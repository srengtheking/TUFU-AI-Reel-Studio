"""One logging configuration for the API, worker and Telegram processes.

Each record carries ``service``, ``job_id``, ``request_id`` and ``feature`` (``-`` when unknown) from context
variables, so a line can be traced to the job or HTTP request that produced it. A redaction filter masks
credentials (bot tokens, bearer tokens, OAuth query values, API keys) in every message before it is written.
"""

from __future__ import annotations

import contextvars
import logging
import os
import re
from collections.abc import Iterator
from contextlib import contextmanager

job_id_var: contextvars.ContextVar[str] = contextvars.ContextVar("tufu_job_id", default="-")
request_id_var: contextvars.ContextVar[str] = contextvars.ContextVar("tufu_request_id", default="-")
feature_var: contextvars.ContextVar[str] = contextvars.ContextVar("tufu_feature", default="-")

FORMAT = "%(asctime)s %(levelname)s %(service)s %(name)s [job=%(job_id)s req=%(request_id)s feature=%(feature)s]: %(message)s"

_SECRETS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"(?<!\d)\d{8,12}:[A-Za-z0-9_-]{30,}"), "<telegram-token>"),  # Telegram bot token (also inside URLs)
    (re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{8,}"), "Bearer <redacted>"),
    (re.compile(r"(?i)\b((?:access|refresh|id)_token|client_secret|api[_-]?key|apikey|password|passwd)=([^&\s\"']+)"),
     r"\1=<redacted>"),
    (re.compile(r"(?i)([?&](?:code|state|token|key))=([^&\s\"']+)"), r"\1=<redacted>"),  # OAuth callback query values
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}\b|\bgithub_pat_[A-Za-z0-9_]{40,}\b"), "<github-token>"),
    (re.compile(r"\bhf_[A-Za-z0-9]{25,}\b"), "<hf-token>"),
    (re.compile(r"\bAIza[A-Za-z0-9_-]{35}\b"), "<google-key>"),
    (re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b"), "<api-key>"),
]


def redact(text: str) -> str:
    for pattern, repl in _SECRETS:
        text = pattern.sub(repl, text)
    return text


class ContextFilter(logging.Filter):
    """Adds service/job/request/feature fields and redacts secrets from the rendered message."""

    def __init__(self, service: str) -> None:
        super().__init__()
        self.service = service

    def filter(self, record: logging.LogRecord) -> bool:
        record.service = getattr(record, "service", self.service)
        record.job_id = getattr(record, "job_id", job_id_var.get())
        record.request_id = getattr(record, "request_id", request_id_var.get())
        record.feature = getattr(record, "feature", feature_var.get())
        try:
            message = record.getMessage()
        except Exception:  # noqa: BLE001 - a malformed log call must never break the caller
            return True
        clean = redact(message)
        if clean != message:
            record.msg, record.args = clean, None
        if record.exc_info and not record.exc_text:
            record.exc_text = redact(logging.Formatter().formatException(record.exc_info))
        elif record.exc_text:
            record.exc_text = redact(record.exc_text)
        return True


def configure(service: str, level: str | int | None = None) -> None:
    """Configure the root logger once per process (idempotent; later calls only update the level)."""
    root = logging.getLogger()
    lvl = level if level is not None else os.environ.get("LOG_LEVEL", "INFO").upper()
    root.setLevel(lvl)
    for h in root.handlers:
        if getattr(h, "_tufu", False):
            return
    handler = logging.StreamHandler()
    handler._tufu = True  # type: ignore[attr-defined]
    handler.setFormatter(logging.Formatter(FORMAT))
    handler.addFilter(ContextFilter(service))
    root.addHandler(handler)
    # httpx logs full request URLs, which can contain bot tokens or OAuth codes.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)


@contextmanager
def log_context(*, job_id: str | None = None, request_id: str | None = None, feature: str | None = None) -> Iterator[None]:
    """Bind job/request/feature to every log line emitted inside the block (thread- and task-local)."""
    tokens = []
    for var, value in ((job_id_var, job_id), (request_id_var, request_id), (feature_var, feature)):
        if value is not None:
            tokens.append((var, var.set(value)))
    try:
        yield
    finally:
        for var, token in reversed(tokens):
            var.reset(token)
