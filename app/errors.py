"""Error categories shared by the worker, API and logs.

Every failed job records one category (``jobs.error_category``) so the UI, Telegram and logs can tell a broken
pipeline apart from a missing model, a full disk or a user cancellation. Categorising never changes which exception
is raised or how a feature handles it; it only labels the failure.
"""

from __future__ import annotations

import errno
import re
import sqlite3
from enum import StrEnum


class ErrorCategory(StrEnum):
    APPLICATION = "application"  # a bug or unexpected state in the studio itself
    VALIDATION = "validation"  # bad request, unsupported or corrupt upload
    MODEL_UNAVAILABLE = "model_unavailable"  # provider/model not installed, not running or returned nothing usable
    HARDWARE_INCOMPATIBLE = "hardware_incompatible"  # needs a GPU/encoder/feature this computer lacks
    INSUFFICIENT_MEMORY = "insufficient_memory"
    INSUFFICIENT_STORAGE = "insufficient_storage"
    NETWORK = "network"
    AUTHORIZATION = "authorization"  # external account token missing, expired or refused
    QUOTA = "quota"  # free quota used up; the job pauses instead of failing
    TIMEOUT = "timeout"
    CANCELLED = "cancelled"
    DATABASE = "database"


_MEMORY = re.compile(r"out of memory|cuda oom|cannot allocate memory|memoryerror|killed .*oom|oom-kill", re.I)
_STORAGE = re.compile(r"no space left|disk (is )?full|insufficient (disk|storage)|low disk", re.I)
_AUTH = re.compile(r"\b(401|403)\b|unauthori[sz]ed|forbidden|invalid[_ ]token|token (expired|revoked)|not authori[sz]ed|oauth", re.I)
_NETWORK = re.compile(r"connection (refused|reset|error|aborted)|timed out connecting|name or service not known|"
                      r"temporary failure in name resolution|network is unreachable|getaddrinfo|connecterror", re.I)
_HARDWARE = re.compile(r"no (nvidia )?gpu|cuda (is )?not available|nvenc (is )?not available|unsupported (gpu|hardware)|"
                       r"requires (an? )?(nvidia|gpu|cuda)", re.I)
_MODEL = re.compile(r"not (installed|running|reachable|available)|unavailable|model .*not found|no such model|"
                    r"provider .*(failed|disabled)|is disabled", re.I)


def categorize(exc: BaseException) -> ErrorCategory:
    """Best-effort category for ``exc`` from its type first, then its message. Never raises."""
    # Local imports keep this module free of feature dependencies (and import cycles).
    from .media.ffmpeg import Cancelled

    name = type(exc).__name__
    if isinstance(exc, Cancelled):
        return ErrorCategory.TIMEOUT if name == "TimedOut" else ErrorCategory.CANCELLED
    if isinstance(exc, MemoryError):
        return ErrorCategory.INSUFFICIENT_MEMORY
    if isinstance(exc, OSError) and getattr(exc, "errno", None) in (errno.ENOSPC, getattr(errno, "EDQUOT", -1)):
        return ErrorCategory.INSUFFICIENT_STORAGE
    if isinstance(exc, sqlite3.Error):
        return ErrorCategory.DATABASE
    if name in ("QuotaPaused", "QuotaExhausted"):
        return ErrorCategory.QUOTA
    if isinstance(exc, TimeoutError) or name in ("TimeoutException", "ReadTimeout", "ConnectTimeout"):
        return ErrorCategory.TIMEOUT
    msg = str(exc)
    if _MEMORY.search(msg):
        return ErrorCategory.INSUFFICIENT_MEMORY
    if _STORAGE.search(msg):
        return ErrorCategory.INSUFFICIENT_STORAGE
    if isinstance(exc, ConnectionError) or name in ("ConnectError", "NetworkError", "RemoteProtocolError"):
        return ErrorCategory.NETWORK
    if _AUTH.search(msg):
        return ErrorCategory.AUTHORIZATION
    if _HARDWARE.search(msg):
        return ErrorCategory.HARDWARE_INCOMPATIBLE
    if _NETWORK.search(msg):
        return ErrorCategory.NETWORK
    from pydantic import ValidationError

    from .providers import ProviderError

    if isinstance(exc, (ValidationError, ValueError)) and not isinstance(exc, ProviderError):
        return ErrorCategory.VALIDATION
    if isinstance(exc, ProviderError):
        # Provider errors are failures of an optional AI/model/service adapter, by definition of ProviderError.
        return ErrorCategory.MODEL_UNAVAILABLE
    if _MODEL.search(msg):
        return ErrorCategory.MODEL_UNAVAILABLE
    return ErrorCategory.APPLICATION
