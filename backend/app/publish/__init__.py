"""Social publishing through official APIs only (YouTube Data API v3, Facebook Graph Reels, TikTok Content
Posting API). Disabled until the user configures their own developer app; nothing is posted without approval."""

from __future__ import annotations

from ..config import Settings
from .base import Platform, PublishError
from .facebook import Facebook
from .tiktok import TikTok
from .youtube import YouTube

PLATFORMS: dict[str, type[Platform]] = {"youtube": YouTube, "facebook": Facebook, "tiktok": TikTok}

__all__ = ["PLATFORMS", "Platform", "PublishError", "platform"]


def platform(settings: Settings, name: str) -> Platform:
    cls = PLATFORMS.get(name)
    if not cls:
        raise PublishError(f"Unknown platform '{name}'")
    return cls(settings)
