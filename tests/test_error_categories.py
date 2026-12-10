"""Failure categories for jobs and logs."""

from __future__ import annotations

import errno
import sqlite3

import pytest

from app.context import TimedOut
from app.errors import CATEGORIES, classify
from app.media.ffmpeg import Cancelled, FFmpegError
from app.providers import ProviderError


@pytest.mark.parametrize(
    ("exc", "category"),
    [
        (Cancelled("Cancelled by user"), "cancelled"),
        (TimedOut("Job exceeded the 60s timeout"), "timeout"),
        (MemoryError(), "insufficient_memory"),
        (ProviderError("CUDA out of memory. Tried to allocate 2 GiB"), "insufficient_memory"),
        (OSError(errno.ENOSPC, "No space left on device"), "insufficient_storage"),
        (sqlite3.OperationalError("database is locked"), "database"),
        (ProviderError("VoxCPM2 service not configured (set VOXCPM_URL)"), "model_unavailable"),
        (ProviderError("model qwen2.5:3b not pulled"), "model_unavailable"),
        (ProviderError("Stable Audio needs an NVIDIA GPU"), "hardware_incompatible"),
        (ProviderError("YouTube upload failed: HTTP 401 invalid token"), "authorization"),
        (ProviderError("free daily quota used up"), "quota"),
        (ConnectionError("Connection refused"), "network"),
        (FFmpegError("ffmpeg exited with code 1"), "media"),
        (ValueError("Unsupported image format"), "validation"),
        (ProviderError("generation returned an empty clip"), "provider"),
        (KeyError("x"), "application"),
    ],
)
def test_classify(exc, category):
    assert classify(exc) == category


def test_words_containing_short_tokens_do_not_misclassify():
    assert classify(ValueError("zoom_in motion on room scene 4013 frames")) == "validation"


def test_categories_are_unique():
    assert len(CATEGORIES) == len(set(CATEGORIES))
