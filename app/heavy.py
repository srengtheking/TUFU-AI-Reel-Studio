"""One heavy AI inference at a time across processes (API, worker, scripts).

VoxCPM2, Ollama, Whisper and ComfyUI each need several GB of RAM; on a 16 GB machine (8 GB Docker VM)
two of them at once can push the system into swap or OOM. Every heavy call runs inside
``heavy(settings, "what")``, which takes an exclusive file lock in ``data/locks``. The lock is re-entrant within a thread.

Waiting. Tasks are served in the order they asked (tickets in ``data/locks/queue``). The running task writes a heartbeat.
* A worker job (inside ``patient``) waits as long as the running task is healthy: a 50-minute video clip is not an error. It
  gives up when that one task has run for ``HEAVY_MAX_HOLD`` seconds, or after ``HEAVY_WAIT_MAX`` seconds in total. Its own
  job timeout does not run while it waits, and cancelling works at any time.
* Every other caller (a click in the browser) waits ``timeout`` or ``HEAVY_WAIT`` seconds, then gets a clear ProviderError.
* A crashed process loses the lock at once (the system frees it). A lock whose heartbeat stopped for ``STALE_S`` although the
  system still reports it as taken is put aside, so nobody waits for a dead task.

The lock alone is not enough on a small GPU: engines keep their model loaded for minutes after the work is done. A caller
therefore names its engine (``uses="ollama:<url>"``, ``"comfyui"``, ``"imagegen"``, ``"voxcpm"``, ``"voiceclean"``,
``"whisper"``); the engine that ran last is noted next to the lock and is asked to unload when another one takes over. This
covers services in Docker and on Windows alike, because both are asked over HTTP. Nothing is ever terminated.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

from .config import Settings
from .providers import NoRoom, ProviderError

log = logging.getLogger(__name__)
BEAT_S = 5.0  # heartbeat of the running task and of every waiting ticket
STALE_S = 120.0  # no heartbeat for this long: the running task is dead
LOW_GB = 2.5  # less memory left on the whole PC (RAM + page file): nothing heavy starts, or Windows ends programs
ROOM_WAIT_S = 600.0  # a worker job waits this long for memory, a click in the browser only a moment
ENGINES = ("voxcpm", "imagegen", "comfyui", "voiceclean", "whisper", "ollama")
TICKET_S = 30.0  # a ticket without a heartbeat for this long no longer counts
_local = threading.local()
_thread_lock = (
    threading.Lock()
)  # threads of one process share the file descriptor's lock

_ME = uuid.uuid4().hex  # this process: container pids repeat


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


def _holder_path(settings: Settings) -> Path:
    return _lock_path(settings).with_suffix(".holder")


def _write(path: Path, data: dict) -> None:
    tmp = path.with_name(f"{path.name}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)
    except OSError:  # the file is being read (Windows) or the disk is full: the next heartbeat tries again
        tmp.unlink(missing_ok=True)


def _read(path: Path) -> dict:
    try:
        d = json.loads(path.read_text(encoding="utf-8") or "{}")
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def running(settings: Settings) -> dict:
    """The task that holds the lock: {id, what, pid, since, beat}, or {} (also when its process died)."""
    d = _read(_holder_path(settings))
    return d if d.get("what") and time.time() - float(d.get("beat") or 0) < STALE_S else {}


def holder(settings: Settings) -> str:
    """What currently holds the lock (best effort, for status pages)."""
    d = running(settings)
    return f"{d['what']} (pid {d.get('pid')})" if d else ""


def _tickets(settings: Settings) -> list[dict]:
    """Waiting tasks, first come first. Tickets of crashed processes stop counting after TICKET_S."""
    out = []
    for f in (_lock_path(settings).parent / "queue").glob("*.json"):
        d = _read(f)
        if d.get("id") and time.time() - float(d.get("beat") or 0) < TICKET_S:
            out.append(d)
        else:
            try:
                if time.time() - f.stat().st_mtime > 3600:
                    f.unlink()
            except OSError:
                pass
    return sorted(out, key=lambda d: (d["since"], d["id"]))


def queue(settings: Settings) -> dict:
    """For status pages: the running AI task and the ones waiting, with seconds."""
    now, run = time.time(), running(settings)
    return {"running": {"what": run["what"], "seconds": round(now - run["since"])} if run else None,
            "waiting": [{"what": d["what"], "seconds": round(now - d["since"])} for d in _tickets(settings)]}


@contextmanager
def patient(on_wait: Callable[[str, float], None] | None = None) -> Iterator[None]:
    """Work of this thread waits for a healthy AI task however long it takes. ``on_wait(task, seconds)`` is called while it
    waits, with the seconds since the last call (the job adds them to its deadline and shows the reason)."""
    before = getattr(_local, "patient", None)
    _local.patient = on_wait or (lambda task, seconds: None)
    try:
        yield
    finally:
        _local.patient = before


def _put_aside(settings: Settings, dead: str) -> None:
    """Replace a lock file whose owner ``dead`` (a holder id) stopped without the system freeing the lock."""
    path = _lock_path(settings)
    fd = os.open(path.with_suffix(".recover"), os.O_RDWR | os.O_CREAT, 0o644)
    try:
        if not _try_lock(fd):
            return
        try:
            if _read(_holder_path(settings)).get("id") == dead:  # nobody else recovered it meanwhile
                os.replace(path, path.with_name(f"heavy-ai.stale-{int(time.time())}"))
                _holder_path(settings).unlink(missing_ok=True)
                log.warning("heavy-AI lock of a dead task was put aside")
        except OSError as e:  # Windows: the file is still open in a living process
            log.warning("heavy-AI lock could not be put aside: %s", type(e).__name__)
        finally:
            _unlock(fd)
    finally:
        os.close(fd)


def _open_locked(settings: Settings) -> int:
    """The locked file descriptor, or -1 when another process has the lock."""
    path = _lock_path(settings)
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
    if _try_lock(fd):
        try:
            if os.path.samestat(os.fstat(fd), os.stat(path)):  # not a file that was just put aside
                return fd
        except OSError:
            pass
        _unlock(fd)
    os.close(fd)
    return -1


def _acquire(settings: Settings, what: str, timeout: float | None, check: Callable[[], None] | None) -> int:
    """Wait for our turn; returns the locked file descriptor (``_thread_lock`` is then held too)."""
    on_wait = getattr(_local, "patient", None) if timeout is None else None
    limit = settings.heavy_wait_max if on_wait else settings.heavy_wait if timeout is None else timeout
    start = last = time.monotonic()
    tid = uuid.uuid4().hex[:12]
    ticket = _lock_path(settings).parent / "queue" / f"{tid}.json"
    ticket.parent.mkdir(exist_ok=True)
    mine = {"id": tid, "what": what, "pid": os.getpid(), "since": time.time(), "beat": time.time()}
    _write(ticket, mine)
    beat_at, seen, seen_at, told = start, None, start, 0.0
    try:
        while True:
            first = next(iter(_tickets(settings)), mine)
            if first["id"] == tid and _thread_lock.acquire(blocking=False):
                fd = -1
                try:
                    fd = _open_locked(settings)
                finally:
                    if fd < 0:
                        _thread_lock.release()
                if fd >= 0:
                    return fd
            now = time.monotonic()
            if now - beat_at > BEAT_S:
                beat_at = now
                _write(ticket, mine | {"beat": time.time()})
            cur = _read(_holder_path(settings))
            if cur and (cur.get("id"), cur.get("beat")) != seen:
                seen, seen_at = (cur.get("id"), cur.get("beat")), now
            elif cur and now - seen_at > STALE_S and cur.get("pid_start") != _ME:
                _put_aside(settings, str(cur.get("id")))
                seen_at = now
            name = holder(settings) or (f"'{first['what']}'" if first["id"] != tid else "another AI task")
            if on_wait and now - told >= 2.0:
                on_wait(name, now - last)
                last = told = now
            if check:
                check()  # lets a cancelled job stop waiting
            held = time.time() - float(cur.get("since") or time.time())
            if now - start >= limit or (on_wait and held > settings.heavy_max_hold):
                raise ProviderError(
                    f"{name} is still running; '{what}' waited {now - start:.0f} s. Heavy AI models run one at a time "
                    "to protect memory. Try again shortly."
                )
            time.sleep(min(0.25, max(0.01, limit)))
    finally:
        ticket.unlink(missing_ok=True)


def waits() -> bool:
    """A worker job, which has waited its full time when ``wait_until`` gives up."""
    return bool(getattr(_local, "patient", None))


def wait_until(settings: Settings, why: str, ready: Callable[[], bool], check: Callable[[], None] | None = None, limit: float = ROOM_WAIT_S) -> bool:
    """A worker job waits for something that passes (memory, a program that starts again) and tells why. Anybody else waits a moment."""
    on_wait = getattr(_local, "patient", None)
    start = last = time.monotonic()
    while not ready():
        now = time.monotonic()
        if now - start > (limit if on_wait else 2.0):
            return False
        if check:
            check()  # a cancelled job stops waiting
        if on_wait and now > last:
            on_wait(why, now - last)
            last = now
        time.sleep(min(3.0, max(0.05, limit / 100)))
    return True


def free_others(settings: Settings, uses: str = "") -> None:
    """Every engine except the one that is needed gives its memory back. Best effort."""
    for name in ENGINES:
        if name != uses.partition(":")[0]:
            try:
                _unload(settings, name)
            except Exception as e:  # noqa: BLE001 - a service that is off has nothing to free
                log.info("could not unload %s: %s", name, type(e).__name__)


def _room(settings: Settings, what: str, uses: str, check: Callable[[], None] | None) -> None:
    """Called with the lock held. The PC once had no memory left in the middle of an episode and Windows ended the voice program."""
    from . import hosthelper

    def left() -> float | None:
        return hosthelper.memory(settings).get("free_gb")

    now = left()
    if now is None or now >= LOW_GB:  # without the Windows helper nothing is known here; the voice program checks for itself
        return
    log.warning("only %.1f GB of memory left on this PC before '%s'", now, what)
    free_others(settings, uses)
    if not wait_until(settings, "Free memory", lambda: (left() or LOW_GB) >= LOW_GB, check):
        raise (NoRoom if waits() else ProviderError)(f"This PC has only {left()} GB of memory left. Close other programs, then start '{what}' again. Finished parts are kept.")


def _keeps_models(settings: Settings) -> bool:
    """A very large GPU has room for several models; everything else frees one before the next loads."""
    from . import hardware

    return hardware.profile(settings)["name"] == "GPU_ADVANCED"


def _unload(settings: Settings, engine: str) -> None:
    from .providers import comfyui, imagegen, ollama, transcribe, voxcpm
    from .voiceclean import client as voiceclean

    name, _, url = engine.partition(":")
    if name == "musetalk":
        return  # The Windows helper runs inference in a fresh process per clip.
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
    fd = _acquire(settings, what, timeout, check)
    path = _holder_path(settings)
    me = {"id": uuid.uuid4().hex, "what": what, "pid": os.getpid(), "pid_start": _ME, "since": time.time(), "beat": time.time()}
    done = threading.Event()

    def beat() -> None:
        while not done.wait(BEAT_S):
            if _read(path).get("id") in (me["id"], None):  # None: being replaced, or lost with a full disk
                _write(path, me | {"beat": time.time()})

    beater = threading.Thread(target=beat, name="heavy-ai-beat", daemon=True)
    try:
        _write(path, me)
        beater.start()
        _local.depth = 1
        try:
            if uses:
                _switch(settings, uses)
                _room(settings, what, uses, check)
            yield
        finally:
            _local.depth = 0
            done.set()
            beater.join(5)
            if _read(path).get("id") == me["id"]:
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    _write(path, {})
            _unlock(fd)
    finally:
        os.close(fd)
        _thread_lock.release()
