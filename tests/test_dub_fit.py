import pytest

from app.assistant.dub_fit import final_mix, placement, plan


@pytest.mark.parametrize("duration,available,speed,length,status", [
    (0.4, 2, 1, 1, "fits"),
    (1, 1, 1, 1, "fits"),
    (1.15, 2, 1.15, 1, "sped up"),
    (1.25, 2, 1.25, 1, "sped up"),
    (1.4, 2, 1, 1.4, "fits"),
    (1.5, 1.2, 1.25, 1.2, "sped up"),
    (1.51, 1.2, 1.25, 1.2, "too long"),
    (1, 0.7, 1.25, 0.7, "too long"),
])
def test_ratio(duration, available, speed, length, status):
    fit = plan(duration, 1, available)
    assert fit.speed == pytest.approx(speed)
    assert (fit.length, fit.status) == (length, status)


def test_filters():
    assert "atempo" not in placement(1, 0, 1, 1)
    assert "atempo=1.250000000,apad,atrim=end_sample=24000,adelay=12000S:all=1" in placement(2, .25, 1.25, .5)
    mix = final_mix("[d1][d2]", 2, 3)
    assert "normalize=0,loudnorm=" in mix and "apad,atrim=end_sample=144000" in mix


def test_refit_cache_rewrite_and_stream_copy(client, media_dir, settings, fake_tts, run_jobs, monkeypatch):
    import subprocess

    from conftest import upload

    from app.media.ffmpeg import media_info
    from app.providers import gemini, tts

    source = media_dir / "long.mp4"
    asset = upload(client, source)
    calls, rewrites = [], []

    def synth(*args):
        calls.append(args[1])
        return fake_tts(*args)

    def rewrite(*args):
        rewrites.append(args[-1])
        return "សួស្តី"

    monkeypatch.setattr(tts, "synthesize", synth)
    monkeypatch.setattr(gemini, "subtitle_text", rewrite)
    line = {"start": 0.5, "end": 1.5, "text": "សួស្តីអ្នកទាំងអស់គ្នា " * 4}
    body = {"asset_id": asset["id"], "target_lang": "km", "audio": "replace", "burn": False}

    def submit(**extra):
        response = client.post("/api/assistant/translate/render", json=body | extra)
        assert response.status_code == 201, response.text
        run_jobs()
        job = client.get("/api/jobs/" + response.json()["id"]).json()
        assert job["status"] == "done", job["error"]
        return job

    for _ in range(2):
        job = submit(segments=[line], next_start=1.5, fit_only=True)
        fit = job["result"]["fits"][0]
        assert fit["status"] == "shortened" and fit["text"] == "សួស្តី"
        assert fit["cps"] > 0 and fit["length"] == 1
    assert len(calls) == 2
    rewrites.clear()
    job = submit(segments=[dict(line, text="សួស្តី", end=.7), dict(line, start=.7, end=2, text="សួស្តី")])
    assert len(rewrites) == 2 and len(calls) == 2
    assert job["result"]["too_long"] == [1]
    assert job["result"]["fits"][0]["length"] == pytest.approx(.2)
    out = settings.jobs_dir / job["id"] / "out"
    video = out / "video-km.mp4"
    assert media_info(video).duration == pytest.approx(media_info(source).duration, abs=.04)
    assert "00:00:00,500 --> 00:00:00,700" in (out / "video-km.srt").read_text(encoding="utf8")

    def bitstream(path):
        return subprocess.check_output(["ffmpeg", "-v", "error", "-i", str(path), "-map", "0:v:0", "-c", "copy", "-f", "hash", "-"])

    assert bitstream(video) == bitstream(source)
