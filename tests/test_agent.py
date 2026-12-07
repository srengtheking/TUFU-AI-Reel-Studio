"""Content agent: run / pause / emergency stop, quality + rights gate, release of held videos."""

from __future__ import annotations

import time
from datetime import datetime

from tests.test_publish import _account
from tests.test_rights import _mp4


def _video(settings, tmp_path, narration, source="ollama", seconds=30):
    import shutil

    from app.repository import JobRepo

    clip = tmp_path / "v.mp4"
    if not clip.exists():
        _mp4(clip, "testsrc")
    repo = JobRepo(settings)
    j = repo.create("auto", {"topic": "Sky", "lang": "en", "seconds": seconds}, title="Sky")
    out = settings.jobs_dir / j["id"] / "out"
    out.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(clip, out / "reel.mp4")
    repo.finish(j["id"], ["reel.mp4"], {"storyboard": {"title": "Sky", "lang": "en", "source": source, "scenes": [{"narration": narration}]},
                                        "notes": []})
    return j["id"]


def _run(settings, job_id, rid="a" * 32):
    from app import scheduler
    from app.db import session

    acc = _account(settings)
    sc = scheduler.save(settings, "S", scheduler.ScheduleConfig(lang="en", use_llm=False, targets=[{"account_id": acc["id"], "privacy": "private"}]), enabled=True)
    with session(settings) as c:
        c.execute("INSERT INTO schedule_runs (id, schedule_id, slot_key, slot_at, topic, job_id, status, created_at, updated_at) "
                  "VALUES (?, ?, 'k', ?, 'Why the sky is blue', ?, 'generating', ?, ?)", (rid, sc["id"], time.time() + 3600, job_id, time.time(), time.time()))
    return sc


GOOD = ("Sunlight holds every colour. Air molecules scatter short blue waves much more than red ones, so blue light "
        "reaches your eyes from all over the sky. At sunset the light travels further and the reds win.")


def test_quality_gate_holds_filler_and_release(client, settings, tmp_path):
    from app import scheduler
    from app.publish import service

    jid = _video(settings, tmp_path, "Here is something about the sky you should know. Follow for more.", source="template")
    _run(settings, jid)
    scheduler._advance(settings, time.time())
    run = scheduler.runs(settings)[0]
    assert run["status"] == "held" and "template" in run["message"] and service.list_jobs(settings) == []
    st = client.get("/api/agent").json()
    assert st["mode"] == "running" and [h["id"] for h in st["held"]] == ["a" * 32]
    r = client.post(f"/api/agent/runs/{'a' * 32}/release").json()
    assert r["status"] == "ready"
    jobs = service.list_jobs(settings)
    assert len(jobs) == 1 and jobs[0]["status"] == "awaiting_approval"  # released ≠ approved
    assert client.post(f"/api/agent/runs/{'a' * 32}/release").status_code == 400


def test_good_video_passes_gate(settings, tmp_path):
    from app import agent

    from app.repository import JobRepo

    assert agent.quality_issues(JobRepo(settings).get(_video(settings, tmp_path, GOOD))) == []


def test_pause_and_emergency_stop(client, settings, tmp_path, monkeypatch):
    from app import scheduler
    from app.db import session
    from app.publish import service
    from app.repository import JobRepo

    starts = []
    monkeypatch.setattr(scheduler, "_start", lambda *a, **k: starts.append(1) or 1)
    scheduler.save(settings, "Daily", scheduler.ScheduleConfig(), enabled=True)
    # fixed local time 11:00: the 12:00 slot is inside its generation window (was time.time(), which failed at some hours)
    noon = datetime.now(scheduler.tz(settings)).replace(hour=11, minute=0, second=0, microsecond=0).timestamp()
    assert client.post("/api/agent/mode", json={"mode": "paused", "reason": "holiday"}).json()["mode"] == "paused"
    assert scheduler.tick(settings, noon)["mode"] == "paused" and starts == []
    client.post("/api/agent/mode", json={"mode": "running"})
    scheduler.tick(settings, noon)
    assert starts  # running again: slots start

    # emergency stop cancels a scheduled render and blocks uploads
    repo = JobRepo(settings)
    render = repo.create("auto", {"topic": "x"}, title="x")
    with session(settings) as c:
        c.execute("INSERT INTO schedule_runs (id, schedule_id, slot_key, slot_at, topic, job_id, status, created_at, updated_at) "
                  "VALUES ('r9', 's', 'k9', ?, 'x', ?, 'generating', ?, ?)", (time.time(), render["id"], time.time(), time.time()))
    claimed = []
    monkeypatch.setattr(service, "claim", lambda s, w: claimed.append(1) or None)
    r = client.post("/api/agent/mode", json={"mode": "stopped", "reason": "something looks wrong"}).json()
    assert r["mode"] == "stopped" and r["effects"]["renders_cancelled"] == 1
    assert repo.get(render["id"])["status"] == "cancelled"
    assert {x["id"]: x["status"] for x in scheduler.runs(settings)}["r9"] == "cancelled"
    assert service.tick(settings, "w1") == 0 and claimed == []  # no upload work while stopped
    starts.clear()
    assert scheduler.tick(settings, noon)["mode"] == "stopped" and starts == []
    assert client.post("/api/agent/mode", json={"mode": "bogus"}).status_code == 422
    client.post("/api/agent/mode", json={"mode": "running"})
    service.tick(settings, "w1")
    assert claimed  # resumed
