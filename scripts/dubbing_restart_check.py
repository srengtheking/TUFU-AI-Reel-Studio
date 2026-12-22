"""Check that a killed container continues a saved movie without repeating finished takes.

Runs inside a throw-away container without network. The voice is a simulated tone: this proves recovery, not speech quality.
scripts/dubbing_restart_check.ps1 starts it.
"""

from __future__ import annotations

import json
import secrets
import subprocess
import sys
import time
from pathlib import Path
from uuid import uuid4

STATE = Path("/data/check.json")
SPOKEN = Path("/data/spoken.txt")
LINES = 24
URL = "/api/assistant/dubbing-projects"


def tone(*args: str) -> None:
    subprocess.run(["ffmpeg", "-v", "error", "-y", *args], check=True, timeout=120)


def client():
    from fastapi.testclient import TestClient

    from app.auth import digest
    from app.config import get_settings
    from app.db import migrate, session
    from app.main import create_app

    migrate(get_settings())
    api = TestClient(create_app(), base_url="https://testserver", headers={"Origin": "https://testserver"})
    api.__enter__()
    if STATE.exists():
        who = json.loads(STATE.read_text())["login"]
        assert api.post("/api/auth/login", headers={"X-Tufu-Session": "1"}, json=who).status_code == 200
        return api, who
    proof, secret = secrets.token_urlsafe(), secrets.token_urlsafe()
    with session(get_settings()) as db:
        db.execute("INSERT INTO studio_setup VALUES (?,?)", (digest(proof), time.time() + 60))
    reply = api.post("/api/auth/setup", headers={"X-Tufu-Session": "1"}, json={
        "username": "owner", "full_name": "Check", "email": "owner@example.test", "proof": proof, "password": secret, "confirm": secret})
    assert reply.status_code == 200, reply.text
    return api, {"username": "owner", "password": secret}


def seed() -> None:
    api, who = client()
    film = Path("/tmp/film.mp4")
    tone("-f", "lavfi", "-i", "testsrc2=s=320x180:r=25", "-f", "lavfi", "-i", "sine=f=300", "-t", str(LINES * 4 + 4), "-c:v", "libx264", "-preset", "ultrafast",
         "-pix_fmt", "yuv420p", "-c:a", "aac", str(film))
    with film.open("rb") as f:
        asset = api.post("/api/assets", files={"file": ("film.mp4", f)}).json()["id"]
    cast = [{"id": uuid4().hex, "name": f"Actor {i}", "voice": "Piseth"} for i in range(3)]
    lines = [{"id": uuid4().hex, "character": cast[i % 3]["id"], "start": i * 4, "end": i * 4 + 3, "source": f"Line {i}", "text": "ក" * (i + 1)} for i in range(LINES)]
    scenes = [{"id": uuid4().hex, "start": i * 16, "summary": ""} for i in range(LINES // 4)]
    reply = api.post(URL, json={"title": "Restart check", "asset_id": asset, "characters": cast, "lines": lines, "scenes": scenes})
    assert reply.status_code == 200, reply.text
    pid = reply.json()["id"]
    voices = api.post(f"{URL}/{pid}/voices", json={"authorized": True, "online_voice": True})
    rows = [{"cue_id": x["id"], "character_id": x["character"], "speaker": f"Actor {i % 3}", "source": x["source"], "text": x["text"], "start": x["start"],
             "end": x["end"], "voice": "Piseth"} for i, x in enumerate(lines)]
    film_job = api.post("/api/assistant/anime", json={"project_id": pid, "title": "Check", "asset_id": asset, "authorized": True, "online_voice": True, "lines": rows})
    assert voices.status_code == film_job.status_code == 201, voices.text + film_job.text
    STATE.write_text(json.dumps({"login": who, "project": pid, "voices": voices.json()["id"], "film": film_job.json()["id"]}))


def work() -> None:
    from app import worker
    from app.context import JobContext
    from app.providers import tts

    def speak(settings, text, lang, voice, rate, path):
        time.sleep(0.5)
        tone("-f", "lavfi", "-i", "sine=f=500:d=2", "-c:a", "libmp3lame", str(path))
        with SPOKEN.open("a", encoding="utf-8") as f:
            f.write(f"voice {len(text)}\n")
        return tts.TTSResult(path, 2.0, [])

    run = JobContext.ffmpeg

    def mix(ctx, args, **kw):
        result = run(ctx, args, **kw)
        if str(args[-1]).endswith(".f32le"):
            time.sleep(1)
            with SPOKEN.open("a", encoding="utf-8") as f:
                f.write(f"scene {Path(str(args[-1])).stem}\n")
        return result

    tts.synthesize = speak
    JobContext.ffmpeg = mix
    worker.main()


def report() -> None:
    api, _ = client()
    state = json.loads(STATE.read_text())
    until = time.time() + 60
    while True:
        jobs = {k: api.get("/api/jobs/" + state[k]).json() for k in ("voices", "film")}
        if time.time() > until or all(x["status"] not in ("queued", "running") for x in jobs.values()):
            break
        time.sleep(0.5)
    done = SPOKEN.read_text(encoding="utf-8").split("\n")[:-1] if SPOKEN.exists() else []
    board = api.get(f"{URL}/{state['project']}/scenes").json()["scenes"]
    print(json.dumps({"jobs": {k: [v["status"], v["error"][:200]] for k, v in jobs.items()}, "takes": sum(x.startswith("voice") for x in done),
                      "distinct_takes": len({x for x in done if x.startswith("voice")}), "scene_mixes": sum(x.startswith("scene") for x in done),
                      "distinct_scenes": len({x for x in done if x.startswith("scene")}), "expected_takes": LINES, "scene_states": [x["state"] for x in board],
                      "verify_files": jobs["film"]["files"]}))


if __name__ == "__main__":
    {"seed": seed, "work": work, "report": report}[sys.argv[1]]()
