"""Telegram settings, pairing and authorization.

Precedence: values saved on Settings -> Telegram Bot override the .env defaults for non-secret options. The bot token
comes from .env (TELEGRAM_BOT_TOKEN) or the encrypted vault; it is never returned by the API. Authorized users are the
.env admins (TELEGRAM_ADMIN_USER_IDS) plus users paired with a one-time code from the web app.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
import time
from datetime import datetime

from pydantic import BaseModel, Field, field_validator

from ..config import Settings
from ..db import session

CONFIG_KEY = "telegram_config"
PAIR_KEY = "telegram_pairing"
PAIR_TTL = 10 * 60
CATEGORIES = ("approvals", "publishing", "agent", "system", "money", "reports")


class TelegramConfig(BaseModel):
    enabled: bool = False
    admin_chat_id: str = Field(default="", max_length=32)
    language: str = Field(default="en", pattern=r"^(en|km)$")
    notify: dict[str, bool] = Field(default_factory=lambda: {c: True for c in CATEGORIES})
    daily_report_enabled: bool = True
    daily_report_time: str = "22:00"
    approval_timeout_hours: int = Field(default=24, ge=1, le=168)
    timezone: str = Field(default="Asia/Phnom_Penh", max_length=60)
    polling_enabled: bool = True
    approval_channel: str = Field(default="", pattern=r"^(|TELEGRAM_ONLY|WEB_ONLY|TELEGRAM_OR_WEB)$")  # "" = APPROVAL_CHANNEL from .env

    @field_validator("daily_report_time")
    @classmethod
    def _time(cls, v: str) -> str:
        datetime.strptime(v, "%H:%M")
        return v

    @field_validator("admin_chat_id")
    @classmethod
    def _chat(cls, v: str) -> str:
        v = v.strip()
        if v and not re.fullmatch(r"-?\d{1,20}", v):
            raise ValueError("The chat ID is a number (negative for groups)")
        return v

    @field_validator("notify")
    @classmethod
    def _notify(cls, v: dict) -> dict:
        return {c: bool(v.get(c, True)) for c in CATEGORIES} | {"approvals": True}  # approval requests cannot be switched off


def _env(settings: Settings) -> dict:
    return {"enabled": settings.telegram_bot_enabled, "admin_chat_id": settings.telegram_admin_chat_id, "language": settings.telegram_language,
            "daily_report_enabled": settings.telegram_daily_report_enabled, "daily_report_time": settings.telegram_daily_report_time,
            "approval_timeout_hours": settings.telegram_approval_timeout_hours, "timezone": settings.telegram_timezone,
            "polling_enabled": settings.telegram_polling_enabled}


def load(settings: Settings) -> TelegramConfig:
    with session(settings) as c:
        r = c.execute("SELECT value FROM app_settings WHERE key=?", (CONFIG_KEY,)).fetchone()
    saved = json.loads(r["value"]) if r else {}
    try:
        return TelegramConfig.model_validate(_env(settings) | saved)
    except ValueError:
        return TelegramConfig.model_validate(_env(settings))


def save(settings: Settings, cfg: TelegramConfig) -> TelegramConfig:
    with session(settings) as c:
        c.execute("INSERT INTO app_settings (key, value, secret, updated_at) VALUES (?,?,0,?) ON CONFLICT(key) DO UPDATE SET "
                  "value=excluded.value, updated_at=excluded.updated_at", (CONFIG_KEY, cfg.model_dump_json(), time.time()))
    return load(settings)


def token(settings: Settings) -> str:
    from .. import vault

    return vault.get(settings, "TELEGRAM_BOT_TOKEN")


def token_source(settings: Settings) -> str:
    from .. import vault

    return vault.source(settings, "TELEGRAM_BOT_TOKEN")


def masked_token(settings: Settings) -> str:
    t = token(settings)
    if not t:
        return ""
    bot_id = t.split(":", 1)[0]
    return f"{bot_id}:••••••••{t[-3:]}" if len(t) > 12 else "••••••••"


def valid_token(t: str) -> bool:
    return bool(re.fullmatch(r"\d{5,}:[A-Za-z0-9_-]{30,}", t.strip()))


def active(settings: Settings) -> bool:
    return load(settings).enabled and bool(token(settings))


# ------------------------------------------------------------------ users and authorization
def env_admins(settings: Settings) -> set[str]:
    return {x.strip() for x in settings.telegram_admin_user_ids.split(",") if re.fullmatch(r"\d{1,20}", x.strip())}


def users(settings: Settings) -> list[dict]:
    with session(settings) as c:
        return [dict(r) for r in c.execute("SELECT * FROM tg_users ORDER BY paired_at").fetchall()]


def add_user(settings: Settings, user_id: str, chat_id: str, name: str) -> None:
    with session(settings) as c:
        c.execute("INSERT INTO tg_users (user_id, chat_id, name, status, paired_at) VALUES (?,?,?, 'active', ?) ON CONFLICT(user_id) DO UPDATE "
                  "SET chat_id=excluded.chat_id, name=excluded.name, status='active'", (str(user_id), str(chat_id), name[:80], time.time()))


def remove_user(settings: Settings, user_id: str) -> bool:
    with session(settings) as c:
        return c.execute("DELETE FROM tg_users WHERE user_id=?", (str(user_id),)).rowcount > 0


def authorized(settings: Settings, user_id: str | int, chat_id: str | int) -> bool:
    """A user may control the bot only if paired (or an .env admin) AND writing from an allowed chat."""
    uid, cid = str(user_id), str(chat_id)
    cfg = load(settings)
    rows = {u["user_id"]: u for u in users(settings) if u["status"] == "active"}
    if uid not in rows and uid not in env_admins(settings):
        return False
    chats = {u["chat_id"] for u in rows.values()} | ({cfg.admin_chat_id} if cfg.admin_chat_id else set())
    return cid in chats


def recipients(settings: Settings) -> list[str]:
    cfg = load(settings)
    chats = [cfg.admin_chat_id] if cfg.admin_chat_id else []
    for u in users(settings):
        if u["status"] == "active" and u["chat_id"] not in chats:
            chats.append(u["chat_id"])
    return chats


# ------------------------------------------------------------------ pairing (one-time code from the web app)
def _h(code: str) -> str:
    return hashlib.sha256(code.strip().upper().encode()).hexdigest()


def new_pairing_code(settings: Settings) -> dict:
    code = "".join(secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(8))
    exp = time.time() + PAIR_TTL
    with session(settings) as c:
        c.execute("INSERT INTO app_settings (key, value, secret, updated_at) VALUES (?,?,0,?) ON CONFLICT(key) DO UPDATE SET "
                  "value=excluded.value, updated_at=excluded.updated_at", (PAIR_KEY, json.dumps({"h": _h(code), "exp": exp}), time.time()))
    return {"code": code, "expires_at": exp}


def use_pairing_code(settings: Settings, code: str) -> bool:
    with session(settings) as c:
        r = c.execute("SELECT value FROM app_settings WHERE key=?", (PAIR_KEY,)).fetchone()
        if not r:
            return False
        d = json.loads(r["value"])
        if d.get("exp", 0) < time.time() or not hmac.compare_digest(d.get("h", ""), _h(code)):
            return False
        c.execute("DELETE FROM app_settings WHERE key=?", (PAIR_KEY,))  # one use only
    return True


def pairing_pending(settings: Settings) -> float | None:
    with session(settings) as c:
        r = c.execute("SELECT value FROM app_settings WHERE key=?", (PAIR_KEY,)).fetchone()
    exp = json.loads(r["value"]).get("exp") if r else None
    return exp if exp and exp > time.time() else None
