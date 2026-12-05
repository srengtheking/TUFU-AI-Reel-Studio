"""Outbound HTTP helpers shared by cloud adapters (AI video, social publishing).

* ``check_public_url``: https only, and the host must not resolve to a private/loopback/link-local address
  (SSRF protection for URLs that come back from third-party APIs).
* ``download``: streamed download with a byte limit, an overall deadline and redirect re-checking.
"""

from __future__ import annotations

import ipaddress
import socket
import time
from collections.abc import Callable
from pathlib import Path
from urllib.parse import urlparse

import httpx

from .providers import ProviderError

UA = "TUFU-AI-Reel-Studio/0.5 (local desktop app)"
TIMEOUT = httpx.Timeout(30.0, connect=10.0)


def check_public_url(url: str) -> None:
    p = urlparse(url)
    if p.scheme != "https" or not p.hostname:
        raise ProviderError("Remote media URL must be https")
    try:
        infos = socket.getaddrinfo(p.hostname, 443)
    except OSError as e:
        raise ProviderError(f"Cannot resolve {p.hostname}") from e
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
            raise ProviderError("Refusing to download from a private network address")


def download(url: str, dest: Path, *, limit_bytes: int, deadline_s: float = 300.0,
             check: Callable[[], None] | None = None, headers: dict | None = None) -> int:
    """Stream ``url`` to ``dest``. Returns the number of bytes written; removes the partial file on error."""
    size = 0
    t_end = time.monotonic() + deadline_s
    try:
        for _ in range(5):
            check_public_url(url)
            with httpx.stream("GET", url, headers={"User-Agent": UA, **(headers or {})}, timeout=TIMEOUT,
                              follow_redirects=False) as r:
                if r.status_code in (301, 302, 303, 307, 308) and r.headers.get("location"):
                    url = str(httpx.URL(url).join(r.headers["location"]))
                    continue
                if r.status_code >= 400:
                    raise ProviderError(f"Download failed: HTTP {r.status_code}")
                total = int(r.headers.get("content-length") or 0)
                if total > limit_bytes:
                    raise ProviderError(f"Remote file is larger than {limit_bytes // (1024 * 1024)} MB")
                with dest.open("wb") as f:
                    for chunk in r.iter_bytes(1 << 16):
                        size += len(chunk)
                        if size > limit_bytes:
                            raise ProviderError(f"Remote file is larger than {limit_bytes // (1024 * 1024)} MB")
                        f.write(chunk)
                        if check:
                            check()
                        if time.monotonic() > t_end:
                            raise ProviderError(f"Download too slow (gave up after {deadline_s:.0f} s)")
                return size
        raise ProviderError("Too many redirects")
    except httpx.HTTPError as e:
        dest.unlink(missing_ok=True)
        raise ProviderError(f"Download failed (network): {e.__class__.__name__}") from e
    except BaseException:
        dest.unlink(missing_ok=True)
        raise
