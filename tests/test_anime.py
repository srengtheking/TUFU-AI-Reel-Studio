import subprocess

import pytest

from app.media.ffmpeg import probe
from app.providers import tts, voxcpm
from app.publish.service import PublishError, video_path
from app.repository import VoicePresetRepo
from conftest import upload


def frames(path):
    return subprocess.check_output(["ffmpeg", "-v", "error", "-i", str(path), "-map", "0:v:0", "-f", "hash", "-"])


def test_line_preview(client, settings, media_dir, monkeypatch):
    from app import voices

    calls = []

    def preview(s, spec, text, lang):
        calls.append((spec.engine, spec.emotion, text, lang))
        return media_dir / "music.wav"

    monkeypatch.setattr(voices, "preview", preview)
    url = "/api/assistant/anime/preview"
    line = {"speaker": "A", "start": 1, "end": 2, "text": "សួស្តី", "emotion": "happy"}
    body = {"line": line, "authorized": True}
    assert client.post(url, json=body | {"authorized": False}).status_code == 403
    assert client.post(url, json=body).status_code == 400
    assert client.post(url, json=body | {"line": line | {"end": 0}}).status_code == 422
    assert not calls
    preset = VoicePresetRepo(settings).add({"name": "design", "engine": "voxcpm", "lang": "km", "design": "warm"})
    res = client.post(url, json=body | {"line": line | {"preset": preset["id"]}})
    assert res.status_code == 200 and res.content == (media_dir / "music.wav").read_bytes()
    assert float(res.headers["X-Audio-Seconds"]) > 1
    assert calls == [("voxcpm", "happy", line["text"], "km")]


def test_early_timing_check(client, media_dir, run_jobs, monkeypatch):
    from app.assistant import anime

    monkeypatch.setattr(anime, "separate", lambda *args: pytest.fail("Separation started before validation"))
    line = {"speaker": "A", "start": 3, "end": 3.1, "text": "សួស្តី", "recording": upload(client, media_dir / "music.wav")["id"]}
    body = {"asset_id": upload(client, media_dir / "long.mp4")["id"], "authorized": True, "title": "test", "demucs": True,
            "lines": [line, line | {"start": 0, "end": 3}]}
    jid = client.post("/api/assistant/anime", json=body).json()["id"]
    run_jobs()
    assert "Shorten line 1" in client.get(f"/api/jobs/{jid}").json()["error"]


def test_generated_timing_before_demucs(client, settings, media_dir, run_jobs, monkeypatch):
    from app.assistant import anime

    monkeypatch.setattr(anime, "separate", lambda *args: pytest.fail("Separation started before synthesis"))
    monkeypatch.setattr(voxcpm, "status", lambda s: {"model_present": True})
    monkeypatch.setattr(voxcpm, "synthesize", lambda *a, **k: tts.TTSResult(media_dir / "music.wav", 3))
    preset = VoicePresetRepo(settings).add({"name": "design", "engine": "voxcpm", "lang": "km", "design": "warm"})
    line = {"speaker": "A", "start": 1, "end": 1.1, "text": "សួស្តី", "preset": preset["id"]}
    body = {"asset_id": upload(client, media_dir / "long.mp4")["id"], "authorized": True, "title": "test", "demucs": True, "lines": [line]}
    jid = client.post("/api/assistant/anime", json=body).json()["id"]
    run_jobs()
    assert "Shorten line 1" in client.get(f"/api/jobs/{jid}").json()["error"]


@pytest.mark.parametrize("container", ["mp4", "mkv"])
def test_episode(client, settings, media_dir, run_jobs, container):
    src = media_dir / "long.mp4"
    video = upload(client, src)["id"]
    voice = upload(client, media_dir / "music.wav")["id"]
    line = {"speaker": "A", "start": 0, "end": 3, "source": "こんにちは", "text": "សួស្តី", "recording": voice}
    body = {"asset_id": video, "authorized": False, "title": "Test", "container": container,
            "lines": [line, line | {"speaker": "B", "start": 2, "end": 5}]}
    url = "/api/assistant/anime"
    assert client.post(url, json=body).status_code == 422
    body["authorized"] = True
    assert client.post(url, json=body | {"lines": [line | {"recording": None}]}).status_code == 422
    if container == "mp4":
        bed = media_dir / "bed.wav"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=d=12", str(bed)], check=True)
        body["bed"] = upload(client, bed)["id"]
    res = client.post(url, json=body)
    assert res.status_code == 201, res.text
    jid = res.json()["id"]
    run_jobs()
    job = client.get(f"/api/jobs/{jid}").json()
    assert job["status"] == "done", job["error"]
    assert job["result"]["overlapping_lines"] == [2]
    out = settings.jobs_dir / jid / "out" / f"review.{container}"
    assert frames(src) == frames(out)
    assert "こんにちは" in (out.parent / "dual.srt").read_text(encoding="utf-8")
    assert "Noto Sans Khmer" in (out.parent / "khmer.ass").read_text(encoding="utf-8")
    assert client.get(f"/media/{jid}/khmer.m4a").headers["content-type"] == "audio/mp4"
    with pytest.raises(PublishError, match="review"):
        video_path(settings, jid, out.name)
    assert probe(out)["streams"][1]["tags"]["language"] == "khm"


def test_embedded(client, tmp_path, media_dir, run_jobs):
    sub = tmp_path / "ja.srt"
    sub.write_text("1\n00:00:01,000 --> 00:00:03,000\nこんにちは\n", encoding="utf-8")
    src = tmp_path / "embedded.mkv"
    subprocess.run(["ffmpeg", "-v", "error", "-i", str(media_dir / "long.mp4"), "-i", str(sub),
                    "-map", "0", "-map", "1", "-c", "copy", "-metadata:s:s:0", "language=jpn", str(src)], check=True)
    body = {"asset_id": upload(client, src)["id"], "authorized": True}
    url = "/api/assistant/anime/tracks"
    assert client.post(url, json=body | {"authorized": False}).status_code == 400
    jid = client.post(url, json=body).json()["id"]
    run_jobs()
    job = client.get(f"/api/jobs/{jid}").json()
    assert job["status"] == "done", job["error"]
    track = job["result"]["tracks"][-1]
    assert track["language"] == "jpn" and track["count"] == 1
    assert "こんにちは" in client.get(job["downloads"][track["file"]]).content.decode()


def test_local_preset_authorization(client, settings, media_dir, run_jobs, monkeypatch):
    video = upload(client, media_dir / "long.mp4")["id"]
    ref = upload(client, media_dir / "music.wav")["id"]
    monkeypatch.setattr(voxcpm, "status", lambda settings: {"model_present": True})
    calls = []

    def synth(settings, text, lang, path, **kwargs):
        calls.append((lang, kwargs["emotion"], kwargs["ref"].is_file()))
        return tts.TTSResult(media_dir / "music.wav", 3)

    monkeypatch.setattr(voxcpm, "synthesize", synth)
    for consent in ("", "fixture authorization"):
        preset = VoicePresetRepo(settings).add({"name": "test", "engine": "voxcpm", "lang": "km", "ref_asset_id": ref, "consent": consent})
        line = {"speaker": "A", "start": 1, "end": 4, "text": "សួស្តី", "preset": preset["id"], "emotion": "excited"}
        body = {"asset_id": video, "authorized": True, "title": "Test", "lines": [line]}
        jid = client.post("/api/assistant/anime", json=body).json()["id"]
        run_jobs()
        job = client.get(f"/api/jobs/{jid}").json()
        if consent:
            assert job["status"] == "done", job["error"]
            assert calls == [("km", "excited", True)]
        else:
            assert "consent" in job["error"] and not calls
