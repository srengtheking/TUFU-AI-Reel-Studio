"""One heavy AI inference at a time across processes (API, worker, scripts).

VoxCPM2, Ollama, Whisper and ComfyUI each need several GB of RAM; on a 16 GB machine (8 GB Docker VM)
two of them at once can push the system into swap or OOM. Every heavy call runs inside
``heavy(settings, "what")``, which takes an exclusive file lock in ``data/locks``. The lock is
re-entrant within a thread, waits up to ``timeout`` seconds and then raises a clear ProviderError.
"""

from __future__ import annotations

import os
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

from .config import Settings
from .providers import ProviderError

_local = threading.local()
_thread_lock = (
    threading.Lock()
)  # threads of one process share the file descriptor's lock


def _lock_path(settings: Settings) -> Path:
    d = settings.data_dir / "locks"
    d.mkdir(parents=True, exist_ok=True)
    return d / "heavy-ai.lock"


def _try_lock(fd: int) -> bool:
    try:
        if os.name == "nt":
            import msvcrt

            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


def _unlock(fd: int) -> None:
    try:
        if os.name == "nt":
            import msvcrt

            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(fd, fcntl.LOCK_UN)
    except OSError:
        pass


def holder(settings: Settings) -> str:
    """What currently holds the lock (best effort, for status pages)."""
    try:
        return (
            _lock_path(settings)
            .with_suffix(".holder")
            .read_text(encoding="utf-8")
            .strip()
        )
    except OSError:
        return ""


@contextmanager
def heavy(
    settings: Settings,
    what: str,
    timeout: float | None = None,
    check: Callable[[], None] | None = None,
) -> Iterator[None]:
    depth = getattr(_local, "depth", 0)
    if depth:  # re-entrant: already held by this thread
        _local.depth = depth + 1
        try:
            yield
        finally:
            _local.depth -= 1
        return
    wait = settings.heavy_wait if timeout is None else timeout
    deadline = time.monotonic() + wait

    def waited() -> None:
        if check:
            check()  # lets a cancelled job stop waiting
        if time.monotonic() >= deadline:
            busy = holder(settings) or "another AI task"
            raise ProviderError(
                f"{busy} is still running; '{what}' waited {wait:.0f} s. Heavy AI models run one at a time "
                "to protect memory. Try again shortly."
            )

    while not _thread_lock.acquire(timeout=0.25):
        waited()
    fd = -1
    try:
        fd = os.open(_lock_path(settings), os.O_RDWR | os.O_CREAT, 0o644)
        while not _try_lock(fd):
            waited()
            time.sleep(0.25)
        info = _lock_path(settings).with_suffix(".holder")
        try:
            info.write_text(f"{what} (pid {os.getpid()})", encoding="utf-8")
        except OSError:
            pass
        _local.depth = 1
        try:
            yield
        finally:
            _local.depth = 0
            try:
                info.write_text("", encoding="utf-8")
            except OSError:
                pass
            _unlock(fd)
    finally:
        if fd >= 0:
            os.close(fd)
        _thread_lock.release()
