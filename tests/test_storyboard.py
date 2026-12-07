"""AI Movie Studio A11: storyboard versions, frame images, cached scene rendering and the rough cut (real FFmpeg,
fake text AI / TTS / image service)."""

import hashlib
import subprocess

import pytest

from tests.test_characters import _with_screenplay
from tests.test_moviestudio import FakeWriter


@pytest.fixture()
def writer(monkeypatch):
    from app.providers import llm

    w = FakeWriter()
    monkeypatch.setattr(llm, "generate_json", w)
    monkeypatch.setattr(llm, "available", lambda s: True)
    return w


@pytest.fixture()
def fakes(monkeypatch, tmp_path):
    """Fake Edge TTS (a short tone per line, cached like the real preview) and a fake local image service."""
    from app.providers import imagegen, tts

    calls = {"tts": 0, "img": []}

    def preview(settings, text, lang, voice, rate, pitch=0):  # noqa: ANN001
        out = settings.cache_dir / f"tts-{hashlib.sha256(f'{voice}|{rate}|{pitch}|{text}'.encode()).hexdigest()[:16]}.mp3"
        if not out.exists():
            calls["tts"] += 1
            secs = min(2.0, 0.6 + len(text) / 80)
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"sine=frequency=440:duration={secs}", "-ar", "48000",
                            str(out)], check=True)
        return out

    def generate(settings, prompt, out_dir, *, aspect="9:16", seed=None, negative="", **kw):  # noqa: ANN001
        calls["img"].append((prompt, seed, negative, aspect))
        f = tmp_path / f"img-{len(calls['img'])}.png"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=0x336699:s=512x896", "-frames:v", "1", str(f)], check=True)
        return f, {"checkpoint": "FakeLCM", "seed": seed}

    monkeypatch.setattr(tts, "preview", preview)
    monkeypatch.setattr(imagegen, "generate", generate)
    return calls


def _storyboard(client, run_jobs, monkeypatch, approve=True, **kw):  # noqa: ANN001
    p = _with_screenplay(client, run_jobs, monkeypatch)
    r = client.post(f"/api/movie-projects/{p['id']}/storyboards", json=kw)
    assert r.status_code == 201, r.text
    run_jobs()
    if approve:
        assert client.post(f"/api/movie-projects/{p['id']}/storyboards/1/approve", json={}).status_code == 200
    return p, client.get(f"/api/movie-projects/{p['id']}/storyboards/1").json()


def test_storyboard_frames_use_the_cast_looks_and_safe_prompts(client, run_jobs, writer, monkeypatch, fakes):
    p, sb = _storyboard(client, run_jobs, monkeypatch, approve=False)
    frames = sb["frames"]
    assert sb["screenplay_version"] == 1 and sb["settings"]["aspect"] == "9:16" and len(frames) == 9
    f = frames[0]
    assert f["move"] == "dolly" and f["characters"][:2] == ["Sokha", "Vann"]  # "slow dolly"; speakers added
    # the child is drawn as a child in modest clothes, the adult fully clothed; the CPU model ignores negatives,
    # so both rules are in the prompt itself
    assert "10-year-old" in f["prompt"] and "red scarf" in f["prompt"] and "fully clothed" in f["prompt"]
    # live finding: CLIP reads ~77 tokens; long prompts lost the safety words at the end -> short, safety first
    for fr in frames:
        w = fr["prompt"].split()
        assert len(w) <= 55 and "10-year-old" in " ".join(w[:20]) and "modest" in " ".join(w[:30])
        assert fr["approved"] is False
    assert "adult body" in f["negative"]
    assert f["image_source"] == "ai_image (FakeLCM)" and len(fakes["img"]) == 9
    assert len({fr["seed"] for fr in frames}) == 9
    assert client.get(f"/api/movie-projects/{p['id']}/frames/{f['image']}").status_code == 200
    assert client.get(f"/api/movie-projects/{p['id']}/frames/..%2F..%2Fstudio.db").status_code in (404, 422)

    # drawing again reuses every image; a rejected frame gets a new seed and a new picture
    client.post(f"/api/movie-projects/{p['id']}/storyboards/1/draw", json={})
    run_jobs()
    assert len(fakes["img"]) == 9
    client.post(f"/api/movie-projects/{p['id']}/storyboards/1/approve", json={})
    client.post(f"/api/movie-projects/{p['id']}/storyboards/1/draw", json={"seqs": [2], "new_seed": True})
    run_jobs()
    after = client.get(f"/api/movie-projects/{p['id']}/storyboards/1").json()["frames"]
    assert after[0]["approved"] is True and after[1]["approved"] is False  # a new picture must be looked at again
    assert len(fakes["img"]) == 10 and after[1]["seed"] != frames[1]["seed"] and after[1]["image"] != frames[1]["image"]
    assert after[0]["image"] == frames[0]["image"]


def test_frames_without_image_ai_use_labelled_fallbacks(client, run_jobs, writer, monkeypatch, fakes):
    from app.providers import ProviderError, imagegen

    def down(*a, **k):  # noqa: ANN002, ANN003
        raise ProviderError("Local image service not configured")

    monkeypatch.setattr(imagegen, "generate", down)
    _, sb = _storyboard(client, run_jobs, monkeypatch)
    f = sb["frames"][0]
    assert f["image"] and f["image_source"] == "placeholder card (no AI image)" and "not configured" in f["image_note"]


def test_scene_render_is_cached_resumable_and_joins_a_rough_cut(client, run_jobs, writer, monkeypatch, fakes, settings):
    from app.media.ffmpeg import media_info

    p, _ = _storyboard(client, run_jobs, monkeypatch)
    pid = p["id"]
    # three scenes only, to keep the test fast
    sp = client.get(f"/api/movie-projects/{pid}/screenplays/1").json()
    assert client.post(f"/api/movie-projects/{pid}/storyboards/1/render", json={"quality": "preview", "seqs": [1, 2, 3]}).status_code == 202
    assert client.post(f"/api/movie-projects/{pid}/storyboards/1/render", json={}).status_code == 409  # one job at a time
    run_jobs()
    sb = client.get(f"/api/movie-projects/{pid}/storyboards/1").json()
    clips = [f["render"]["preview"] for f in sb["frames"][:3]]
    assert not any("preview" in (f.get("render") or {}) for f in sb["frames"][3:])
    n_lines = 1 + len(sp["scenes"][0]["dialogue"])
    distinct = {("Narrator", sc["narration"]) for sc in sp["scenes"][:3]} | {(d["character"], d["line"]) for sc in sp["scenes"][:3]
                                                                           for d in sc["dialogue"]}
    assert fakes["tts"] == len(distinct)  # each line voiced once per voice (the identical narration is reused)
    for c in clips:
        info = media_info(settings.data_dir / "scene_cache" / pid / c["file"])
        assert (info.width, info.height) == (720, 1280) and info.has_audio and info.vcodec == "h264"
        assert c["duration"] >= 3.0 and c["parts"] == n_lines and c["cached"] is False
    assert sb["rough_cut"] == {}  # not every scene has a clip yet

    # the rest of the film: finished scenes come from the cache, the rough cut is joined
    client.post(f"/api/movie-projects/{pid}/storyboards/1/render", json={"quality": "preview"})
    run_jobs()
    sb = client.get(f"/api/movie-projects/{pid}/storyboards/1").json()
    cut = sb["rough_cut"]["preview"]
    total = sum(f["render"]["preview"]["duration"] for f in sb["frames"])
    assert cut["scenes"] == 9 and abs(cut["duration"] - total) < 1.0 and "not AI video" in cut["label"]
    assert client.get(f"/api/movie-projects/{pid}/rough-cuts/{cut['file']}").status_code == 200
    assert client.get(f"/api/movie-projects/{pid}/scene-clips/{clips[0]['file']}").status_code == 200
    assert all(f["render"]["preview"]["cached"] == (f["seq"] <= 3) for f in sb["frames"])

    # an edited scene is the only one rendered again
    tts_before = fakes["tts"]
    sc2 = sp["scenes"][1]
    client.put(f"/api/movie-projects/{pid}/screenplays/1/scenes/2", json={"dialogue": [{"character": "Vann", "line": "ខ្ញុំត្រឡប់មកវិញ។"}]})
    client.post(f"/api/movie-projects/{pid}/storyboards/1/render", json={"quality": "preview"})
    run_jobs()
    sb2 = client.get(f"/api/movie-projects/{pid}/storyboards/1").json()
    redone = [f["seq"] for f in sb2["frames"] if not f["render"]["preview"]["cached"]]
    assert redone == [2] and fakes["tts"] == tts_before + 1  # only the new line was voiced
    assert sb2["frames"][1]["render"]["preview"]["file"] != sb["frames"][1]["render"]["preview"]["file"]
    assert sc2["seq"] == 2


def test_render_failure_keeps_finished_scenes(client, run_jobs, writer, monkeypatch, fakes):
    from app.providers import ProviderError, tts

    p, _ = _storyboard(client, run_jobs, monkeypatch)
    real = tts.preview
    n = {"i": 0}

    def flaky(settings, text, *a, **k):  # noqa: ANN001, ANN002, ANN003
        n["i"] += 1
        if n["i"] > 6:  # the service drops during scene 3
            raise ProviderError("Edge TTS failed after 3 attempts")
        return real(settings, text, *a, **k)

    monkeypatch.setattr(tts, "preview", flaky)
    client.post(f"/api/movie-projects/{p['id']}/storyboards/1/render", json={"seqs": [1, 2, 3]})
    run_jobs()
    sb = client.get(f"/api/movie-projects/{p['id']}/storyboards/1").json()
    job = client.get(f"/api/jobs/{sb['job_id']}").json()
    assert job["status"] == "failed" and "2 scene(s) are saved" in job["error"]
    assert [bool((f.get("render") or {}).get("preview")) for f in sb["frames"][:3]] == [True, True, False]
    assert sb["status"] == "ready"  # not stuck in "rendering"


def test_storyboard_needs_a_finished_screenplay_and_valid_input(client, run_jobs, writer, monkeypatch):
    from tests.test_moviestudio import _project

    p = _project(client, lang="km")
    assert client.post(f"/api/movie-projects/{p['id']}/storyboards", json={}).status_code == 409
    p2 = _with_screenplay(client, run_jobs, monkeypatch)
    assert client.post(f"/api/movie-projects/{p2['id']}/storyboards", json={"aspect": "4:3"}).status_code == 422
    r = client.post(f"/api/movie-projects/{p2['id']}/storyboards", json={"aspect": "16:9", "draw": False})
    assert r.status_code == 201 and r.json()["job"] is None
    f = client.put(f"/api/movie-projects/{p2['id']}/storyboards/1/frames/1", json={"move": "pan_left", "prompt": "a quiet temple at dawn"}).json()
    assert f["move"] == "pan_left" and f["edited"] is True
    assert client.put(f"/api/movie-projects/{p2['id']}/storyboards/1/frames/1", json={"move": "spin"}).status_code == 422


def test_unapproved_pictures_are_never_rendered(client, run_jobs, writer, monkeypatch, fakes):
    p, _ = _storyboard(client, run_jobs, monkeypatch, approve=False)
    r = client.post(f"/api/movie-projects/{p['id']}/storyboards/1/render", json={"seqs": [1]})
    assert r.status_code == 409 and "approve the pictures of scene(s) 1" in r.text
    assert client.put(f"/api/movie-projects/{p['id']}/storyboards/1/frames/1", json={"approved": True}).json()["approved"] is True
    assert client.post(f"/api/movie-projects/{p['id']}/storyboards/1/render", json={"seqs": [1]}).status_code == 202
    assert client.post(f"/api/movie-projects/{p['id']}/storyboards/1/render", json={"seqs": [2]}).status_code == 409


def test_frame_prompt_covers_people_the_picture_mentions():
    from app.moviestudio import storyboard

    cast = {"srey": {"name": "Srey", "kind": "character", "data": {"voice_type": "child", "look": "girl, ponytail"}},
            "thong": {"name": "Thong", "kind": "character", "data": {"voice_type": "male", "look": "man, shabby outfit"}}}
    scene = {"characters": ["Srey"], "dialogue": [], "visual": "Srey sits beside Thong, who is wounded, in a long detailed jungle " * 4}
    prompt, negative = storyboard.frame_prompt("2d_animation", scene, cast)
    w = prompt.split()
    assert len(w) <= 55 and "shabby outfit" in prompt and "everyone fully clothed" in " ".join(w[:35])
    assert "adult body" in negative
