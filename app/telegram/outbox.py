"""Durable Telegram outbox: every message is a row with a unique key (no duplicates), sent by the bot process with
retries, backoff and Telegram's rate-limit hint. Nothing is queued unless the bot is enabled and someone is paired."""

from __future__ import annotations

import json
import logging
import secrets
import time

from ..config import Settings
from ..db import immediate, session
from . import config as tgconfig

log = logging.getLogger("tufu.telegram")

MAX_ATTEMPTS = 8
APPROVAL_DELAY = 15.0  # posts for several accounts are created one by one: send one message for all of them
SEND_LEASE = 600.0


def _enqueue(settings: Settings, key: str, kind: str, payload: dict, *, approval_id: str = "", delay: float = 0.0) -> int:
    if not tgconfig.active(settings):
        return 0
    n = 0
    now = time.time()
    with session(settings) as c:
        for chat in tgconfig.recipients(settings):
            n += c.execute("INSERT OR IGNORE INTO tg_outbox (id, key, chat_id, kind, payload, status, next_at, approval_id, created_at) "
                           "VALUES (?,?,?,?,?, 'pending', ?,?,?)",
                           (secrets.token_hex(12), f"{key}|{chat}"[:300], chat, kind, json.dumps(payload, ensure_ascii=False),
                            now + delay, approval_id, now)).rowcount
    return n


def notify(settings: Settings, key: str, category: str, text: str, *, approval_id: str = "") -> int:
    cfg = tgconfig.load(settings)
    if category not in tgconfig.CATEGORIES or not cfg.notify.get(category, True):
        return 0
    return _enqueue(settings, key, "text", {"text": text}, approval_id=approval_id)


def safe_notify(settings: Settings, key: str, category: str, text: str) -> None:
    """For hooks in other modules: a Telegram problem never breaks the action that triggered it."""
    try:
        notify(settings, key, category, text)
    except Exception:  # noqa: BLE001
        log.exception("telegram notification %s not queued", key)


def queue_approval(settings: Settings, aid: str) -> int:
    from .. import approvals

    req = approvals.get(settings, aid)
    if not req:
        return 0
    return _enqueue(settings, f"appr:{aid}:{req['meta_rev']}:{req['revision_id']}", "approval", {"approval_id": aid},
                    approval_id=aid, delay=APPROVAL_DELAY)


def queue_episode(settings: Settings, ask: dict) -> int:
    """One question per finished version of an episode and per press of the button."""
    return _enqueue(settings, f"episode:{ask['job']}:{int(time.time() // 60)}", "episode_review", ask)


def send_episode(settings: Settings, client, chat_id: str, ask: dict) -> str:  # type: ignore[no-untyped-def]
    from ..assistant import episodes
    from . import cards

    lang = tgconfig.load(settings).language
    text = episodes.telegram_card(settings, ask, lang)
    if not text:
        return ""
    yes, no = ("✅ អនុម័ត", "❌ បដិសេធ") if lang == "km" else ("✅ Approve", "❌ Reject")
    arg = json.dumps(ask)
    return str(client.send_message(chat_id, text, [[cards.btn(yes, cards.cb(settings, chat_id, "episode_approve", arg=arg)),
                                                   cards.btn(no, cards.cb(settings, chat_id, "episode_reject", arg=arg))]])["message_id"])


def send_text_now(settings: Settings, chat_id: str, text: str, key: str = "") -> int:
    """For direct replies the handler cannot send itself (rare): still goes through the outbox for retries."""
    now = time.time()
    with session(settings) as c:
        return c.execute("INSERT OR IGNORE INTO tg_outbox (id, key, chat_id, kind, payload, status, next_at, created_at) "
                         "VALUES (?,?,?, 'text', ?, 'pending', ?, ?)",
                         (secrets.token_hex(12), (key or secrets.token_hex(8)) + f"|{chat_id}", chat_id, json.dumps({"text": text}), now, now)).rowcount


def _claim(settings: Settings) -> dict | None:
    now = time.time()
    with session(settings) as c, immediate(c):
        r = c.execute("SELECT * FROM tg_outbox WHERE (status='pending' AND next_at<=?) OR (status='sending' AND next_at<=?) "
                      "ORDER BY next_at LIMIT 1", (now, now - SEND_LEASE)).fetchone()
        if not r:
            return None
        c.execute("UPDATE tg_outbox SET status='sending', next_at=?, attempts=attempts+1 WHERE id=?", (now, r["id"]))
    return dict(r) | {"attempts": r["attempts"] + 1}


def _done(settings: Settings, oid: str, message_id: str = "") -> None:
    with session(settings) as c:
        c.execute("UPDATE tg_outbox SET status='sent', sent_at=?, message_id=?, error='' WHERE id=?", (time.time(), message_id, oid))


def _retry(settings: Settings, row: dict, err: str, after: float) -> None:
    final = row["attempts"] >= MAX_ATTEMPTS
    with session(settings) as c:
        c.execute("UPDATE tg_outbox SET status=?, next_at=?, error=? WHERE id=?",
                  ("failed" if final else "pending", time.time() + after, err[:500], row["id"]))


def send_due(settings: Settings, client, limit: int = 10) -> int:  # type: ignore[no-untyped-def]
    """Send up to ``limit`` due messages. Returns how many were sent."""
    from .. import vault
    from .client import TelegramError

    sent = 0
    for _ in range(limit):
        row = _claim(settings)
        if not row:
            break
        try:
            payload = json.loads(row["payload"])
            if row["kind"] == "approval":
                mid = send_approval(settings, client, row["chat_id"], payload["approval_id"])
            elif row["kind"] == "movie_review":
                from ..moviestudio import review

                mid = review.send_telegram(settings, client, row["chat_id"], payload["review_id"])
            elif row["kind"] == "episode_review":
                mid = send_episode(settings, client, row["chat_id"], payload)
            else:
                mid = str(client.send_message(row["chat_id"], payload["text"], payload.get("keyboard"))["message_id"])
            _done(settings, row["id"], mid)
            sent += 1
            time.sleep(0.05)
        except TelegramError as e:
            msg = vault.redact(settings, str(e))
            wait = e.retry_after or min(3600.0, 30.0 * 2 ** (row["attempts"] - 1))
            log.warning("telegram send %s failed (%s), retry in %.0fs", row["kind"], msg, wait)
            if e.transient or e.retry_after:
                _retry(settings, row, msg, wait)
            else:
                _retry(settings, row | {"attempts": MAX_ATTEMPTS}, msg, 0)
            if e.retry_after:
                break  # rate limited: stop this round
        except Exception as e:  # noqa: BLE001 - one bad message never blocks the queue
            log.exception("telegram outbox item %s failed", row["id"])
            _retry(settings, row, vault.redact(settings, f"{e.__class__.__name__}: {e}"), 120)
    return sent


def send_approval(settings: Settings, client, chat_id: str, aid: str) -> str:  # type: ignore[no-untyped-def]
    """Video (original or compressed preview) + the approval card with buttons. Returns the card's message id."""
    from .. import approvals
    from ..publish import service
    from . import cards

    st = approvals.status(settings, aid)
    if st["status"] not in approvals.OPEN + (approvals.EXPIRED,):
        return ""  # decided meanwhile on the web: nothing to ask
    rev = st.get("revision") or {}
    qcr = approvals.qc_for(settings, aid)  # only videos that pass quality control are offered for approval
    if qcr.get("verdict") == "fail":
        m = client.send_message(chat_id, cards.qc_failed_text(settings, st, qcr),
                                [[cards.btn("📋 " + cards.t(settings, "qc_report"), cards.cb(settings, chat_id, "qc_report", aid=aid, one_shot=False))]])
        return str(m["message_id"])
    try:
        src = service.video_path(settings, st["video_job_id"], st["video_file"])
    except Exception:  # noqa: BLE001
        src = None
    with session(settings) as c:  # the video goes once per revision; later cards (edits) are text only
        seen = c.execute("SELECT 1 FROM tg_outbox WHERE chat_id=? AND approval_id=? AND kind='approval' AND status='sent' AND key LIKE ?",
                         (str(chat_id), aid, f"appr:{aid}:%:{st['revision_id']}|%")).fetchone()
    if src is not None and not seen:
        info = rev.get("info") or {}
        path, compressed = cards.preview_file(settings, st["video_job_id"], src, info)
        cap = f"🎬 [{aid[:6]}] {st['video_job_id'][:8]}" + (" (compressed preview; the final video is unchanged)" if compressed else "")
        client.send_video(chat_id, path, cap, cards.thumb_file(settings, st["video_job_id"], src), info)
    m = client.send_message(chat_id, cards.card_text(settings, st), cards.card_keyboard(settings, chat_id, st))
    return str(m["message_id"])


def approval_for_message(settings: Settings, chat_id: str, message_id: int | str) -> str:
    with session(settings) as c:
        r = c.execute("SELECT approval_id FROM tg_outbox WHERE chat_id=? AND message_id=? AND approval_id<>''", (str(chat_id), str(message_id))).fetchone()
    return r["approval_id"] if r else ""


def stats(settings: Settings) -> dict:
    with session(settings) as c:
        rows = c.execute("SELECT status, COUNT(*) n FROM tg_outbox GROUP BY status").fetchall()
        last = c.execute("SELECT error, created_at FROM tg_outbox WHERE status='failed' ORDER BY created_at DESC LIMIT 1").fetchone()
    return {"counts": {r["status"]: r["n"] for r in rows}, "last_error": last["error"] if last else ""}
