"""AI services that exist twice: in a container (CPU) and as a Windows program that uses the GPU.

The studio uses the Windows one while it answers and has its model, otherwise the container. ``*_GPU_URL=auto`` finds it from
inside a container; the service itself stays bound to the PC's own localhost.
"""

from __future__ import annotations

import time
from pathlib import Path

import httpx

_seen: dict[str, tuple[float, bool]] = {}  # url -> (time, answers and has the model)
OFF = ("off", "false", "0", "no", "none")


def gpu_url(cpu_url: str, setting: str, port: int) -> str:
    """Address of the Windows copy, or "" when there is none to look for."""
    if not cpu_url or setting.lower() in OFF:
        return ""
    if setting.lower() == "auto":
        setting = f"http://host.docker.internal:{port}" if Path("/.dockerenv").exists() else ""
    return "" if setting == cpu_url else setting


def choose(cpu_url: str, url: str, ready_key: str, max_age: float = 20.0) -> str:
    """``url`` while that service is ready (``ready_key`` of its /health), otherwise ``cpu_url``."""
    if not url:
        return cpu_url
    hit = _seen.get(url)
    if not hit or time.monotonic() - hit[0] > max_age:
        try:
            ok = bool(httpx.get(url + "/health", timeout=3).json().get(ready_key))
        except (httpx.HTTPError, ValueError, AttributeError):
            ok = False
        hit = _seen[url] = (time.monotonic(), ok)
    return url if hit[1] else cpu_url


def failed(url: str) -> None:
    """Use the container for a while: the Windows copy just failed."""
    _seen[url] = (time.monotonic() + 280, False)


def lost(url: str) -> None:
    """The Windows copy does not answer any more: look again at the next call."""
    _seen.pop(url, None)


def unload(urls: list[str]) -> bool:
    """Ask every copy to free its model; the one that is off simply does not answer."""
    done = False
    for url in {u for u in urls if u}:
        try:
            done = httpx.post(url + "/unload", timeout=httpx.Timeout(30, connect=3)).status_code == 200 or done
        except httpx.HTTPError:
            pass
    return done
