"""Shared architecture pieces: error categories, log redaction/context, job claim fencing, AI provider registry."""

from __future__ import annotations

import errno
import logging

import pytest

from app.errors import ErrorCategory, categorize
from app.logging_setup import ContextFilter, log_context, redact


@pytest.mark.parametrize(
    ("exc", "expected"),
    [
        (MemoryError(), ErrorCategory.INSUFFICIENT_MEMORY),
        (RuntimeError("CUDA out of memory. Tried to allocate 2.00 GiB"), ErrorCategory.INSUFFICIENT_MEMORY),
        (OSError(errno.ENOSPC, "No space left on device"), ErrorCategory.INSUFFICIENT_STORAGE),
        (ConnectionRefusedError("refused"), ErrorCategory.NETWORK),
        (RuntimeError("401 Unauthorized: invalid token"), ErrorCategory.AUTHORIZATION),
        (RuntimeError("CUDA is not available on this computer"), ErrorCategory.HARDWARE_INCOMPATIBLE),
        (ValueError("Unsupported image format"), ErrorCategory.VALIDATION),
        (KeyError("scene"), ErrorCategory.APPLICATION),
        (TimeoutError(), ErrorCategory.TIMEOUT),
    ],
)
def test_categorize_builtin_errors(exc, expected):
    assert categorize(exc) is expected


def test_categorize_feature_errors():
    from app.context import TimedOut
    from app.media.ffmpeg import Cancelled
    from app.providers import ProviderError
    from app.videogen import QuotaPaused

    assert categorize(Cancelled("Cancelled by user")) is ErrorCategory.CANCELLED
    assert categorize(TimedOut("Job exceeded the 60s timeout")) is ErrorCategory.TIMEOUT
    assert categorize(ProviderError("Ollama is not running")) is ErrorCategory.MODEL_UNAVAILABLE
    assert categorize(QuotaPaused("quota used up", 0.0)) is ErrorCategory.QUOTA


def test_redact_masks_credentials_but_keeps_ordinary_text():
    line = ("GET https://api.telegram.org/bot123456789:AAEhBP0av18eYwxyzABCDEFGHIJKLMNOPQRS/getUpdates "
            "Authorization: Bearer abcdef1234567890 /callback?code=SECRETCODE&state=xyz access_token=tok123 exit code=1")
    out = redact(line)
    for secret in ("AAEhBP0av18eYw", "abcdef1234567890", "SECRETCODE", "tok123"):
        assert secret not in out
    assert "exit code=1" in out  # a process exit code is not a credential
    assert redact("rendered 12 scenes in 3.2 s") == "rendered 12 scenes in 3.2 s"


def test_context_filter_adds_job_request_and_feature():
    flt = ContextFilter("api")
    rec = logging.LogRecord("tufu", logging.INFO, __file__, 1, "token hf_%s", ("a" * 30,), None)
    with log_context(job_id="job-1", request_id="req-9", feature="story"):
        assert flt.filter(rec)
    assert (rec.service, rec.job_id, rec.request_id, rec.feature) == ("api", "job-1", "req-9", "story")
    assert rec.getMessage() == "token <hf-token>"
    rec2 = logging.LogRecord("tufu", logging.INFO, __file__, 1, "outside", None, None)
    flt.filter(rec2)
    assert rec2.job_id == "-"


def test_stale_worker_cannot_overwrite_a_reclaimed_job(settings):
    from app.db import migrate
    from app.repository import JobRepo

    migrate(settings)
    repo = JobRepo(settings)
    job = repo.create("story", {}, title="fencing")
    first = repo.claim_next("worker-a")
    assert first and first["worker_id"] == "worker-a"
    # worker-a stalls; recovery re-queues the job and worker-b claims it
    assert repo.recover_stale(stale_after=-1) == [job["id"]]
    second = repo.claim_next("worker-b")
    assert second and second["worker_id"] == "worker-b"

    assert repo.progress(job["id"], 50, "late progress", worker_id="worker-a") is False
    assert repo.finish(job["id"], ["late.mp4"], {"late": True}, worker_id="worker-a") is False
    assert repo.fail(job["id"], "late failure", worker_id="worker-a", category="application") is False
    current = repo.get(job["id"])
    assert current["status"] == "running" and current["worker_id"] == "worker-b" and current["outputs"] == []

    assert repo.finish(job["id"], ["video.mp4"], {"ok": True}, worker_id="worker-b") is True
    done = repo.get(job["id"])
    assert done["status"] == "done" and done["outputs"] == ["video.mp4"] and done["error_category"] == ""


def test_worker_records_error_category(settings, monkeypatch):
    from app import worker
    from app.providers import ProviderError

    service = worker.Worker(settings, worker_id="cat-test")
    created = service.repo.create("story", {}, title="category")
    job = service.repo.claim_next(service.id)

    def boom(ctx):
        raise ProviderError("VoxCPM2 service is not running")

    monkeypatch.setattr(worker, "handle", boom)
    service.process(job)
    failed = service.repo.get(created["id"])
    assert failed["status"] == "failed"
    assert failed["error_category"] == "model_unavailable"
    assert "VoxCPM2" in failed["error"]


def test_ai_provider_registry_reports_every_provider_honestly(client):
    r = client.get("/api/ai/providers")
    assert r.status_code == 200
    body = r.json()
    ids = {p["id"] for p in body["providers"]}
    assert {"ollama", "voxcpm2", "whisper", "edge_tts", "ffmpeg", "video_generation", "lipsync"} <= ids
    for p in body["providers"]:
        assert set(p) >= {"capabilities", "languages", "hardware", "license", "available", "reason", "model"}
        if not p["available"]:
            assert p["reason"], f"{p['id']} is unavailable without a reason"
    by_id = {p["id"]: p for p in body["providers"]}
    assert by_id["ollama"]["available"] is False  # tests point Ollama at an unreachable port
    assert by_id["ffmpeg"]["available"] is True
    assert "th" not in {lang for p in body["providers"] for lang in p["languages"]}
    assert client.get("/api/ai/providers?capability=lip_sync").json()["providers"][0]["id"] == "lipsync"
    assert client.get("/api/ai/providers?capability=telepathy").status_code == 422
