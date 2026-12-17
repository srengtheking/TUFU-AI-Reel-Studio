import pytest

from app.assistant.episode_voices import Turn, eligible
from tests.conftest import ff, upload
from tests.test_voiceclean import speechlike

URL = "/api/assistant/anime/voices"


def test_exclude_overlap_and_short():
    turns = [Turn(start=a, end=b, speaker=k) for a, b, k in [(0, 3, "A"), (2, 4, "B"), (4, 4.3, "A"), (5, 9, "A"), (9, 12, "B")]]
    assert eligible(turns, "A") == [3]
    assert eligible(turns, "") == [3, 4]


@pytest.fixture()
def episode(client, tmp_path, media_dir, monkeypatch):
    from app.voiceclean import client as service

    monkeypatch.setattr(service, "status", lambda s: {})
    sound = tmp_path / "speaker.wav"
    speechlike(sound, 12)
    video = tmp_path / "source.mkv"
    ff("-i", str(media_dir / "long.mp4"), "-i", str(sound), "-map", "0:v", "-map", "0:a", "-map", "1:a", "-c", "copy", str(video))
    asset = upload(client, video)["id"]
    return {"asset_id": asset, "audio_index": 1, "authorized": True,
            "turns": [{"start": i, "end": i + 2, "speaker": "A" if i < 8 else "B"} for i in [0, 2.2, 4.4, 6.6, 8.8]]}


def run(client, run_jobs, body):
    req = client.post(URL, json=body)
    assert req.status_code == 201, req.text
    run_jobs()
    return client.get("/api/jobs/" + req.json()["id"]).json()


def test_source_reference(client, episode, run_jobs):
    assert client.post(URL, json=episode | {"authorized": False}).status_code == 422
    body = episode | {"character": "A", "statement": "Synthetic test recording only"}
    assert client.post(URL, json=body).status_code == 422
    assert client.post(URL, json=body | {"consent": True, "statement": " " * 25}).status_code == 422
    assert client.post(URL, json=body | {"consent": True, "character": "Z"}).status_code == 422
    body["consent"] = True
    job = run(client, run_jobs, body)
    assert job["status"] == "done", job["error"]
    result = job["result"]
    assert result["lines"] == [1, 2, 3, 4]
    assert job["files"] == [] and result["requires_review"]
    assert client.get("/api/assets/" + result["reference"] + "/content").content.startswith(b"RIFF")
    assert client.get("/api/voices/presets").json() == []
    preset = {"name": "A", "lang": "km", "ref_asset_id": result["reference"], "engine": "voxcpm"}
    assert client.post("/api/voices/presets", json=preset).status_code == 422
    saved = client.post("/api/voices/presets", json=preset | {"consent": True, "consent_statement": body["statement"]})
    assert saved.status_code == 201 and saved.json()["cloned"]
    rejected = run(client, run_jobs, body | {"character": "B"})
    assert rejected["status"] == "failed" and "solo speech" in rejected["error"]


def test_source_groups(client, episode, run_jobs):
    job = run(client, run_jobs, episode)
    assert job["status"] == "done", job["error"]
    assert job["result"]["method"] == "pitch"
    assert set(job["result"]["labels"].values()) == {1}
    assert "reference" not in job["result"]


def test_two_groups(client, episode, run_jobs, monkeypatch):
    from contextlib import nullcontext
    from app.assistant import episode_voices as ev

    monkeypatch.setattr(ev, "heavy", lambda *args, **kw: nullcontext())
    monkeypatch.setattr(ev.client, "status", lambda s: {"speaker_model": {"present": True}})

    def fake(settings, route, body):
        assert route == "/speakers" and body["method"] == "ecapa"
        return {"method": "ecapa", "segments": [{"speaker": i % 2} for i in range(len(body["segments"]))]}

    monkeypatch.setattr(ev.client, "call", fake)
    job = run(client, run_jobs, episode)
    assert job["result"]["labels"] == {"0": 1, "1": 2, "2": 1, "3": 2, "4": 1}
