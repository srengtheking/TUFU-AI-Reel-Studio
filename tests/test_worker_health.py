from threading import Event

from app import worker


def test_running_job_refreshes_service_health(settings, monkeypatch):
    service = worker.Worker(settings, worker_id="health-test")
    queued = service.repo.create("story", {}, title="Health check")
    job = service.repo.claim_next(service.id)
    refreshed = Event()
    original = service._write_health

    def record_health():
        original()
        refreshed.set()

    def run_job(ctx):
        assert refreshed.wait(timeout=12), "worker health was not refreshed"
        timestamp, owner, job_id = (settings.data_dir / "worker.alive").read_text().splitlines()
        assert float(timestamp) > 0
        assert (owner, job_id) == (service.id, ctx.id)
        return [], {}

    monkeypatch.setattr(service, "_write_health", record_health)
    monkeypatch.setattr(worker, "handle", run_job)
    assert job is not None and job["id"] == queued["id"]
    service.process(job)
    assert service.repo.get(queued["id"])["status"] == "done"
