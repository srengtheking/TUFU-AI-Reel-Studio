"""Common types for official-API social publishing adapters.

Adapters never use passwords, browser automation or unofficial endpoints: only OAuth 2.0 with the user's own
developer app and the platform's documented upload API. Tokens are handled by ``accounts`` (encrypted at rest).
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import httpx

from ..config import Settings
from ..providers import ProviderError

TIMEOUT = httpx.Timeout(30.0, connect=10.0)


class PublishError(ProviderError):
    """``transient`` errors are retried with backoff; others fail the publish job immediately."""

    def __init__(self, message: str, *, transient: bool = False, reconnect: bool = False):
        super().__init__(message)
        self.transient = transient
        self.reconnect = reconnect


def http_error(platform: str, r: httpx.Response) -> PublishError:
    try:
        d = r.json()
        err = d.get("error") if isinstance(d, dict) else None
        if isinstance(err, dict):
            msg = err.get("message") or err.get("error_user_msg") or err.get("code") or json.dumps(err)[:300]
        else:
            msg = (d.get("error_description") if isinstance(d, dict) else None) or err or str(d)[:300]
    except ValueError:
        msg = r.text[:300]
    transient = r.status_code in (408, 425, 429) or r.status_code >= 500
    reconnect = r.status_code == 401
    hint = " Reconnect the account on the Social Accounts page." if reconnect else ""
    return PublishError(f"{platform} HTTP {r.status_code}: {msg}.{hint}", transient=transient, reconnect=reconnect)


def net_error(platform: str, e: Exception) -> PublishError:
    return PublishError(f"Cannot reach {platform} ({e.__class__.__name__}); will retry", transient=True)


@dataclass
class Tokens:
    access: str
    refresh: str = ""
    expires_at: float | None = None
    refresh_expires_at: float | None = None
    scopes: str = ""


@dataclass
class AccountInfo:
    """One publishable destination returned by an OAuth exchange (a channel, a Page, a TikTok user)."""

    remote_id: str
    name: str
    tokens: Tokens
    kind: str = "user"  # user | channel | page
    avatar_url: str = ""
    extra: dict = field(default_factory=dict)


@dataclass
class PublishContext:
    settings: Settings
    job: dict  # publish_jobs row (options/state decoded)
    account: dict  # social_accounts row (no tokens)
    token: str  # decrypted access token (never logged)
    video: Path
    video_info: dict  # width, height, duration, fps, acodec, size
    progress: Callable[[int, str], None]
    save_state: Callable[[dict], None]
    check: Callable[[], None]

    @property
    def state(self) -> dict:
        return self.job["state"]

    @property
    def options(self) -> dict:
        return self.job["options"]


@dataclass
class Outcome:
    status: str  # processing | published | scheduled | sent_to_inbox | draft
    remote_id: str = ""
    url: str = ""
    message: str = ""


class Platform:
    name = ""
    label = ""
    docs_url = ""
    scopes: list[str] = []
    privacy_options: list[str] = []  # [] = asked from the platform (TikTok creator_info)
    default_privacy = ""
    https_redirect_required = True

    def __init__(self, settings: Settings):
        self.s = settings

    # -- configuration
    def client_values(self) -> tuple[str, str, str]:
        raise NotImplementedError

    def configured(self) -> tuple[bool, str]:
        cid, secret, redirect = self.client_values()
        missing = [n for n, v in zip(self.config_names(), (cid, secret, redirect), strict=True) if not v]
        if missing:
            return False, f"Set {', '.join(missing)} (your own {self.label} developer app) on the Settings page or in .env"
        if self.https_redirect_required and not redirect.startswith("https://"):
            return False, f"{self.label} requires an HTTPS redirect URI ({self.config_names()[2]})"
        return True, ""

    def config_names(self) -> tuple[str, str, str]:
        raise NotImplementedError

    # -- OAuth
    def authorize_url(self, state: str, verifier: str) -> str:
        raise NotImplementedError

    def exchange(self, code: str, verifier: str) -> list[AccountInfo]:
        raise NotImplementedError

    def refresh(self, refresh_token: str) -> Tokens:
        raise PublishError(f"{self.label} tokens cannot be refreshed; reconnect the account", reconnect=True)

    # -- publishing
    def validate(self, info: dict, job: dict) -> list[str]:
        """Problems that would make the platform reject the video (checked before any upload)."""
        return []

    def publish(self, ctx: PublishContext) -> Outcome:
        raise NotImplementedError

    def poll(self, ctx: PublishContext) -> Outcome:
        """Check remote processing after upload. Default: already final."""
        return Outcome("published", ctx.job["remote_id"], ctx.job["remote_url"])

    def cancel(self, ctx: PublishContext) -> bool:
        return False

    def metrics(self, token: str, remote_id: str) -> dict:
        raise PublishError(f"Analytics for {self.label} are not available with the requested permissions")


def now() -> float:
    return time.time()


def chunks(path: Path, start: int, size: int):  # type: ignore[no-untyped-def]
    with path.open("rb") as f:
        f.seek(start)
        return f.read(size)
