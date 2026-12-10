"""HTTP client for the optional voice cleaner service (``services/voiceclean``). Files are passed as paths relative to
the shared data folder (``voiceclean/<key>/...``); the service refuses anything outside that folder."""

from __future__ import annotations

from pathlib import Path

import httpx

from ..config import Settings
from ..providers import ProviderError


def status(settings: Settings, timeout: float = 2.0) -> dict:
    if not settings.voiceclean_url:
        return {"reachable": False, "reason": "voice cleaner service not configured (VOICECLEAN_URL is empty; "
                                              "start it with: docker compose --profile voiceclean up -d)"}
    try:
        r = httpx.get(settings.voiceclean_url + "/health", timeout=timeout)
        r.raise_for_status()
        return r.json() | {"reachable": True}
    except (httpx.HTTPError, ValueError) as e:
        return {"reachable": False, "reason": f"voice cleaner service not reachable ({type(e).__name__})"}


def rel(settings: Settings, p: Path) -> str:
    return p.resolve().relative_to(settings.data_dir.resolve()).as_posix()


def call(settings: Settings, route: str, body: dict) -> dict:
    try:
        r = httpx.post(settings.voiceclean_url + route, json=body, timeout=settings.voiceclean_timeout)
    except httpx.HTTPError as e:
        raise ProviderError(f"voice cleaner service unavailable ({type(e).__name__})") from e
    if r.status_code != 200:
        try:
            detail = r.json().get("detail")
        except ValueError:
            detail = r.text[:200]
        raise ProviderError(f"voice cleaner {route} failed (HTTP {r.status_code}): {detail}")
    return r.json()


def unload(settings: Settings) -> bool:
    if not settings.voiceclean_url:
        return False
    try:
        return httpx.post(settings.voiceclean_url + "/unload", timeout=60).status_code == 200
    except httpx.HTTPError:
        return False
