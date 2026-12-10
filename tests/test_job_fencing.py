"""Claim fencing: a worker whose job was recovered and re-claimed cannot overwrite the new attempt.
Failed jobs record a failure category."""

from __future__ import annotations

import time

from app import worker
from app.providers import ProviderError


def _stale(repo, jid):
    from app.db import session

    with session(repo.s) as c:
        c.execute("UPDATE jobs SET heartbeat_at=? WHERE id=?", (time.time() - 3600, jid))


def test_old_worker_cannot_finish_a_reclaimed_job(settings):
    a = worker.Worker(settings, worker_id="worker-a")
    b = worker.Worker(settings, worker_id="worker-b")
    job = a.repo.create("story", {}, title="fencing")
    claimed_a = a.repo.claim_next(a.id)
    _stale(a.repo, job["id"])
    assert a.repo.recover_stale(60) == [job["id"]]
    claimed_b = b.repo.claim_next(b.id)
    assert claimed_b and claimed_b["worker_id"] == "worker-b"

    # the old worker wakes up and tries to record its result: refused
    assert a.repo.finish(job["id"], ["video.mp4"], {"from": "a"}, worker_id="worker-a") is False
    assert a.repo.fail(job["id"], "late failure", worker_id="worker-a") is False
    assert a.repo.heartbeat(job["id"], "worker-a") is False
    row = a.repo.get(job["id"])
    assert row["status"] == "running" and row["worker_id"] == "worker-b"

    # the owner can
    assert b.repo.finish(job["id"], ["video.mp4"], {"from": "b"}, worker_id="worker-b") is True
    row = b.repo.get(job["id"])
    assert row["status"] == "done" and row["result"]["from"] == "b"
    assert claimed_a["worker_id"] == "worker-a"


def test_worker_stops_when_claim_is_lost(settings, monkeypatch):
    a = worker.Worker(settings, worker_id="worker-a")
    job = a.repo.create("story", {}, title="lost claim")
    claimed = a.repo.claim_next(a.id)

    def run_job(ctx):
        # simulate recovery + takeover by another worker while this one is still rendering
        _stale(a.repo, ctx.id)
        a.repo.recover_stale(60)
        a.repo.claim_next("worker-b")
        deadline = time.time() + 15
        while time.time() < deadline:
            ctx.check()  # raises ClaimLost once the heartbeat notices
            time.sleep(0.2)
        raise AssertionError("claim loss was not detected")

    monkeypatch.setattr(worker, "handle", run_job)
    a.process(claimed)
    row = a.repo.get(job["id"])
    assert row["status"] == "running" and row["worker_id"] == "worker-b"


def test_failed_job_records_category_and_keeps_partial_result(settings, monkeypatch):
    w = worker.Worker(settings, worker_id="worker-c")
    job = w.repo.create("story", {}, title="category")
    claimed = w.repo.claim_next(w.id)

    def run_job(ctx):
        raise ProviderError("VoxCPM2 service not configured (set VOXCPM_URL)")

    monkeypatch.setattr(worker, "handle", run_job)
    w.process(claimed)
    row = w.repo.get(job["id"])
    assert row["status"] == "failed"
    assert row["result"]["error_category"] == "model_unavailable"
    assert "VoxCPM2" in row["message"]
