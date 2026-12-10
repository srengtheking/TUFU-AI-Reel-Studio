"""System supervisor: watches the services the autopilot depends on, recovers safe failures, alerts the owner.

Runs inside the worker's background loop (every few minutes). Recoveries are bounded and only of the safe kind:
re-queueing render jobs whose worker vanished (stuck Master Agent steps are retried by the agent itself). Uploads whose remote
result is uncertain are never repeated here: the publisher resumes them from their saved upload session (YouTube
resumable upload) or asks the owner. Docker restarts crashed containers (restart: unless-stopped); this module does
not restart containers itself, so it cannot cause restart loops.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import time

from .config import Settings
from .db import session

log = logging.getLogger("tufu.supervisor")
KEY = "supervisor_status"
STUCK_UPLOAD_S = 3 * 3600
MAX_RECOVERIES_PER_DAY = 6


def _mem() -> dict:
    """Memory of this container/host from /proc (Linux) or psutil when available; never guessed."""
    try:
        info = {}
        with open("/proc/meminfo", encoding="ascii") as f:
            for line in f:
                k, v = line.split(":", 1)
                info[k] = int(v.strip().split()[0]) * 1024
        tot, avail = info.get("MemTotal"), info.get("MemAvailable")
        if tot and avail is not None:
            return {"total_gb": round(tot / 1024**3, 1), "available_gb": round(avail / 1024**3, 1), "used_pct": round(100 * (1 - avail / tot))}
    except (OSError, ValueError):
        pass
    try:
        import psutil  # type: ignore[import-not-found]

        vm = psutil.virtual_memory()
        return {"total_gb": round(vm.total / 1024**3, 1), "available_gb": round(vm.available / 1024**3, 1), "used_pct": round(vm.percent)}
    except Exception:  # noqa: BLE001
        return {}


def _cpu() -> dict:
    try:
        la = os.getloadavg()
    except (AttributeError, OSError):
        return {}
    n = os.cpu_count() or 1
    return {"load_1m": round(la[0], 2), "cpus": n, "load_pct": round(100 * la[0] / n)}


def _ollama(settings: Settings) -> dict:
    import httpx

    if not settings.ollama_url:
        return {"status": "off"}
    try:
        tags = httpx.get(settings.ollama_url.rstrip("/") + "/api/tags", timeout=4).json()
        return {"status": "ok", "models": [m.get("name") for m in (tags.get("models") or [])][:8]}
    except Exception as e:  # noqa: BLE001
        return {"status": "down", "error": str(e)[:160]}


def _db(settings: Settings, deep: bool) -> dict:
    try:
        with session(settings) as c:
            r = c.execute("PRAGMA quick_check" if deep else "SELECT 1").fetchone()[0]
        return {"status": "ok" if str(r) in ("ok", "1") else "corrupt", "detail": str(r)[:200], "checked": "quick_check" if deep else "query"}
    except Exception as e:  # noqa: BLE001
        return {"status": "error", "detail": str(e)[:200]}


def _telegram(settings: Settings) -> dict:
    from .telegram import config as tgconfig
    from .telegram import runner

    if not tgconfig.active(settings):
        return {"status": "off"}
    st = runner.get_status(settings)
    age = time.time() - float(st.get("last_ok") or 0)
    ok = st.get("state") == "connected" and age < 600
    return {"status": "ok" if ok else "down", "state": st.get("state"), "last_ok_s": round(age), "error": st.get("last_error", "")}


def _stuck(settings: Settings, now: float) -> dict:
    from . import master

    with session(settings) as c:
        tasks = [dict(r) for r in c.execute("SELECT id, key, started_at FROM agent_tasks WHERE status='running' AND started_at<?",
                                            (now - master.STALE_RUNNING_S,))]  # the Master Agent retries these itself
        uploads = [dict(r) for r in c.execute("SELECT id, platform, updated_at FROM publish_jobs WHERE status='uploading' AND updated_at<?",
                                              (now - STUCK_UPLOAD_S,))]
        renders = c.execute("SELECT COUNT(*) FROM jobs WHERE status='running' AND COALESCE(heartbeat_at, updated_at)<?", (now - 900,)).fetchone()[0]
    return {"agent_tasks": tasks, "uploads": uploads, "renders": renders}


def _recoveries_today(settings: Settings, day: str) -> int:
    with session(settings) as c:
        r = c.execute("SELECT value FROM app_settings WHERE key=?", (f"supervisor_recover:{day}",)).fetchone()
    return int(r["value"]) if r else 0


def _count_recovery(settings: Settings, day: str) -> None:
    with session(settings) as c:
        c.execute("INSERT INTO app_settings (key, value, secret, updated_at) VALUES (?, '1', 0, ?) ON CONFLICT(key) DO UPDATE SET "
                  "value=CAST(value AS INTEGER)+1, updated_at=excluded.updated_at", (f"supervisor_recover:{day}", time.time()))


def check(settings: Settings, *, now: float | None = None, recover: bool = True, deep_db: bool = False) -> dict:
    """One supervision pass. Returns the component table; stores it for the API and alerts on problems."""
    from . import master
    from .repository import JobRepo

    now = now or time.time()
    day = master._local_now(settings).date().isoformat()
    hour = master._local_now(settings).strftime("%Y-%m-%d %H")
    sys = master.system_health(settings)
    comp: dict[str, dict] = {
        "database": _db(settings, deep_db),
        "worker": {"status": "ok" if sys["worker_alive"] else "down", "last_seen_s": sys["worker_last_seen_s"]},
        "telegram": _telegram(settings),
        "ollama": _ollama(settings),
        "disk": {"status": "ok" if sys["disk_free_gb"] >= 5 else "low", "free_gb": sys["disk_free_gb"],
                 "total_gb": round(shutil.disk_usage(settings.data_dir).total / 1024**3, 1)},
        "memory": _mem(),
        "cpu": _cpu(),
        "failed_jobs_24h": {"status": "ok" if sys["failed_jobs_24h"] < 3 else "warn", "count": sys["failed_jobs_24h"]},
        "accounts": {"status": "ok" if not sys["accounts_to_reconnect"] else "action", "reconnect": sys["accounts_to_reconnect"]},
        "agent": {"status": "on" if master.config(settings).enabled else "off", "mode": master.config(settings).mode},
        "heavy_model": {"holder": sys["heavy_model"]},
    }
    stuck = _stuck(settings, now)
    actions: list[str] = []
    if recover and _recoveries_today(settings, day) < MAX_RECOVERIES_PER_DAY:
        if stuck["renders"] and comp["worker"]["status"] == "ok":
            ids = JobRepo(settings).recover_stale(900)
            if ids:
                actions.append(f"re-queued {len(ids)} render job(s) whose worker stopped")
                _count_recovery(settings, day)
    comp["stuck"] = {"status": "warn" if stuck["uploads"] or stuck["agent_tasks"] or stuck["renders"] else "ok",
                     "uploads": stuck["uploads"], "agent_tasks": len(stuck["agent_tasks"]), "renders": stuck["renders"]}
    out = {"at": now, "components": comp, "actions": actions}
    _alerts(settings, comp, hour, day)
    with session(settings) as c:
        c.execute("INSERT INTO app_settings (key, value, secret, updated_at) VALUES (?,?,0,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value, "
                  "updated_at=excluded.updated_at", (KEY, json.dumps(out, default=str), now))
    if actions:
        log.info("supervisor: %s", "; ".join(actions))
    return out


def _alerts(settings: Settings, comp: dict, hour: str, day: str) -> None:
    """Deduplicated owner alerts (Telegram + notification centre) for problems that need a person."""
    from . import master

    def say(key: str, title: str, body: str) -> None:
        master.notify(settings, key, "warn", title, body, "#/system")

    if comp["database"]["status"] not in ("ok",):
        say(f"sup:db:{hour}", "Database problem", f"{comp['database'].get('detail', '')} — restore from a backup (System → Backup).")
    if comp["ollama"]["status"] == "down":
        say(f"sup:ollama:{day}", "Local AI (Ollama) is not reachable", "Scripts fall back to templates. Check: docker compose ps ollama")
    if comp["telegram"]["status"] == "down":
        tg = comp["telegram"]
        say(f"sup:tg:{hour}", "Telegram bot offline", f"No contact with Telegram for {tg.get('last_ok_s', 0) // 60} min (last state: {tg.get('state')}): "
            "approvals and TELEGRAM_ONLY publishing wait. Check: docker compose logs --tail=50 telegram")
    mem = comp.get("memory") or {}
    if mem.get("used_pct", 0) >= 92:
        say(f"sup:mem:{hour}", "Memory almost full", f"{mem['used_pct']}% used: heavy AI steps may fail. Close other programs.")
    for u in comp["stuck"]["uploads"]:
        say(f"sup:upload:{u['id']}", "Upload needs checking",
            f"A {u['platform']} upload has been in progress for over 3 hours. It is not retried automatically (the result is uncertain): "
            "check the channel, then retry or cancel it in Auto Publisher.")


def status(settings: Settings) -> dict:
    with session(settings) as c:
        r = c.execute("SELECT value FROM app_settings WHERE key=?", (KEY,)).fetchone()
    return json.loads(r["value"]) if r else {}
