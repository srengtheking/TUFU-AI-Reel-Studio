"""The worker keeps data/worker.alive fresh while a long job blocks its main loop."""
from __future__ import annotations

import time


def test_worker_alive_refreshed_during_long_job(settings, monkeypatch):
    from app import worker as worker_mod
    from app.repository import JobRepo

    alive = settings.data_dir / "worker.alive"
    seen: list[float] = []

    def slow_handle(ctx):
        start = time.time()
        while time.time() - start < 6.5:  # longer than one 5 s heartbeat
            if alive.exists():
                seen.append(float(alive.read_text().split("\n", 1)[0]))
            time.sleep(0.25)
        return [], {}

    monkeypatch.setattr(worker_mod, "handle", slow_handle)
    job = JobRepo(settings).create("text", {"x": 1}, title="t")
    w = worker_mod.Worker(settings, worker_id="test-worker")
    claimed = JobRepo(settings).claim_next(w.id)
    assert claimed and claimed["id"] == job["id"]
    alive.unlink(missing_ok=True)
    t0 = time.time()
    w.process(claimed)
    assert seen and max(seen) >= t0, "worker.alive was not written while the job was running"
    assert job["id"] in alive.read_text()
    assert JobRepo(settings).get(job["id"])["status"] == "done"
