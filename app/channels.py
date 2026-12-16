"""Channel profiles: who a video is for and how the channel sounds and looks. Any number of profiles, all editable; one is active.

The active profile goes into the script, topic and post-text prompts and adds its own hashtags and closing line to the metadata.
``presets.json`` holds starting points; nothing in the program depends on a particular channel name."""

from __future__ import annotations

import json
import time
import uuid
from datetime import datetime
from pathlib import Path

from pydantic import BaseModel, Field, field_validator

from .config import Settings
from .db import session

KEY = "channel_profiles"
ACTIVE = "channel_active"
PRESETS = Path(__file__).with_name("channel_presets.json")


class PostText(BaseModel):
    hashtags: str = Field(default="", max_length=300)
    closing: str = Field(default="", max_length=500)  # added under the description


class Channel(BaseModel):
    id: str = Field(default="", max_length=32)
    name: str = Field(min_length=1, max_length=80)
    about: str = Field(default="", max_length=600)
    audience: str = Field(default="", max_length=300)
    tone: str = Field(default="", max_length=300)
    visual_style: str = Field(default="", max_length=300)
    voice_style: str = Field(default="", max_length=300)
    avoid: str = Field(default="", max_length=300)
    categories: list[str] = Field(default_factory=list, max_length=10)
    langs: list[str] = Field(default_factory=lambda: ["km"], min_length=1, max_length=2)
    seconds: int = Field(default=30, ge=15, le=180)
    times: list[str] = Field(default_factory=lambda: ["07:00", "12:00", "19:00"], min_length=1, max_length=6)
    posts: dict[str, PostText] = Field(default_factory=dict)  # youtube | facebook | tiktok

    @field_validator("langs")
    @classmethod
    def _langs(cls, v: list[str]) -> list[str]:
        if bad := [x for x in v if x not in ("km", "en")]:
            raise ValueError(f"Choose Khmer and/or English, not {', '.join(bad)}")
        return list(dict.fromkeys(v))

    @field_validator("times")
    @classmethod
    def _times(cls, v: list[str]) -> list[str]:
        return sorted({datetime.strptime(t, "%H:%M").strftime("%H:%M") for t in v})

    @field_validator("posts")
    @classmethod
    def _posts(cls, v: dict[str, PostText]) -> dict[str, PostText]:
        return {k: p for k, p in v.items() if k in ("youtube", "facebook", "tiktok")}


def _get(settings: Settings, key: str) -> str:
    with session(settings) as c:
        r = c.execute("SELECT value FROM app_settings WHERE key=?", (key,)).fetchone()
    return r["value"] if r else ""


def _set(settings: Settings, key: str, value: str) -> None:
    with session(settings) as c:
        c.execute("INSERT INTO app_settings (key, value, secret, updated_at) VALUES (?,?,0,?) "
                  "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at", (key, value, time.time()))


def profiles(settings: Settings) -> list[Channel]:
    return [Channel.model_validate(x) for x in json.loads(_get(settings, KEY) or "[]")]


def presets() -> list[dict]:
    return [Channel.model_validate(x).model_dump() for x in json.loads(PRESETS.read_text(encoding="utf-8"))]


def active(settings: Settings) -> Channel | None:
    aid = _get(settings, ACTIVE)
    return next((p for p in profiles(settings) if p.id == aid), None) if aid else None


def save(settings: Settings, p: Channel) -> Channel:
    rows = profiles(settings)
    if p.id and p.id not in {x.id for x in rows}:
        raise KeyError(p.id)
    if not p.id:
        if len(rows) >= 20:
            raise ValueError("At most 20 channel profiles")
        p = p.model_copy(update={"id": uuid.uuid4().hex})
        rows.append(p)
    else:
        rows = [p if x.id == p.id else x for x in rows]
    _set(settings, KEY, json.dumps([x.model_dump() for x in rows], ensure_ascii=False))
    return p


def delete(settings: Settings, pid: str) -> bool:
    rows = profiles(settings)
    left = [x for x in rows if x.id != pid]
    _set(settings, KEY, json.dumps([x.model_dump() for x in left], ensure_ascii=False))
    return len(left) < len(rows)


def activate(settings: Settings, pid: str) -> Channel | None:
    """``""`` switches the profile off."""
    p = next((x for x in profiles(settings) if x.id == pid), None)
    if pid and not p:
        raise KeyError(pid)
    _set(settings, ACTIVE, pid)
    return p


def prompt(settings: Settings) -> str:
    """Lines for a text prompt, or ""."""
    p = active(settings)
    if not p:
        return ""
    rows = (("Channel", f"{p.name}. {p.about}".strip()), ("Audience", p.audience), ("Tone", p.tone), ("Look of the pictures", p.visual_style),
            ("Avoid", p.avoid))
    return "\nThis is for one channel. Follow its style, do not mention the channel unless the topic is about it.\n" + "".join(
        f"{k}: {' '.join(v.split())}\n" for k, v in rows if v.strip())


def post_text(settings: Settings, platform: str, description: str, hashtags: str) -> tuple[str, str]:
    """Description and hashtags for one platform with the channel's own additions (nothing twice)."""
    p = active(settings)
    extra = p.posts.get(platform) if p else None
    if not extra:
        return description, hashtags
    tags = list(dict.fromkeys([*hashtags.split(), *(("#" + t.lstrip("#")) for t in extra.hashtags.split())]))
    close = extra.closing.strip()
    return (f"{description}\n\n{close}".strip() if close and close not in description else description), " ".join(tags)
