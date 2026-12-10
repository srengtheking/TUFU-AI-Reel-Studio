"""Structured log context and secret redaction (app/logging_setup.py, ported from the parallel
refactor/project-architecture branch)."""

from __future__ import annotations

import logging

from app.logging_setup import ContextFilter, log_context, redact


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
