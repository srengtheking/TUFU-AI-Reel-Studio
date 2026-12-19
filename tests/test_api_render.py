"""Integration tests: API + validation + real FFmpeg rendering for all three modes."""
from __future__ import annotations

import json
import time

import pytest
from conftest import upload

from app.media.ffmpeg import media_info, probe

pytestmark = pytest.mark.slow


def wait_done(client, jid: str) -> dict:
    j = client.get(f"/api/jobs/{jid}").json()
    return j


def out_path(settings, jid: str, name: str):
    return settings.jobs_dir / jid / "out" / name


# ------------------------------------------------------------------ health / validation / security
def test_health_and_capabilities(client):
    h = client.get("/api/health").json()
    assert h["status"] == "ok" and h["ffmpeg"]["ffmpeg"]
    caps = client.get("/api/capabilities").json()
    assert "km" in caps["voices"] and caps["ollama"]["reachable"] is False
    assert caps["visual_providers"]["template"] is True


@pytest.mark.parametrize("name,status", [("fake.jpg", 400), ("notes.txt", 400), ("truncated.mp4", 400)])
def test_rejects_invalid_uploads(client, media_dir, settings, name, status):
    with (media_dir / name).open("rb") as f:
        r = client.post("/api/assets", files={"file": (name, f)})
    assert r.status_code == status, r.text
    assert not list(settings.tmp_dir.glob("up-*")), "partial upload must be cleaned"
    assert client.get("/api/assets").json() == []


def test_upload_size_limit(client, media_dir, settings, monkeypatch):
    from app import config

    monkeypatch.setenv("MAX_UPLOAD_MB", "0")
    config.get_settings.cache_clear()
    with (media_dir / "landscape.jpg").open("rb") as f:
        r = client.post("/api/assets", files={"file": ("a.jpg", f)})
    assert r.status_code == 413
    assert not list(config.get_settings().tmp_dir.glob("up-*"))


def test_kind_mismatch_rejected(client, media_dir):
    with (media_dir / "music.wav").open("rb") as f:
        r = client.post("/api/assets", files={"file": ("m.wav", f)}, data={"kind": "image"})
    assert r.status_code == 400


def test_transport_stream_named_mp4(client, tmp_path, settings):
    import hashlib

    from app.media.ffmpeg import run

    path = tmp_path / "episode.mp4"
    run(["-f", "lavfi", "-i", "color=size=320x180", "-f", "lavfi", "-i", "sine", "-t", "2",
         "-map", "0:v", "-map", "1:a", "-map", "1:a", "-c:v", "libx264", "-c:a", "aac", "-f", "mpegts", path])
    original = path.read_bytes()
    asset = upload(client, path, kind="video")
    stored = settings.assets_dir / asset["id"] / "original.mp4"
    assert stored.read_bytes()[4:8] == b"ftyp"
    assert asset["sha256"] == hashlib.sha256(stored.read_bytes()).hexdigest()
    assert asset["mime"] == "video/mp4"
    assert [s["codec_name"] for s in probe(stored)["streams"]] == ["h264", "aac", "aac"]
    assert path.read_bytes() == original
    assert not list(settings.tmp_dir.glob("up-*"))


def test_asset_metadata_and_rotation(client, media_dir):
    img = upload(client, media_dir / "landscape.jpg", license="CC-BY 4.0", source="my camera")
    assert img["kind"] == "image" and img["width"] == 640 and img["license"] == "CC-BY 4.0"
    rot = upload(client, media_dir / "rotated.mp4")
    assert rot["kind"] == "video" and (rot["width"], rot["height"]) == (270, 480), "rotation must swap display size"
    assert rot["has_audio"] is False
    assert client.get(f"/api/assets/{img['id']}/thumbnail").status_code == 200


def test_media_serving_is_restricted(client, settings):
    for url in ("/media/../studio.db", "/media/abc/..%2Fstudio.db", "/media/nonexistent/reel.mp4", "/studio.db", "/api/assets/x/content"):
        r = client.get(url)
        assert r.status_code == 404 or "SQLite" not in r.text, url
    assert client.get("/data/studio.db").headers.get("content-type", "").startswith("text/html") or client.get("/data/studio.db").status_code == 404


def test_render_request_validation(client):
    r = client.post("/api/render/story", json={"storyboard": {"scenes": []}})
    assert r.status_code == 422
    r = client.post("/api/render/story", json={"storyboard": {"scenes": [{"narration": "x", "asset_id": "0" * 32}]}, "options": {"voice": {"provider": "none"}}})
    assert r.status_code == 400 and "not found" in r.text
    r = client.post("/api/render/story", json={"storyboard": {"scenes": [{"narration": "x"}]}, "options": {"captions": {"color": "red"}}})
    assert r.status_code == 422


# ------------------------------------------------------------------ text mode
def test_text_mode_template_no_voice(client, settings, run_jobs):
    sb = client.post("/api/storyboard", json={"topic": "Drink water. Sleep well. Walk daily.", "lang": "en", "seconds": 9, "provider": "manual"}).json()
    r = client.post("/api/render/story", json={"mode": "text", "storyboard": sb, "options": {"voice": {"provider": "none"}, "quality": "preview"}})
    assert r.status_code == 202, r.text
    jid = r.json()["id"]
    run_jobs()
    job = wait_done(client, jid)
    assert job["status"] == "done", job
    v = job["result"]["verify"]
    assert (v["width"], v["height"]) == (720, 1280) and v["vcodec"] == "h264" and v["has_audio"] is False
    info = media_info(out_path(settings, jid, "reel.mp4"))
    assert abs(info.duration - sb_total(sb)) < 0.3
    assert "captions.srt" in job["files"] and "procedural template" in job["result"]["metadata"]["visuals"][0]
    assert client.get(job["outputs"][0]).status_code == 200
    assert not (settings.jobs_dir / jid / "work").exists(), "intermediate files cleaned"


def sb_total(sb: dict) -> float:
    return sum(s["duration"] for s in sb["scenes"])


def test_text_mode_khmer_with_tts_and_music_final_1080(client, settings, media_dir, run_jobs, fake_tts):
    music = upload(client, media_dir / "music.wav")
    text = "សួស្តី! នេះជាការសាកល្បងវីដេអូខ្លី។ សូមអរគុណ។"
    sb = client.post("/api/storyboard", json={"topic": text, "lang": "km", "seconds": 6, "provider": "manual"}).json()
    body = {"mode": "text", "storyboard": sb, "options": {"voice": {"provider": "edge"}, "music": {"asset_id": music["id"], "ducking": True},
                                                         "brand": {"watermark_text": "TUFU"}, "captions": {"style": "boxed"}}}
    jid = client.post("/api/render/story", json=body).json()["id"]
    run_jobs()
    job = wait_done(client, jid)
    assert job["status"] == "done", job
    v = job["result"]["verify"]
    assert (v["width"], v["height"]) == (1080, 1920) and v["acodec"] == "aac"
    video_stream = next(stream for stream in probe(out_path(settings, jid, "reel.mp4"))["streams"] if stream["codec_type"] == "video")
    assert video_stream["pix_fmt"] == "yuv420p" and video_stream["r_frame_rate"] == "30/1"
    srt = out_path(settings, jid, "captions.srt").read_text(encoding="utf-8")
    assert "សួស្តី" in srt
    meta = json.loads(out_path(settings, jid, "metadata.json").read_text(encoding="utf-8"))
    assert meta["lang"] == "km" and meta["assets"][0]["license"] == "user-owned"


# ------------------------------------------------------------------ image mode
def test_image_mode_transitions_logo_upload_voice_square(client, settings, media_dir, run_jobs):
    a = upload(client, media_dir / "landscape.jpg")
    b = upload(client, media_dir / "portrait.png")
    voice = upload(client, media_dir / "voice.mp3")
    sb = {"lang": "en", "scenes": [
        {"asset_id": a["id"], "duration": 2, "narration": "First image here.", "motion": "pan_left"},
        {"asset_id": b["id"], "duration": 2, "narration": "Second image.", "transition": "slideleft", "overlay_text": "Title"},
        {"asset_id": a["id"], "duration": 1.5, "transition": "cut", "motion": "zoom_out"},
    ]}
    body = {"mode": "image", "storyboard": sb, "options": {"aspect": "1:1", "quality": "preview", "voice": {"provider": "upload", "audio_asset_id": voice["id"]},
                                                          "brand": {"logo_asset_id": a["id"], "position": "bottom-left"}}}
    jid = client.post("/api/render/story", json=body).json()["id"]
    run_jobs()
    job = wait_done(client, jid)
    assert job["status"] == "done", job
    v = job["result"]["verify"]
    assert (v["width"], v["height"]) == (720, 720) and v["has_audio"]
    # voice (4 s) longer than scenes (5.5 s)? no -> total stays 5.5
    assert abs(v["duration"] - 5.5) < 0.2


def test_image_mode_with_video_scene_and_16_9(client, settings, media_dir, run_jobs):
    vid = upload(client, media_dir / "rotated.mp4")
    sb = {"lang": "en", "scenes": [{"asset_id": vid["id"], "duration": 4, "narration": "Looping a short rotated clip."}]}
    jid = client.post("/api/render/story", json={"mode": "image", "storyboard": sb, "options": {"aspect": "16:9", "quality": "preview", "voice": {"provider": "none"}}}).json()["id"]
    run_jobs()
    job = wait_done(client, jid)
    assert job["status"] == "done", job
    assert job["result"]["verify"]["width"] == 1280 and abs(job["result"]["verify"]["duration"] - 4) < 0.2


# ------------------------------------------------------------------ long mode
def test_long_mode_manual_split(client, settings, media_dir, run_jobs):
    vid = upload(client, media_dir / "long.mp4")
    jid = client.post("/api/render/long", json={"video_asset_id": vid["id"], "split_seconds": 5, "options": {"quality": "preview"}}).json()["id"]
    run_jobs()
    job = wait_done(client, jid)
    assert job["status"] == "done", job
    mp4s = [f for f in job["files"] if f.endswith(".mp4")]
    assert mp4s == ["reel-1.mp4", "reel-2.mp4", "reel-3.mp4"]
    durs = [c["duration"] for c in job["result"]["clips"]]
    assert abs(durs[0] - 5) < 0.15 and abs(durs[2] - 2) < 0.2
    assert all(c["has_audio"] and c["acodec"] == "aac" for c in job["result"]["clips"])


def test_long_mode_clips_fit_captions_music(client, settings, media_dir, run_jobs):
    vid = upload(client, media_dir / "long.mp4")
    music = upload(client, media_dir / "music.wav")
    body = {"video_asset_id": vid["id"], "crop": "fit", "clips": [{"start": 1, "end": 4.5, "title": "A"}, {"start": 6, "end": 9}],
            "transcript": [{"start": 1.2, "end": 3.0, "text": "Hello from the transcript"}, {"start": 6.5, "end": 8, "text": "សួស្តី"}],
            "options": {"quality": "preview", "music": {"asset_id": music["id"]}}}
    jid = client.post("/api/render/long", json=body).json()["id"]
    run_jobs()
    job = wait_done(client, jid)
    assert job["status"] == "done", job
    assert "reel-1.srt" in job["files"] and "reel-2.srt" in job["files"]
    assert abs(job["result"]["clips"][0]["duration"] - 3.5) < 0.15


def test_long_mode_track_falls_back_without_faces(client, settings, media_dir, run_jobs):
    vid = upload(client, media_dir / "long.mp4")
    jid = client.post("/api/render/long", json={"video_asset_id": vid["id"], "crop": "track", "clips": [{"start": 0, "end": 3}], "options": {"quality": "preview"}}).json()["id"]
    run_jobs()
    job = wait_done(client, jid)
    assert job["status"] == "done", job
    assert job["result"]["clips"][0]["crop"] in ("center", "track")


def test_analyze_candidates_without_transcript(client, settings, media_dir, run_jobs):
    vid = upload(client, media_dir / "long.mp4")
    jid = client.post("/api/analyze", json={"video_asset_id": vid["id"], "target_seconds": 10}).json()["id"]
    run_jobs()
    job = wait_done(client, jid)
    assert job["status"] == "done", job
    res = job["result"]
    assert res["candidates"] and any(5 <= c <= 7 for c in res["scene_cuts"]), res["scene_cuts"]
    assert "not predictions" in res["disclaimer"]
    assert res["notes"], "should explain transcript was skipped"


# ------------------------------------------------------------------ job lifecycle
def test_cancel_running_job(client, settings, media_dir):
    """Cancel while the worker renders; FFmpeg is killed and the job ends as cancelled."""
    import threading

    from app.worker import Worker

    sb = {"lang": "en", "scenes": [{"duration": 60, "narration": "long scene " * 20}]}
    jid = client.post("/api/render/story", json={"storyboard": sb, "options": {"voice": {"provider": "none"}}}).json()["id"]
    w = Worker(settings, "cancel-test")
    t = threading.Thread(target=w.run_once)
    t.start()
    for _ in range(100):
        if client.get(f"/api/jobs/{jid}").json()["status"] == "running":
            break
        time.sleep(0.1)
    time.sleep(1.0)
    assert client.post(f"/api/jobs/{jid}/cancel").status_code == 200
    t.join(timeout=60)
    assert not t.is_alive()
    job = client.get(f"/api/jobs/{jid}").json()
    assert job["status"] == "cancelled"
    # retry then delete
    assert client.post(f"/api/jobs/{jid}/retry").json()["status"] == "queued"
    assert client.delete(f"/api/jobs/{jid}").status_code == 409
    client.post(f"/api/jobs/{jid}/cancel")
    assert client.delete(f"/api/jobs/{jid}").status_code == 200


def test_restart_recovery_requeues_and_preserves_done(client, settings, run_jobs):
    from app.repository import JobRepo

    repo = JobRepo(settings)
    sb = {"lang": "en", "scenes": [{"duration": 2, "narration": "hi"}]}
    jid = client.post("/api/render/story", json={"storyboard": sb, "options": {"voice": {"provider": "none"}, "quality": "preview"}}).json()["id"]
    claimed = repo.claim_next("crashed-worker")  # simulate a worker that died mid-job
    assert claimed["id"] == jid
    with __import__("sqlite3").connect(settings.db_path) as c:
        c.execute("UPDATE jobs SET heartbeat_at=? WHERE id=?", (time.time() - 3600, jid))
    run_jobs()  # new worker recovers the stale job and completes it
    job = client.get(f"/api/jobs/{jid}").json()
    assert job["status"] == "done" and job["attempts"] == 2
    # done jobs survive an app restart (new app instance, same data dir)
    from fastapi.testclient import TestClient

    from app.main import create_app

    with TestClient(create_app(), base_url="https://testserver", cookies=client.cookies) as c2:
        assert c2.get(f"/api/jobs/{jid}").json()["status"] == "done"
        assert c2.get("/api/jobs").json()["total"] >= 1


def test_failed_job_reports_error(client, settings, run_jobs, monkeypatch):
    from app.providers import ProviderError, tts

    def boom(*a, **k):
        raise ProviderError("Edge TTS failed (offline). Retry, choose 'No voice', or upload your own narration audio.")

    monkeypatch.setattr(tts, "synthesize", boom)
    jid = client.post("/api/render/story", json={"storyboard": {"scenes": [{"narration": "hello"}]}}).json()["id"]
    run_jobs()
    job = client.get(f"/api/jobs/{jid}").json()
    assert job["status"] == "failed" and "No voice" in job["message"]


def test_legacy_multipart_endpoint(client, settings, media_dir, run_jobs):
    with (media_dir / "landscape.jpg").open("rb") as f:
        r = client.post("/api/jobs", data={"mode": "image", "topic": "Legacy image reel test.", "seconds": "5", "narrate": "false", "lang": "en"},
                        files=[("images", ("a.jpg", f))])
    assert r.status_code == 202, r.text
    jid = r.json()["id"]
    run_jobs()
    j = client.get(f"/api/jobs/{jid}").json()
    assert j["status"] == "done", j
    assert j["outputs"] == [f"/media/{jid}/reel.mp4"]
    r = client.post("/api/jobs", data={"mode": "long", "seconds": "30"})
    assert r.status_code == 400


def test_zip_and_calendar(client, settings, run_jobs):
    sb = {"lang": "en", "scenes": [{"duration": 2, "narration": "hi"}]}
    jid = client.post("/api/render/story", json={"storyboard": sb, "scheduled_for": "2026-12-24", "notes": "xmas",
                                                 "options": {"voice": {"provider": "none"}, "quality": "preview"}}).json()["id"]
    run_jobs()
    z = client.get(f"/api/jobs/{jid}/download.zip")
    assert z.status_code == 200 and z.content[:2] == b"PK"
    cal = client.get("/api/calendar.csv")
    assert "2026-12-24" in cal.text
    assert client.patch(f"/api/jobs/{jid}", json={"title": "Renamed"}).json()["title"] == "Renamed"


def test_job_size_limit_and_legacy_rollback(client, settings, media_dir, monkeypatch):
    from app import config

    img = upload(client, media_dir / "landscape.jpg")
    monkeypatch.setenv("MAX_JOB_MB", "0")
    config.get_settings.cache_clear()
    r = client.post("/api/render/story", json={"storyboard": {"scenes": [{"asset_id": img["id"]}]}, "options": {"voice": {"provider": "none"}}})
    assert r.status_code == 413
    monkeypatch.setenv("MAX_JOB_MB", "2000")
    config.get_settings.cache_clear()
    before = len(client.get("/api/assets").json())
    with (media_dir / "landscape.jpg").open("rb") as good, (media_dir / "fake.jpg").open("rb") as bad:
        r = client.post("/api/jobs", data={"mode": "image", "seconds": "5", "narrate": "false"}, files=[("images", ("a.jpg", good)), ("images", ("b.jpg", bad))])
    assert r.status_code == 400
    assert len(client.get("/api/assets").json()) == before, "assets from the failed request are rolled back"


def test_graceful_shutdown_requeues_running_job(client, settings):
    """Stopping the worker mid-render (e.g. container restart) re-queues the job immediately."""
    import threading

    from app.worker import Worker

    sb = {"lang": "en", "scenes": [{"duration": 60, "narration": "long scene " * 20}]}
    jid = client.post("/api/render/story", json={"storyboard": sb, "options": {"voice": {"provider": "none"}}}).json()["id"]
    w = Worker(settings, "shutdown-test")
    t = threading.Thread(target=w.run_once)
    t.start()
    for _ in range(100):
        if client.get(f"/api/jobs/{jid}").json()["status"] == "running":
            break
        time.sleep(0.1)
    time.sleep(1.0)
    w.stop.set()
    t.join(timeout=60)
    job = client.get(f"/api/jobs/{jid}").json()
    assert job["status"] == "queued" and job["attempts"] == 0 and "worker stopped" in job["message"]


def test_word_timed_captions_from_tts(client, settings, run_jobs, monkeypatch):
    from conftest import ff

    from app.providers import tts

    def synth(settings, text, lang, voice, rate, path):
        ff("-f", "lavfi", "-i", "sine=f=400:d=3", "-c:a", "libmp3lame", str(path))
        toks = text.replace(".", "").split()
        step = 2.8 / len(toks)
        words = [(round(0.1 + i * step, 2), round(0.1 + (i + 1) * step - 0.05, 2), w) for i, w in enumerate(toks)]
        from app.media.captions import align_words

        return tts.TTSResult(path, 3.0, [(0.1, 2.9, text)], align_words(text, words) or [])

    monkeypatch.setattr(tts, "synthesize", synth)
    sb = {"lang": "en", "scenes": [{"narration": "One two three four five six seven eight nine ten.", "duration": 3}]}
    jid = client.post("/api/render/story", json={"storyboard": sb, "options": {
        "quality": "preview", "voice": {"provider": "edge"}, "captions": {"animation": "karaoke"}}}).json()["id"]
    run_jobs()
    j = client.get(f"/api/jobs/{jid}").json()
    assert j["status"] == "done", j
    assert j["result"]["metadata"]["caption_timing"].startswith("Edge TTS word/phrase")
    assert abs(j["result"]["cues"][0]["start"] - 0.1) < 0.01  # first cue starts with the first spoken word


# ------------------------------------------------------------------ pacing
PACING_SB = {"lang": "en", "scenes": [
    {"duration": 6, "narration": "This sentence is exactly forty five characters"},  # 3.0 s of (fake) speech
    {"duration": 6, "narration": "Short line."},  # 1.0 s of speech -> minimum scene length
]}


def _render_pacing(client, run_jobs, pacing: str | None) -> dict:
    opts = {"quality": "preview", "voice": {"provider": "edge"}}
    if pacing:
        opts["pacing"] = pacing
    jid = client.post("/api/render/story", json={"mode": "text", "storyboard": PACING_SB, "options": opts}).json()["id"]
    run_jobs()
    job = wait_done(client, jid)
    assert job["status"] == "done", job
    return job["result"]


def test_fit_voice_pacing_sizes_scenes_to_the_narration(client, run_jobs, fake_tts):
    from app.media.render import FIT_END_HOLD, FIT_MIN_SCENE, FIT_PAUSE

    res = _render_pacing(client, run_jobs, "fit_voice")
    d = [t["duration"] for t in res["timeline"]]
    speech = len(PACING_SB["scenes"][0]["narration"]) / 15
    assert abs(d[0] - (speech + FIT_PAUSE)) < 0.05, d
    assert abs(d[1] - max(FIT_MIN_SCENE, 1.0 + FIT_PAUSE + FIT_END_HOLD)) < 0.05, d
    assert res["verify"]["duration"] < 7, res["verify"]  # vs ~11.5 s with the 6 s scene lengths
    assert res["metadata"]["providers"]["pacing"] == "fit_voice"


def test_fixed_pacing_is_the_editor_default(client, run_jobs, fake_tts):
    for pacing in (None, "fixed"):
        res = _render_pacing(client, run_jobs, pacing)
        assert [round(t["duration"], 1) for t in res["timeline"]] == [6.0, 6.0]
        assert res["verify"]["duration"] > 11


def test_speech_end_ignores_trailing_silence(tmp_path):
    from app.media.ffmpeg import media_info, speech_end

    from tests.conftest import ff

    talk = tmp_path / "talk.mp3"  # 1.5 s tone + 0.7 s silence, as Edge TTS files end
    ff("-f", "lavfi", "-i", "sine=f=400:d=1.5", "-af", "apad=pad_dur=0.7", "-c:a", "libmp3lame", str(talk))
    d = media_info(talk).duration
    assert d > 2.1
    assert abs(speech_end(talk, d) - 1.5) < 0.1
    tone = tmp_path / "tone.mp3"  # no trailing silence -> unchanged
    ff("-f", "lavfi", "-i", "sine=f=400:d=2", "-c:a", "libmp3lame", str(tone))
    d2 = media_info(tone).duration
    assert speech_end(tone, d2) == d2
