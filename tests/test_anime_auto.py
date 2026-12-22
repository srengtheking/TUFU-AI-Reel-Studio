import pytest

from app.assistant import anime_auto as auto
from app.providers import ProviderError
from tests.conftest import ff, upload

URL = "/api/assistant/anime/auto"


def test_embedded_local_only(client, run_jobs, media_dir, tmp_path, monkeypatch):
    sub = tmp_path / "lines.srt"
    sub.write_text("1\n00:00:01,000 --> 00:00:03,000\nHello!\n\n2\n00:00:04,000 --> 00:00:04,500\nWait!\n", encoding="utf8")
    src = tmp_path / "embedded.mkv"
    ff("-i", str(media_dir / "long.mp4"), "-i", str(sub), "-map", "0", "-map", "1", "-c", "copy", str(src))
    data = {"asset_id": upload(client, src)["id"], "authorized": False}
    assert client.post(URL, json=data).status_code == 403
    data["authorized"] = True
    monkeypatch.setattr(auto.transcribe, "transcribe", lambda *a, **k: pytest.fail("Unexpected transcription"))
    monkeypatch.setattr(auto.khmer_quality, "can_judge", lambda *a: pytest.fail("Unexpected cloud provider access"))
    monkeypatch.setattr(auto.episode_voices.client, "status", lambda s: {})
    jid = client.post(URL, json=data).json()["id"]
    run_jobs()
    job = client.get("/api/jobs/" + jid).json()
    assert job["status"] == "done", job["error"]
    r = job["result"]
    assert r["source"] == "subtitles" and r["missing"] == 2 and r["requires_review"]
    assert r["lines"][0]["source"] == "Hello!" and r["lines"][0]["start"] == 1
    assert r["lines"][1]["speaker"] == "?2" and 2 in r["uncertain"]
    assert all(not x.get("preset") and not x["text"] for x in r["lines"])


@pytest.mark.parametrize("outage", [False, True])
def test_auto_whisper_and_draft(client, run_jobs, media_dir, monkeypatch, outage):
    data = {"asset_id": upload(client, media_dir / "long.mp4")["id"], "authorized": True, "translate": True}

    def recognize(settings, path, lang, **kw):
        assert path.is_file() and not settings.whisper_allow_download and lang is None and not kw["use_dictionary"]
        return {"segments": [{"text": "Hello", "start": 0, "end": 2}, {"text": "Bye", "start": 3, "end": 5}]}

    def identify(ctx, request, emotions):
        assert emotions and not request.character and not request.consent
        return [], {"method": "ecapa", "labels": {"0": 1, "1": 2}, "emotions": {1: "happy"}}

    def draft(settings, inputs, history, translate, **kw):
        assert not settings.khmer_local_fallback and translate and inputs[1]["emotion"] == "happy"
        if outage:
            raise ProviderError("Unavailable")
        return ["សួស្តី។", "លាហើយ។"], []

    monkeypatch.setattr(auto.transcribe, "transcribe", recognize)
    monkeypatch.setattr(auto.episode_voices, "run", identify)
    monkeypatch.setattr(auto.khmer_quality, "can_judge", lambda s: True)
    monkeypatch.setattr(auto.khmer_quality, "polish_lines", draft)
    jid = client.post(URL, json=data).json()["id"]
    run_jobs()
    job = client.get("/api/jobs/" + jid).json()
    assert job["status"] == "done", job["error"]
    r = job["result"]
    assert r["source"] == "whisper" and r["missing"] == (2 if outage else 0)
    assert [x["speaker"] for x in r["lines"]] == ["S1", "S2"]
    assert [x["voice"] for x in r["lines"]] == [None, None]
    assert r["lines"][1]["emotion"] == "happy" and r["lines"][1]["source"] == "Bye"


def test_auto_emotion_alignment(monkeypatch, settings, tmp_path):
    from contextlib import nullcontext
    from types import SimpleNamespace

    service = auto.episode_voices
    monkeypatch.setattr(service, "heavy", lambda *a, **kw: nullcontext())
    monkeypatch.setattr(service.client, "status", lambda s: {"emotion_model": {"present": True}})
    monkeypatch.setattr(service.client, "call", lambda *a: {"segments": [
        {"start": 3, "scores": {"happy": .9}}, {"start": 6, "scores": {"sad": .51, "happy": .49}}]})
    ctx = SimpleNamespace(settings=settings, check=lambda: None)
    spans = [{"start": i * 3, "end": i * 3 + 2, "index": i} for i in range(3)]
    assert service._emotions(ctx, settings.data_dir / "sample.wav", spans) == {1: "happy"}


@pytest.mark.parametrize("count", [454, 1000, 1001])
def test_full_episode_limits(client, run_jobs, media_dir, monkeypatch, count):
    from app.assistant.anime import Episode

    data = {"asset_id": upload(client, media_dir / "long.mp4")["id"], "authorized": True}
    cues = [{"start": i * 2, "end": i * 2 + 1, "text": f"Line {i}"} for i in range(count)]
    monkeypatch.setattr(auto, "_subtitles", lambda *a: cues)
    monkeypatch.setattr(auto, "media_info", lambda path: type("Info", (), {"duration": 2200})())
    monkeypatch.setattr(auto.episode_voices, "run", lambda ctx, req, emotions: ([], {"labels": {"0": 1}, "method": "test"}))
    jid = client.post(URL, json=data).json()["id"]
    run_jobs()
    job = client.get("/api/jobs/" + jid).json()
    assert job["status"] == "done", job["error"]
    lines = job["result"]["lines"]
    assert len(lines) == count and lines[-1]["source"] == f"Line {count - 1}"
    for line in lines:
        assert line["voice"] is None
        line["voice"] = "Piseth"
        line["text"] = "\u1780"
    episode = Episode(**data, title="Episode", online_voice=True, lines=lines)
    assert len(episode.lines) == count


def test_movie_overlap_across_scene_boundary(tmp_path):
    from types import SimpleNamespace

    import numpy as np

    from app.assistant.anime import mix_scene

    track = tmp_path / "mix"
    track.write_bytes(b"")
    scene = tmp_path / "scene"
    np.full(48000 * 2, 0.25, dtype="<f4").tofile(scene)
    for start in (0, 500):
        mix_scene(track, scene, start, SimpleNamespace(check=lambda: None))
    audio = np.fromfile(track, dtype="<f4").reshape(3, -1)
    assert np.all(audio[0] == .25) and np.all(audio[1] == .5) and np.all(audio[2] == .25)


def test_movie_schedule_three_hours():
    from app.assistant.anime import Line, scene_ranges

    lines = [Line(speaker=f"S{i % 20}", start=i * 5, end=i * 5 + 4, text="x") for i in range(2160)]
    scenes = scene_ranges(lines)
    assert len(scenes) == 360
    assert [i for start, stop in scenes for i in range(start, stop)] == list(range(2160))
    assert all(stop - start <= 20 and lines[stop - 1].start - lines[start].start < 30 for start, stop in scenes)


def test_take_restart_identity(tmp_path, monkeypatch):
    import shutil
    from pathlib import Path
    from types import SimpleNamespace

    from app.assistant import anime

    calls = []

    def speak(settings, spec, text, lang, path, check):
        calls.append(text)
        path.write_bytes(b"take")
        return SimpleNamespace(path=path)

    monkeypatch.setattr(anime.voices, "narrate", speak)
    monkeypatch.setattr(anime, "tidy", lambda take, target, check: Path(shutil.copyfile(take, target)))
    monkeypatch.setattr(anime, "media_info", lambda path: SimpleNamespace(has_audio=True, duration=1))
    spec = anime.voices.VoiceSpec(engine="edge", edge_voice="one")
    for voice, text in [("one", "a"), ("one", "a"), ("two", "a"), ("two", "b")]:
        work = tmp_path / f"work-{len(list(tmp_path.iterdir()))}"
        work.mkdir()
        ctx = SimpleNamespace(dir=tmp_path, work=work, settings=None, check=lambda: None)
        spec.edge_voice = voice
        saved = anime.checkpoint_take(ctx, spec, text, work / "line-1.mp3")
        assert saved.read_bytes() == b"take"
    assert calls == ["a", "a", "b"]
