"""One heavy AI inference at a time across processes (API, worker, scripts).

VoxCPM2, Ollama, Whisper and ComfyUI each need several GB of RAM; on a 16 GB machine (8 GB Docker VM)
two of them at once can push the system into swap or OOM. Every heavy call runs inside
``heavy(settings, "what")``, which takes an exclusive file lock in ``data/locks``. The lock is
re-entrant within a thread, waits up to ``timeout`` seconds and then raises a clear ProviderError.

The lock alone is not enough on a small GPU: engines keep their model loaded for minutes after the work is done. A caller
therefore names its engine (``uses="ollama:<url>"``, ``"comfyui"``, ``"imagegen"``, ``"voxcpm"``, ``"voiceclean"``,
``"whisper"``); the engine that ran last is noted next to the lock and is asked to unload when another one takes over. This
covers services in Docker and on Windows alike, because both are asked over HTTP. Nothing is ever terminated.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

from .config import Settings
from .providers import ProviderError

log = logging.getLogger(__name__)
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


def _keeps_models(settings: Settings) -> bool:
    """A very large GPU has room for several models; everything else frees one before the next loads."""
    from . import hardware

    return hardware.profile(settings)["name"] == "GPU_ADVANCED"


def _unload(settings: Settings, engine: str) -> None:
    from .providers import comfyui, imagegen, ollama, transcribe, voxcpm
    from .voiceclean import client as voiceclean

    name, _, url = engine.partition(":")
    if name == "ollama":
        ollama._unload(url or settings.ollama_url)
    elif name in ("comfyui", "imagegen", "voxcpm", "voiceclean", "whisper"):
        {"comfyui": comfyui.unload, "imagegen": imagegen.unload, "voxcpm": voxcpm.unload, "voiceclean": voiceclean.unload,
         "whisper": transcribe.unload}[name](settings)


def _switch(settings: Settings, uses: str) -> None:
    """Called with the lock held: free the previous engine's RAM/VRAM when another engine takes over. Best effort."""
    note = _lock_path(settings).with_suffix(".engine")
    try:
        last = note.read_text(encoding="utf-8").strip()
    except OSError:
        last = ""
    if last == uses:
        return
    if last and not (last.startswith("ollama") and uses == "voxcpm" and not settings.voxcpm_unload_ollama):
        try:
            if not _keeps_models(settings):
                _unload(settings, last)
        except Exception as e:  # noqa: BLE001 - a service that is switched off has nothing to free
            log.info("could not unload %s before %s: %s", last.split(":")[0], uses.split(":")[0], type(e).__name__)
    try:
        note.write_text(uses, encoding="utf-8")
    except OSError:
        pass


@contextmanager
def heavy(
    settings: Settings,
    what: str,
    timeout: float | None = None,
    check: Callable[[], None] | None = None,
    uses: str = "",
) -> Iterator[None]:
    depth = getattr(_local, "depth", 0)
    if depth:  # re-entrant: already held by this thread
        if uses:
            _switch(settings, uses)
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
            if uses:
                _switch(settings, uses)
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
