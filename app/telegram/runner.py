"""The Telegram bot process: ``python -m app.telegram`` (Docker service ``telegram``).

Long polling (no public URL, no webhook). Only one process polls a token: a lease row in SQLite (other copies wait
on standby), and Telegram itself answers 409 Conflict to a second poller anywhere else. The process also sends the
outbox, the daily report and system alerts. State for the web page and the health check: ``tg_status`` setting and
``data/telegram.alive``.
"""

from __future__ import annotations

import json
import logging
import os
import secrets
import signal
import socket
import threading
import time
from datetime import datetime

from ..config import Settings, get_settings
from ..db import immediate, migrate, session
from . import config as tgconfig

log = logging.getLogger("tufu.telegram")

LEASE_TTL = 90.0
STATUS_KEY = "tg_status"
OFFSET_KEY = "tg_offset"


def set_status(settings: Settings, **kw: object) -> None:
    from .. import vault

    with session(settings) as c:
        r = c.execute("SELECT value FROM app_settings WHERE key=?", (STATUS_KEY,)).fetchone()
        cur = json.loads(r["value"]) if r else {}
        cur |= {k: (vault.redact(settings, v) if isinstance(v, str) else v) for k, v in kw.items()} | {"updated_at": time.time()}
        c.execute("INSERT INTO app_settings (key, value, secret, updated_at) VALUES (?,?,0,?) ON CONFLICT(key) DO UPDATE SET "
                  "value=excluded.value, updated_at=excluded.updated_at", (STATUS_KEY, json.dumps(cur), time.time()))


def get_status(settings: Settings) -> dict:
    with session(settings) as c:
        r = c.execute("SELECT value FROM app_settings WHERE key=?", (STATUS_KEY,)).fetchone()
    return json.loads(r["value"]) if r else {}


def acquire_lease(settings: Settings, holder: str, now: float | None = None) -> bool:
    now = now or time.time()
    with session(settings) as c, immediate(c):
        r = c.execute("SELECT holder, heartbeat FROM tg_lease WHERE name='poller'").fetchone()
        if r and r["holder"] != holder and r["heartbeat"] > now - LEASE_TTL:
            return False
        c.execute("INSERT INTO tg_lease (name, holder, heartbeat) VALUES ('poller', ?, ?) ON CONFLICT(name) DO UPDATE SET "
                  "holder=excluded.holder, heartbeat=excluded.heartbeat", (holder, now))
    return True


def release_lease(settings: Settings, holder: str) -> None:
    with session(settings) as c:
        c.execute("DELETE FROM tg_lease WHERE name='poller' AND holder=?", (holder,))


def _get_offset(settings: Settings) -> int | None:
    with session(settings) as c:
        r = c.execute("SELECT value FROM app_settings WHERE key=?", (OFFSET_KEY,)).fetchone()
    return int(r["value"]) if r and r["value"] else None


def _set_offset(settings: Settings, off: int) -> None:
    with session(settings) as c:
        c.execute("INSERT INTO app_settings (key, value, secret, updated_at) VALUES (?,?,0,?) ON CONFLICT(key) DO UPDATE SET "
                  "value=excluded.value, updated_at=excluded.updated_at", (OFFSET_KEY, str(off), time.time()))


# ------------------------------------------------------------------ periodic jobs
def periodic(settings: Settings, now: float | None = None) -> list[str]:
    """Daily report, weekly report and system alerts (deduplicated by key in the outbox)."""
    from . import cards, handlers, outbox

    now = now or time.time()
    cfg = tgconfig.load(settings)
    local = datetime.fromtimestamp(now, cards.tzinfo(settings))
    sent = []
    if cfg.daily_report_enabled and local.strftime("%H:%M") >= cfg.daily_report_time:
        day = local.date().isoformat()
        if outbox.notify(settings, f"daily:{day}", "reports", handlers.report_text(settings, day)):
            sent.append("daily")
    with session(settings) as c:
        w = c.execute("SELECT week_start, data FROM weekly_reports ORDER BY week_start DESC LIMIT 1").fetchone()
    if w:
        d = json.loads(w["data"])
        tot = d.get("totals") or {}
        txt = (f"📅 Weekly report {d.get('week_start')} – {d.get('week_end')} (official metrics; missing = not measured)\n"
               f"New posts {d.get('new_posts', 0)} · measured {d.get('measured_posts', 0)}\n"
               + "\n".join(f"{k}: {tot.get(k) if tot.get(k) is not None else 'not measured'}" for k in ("views", "likes", "comments", "shares")))
        if outbox.notify(settings, f"weekly:{w['week_start']}", "reports", txt):
            sent.append("weekly")
    try:
        from .. import master

        h = master.system_health(settings)
        hour = local.strftime("%Y-%m-%d")
        if h.get("disk_free_gb") is not None and h["disk_free_gb"] < 5:
            outbox.notify(settings, f"disk:{hour}", "system", f"💽 Low disk space: {h['disk_free_gb']} GB free on the data drive")
        if not h.get("worker_alive"):
            outbox.notify(settings, f"worker:{local.strftime('%Y-%m-%d %H')}", "system",
                          "🧯 The render/publish worker is not running (no heartbeat). Check: docker compose ps")
        for a in h.get("accounts_to_reconnect") or []:
            name = a.get("name", "") if isinstance(a, dict) else str(a)
            outbox.notify(settings, f"reconnect:{name}:{hour}", "system", f"🔌 Social account needs reconnecting (login expired): {name}")
    except Exception:  # noqa: BLE001
        log.exception("system check failed")
    return sent


# ------------------------------------------------------------------ main loop
class Runner:
    def __init__(self, settings: Settings):
        self.s = settings
        self.holder = f"{socket.gethostname()}:{os.getpid()}:{secrets.token_hex(3)}"
        self.stop = threading.Event()
        self.client = None
        self._token = ""
        self._next_periodic = 0.0
        self._backoff = 5.0

    def _alive(self, state: str) -> None:
        try:
            (self.s.data_dir / "telegram.alive").write_text(f"{time.time()} {state}\n")
        except OSError:
            pass

    def _connect(self, token: str) -> None:
        from .client import Client
        from .handlers import COMMANDS, COMMANDS_KM

        if self.client:
            self.client.close()
        self.client = Client(token)
        me = self.client.get_me()
        self._token = token
        set_status(self.s, state="connected", bot_username=me.get("username", ""), bot_id=str(me.get("id", "")), last_error="",
                   holder=self.holder, connected_at=time.time())
        try:
            self.client.set_commands(COMMANDS)
            self.client.set_commands(COMMANDS_KM, language="km")  # phones set to Khmer show Khmer descriptions
        except Exception as e:  # noqa: BLE001
            log.info("setMyCommands: %s", e)
        log.info("telegram bot connected as @%s", me.get("username"))

    def once(self) -> str:
        from . import handlers, outbox
        from .client import TelegramError

        cfg = tgconfig.load(self.s)
        token = tgconfig.token(self.s)
        if not cfg.enabled or not token:
            set_status(self.s, state="disabled")
            self._alive("disabled")
            return "disabled"
        if not acquire_lease(self.s, self.holder):
            set_status(self.s, standby=self.holder)
            self._alive("standby")
            return "standby"
        self._alive("running")
        try:
            if token != self._token or not self.client:
                self._connect(token)
            if time.time() >= self._next_periodic:
                periodic(self.s)
                self._next_periodic = time.time() + 60
            outbox.send_due(self.s, self.client)
            if cfg.polling_enabled:
                off = _get_offset(self.s)
                ups = self.client.get_updates(off, timeout=10)
                for u in ups:
                    handlers.handle_update(self.s, self.client, u)
                    _set_offset(self.s, int(u["update_id"]) + 1)
            set_status(self.s, state="connected", last_ok=time.time())
            self._backoff = 5.0
            return "ok"
        except TelegramError as e:
            from .. import vault

            msg = vault.redact(self.s, str(e))
            if e.conflict:
                set_status(self.s, state="conflict", last_error="Another program is polling this bot token (409). Stop it; only one may run.")
                self.stop.wait(30)
            elif e.unauthorized:
                set_status(self.s, state="token_rejected", last_error="Telegram rejected the bot token. Check it in Settings → Telegram Bot.")
                self._token = ""
                self.stop.wait(60)
            else:
                set_status(self.s, state="offline", last_error=msg)
                self.stop.wait(e.retry_after or self._backoff)
                self._backoff = min(300.0, self._backoff * 2)
            return "error"

    def run_forever(self) -> None:
        log.info("telegram runner %s started", self.holder)
        while not self.stop.is_set():
            r = self.once()
            if r in ("disabled", "standby"):
                self.stop.wait(10)
        release_lease(self.s, self.holder)
        set_status(self.s, state="stopped")
        self._alive("stopped")
        if self.client:
            self.client.close()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # httpx logs request URLs, which contain the bot token
    s = get_settings()
    migrate(s)
    from ..agent import apply_restore_hold

    apply_restore_hold(s)
    r = Runner(s)
    signal.signal(signal.SIGTERM, lambda *_: r.stop.set())
    signal.signal(signal.SIGINT, lambda *_: r.stop.set())
    r.run_forever()
