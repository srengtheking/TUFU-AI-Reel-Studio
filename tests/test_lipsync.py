import os
import time
from pathlib import Path

from app import api_lipsync as sync
from app.media.ffmpeg import probe


def test_offline(client):
    assert not client.get("/api/lipsync").json()["online"]
    assert client.post("/api/lipsync", files={"video": b"x", "audio": b"x"}).status_code == 503
    assert client.get("/api/lipsync/heartbeat").status_code == 404
    assert client.put("/api/lipsync/automatic?enabled=true").status_code == 503


def test_automatic_mode_is_opt_in(client):
    sync.root().mkdir()
    (sync.root() / "heartbeat").touch()
    assert not client.get("/api/lipsync").json()["automatic"]
    assert client.put("/api/lipsync/automatic?enabled=true").json()["automatic"]
    (sync.root() / "heartbeat").unlink()
    assert not client.put("/api/lipsync/automatic?enabled=false").json()["automatic"]


def test_invalid(client):
    sync.root().mkdir()
    (sync.root() / "heartbeat").touch()
    r = client.post("/api/lipsync", files={"video": b"bad", "audio": b"bad"})
    d = sync.folder(r.json()["id"])
    assert sync.progress(d.name)["status"] == "invalid"
    assert not (d / "video").exists()
    assert client.get(f"/api/lipsync/{d.name}/video").status_code == 404
    os.utime(sync.root() / "heartbeat", (time.time()-60, time.time()-60))
    assert not sync.online()


def test_clip_bridge(client, media_dir, monkeypatch):
    sync.root().mkdir()
    (sync.root() / "heartbeat").touch()
    touch = Path.touch

    def simulate_request(path, *args, **kwargs):
        if path.name != "request":
            return touch(path, *args, **kwargs)
        d = path.parent
        v = probe(d / "input.mp4")
        assert float(v["format"]["duration"]) <= 10.05
        assert v["streams"][0]["r_frame_rate"] == "25/1"
        assert probe(d / "voice.wav")["streams"][0]["sample_rate"] == "16000"
        (d / "result.mp4").write_bytes(b"simulated")

    monkeypatch.setattr(Path, "touch", simulate_request)
    clip = (media_dir / "long.mp4").read_bytes()
    r = client.post("/api/lipsync", files={"video": clip, "audio": clip})
    assert r.status_code == 202
    key = r.json()["id"]
    assert client.get(f"/api/lipsync/{key}").json()["status"] == "done"
    assert client.get(f"/api/lipsync/{key}/video").content == b"simulated"
    assert not (sync.folder(key) / "voice.wav").exists()
