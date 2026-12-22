"""Endpoints and renderer options added for the redesigned studio: metrics, overview, search, waveform, models, posters,
4:5 output, editor clip options, sound effects and the translation editor."""
from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path

import httpx
import pytest
from conftest import ff, upload

from app import modelhub
from app.media.ffmpeg import media_info
from app.media.render import cover, framing
from app.providers import ollama
from app.repository import JobRepo
from app.schemas import Scene


@pytest.fixture(autouse=True)
def _no_pulls():
    modelhub._pulls.clear()
    yield
    modelhub._pulls.clear()


def test_metrics_are_measured(client):
    client.get("/api/system/metrics")
    time.sleep(0.1)
    m = client.get("/api/system/metrics").json()
    assert m["cpu"]["threads"] >= 1 and m["cpu"]["name"]
    assert m["cpu"]["load_pct"] is None or 0 <= m["cpu"]["load_pct"] <= 100
    assert m["memory"]["total_gb"] > 0 and 0 <= m["disk"]["used_pct"] <= 100
    assert m["gpu"] or m["gpu_reason"]


def test_overview_counts_only_real_rows(client, settings):
    empty = client.get("/api/overview").json()
    assert empty["videos"] == empty["published"] == empty["approvals"] == 0
    assert empty["social"] == {"views": None, "likes": None, "comments": None, "posts_measured": 0}
    repo = JobRepo(settings)
    j = repo.create("story", {}, title="Rice farming")
    repo.claim_next("w")
    repo.finish(j["id"], ["reel.mp4"], {})
    repo.create("aiimage", {}, title="waiting")
    d = client.get("/api/overview").json()
    assert d["videos"] == 1 and d["videos_week"] == 1 and d["active"] == 1


def test_search_finds_titles_and_escapes_wildcards(client, settings, media_dir):
    JobRepo(settings).create("story", {}, title="អង្គរវត្ត Angkor story")
    a = upload(client, media_dir / "landscape.jpg")
    assert client.get("/api/search", params={"q": "angkor"}).json()["projects"][0]["title"].endswith("story")
    assert client.get("/api/search", params={"q": "អង្គរ"}).json()["projects"]
    assert client.get("/api/search", params={"q": "landscape"}).json()["assets"][0]["id"] == a["id"]
    assert client.get("/api/search", params={"q": "%"}).json() == {"q": "%", "projects": [], "assets": [], "movies": []}
    assert client.get("/api/search", params={"q": ""}).status_code == 422


def test_waveform_shows_the_real_loudness(client, media_dir):
    a = upload(client, media_dir / "long.mp4")  # quiet for 6 s, then loud
    w = client.get(f"/api/assets/{a['id']}/waveform", params={"points": 100}).json()
    assert 95 <= len(w["peaks"]) <= 100 and max(w["peaks"]) == 1
    assert max(w["peaks"][5:40]) < 0.5 < min(w["peaks"][60:90])
    assert client.get(f"/api/assets/{a['id']}/waveform", params={"points": 100}).json() == w
    img = upload(client, media_dir / "landscape.jpg")
    assert client.get(f"/api/assets/{img['id']}/waveform").status_code == 400


# ------------------------------------------------------------------ posters
@pytest.mark.parametrize("aspect,size", [("9:16", (1080, 1920)), ("4:5", (1080, 1350)), ("2:3", (1200, 1800))])
def test_poster_from_picture(client, media_dir, aspect, size):
    a = upload(client, media_dir / "landscape.jpg", license="CC-BY", source="me")
    r = client.post("/api/posters", json={"asset_id": a["id"], "aspect": aspect, "title": "ដំណើរកម្សាន្ត Angkor", "subtitle": "A short film",
                                          "footer": "TUFU", "panel": True, "darken": 30})
    assert r.status_code == 201, r.text
    p = r.json()
    assert (p["width"], p["height"]) == size and p["license"] == "CC-BY" and p["tags"] == "poster"


def test_poster_text_is_drawn_and_input_checked(client, settings):
    r = client.post("/api/posters", json={"title": "Hello", "background": "#112233", "aspect": "1:1"})
    assert r.status_code == 201
    from PIL import Image

    p = r.json()
    with Image.open(settings.assets_dir / p["id"] / p["filename"]) as im:
        bright = sum(im.convert("L").histogram()[200:])
    assert 5_000 < bright < 200_000  # white letters on a plain dark picture (1080x1080)
    assert client.post("/api/posters", json={}).status_code == 400
    assert client.post("/api/posters", json={"title": "x", "color": "red"}).status_code == 422


# ------------------------------------------------------------------ models
class FakeOllama:
    """Just enough of Ollama's HTTP API."""

    def __init__(self, monkeypatch, models):
        self.models, self.calls = list(models), []
        monkeypatch.setattr(httpx, "get", self.get)
        monkeypatch.setattr(httpx, "request", self.request)
        ollama._status_cache.clear()

    def _r(self, url, body, status=200):
        return httpx.Response(status, json=body, request=httpx.Request("GET", url))

    def get(self, url, **kw):
        if url.endswith("/api/tags"):
            return self._r(url, {"models": [{"name": m, "size": 2_000_000_000, "details": {"parameter_size": "3B"}} for m in self.models]})
        if url.endswith("/api/ps"):
            return self._r(url, {"models": []})
        if "/manifests/" in url:
            if "nothing" in url:
                return self._r(url, {}, 404)
            return self._r(url, {"layers": [{"size": 1_500_000_000}], "config": {"size": 500}})
        raise httpx.ConnectError("offline")

    def request(self, method, url, json=None, **kw):
        self.calls.append((method, url, json))
        if url.endswith("/api/delete"):
            self.models.remove(json["model"])
        return self._r(url, {"response": "The sea is blue.", "eval_count": 10, "eval_duration": 2_000_000_000})


def test_model_list_is_honest_when_nothing_runs(client):
    d = client.get("/api/models").json()
    assert d["errors"] == [] and not d["ollama"]["reachable"]
    rows = {m["id"]: m for m in d["models"]}
    assert not rows["ollama:gemma3:4b"]["installed"] and rows["ollama:gemma3:4b"]["actions"] == []
    assert rows["ollama:qwen2.5:3b"]["commercial"] == "no"
    assert {"text", "voice", "speech", "image", "video", "lipsync", "sound"} <= {m["category"] for m in d["models"]}
    assert len(rows) == len(d["models"])  # no duplicates


def test_model_install_checks_before_downloading(client, settings, monkeypatch):
    FakeOllama(monkeypatch, [])
    ok = client.post("/api/models/check", json={"name": "gemma3:1b"}).json()
    assert ok["exact"] and ok["download_gb"] == 1.5
    monkeypatch.setattr(modelhub, "machine", lambda s: {"ram_gb": 16, "vram_gb": 4, "disk_free_gb": 1.0, "min_free_gb": 0})
    bad = client.post("/api/models/install", json={"name": "gemma3:1b"})
    assert bad.status_code == 400 and "free" in bad.json()["detail"]
    assert client.post("/api/models/check", json={"name": "nothing:1b"}).status_code == 400
    assert client.post("/api/models/check", json={"name": "../etc/passwd"}).status_code == 400
    assert modelhub.downloads() == []


def test_model_pull_progress_pause_and_resume(settings, monkeypatch):
    lines = [json.dumps({"status": "pulling", "digest": "a", "total": 100, "completed": n}) for n in (10, 60)]

    class Stream:
        def __init__(self, end):
            self.end = end

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def raise_for_status(self):
            pass

        def iter_lines(self):
            yield from lines
            yield from self.end

    p = modelhub.Pull("x:1b", "http://o")
    monkeypatch.setattr(httpx, "stream", lambda *a, **k: Stream([]))
    modelhub._pull(p)
    assert p.status == "failed" and p.view()["percent"] == 60.0
    p = modelhub.Pull("x:1b", "http://o")
    p.stop.set()
    modelhub._pull(p)
    assert p.status == "paused"
    p = modelhub.Pull("x:1b", "http://o")
    monkeypatch.setattr(httpx, "stream", lambda *a, **k: Stream([json.dumps({"status": "success"})]))
    modelhub._pull(p)
    assert p.status == "done"


def test_default_model_choice_is_used_and_cleared_on_remove(client, settings, monkeypatch):
    fake = FakeOllama(monkeypatch, ["qwen2.5:3b", "qwen2.5:1.5b"])
    assert client.post("/api/models/default", json={"name": "llama9:1b"}).status_code == 400
    assert client.post("/api/models/default", json={"name": "qwen2.5:1.5b"}).status_code == 200
    ollama._status_cache.clear()
    assert ollama.with_choice(settings).ollama_model == "qwen2.5:1.5b"
    from app.providers import llm

    assert llm.status(settings)["chain"] == ["ollama:qwen2.5:1.5b"]
    # a model picked for one task (the Khmer writer) is not replaced by the default
    assert client.post("/api/models/default", json={"name": "qwen2.5:3b", "role": "khmer"}).status_code == 200
    assert ollama.with_choice(ollama.km_settings(settings)).ollama_model == "qwen2.5:3b"
    t = client.post("/api/models/test", json={"name": "qwen2.5:1.5b"}).json()
    assert t["ok"] and t["tokens_per_s"] == 5.0
    assert client.post("/api/models/remove", json={"name": "qwen2.5:1.5b"}).status_code == 400  # needs confirm
    assert client.post("/api/models/remove", json={"name": "qwen2.5:1.5b", "confirm": True}).status_code == 200
    assert fake.models == ["qwen2.5:3b"] and ollama.with_choice(settings).ollama_model == settings.ollama_model


def test_model_space_is_measured_where_ollama_stores_models(settings, monkeypatch):
    """Not on the drive of the studio's data folder: Docker keeps the Ollama volume on its own disk, Windows in the user folder."""
    import shutil
    from types import SimpleNamespace

    from app import hardware

    sizes = {"ollama": 7, "/": 900}
    seen = []

    def usage(path):  # noqa: ANN001
        seen.append(str(path))
        key = "ollama" if "models-here" in str(path) else "/" if str(path) in ("/", "\\") else "data"
        return SimpleNamespace(total=1000 * 1024**3, used=0, free=sizes.get(key, 500) * 1024**3)

    monkeypatch.setattr(shutil, "disk_usage", usage)
    monkeypatch.setattr(hardware, "host_snapshot", lambda s: {"available": True, "drives": [{"letter": "C:", "free_gb": 12.5}, {"letter": "D:", "free_gb": 107}]})
    folder = settings.data_dir / "models-here"
    folder.mkdir()
    monkeypatch.setenv("OLLAMA_MODELS", str(folder))
    monkeypatch.setattr(hardware, "docker_gpu", lambda: {"in_docker": False})
    assert modelhub.machine(settings)["disk_free_gb"] == 7
    monkeypatch.setattr(hardware, "docker_gpu", lambda: {"in_docker": True})
    assert modelhub.machine(settings)["disk_free_gb"] == 12.5  # the smaller of Docker's disk and the Windows drive below it


def test_model_is_removed_only_from_the_ollama_that_was_confirmed(client, settings, monkeypatch):
    fake = FakeOllama(monkeypatch, ["gemma3:1b"])
    monkeypatch.setattr(ollama, "gpu_url", lambda s: "http://gpu:11434")
    body = {"name": "gemma3:1b", "confirm": True}
    assert client.post("/api/models/remove", json=body | {"engine": "Somewhere else"}).status_code == 400
    assert client.post("/api/models/remove", json=body | {"engine": "Ollama (Windows GPU)"}).status_code == 200
    assert [u for m, u, _ in fake.calls if m == "DELETE"] == ["http://gpu:11434/api/delete"]


def test_pausing_a_download_is_not_reported_as_paused_early():
    p = modelhub._pulls["x:1b"] = modelhub.Pull("x:1b", "http://o", status="downloading")
    assert modelhub.pause("x:1b")["status"] == "pausing" == modelhub.downloads()[0]["status"]
    assert modelhub._pull_actions(p) == []
    p.status = "paused"
    assert p.view()["status"] == "paused" and modelhub._pull_actions(p) == ["resume"]


# ------------------------------------------------------------------ renderer options
def test_framing_default_is_the_old_crop():
    assert framing(720, 1280) == framing(720, 1280, Scene()) == cover(720, 1280)
    assert "transpose=1," in framing(720, 1280, Scene(rotate=90))
    assert "pad=720:1280" in framing(720, 1280, Scene(fit="contain"))
    assert "crop=720:1280:(iw-ow)*1.0000" in framing(720, 1280, Scene(zoom=2, pan_x=1))


def _volume(path: Path, start: float, seconds: float) -> float:
    r = subprocess.run(["ffmpeg", "-hide_banner", "-ss", str(start), "-t", str(seconds), "-i", str(path), "-af", "volumedetect", "-vn", "-f", "null", "-"],
                       capture_output=True, text=True)
    return float(r.stderr.split("mean_volume:")[1].split()[0])


def test_editor_options_render(client, media_dir, run_jobs, settings):
    v = upload(client, media_dir / "long.mp4")
    img = upload(client, media_dir / "landscape.jpg")
    beep = upload(client, media_dir / "music.wav")
    body = {"title": "Edited", "storyboard": {"title": "Edited", "scenes": [
        {"asset_id": v["id"], "duration": 2, "trim_start": 7, "speed": 2, "clip_volume": 1, "rotate": 90, "transition": "cut", "motion": "none"},
        {"asset_id": img["id"], "duration": 4, "fit": "contain", "transition": "cut"}]},
        "options": {"aspect": "4:5", "quality": "preview", "voice": {"provider": "none"}, "captions": {"enabled": False},
                    "sfx": [{"asset_id": beep["id"], "start": 4.5, "volume": 1}]}}
    r = client.post("/api/render/story", json=body)
    assert r.status_code == 202, r.text
    run_jobs()
    j = client.get(f"/api/jobs/{r.json()['id']}").json()
    assert j["status"] == "done", j["error"]
    out = settings.jobs_dir / j["id"] / "out" / "reel.mp4"
    info = media_info(out)
    assert (info.width, info.height) == (720, 900) and abs(info.duration - 6) < 0.1 and info.acodec == "aac"
    assert _volume(out, 0.3, 1.4) > -40  # the clip's own sound
    assert _volume(out, 2.5, 1.5) < -60  # nothing between
    assert _volume(out, 4.7, 1.0) > -40  # the placed sound
    assert beep["id"] in {x["asset_id"] for x in j["result"]["metadata"]["assets"]}


# ------------------------------------------------------------------ translation editor
def test_translation_draft_edit_and_render_for_an_upload(client, media_dir, run_jobs, settings, fake_tts, monkeypatch):
    from app.assistant import translate

    monkeypatch.setattr(translate, "translate_segments", lambda s, segs, t, src, check=None, progress=None: (["សួស្តី " + x["text"] for x in segs], "ollama:test"))
    v = upload(client, media_dir / "long.mp4")
    d = client.post("/api/assistant/translate/draft", json={"target_lang": "km", "source_lang": "en", "cues": [
        {"start": 0.5, "end": 2, "text": "Hello."}, {"start": 3, "end": 5, "text": "Good bye."}]})
    assert d.status_code == 201, d.text
    run_jobs()
    draft = client.get(f"/api/jobs/{d.json()['id']}").json()
    assert draft["status"] == "done", draft["error"]
    segs = draft["result"]["segments"]
    assert [s["source"] for s in segs] == ["Hello.", "Good bye."]
    segs[1]["text"] = "លាហើយ"
    r = client.post("/api/assistant/translate/render", json={"asset_id": v["id"], "target_lang": "km", "source_lang": "en", "segments": segs,
                                                            "region": {"mode": "blur", "x": 0, "y": 75, "w": 100, "h": 25},
                                                            "audio": "dub", "burn": True, "original_volume": 0.3})
    assert r.status_code == 201, r.text
    run_jobs()
    j = client.get(f"/api/jobs/{r.json()['id']}").json()
    assert j["status"] == "done", j["error"]
    out = settings.jobs_dir / j["id"] / "out"
    assert {"video-km.mp4", "video-km.srt", "video-km.vtt"} <= set(p.name for p in out.iterdir())
    assert "លាហើយ" in (out / "video-km.srt").read_text(encoding="utf-8")
    assert (out / "video-km.vtt").read_text(encoding="utf-8").startswith("WEBVTT")
    assert j["result"]["captions_burned"] and j["result"]["edited"]
    info = media_info(out / "video-km.mp4")
    assert (info.width, info.height) == (640, 360) and info.acodec == "aac"


def test_translation_input_errors(client):
    assert client.post("/api/assistant/translate/draft", json={"target_lang": "km"}).status_code == 400
    assert client.post("/api/assistant/translate/draft", json={"target_lang": "th", "cues": [{"start": 0, "end": 1, "text": "x"}]}).status_code == 422
    seg = {"start": 2, "end": 1, "text": "x"}
    assert client.post("/api/assistant/translate/render", json={"target_lang": "km", "segments": [seg]}).status_code == 400
    assert client.post("/api/assistant/translate/render", json={"target_lang": "km", "segments": []}).status_code == 422


def test_long_dub_is_mixed_in_groups(settings):
    from app.assistant.translate import _group_dubs
    from app.context import JobContext

    ctx = JobContext(JobRepo(settings).create("translate", {}), settings)
    ff("-f", "lavfi", "-i", "sine=f=500:d=0.2", str(ctx.work / "dub-0.mp3"))
    parts = [(i * 0.3, ctx.work / "dub-0.mp3", 1.0) for i in range(85)]
    out = _group_dubs(ctx, parts, 26)
    assert len(out) == 3 and all(p.is_file() for _, p, _ in out)
    assert _group_dubs(ctx, parts[:5], 26) == parts[:5]


def test_translation_with_a_third_alphabet_is_retried_then_reported(settings, monkeypatch):
    from app.assistant import translate

    assert translate.wrong_letters("ទឹក Angkor ២០", "km") == "" and translate.wrong_letters("నీరు ធម្មជាតិ", "km") == "నర"
    assert translate.wrong_letters("plain café", "en") == "" and translate.wrong_letters("ទឹក", "en") != ""
    answers = ["నీరు ល្អ\nផឹកទឹក", "ទឹកល្អ"]
    asked: list[str] = []

    def fake(s, model, prompt, system):
        asked.append(prompt)
        return answers[len(asked) - 1]

    monkeypatch.setattr("app.providers.gemini.subtitle_text", fake)
    segs = [{"start": 0, "end": 1, "text": "Good water"}, {"start": 1, "end": 2, "text": "Drink water"}]
    assert translate.translate_segments(settings, segs, "km", "en")[0] == ["ទឹកល្អ", "ផឹកទឹក"]
    assert len(asked) == 2 and "Good water" in asked[1] and "Drink water" in asked[1] and "only row 1 " in asked[1]  # only the wrong line is asked again


def test_failed_second_try_keeps_the_first_translation(settings, monkeypatch):
    from app.assistant import translate
    from app.providers import ProviderError

    calls = []

    def fake(*a, **k):  # noqa: ANN002, ANN003
        calls.append(1)
        if len(calls) > 1:
            raise ProviderError("the model stopped")
        return "నీరు ល្អ"

    monkeypatch.setattr("app.providers.gemini.subtitle_text", fake)
    assert translate.translate_segments(settings, [{"start": 0, "end": 1, "text": "Good water"}], "km", "en")[0] == ["నీరు ល្អ"]


def test_short_clip_with_its_own_sound_is_not_played_backwards(client, media_dir, run_jobs, settings, tmp_path, monkeypatch):
    """Sound cannot follow the forward-backward loop, so a clip that keeps its sound repeats forwards."""
    from app.context import JobContext

    clip = tmp_path / "short.mp4"
    ff("-f", "lavfi", "-i", "testsrc2=s=320x180:r=30", "-f", "lavfi", "-i", "sine=f=400", "-t", "2", "-pix_fmt", "yuv420p", str(clip))
    v = upload(client, clip)
    graphs = []
    real = JobContext.ffmpeg
    monkeypatch.setattr(JobContext, "ffmpeg", lambda self, args, **k: graphs.append(" ".join(map(str, args))) or real(self, args, **k))
    for volume in (0, 1):
        graphs.clear()
        r = client.post("/api/render/story", json={"title": "x", "storyboard": {"title": "x", "scenes": [
            {"asset_id": v["id"], "duration": 5, "clip_volume": volume, "transition": "cut", "motion": "none"}]},
            "options": {"quality": "preview", "voice": {"provider": "none"}, "captions": {"enabled": False}}})
        run_jobs()
        j = client.get(f"/api/jobs/{r.json()['id']}").json()
        assert j["status"] == "done", j["error"]
        assert any("reverse" in g for g in graphs) is (volume == 0)


def test_other_websites_cannot_change_anything(client, media_dir):
    """A page on the internet that is open in the same browser can send simple requests to localhost; the studio refuses them."""
    evil = {"Origin": "https://evil.example"}
    with (media_dir / "landscape.jpg").open("rb") as f:
        assert client.post("/api/assets", files={"file": f}, headers=evil).status_code == 403
    assert client.post("/api/approvals/0123456789abcdef/cancel", headers=evil).status_code == 403
    assert client.post("/api/approvals/0123456789abcdef/cancel", headers={"Origin": "null"}).status_code == 403
    assert client.post("/api/master/stop", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
    assert client.get("/api/assets").json() == []
    # The studio's own pages on this computer still work. There is no login, so a network address gets nothing.
    for host in ("localhost:8090", "127.0.0.1:8090"):
        r = client.post("/api/models/pause", json={"name": "x:1b"}, headers={"Host": host, "Origin": f"http://{host}"})
        assert r.status_code == 400 and "not downloading" in r.json()["detail"]
    for host in ("192.168.1.5:8090", "studio.home"):
        assert client.post("/api/models/pause", json={"name": "x:1b"}, headers={"Host": host, "Origin": f"http://{host}"}).status_code == 403
    assert client.post("/api/models/pause", json={"name": "x:1b"}).status_code == 400


def test_translator_model_choice(client, media_dir, run_jobs, settings, monkeypatch):
    from app.providers import transcribe

    object.__setattr__(settings, "whisper_model", "small")
    monkeypatch.setenv("WHISPER_MODEL", "small")
    folder = settings.models_dir / "faster-whisper-base"
    folder.mkdir(parents=True)
    for name in ("model.bin", "config.json"):
        (folder / name).touch()
    body = {"video_asset_id": upload(client, media_dir / "long.mp4")["id"]}
    assert client.post("/api/analyze", json=body | {"transcription_model": "../base"}).status_code == 400
    assert "base" in client.get("/api/assistant/status").json()["transcription_models"]
    monkeypatch.setattr(transcribe, "status", lambda s: {"ready": True})

    def recognize(s, *args, **kwargs):
        assert s.whisper_model == "base" and not s.whisper_allow_download and not s.whisper_model_km
        return {"segments": [{"start": 0, "end": 1, "text": "Test"}], "language": "en", "model": "base"}

    monkeypatch.setattr(transcribe, "transcribe", recognize)
    response = client.post("/api/analyze", json=body | {"transcription_model": "base"})
    assert response.status_code == 202, response.text
    run_jobs()
    job = client.get("/api/jobs/" + response.json()["id"]).json()
    assert job["status"] == "done", job["error"]
    assert job["result"]["transcription_model"] == "base" and settings.whisper_model == "small"


def test_translator_clone_and_background(client, media_dir, settings, run_jobs, monkeypatch):
    from app import voices
    from app.assistant import anime
    from app.providers import tts

    endpoint = "/api/assistant/translate/render"
    video = upload(client, media_dir / "long.mp4")
    audio = upload(client, media_dir / "voice.mp3")
    preset = client.post("/api/voices/presets", json={"engine": "voxcpm", "name": "Test speaker", "ref_asset_id": audio["id"],
                         "consent": True, "consent_statement": "Test fixture with permission for this test."})
    assert preset.status_code == 201, preset.text
    body = {"target_lang": "en", "asset_id": video["id"], "burn": False}
    dub = body | {"audio": "dub", "separate_vocals": True, "segments": [{"start": 0, "end": 1, "text": "Test", "source": "Source"}]}
    assert client.post(endpoint, json=dub | {"preset_id": "a" * 32}).status_code == 400
    monkeypatch.setattr(tts, "synthesize", lambda *a: pytest.fail("Unexpected Edge request"))

    def synth(s, spec, text, lang, path, check):
        assert spec.ref_path.is_file() and spec.consent and spec.engine == "voxcpm"
        ff("-f", "lavfi", "-i", "sine=f=700:d=1", str(path))
        return tts.TTSResult(path, 1, [])

    def separate(ctx, src, duration, audio_index):
        path = ctx.work / "test-bed.wav"
        ff("-f", "lavfi", "-i", f"sine=f=320:d={duration}", str(path))
        return path

    monkeypatch.setattr(voices, "narrate", synth)
    monkeypatch.setattr(anime, "separate", separate)
    for request in [body | {"audio": "background", "segments": []}, dub | {"preset_id": preset.json()["id"]}]:
        response = client.post(endpoint, json=request)
        assert response.status_code == 201, response.text
        run_jobs()
        job = client.get("/api/jobs/" + response.json()["id"]).json()
        assert job["status"] == "done", job["error"]
        assert job["result"]["requires_review"]
        if request["audio"] == "background":
            assert job["outputs"][0].endswith("background.mp4")
        else:
            assert job["result"]["voice"].startswith("voxcpm2:clone") and job["result"]["separate_vocals"]
