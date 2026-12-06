"""Khmer word boundaries from the system ICU library (no extra Python package, no download).

Khmer is written without spaces between words. ICU's word break iterator ships a Khmer dictionary
(``khmerdict``) and is already present in the Docker image (``libicuuc.so.72``, pulled in by FFmpeg's
dependencies) and in Windows 10 1903+ (``icu.dll``). It is called through ``ctypes``; when no ICU is
found every function returns ``None`` and callers keep their previous heuristic.
"""

from __future__ import annotations

import ctypes
import ctypes.util
import glob
import os
import re
import sys
import threading
from functools import lru_cache

UBRK_WORD = 1
UBRK_DONE = -1

_lock = threading.Lock()
_api: dict | None = None
_loaded = False
_info = ""


def _candidates() -> list[tuple[str, int | None]]:
    out: list[tuple[str, int | None]] = []
    if sys.platform == "win32":
        out.append(("icu.dll", None))  # Windows 10 1903+: unversioned C API
        return out
    paths = sorted(glob.glob("/usr/lib/*/libicuuc.so.*") + glob.glob("/usr/lib/libicuuc.so.*") + glob.glob("/usr/local/lib/libicuuc.so.*"))
    found = ctypes.util.find_library("icuuc")
    if found:
        paths.append(found)
    for p in paths:
        m = re.search(r"libicuuc\.so\.(\d+)", p)
        out.append((p, int(m.group(1)) if m else None))
    return out


def _load() -> dict | None:
    global _api, _loaded, _info
    if _loaded:
        return _api
    with _lock:
        if _loaded:
            return _api
        _loaded = True
        if os.environ.get("TUFU_DISABLE_ICU") == "1":
            _info = "disabled (TUFU_DISABLE_ICU=1)"
            return None
        for path, ver in _candidates():
            try:
                lib = ctypes.CDLL(path)
            except OSError:
                continue
            suffixes = [""] + ([f"_{ver}"] if ver else []) + [f"_{v}" for v in range(80, 49, -1)]
            for suf in suffixes:
                try:
                    fns = {n: getattr(lib, n + suf) for n in ("ubrk_open", "ubrk_first", "ubrk_next", "ubrk_close")}
                except AttributeError:
                    continue
                fns["ubrk_open"].restype = ctypes.c_void_p
                fns["ubrk_open"].argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_void_p, ctypes.c_int32, ctypes.POINTER(ctypes.c_int)]
                for n in ("ubrk_first", "ubrk_next"):
                    fns[n].restype = ctypes.c_int32
                    fns[n].argtypes = [ctypes.c_void_p]
                fns["ubrk_close"].restype = None
                fns["ubrk_close"].argtypes = [ctypes.c_void_p]
                _api = fns
                _info = f"ICU {os.path.basename(path)}{' v' + str(ver) if ver else ''}"
                if _probe() is None:  # loaded but unusable (e.g. data library missing): fall back
                    _api = None
                    continue
                return _api
        _info = _info or "not found"
        return None


def _probe() -> list[str] | None:
    try:
        return _segment_raw("សួស្តី")
    except Exception:  # noqa: BLE001 - any ICU/ctypes failure means "unavailable"
        return None


def _segment_raw(text: str) -> list[str] | None:
    api = _api
    if api is None:
        return None
    data = text.encode("utf-16-le")
    n16 = len(data) // 2
    buf = ctypes.create_string_buffer(data, len(data) + 2)
    status = ctypes.c_int(0)
    bi = api["ubrk_open"](UBRK_WORD, b"km", buf, n16, ctypes.byref(status))
    if not bi or status.value > 0:  # U_FAILURE: status > U_ZERO_ERROR
        return None
    try:
        # map UTF-16 offsets back to Python string indices (handles non-BMP characters such as emoji)
        to_py = {}
        u = 0
        for i, ch in enumerate(text):
            to_py[u] = i
            u += 2 if ord(ch) > 0xFFFF else 1
        to_py[u] = len(text)
        bounds = []
        b = api["ubrk_first"](bi)
        while b != UBRK_DONE:
            if b in to_py:
                bounds.append(to_py[b])
            b = api["ubrk_next"](bi)
    finally:
        api["ubrk_close"](bi)
    return [text[a:b] for a, b in zip(bounds, bounds[1:]) if b > a]


def available() -> bool:
    return _load() is not None


def info() -> str:
    _load()
    return _info


@lru_cache(maxsize=4096)
def _cached(text: str) -> tuple[str, ...] | None:
    out = _segment_raw(text)
    return tuple(out) if out is not None else None


def words(text: str) -> list[str] | None:
    """Split ``text`` into ICU word-break segments (spaces/punctuation are their own segments).

    ``"".join(words(t)) == t`` always holds. Returns None when ICU is unavailable.
    """
    if not text or _load() is None:
        return None
    out = _cached(text)
    return list(out) if out is not None else None


def boundaries(text: str) -> set[int] | None:
    """Character offsets (0 < i < len(text)) where a line may break between two words."""
    ws = words(text)
    if ws is None:
        return None
    out, pos = set(), 0
    for w in ws[:-1]:
        pos += len(w)
        out.add(pos)
    return out
