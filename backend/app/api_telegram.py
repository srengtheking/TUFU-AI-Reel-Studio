"""Routes: Settings -> Telegram Bot, and publishing approvals shared by the web app and Telegram.

The bot token is write-only: responses only show a masked form (bot id + last 3 characters) and where it comes from.
"""

from __future__ import annotations

import time

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from . import approvals, vault
from .config import get_settings
from .telegram import config as tgconfig
from .telegram import outbox, runner

router = APIRouter()


class TokenIn(BaseModel):
    token: str = Field(min_length=20, max_length=120)


class ConfigIn(BaseModel):
    enabled: bool | None = None
    admin_chat_id: str | None = Field(default=None, max_length=32)
    language: str | None = Field(default=None, pattern=r"^(en|km)$")
    notify: dict[str, bool] | None = None
    daily_report_enabled: bool | None = None
    daily_report_time: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    approval_timeout_hours: int | None = Field(default=None, ge=1, le=168)
    timezone: str | None = Field(default=None, max_length=60)
    polling_enabled: bool | None = None
    approval_channel: str | None = Field(default=None, pattern=r"^(|TELEGRAM_ONLY|WEB_ONLY|TELEGRAM_OR_WEB)$")


def _view() -> dict:
    s = get_settings()
    cfg = tgconfig.load(s)
    st = runner.get_status(s)
    alive = s.data_dir / "telegram.alive"
    try:
        age = time.time() - float(alive.read_text().split()[0])
    except (OSError, ValueError, IndexError):
        age = None
    return {"config": cfg.model_dump(), "token": {"configured": bool(tgconfig.token(s)), "source": tgconfig.token_source(s),
                                                  "masked": tgconfig.masked_token(s)},
            "status": {k: v for k, v in st.items() if k in ("state", "bot_username", "last_error", "last_ok", "connected_at", "updated_at")},
            "process_seen_s": None if age is None else round(age, 1),
            "users": [{"user_id": u["user_id"], "chat_id": u["chat_id"], "name": u["name"], "status": u["status"], "paired_at": u["paired_at"]}
                      for u in tgconfig.users(s)],
            "env_admins": sorted(tgconfig.env_admins(s)), "pairing_expires_at": tgconfig.pairing_pending(s),
            "outbox": outbox.stats(s), "categories": list(tgconfig.CATEGORIES),
            "require_approval": s.telegram_require_approval, "approval_channel": approvals.channel(s),
            "approval_channel_env": s.approval_channel}


@router.get("/api/telegram")
def tg_get() -> dict:
    return _view()


@router.put("/api/telegram/config")
def tg_config(b: ConfigIn) -> dict:
    s = get_settings()
    cur = tgconfig.load(s).model_dump()
    upd = {k: v for k, v in b.model_dump().items() if v is not None}
    try:
        tgconfig.save(s, tgconfig.TelegramConfig.model_validate(cur | upd))
    except ValueError as e:
        raise HTTPException(400, str(e).splitlines()[0][:200]) from None
    return _view()


@router.put("/api/telegram/token")
def tg_token(b: TokenIn) -> dict:
    s = get_settings()
    if s.telegram_bot_token:
        raise HTTPException(409, "TELEGRAM_BOT_TOKEN is set in .env; change it there")
    if not tgconfig.valid_token(b.token):
        raise HTTPException(400, "That does not look like a bot token from @BotFather (digits:letters)")
    vault.set_value(s, "TELEGRAM_BOT_TOKEN", b.token.strip(), secret=True)
    return _view()


@router.delete("/api/telegram/token")
def tg_disconnect() -> dict:
    """Disconnect: forget the saved token, turn the bot off and unpair everyone (history is kept)."""
    s = get_settings()
    vault.delete_value(s, "TELEGRAM_BOT_TOKEN")
    cfg = tgconfig.load(s)
    cfg.enabled = False
    tgconfig.save(s, cfg)
    for u in tgconfig.users(s):
        tgconfig.remove_user(s, u["user_id"])
    return _view()


@router.post("/api/telegram/test")
def tg_test() -> dict:
    from .telegram.client import Client, TelegramError

    s = get_settings()
    tok = tgconfig.token(s)
    if not tok:
        raise HTTPException(400, "Save the bot token first")
    try:
        c = Client(tok, timeout=15)
        me = c.get_me()
        c.close()
    except TelegramError as e:
        raise HTTPException(502, vault.redact(s, str(e))) from None
    return {"ok": True, "bot_username": me.get("username"), "bot_name": me.get("first_name"),
            "note": "Connection works. The bot process (docker compose service 'telegram') does the polling."}


@router.post("/api/telegram/test-message")
def tg_test_message() -> dict:
    s = get_settings()
    if not tgconfig.active(s):
        raise HTTPException(400, "Enable the bot and save the token first")
    chats = tgconfig.recipients(s)
    if not chats:
        raise HTTPException(400, "Nobody is paired yet: create a pairing code and send /start CODE to the bot")
    n = 0
    for c in chats:
        n += outbox.send_text_now(s, c, "✅ TUFU AI Studio: test notification. Approvals and reports will arrive here.", key=f"test:{time.time()}")
    return {"queued": n, "note": "Sent by the bot process within a few seconds if it is running."}


@router.post("/api/telegram/pairing")
def tg_pairing() -> dict:
    s = get_settings()
    if not tgconfig.token(s):
        raise HTTPException(400, "Save the bot token first")
    p = tgconfig.new_pairing_code(s)
    st = runner.get_status(s)
    user = st.get("bot_username", "")
    # deep link: pressing Start in Telegram sends "/start CODE" by itself (typing a bare /start does not)
    link = f"https://t.me/{user}?start={p['code']}" if user else ""
    return p | {"bot_username": user, "link": link, "instructions": f"In Telegram, open your bot and send: {p['code']} "
                "(valid 10 minutes, one use)."}


@router.delete("/api/telegram/users/{uid}")
def tg_unpair(uid: str) -> dict:
    s = get_settings()
    if not tgconfig.remove_user(s, uid):
        raise HTTPException(404, "Not paired")
    return _view()


# ------------------------------------------------------------------ approvals (same records as Telegram)
class ApproveIn(BaseModel):
    platform: str | None = Field(default=None, pattern=r"^(youtube|facebook|tiktok)$")
    meta_rev: int | None = None


class RejectIn(BaseModel):
    reason: str = Field(default="", max_length=20)
    note: str = Field(default="", max_length=500)


class EditIn(BaseModel):
    title: str | None = Field(default=None, max_length=150)
    description: str | None = Field(default=None, max_length=5000)
    hashtags: str | None = Field(default=None, max_length=600)
    scheduled_at: float | None = None
    clear_schedule: bool = False
    account_ids: list[str] | None = Field(default=None, max_length=20)


def _err(e: Exception) -> HTTPException:
    return HTTPException(400, str(e)[:300])


@router.get("/api/approvals")
def ap_list(status: str = "", limit: int = 50) -> dict:
    s = get_settings()
    sts = tuple(x for x in status.upper().split(",") if x in approvals.STATES) or None
    return {"items": approvals.list_requests(s, sts, max(1, min(200, limit))), "states": approvals.STATES,
            "reasons": approvals.REJECT_REASONS}


@router.get("/api/approvals/{aid}")
def ap_get(aid: str) -> dict:
    s = get_settings()
    try:
        return approvals.status(s, aid) | {"decisions": approvals.decisions(s, aid)}
    except approvals.ApprovalError as e:
        raise HTTPException(404, str(e)) from None


@router.post("/api/approvals/{aid}/approve")
def ap_approve(aid: str, b: ApproveIn) -> dict:
    try:
        return approvals.approve(get_settings(), aid, "web", platform=b.platform, meta_rev=b.meta_rev)
    except approvals.ApprovalError as e:
        raise _err(e) from None


@router.post("/api/approvals/{aid}/reject")
def ap_reject(aid: str, b: RejectIn) -> dict:
    try:
        return approvals.reject(get_settings(), aid, "web", b.reason, b.note)
    except approvals.ApprovalError as e:
        raise _err(e) from None


@router.post("/api/approvals/{aid}/cancel")
def ap_cancel(aid: str) -> dict:
    try:
        return approvals.cancel(get_settings(), aid, "web")
    except approvals.ApprovalError as e:
        raise _err(e) from None


@router.post("/api/approvals/{aid}/regenerate")
def ap_regen(aid: str, how: str = "same") -> dict:
    if how not in ("same", "hook", "new_topic"):
        raise HTTPException(400, "how: same | hook | new_topic")
    try:
        return approvals.regenerate(get_settings(), aid, "web", how)
    except approvals.ApprovalError as e:
        raise _err(e) from None


@router.post("/api/approvals/{aid}/resend")
def ap_resend(aid: str) -> dict:
    """Ask again (e.g. after expiry): a fresh expiry time and a new Telegram message."""
    try:
        return approvals.refresh(get_settings(), aid, "web", "sent again")
    except approvals.ApprovalError as e:
        raise _err(e) from None


@router.put("/api/approvals/{aid}")
def ap_edit(aid: str, b: EditIn) -> dict:
    s = get_settings()
    try:
        fields = {k: v for k, v in (("title", b.title), ("description", b.description), ("hashtags", b.hashtags)) if v is not None}
        st = approvals.edit_fields(s, aid, "web", **fields) if fields else approvals.status(s, aid)
        if b.scheduled_at is not None or b.clear_schedule:
            st = approvals.reschedule(s, aid, "web", None if b.clear_schedule else b.scheduled_at)
        if b.account_ids is not None:
            st = approvals.set_accounts(s, aid, "web", b.account_ids)
        return st
    except approvals.ApprovalError as e:
        raise _err(e) from None
