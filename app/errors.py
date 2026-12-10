"""One vocabulary for failure categories (jobs, logs, API).

``classify`` maps an exception to a stable category string without changing the exception
hierarchy every feature already uses (ProviderError, UploadError, Cancelled, ...). The
category is stored on failed jobs as ``result.error_category`` and written to the worker log,
so the UI, Telegram and future agents can tell "model unavailable" from "out of memory".
"""

from __future__ import annotations

import errno
import sqlite3

CATEGORIES = (
    "cancelled",               # user cancelled
    "timeout",                 # job exceeded JOB_TIMEOUT_S
    "validation",              # bad request / unsupported or corrupt upload
    "model_unavailable",       # provider or model not configured, not pulled, service down
    "hardware_incompatible",   # needs a GPU/feature this computer does not have
    "insufficient_memory",     # out of RAM/VRAM
    "insufficient_storage",    # disk full or below the safety margin
    "network",                 # internet or local service connection failure
    "authorization",           # external account token/credential rejected or missing
    "quota",                   # free quota used up / rate limited
    "provider",                # an AI/provider call failed for another reason
    "media",                   # FFmpeg/ffprobe failure
    "database",                # SQLite error
    "application",             # anything else (a bug)
)

_TEXT_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("insufficient_memory", ("out of memory", "cannot allocate memory", "oomkilled", "memoryerror")),
    ("insufficient_storage", ("no space left", "disk full", "low disk", "disk quota")),
    ("hardware_incompatible", ("needs an nvidia gpu", "no gpu", "requires a gpu", "cuda is not available", "not supported on this hardware")),
    ("authorization", ("unauthorized", "http 401", "http 403", "status 401", "status 403", "forbidden", "invalid token",
                       "token expired", "invalid_grant", "reconnect the account")),
    ("quota", ("quota", "rate limit", "http 429", "status 429", "too many requests")),
    ("network", ("connecterror", "connection refused", "timed out connecting", "name or service not known",
                 "temporary failure in name resolution", "network is unreachable", "not reachable")),
    ("model_unavailable", ("not configured", "not downloaded", "not pulled", "model not found", "not installed",
                           "service not reachable", "unavailable")),
)


def classify(exc: BaseException) -> str:
    """Best-effort category for an exception; never raises."""
    from .context import TimedOut
    from .media.ffmpeg import Cancelled, FFmpegError
    from .providers import ProviderError

    if isinstance(exc, TimedOut):
        return "timeout"
    if isinstance(exc, Cancelled):
        return "cancelled"
    if isinstance(exc, MemoryError):
        return "insufficient_memory"
    if isinstance(exc, OSError) and exc.errno in (errno.ENOSPC, getattr(errno, "EDQUOT", -1)):
        return "insufficient_storage"
    if isinstance(exc, sqlite3.Error):
        return "database"
    text = f"{type(exc).__name__}: {exc}".lower()
    for category, needles in _TEXT_RULES:
        if any(n in text for n in needles):
            return category
    from pydantic import ValidationError

    if isinstance(exc, ValidationError):
        return "validation"
    if isinstance(exc, FFmpegError):
        return "media"
    if isinstance(exc, (ConnectionError, TimeoutError)):
        return "network"
    if isinstance(exc, ProviderError):
        return "provider"
    if isinstance(exc, ValueError):
        return "validation"
    return "application"
