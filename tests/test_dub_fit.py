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
    rows = [dict(line, text="សួស្តី", end=1.35), dict(line, start=2, end=2.2), dict(line, start=2.2, end=4, text="សួស្តី")]
    check = submit(segments=rows, fit_only=True, measure_only=True)
    assert not rewrites and check["result"]["too_long"] == [2]
    assert check["result"]["fits"][0]["speed"] == 1
    assert check["result"]["fits"][1]["text"] == line["text"].strip()
    assert not list((settings.jobs_dir / check["id"] / "out").glob("*.mp4"))
    rendered = submit(segments=rows[::2])
    caption = settings.jobs_dir / rendered["id"] / "out" / "video-km.srt"
    assert "00:00:00,500 --> 00:00:01,5" in caption.read_text(encoding="utf8")
    # Decode the AAC track and check both onsets, including the pause after the first phrase.
    from array import array

    samples = array("h", subprocess.check_output([
        "ffmpeg", "-v", "error", "-i", str(caption.with_suffix(".mp4")), "-ac", "1", "-ar", "16000", "-f", "s16le", "-",
    ]))
    for start in (0.5, 2.2):
        offset = round(start * 16000)
        assert max(map(abs, samples[offset-3200:offset-800])) < 100
        assert max(map(abs, samples[offset+800:offset+3200])) > 500
    tight = [dict(rows[0], end=.7), dict(rows[2], start=.7, end=2)]
    response = client.post("/api/assistant/translate/render", json=body | {"segments": tight})
    assert response.status_code == 201
    run_jobs()
    blocked = client.get("/api/jobs/" + response.json()["id"]).json()
    assert blocked["status"] == "failed" and "segment 1" in blocked["error"]
    assert not list((settings.jobs_dir / blocked["id"] / "out").glob("*.mp4"))
    cast = [dict(row, speaker=name, cast=choice) for row, name, choice in zip(rows, ["A", "B", "A"], ["male", "female", "male"], strict=True)]
    fits = submit(segments=cast, fit_only=True, measure_only=True)["result"]["fits"]
    assert [f["speaker"] for f in fits] == ["A", "B", "A"]
    assert fits[0]["voice"] == fits[2]["voice"] != fits[1]["voice"]
    video = caption.with_suffix(".mp4")
    assert media_info(video).duration == pytest.approx(media_info(source).duration, abs=.04)

    def bitstream(path):
        return subprocess.check_output(["ffmpeg", "-v", "error", "-i", str(path), "-map", "0:v:0", "-c", "copy", "-f", "hash", "-"])

    assert bitstream(video) == bitstream(source)


def test_slowdown_only_stretches_last_second(tmp_path):
    import subprocess

    from app.assistant.dub_fit import extend_final, video_length
    from app.assistant.translate import picture_filter

    fit = dict(start=1, end=2, input="abc", text="abc", duration=1.5)
    assert extend_final(fit, 2) is None
    fit["duration"] = 1.375
    slow = extend_final(fit, 2)
    assert slow == (1, 1, .1)
    graph = picture_filter((160, 90), None, slow=slow)
    video = tmp_path / "slow.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=160x90:d=2:r=30",
                    "-vf", graph, "-r", "30", "-c:v", "libx264", str(video)], check=True)
    assert video_length(video, 0) == pytest.approx(2.1, abs=.001)


def test_clipped_speech_stops_before_next_slot():
    import subprocess
    from array import array

    graph = placement(0, .1, 1.25, .2) + ";[d0]apad,atrim=end_sample=24000[out]"
    audio = subprocess.check_output(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=f=500:r=48000:d=1",
                                     "-filter_complex", graph, "-map", "[out]", "-f", "s16le", "-"])
    samples = array("h", audio)
    assert not any(samples[:4800])
    assert max(samples[4800:14400]) > 1000
    assert not any(samples[14400:])


def test_outer_silence_removed_without_cutting_internal_pause(tmp_path):
    from conftest import ff

    from app.assistant.dub_fit import trim_edges

    path = tmp_path / "padded.wav"
    ff("-f", "lavfi", "-i", "sine=f=500:d=2", "-af", "volume=enable='between(t,0,.2)+between(t,.6,.9)+gte(t,1.3)':volume=0", str(path))
    trimmed, seconds = trim_edges(path, 2, lambda: None)
    assert trimmed != path and path.exists()
    assert seconds == pytest.approx(1.215, abs=.055)
    assert trim_edges(path, 2, lambda: None)[0] == trimmed


def test_khmer_only_checks_spoken_dictionary_form(settings, monkeypatch):
    from types import SimpleNamespace

    from app.assistant.dub_fit import Speaker
    from app.providers import ProviderError

    ctx = SimpleNamespace(settings=settings, params={"target_lang":"km", "khmer_only":True}, job={})
    monkeypatch.setattr("app.lexicon.spoken_for", lambda *args: ("សួស្តី ABC", []))
    with pytest.raises(ProviderError, match="English letters"):
        Speaker(ctx, "test", None).measure("សួស្តី", 0, 0)
