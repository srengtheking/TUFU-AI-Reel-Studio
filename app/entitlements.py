"""UTC entitlement rules shared by the API, render queue and publisher."""
from __future__ import annotations

import calendar
import os
import sqlite3
import time
from contextvars import ContextVar
from datetime import UTC, datetime

DAY = 86400
PLANS = ("DAILY", "WEEKLY", "MONTHLY", "YEARLY")
actor: ContextVar[int | None] = ContextVar("studio_actor", default=None)


def now() -> float:
    return time.time()


def enabled(name: str) -> bool:
    return os.getenv("STUDIO_" + name, "1") == "1"


def trial_days() -> int:
    if not enabled("FREE_TRIAL_ENABLED"):
        return 0
    try:
        days = int(os.getenv("STUDIO_FREE_TRIAL_DAYS", "7"))
    except ValueError:
        return 7
    return days if 1 <= days <= 365 else 7


def end_of(start: float, duration: str) -> float | None:
    if duration == "LIFETIME":
        return None
    if duration in ("DAILY", "WEEKLY"):
        return start + DAY * (7 if duration == "WEEKLY" else 1)
    if duration not in PLANS:
        raise ValueError("Unknown license duration")
    dt = datetime.fromtimestamp(start, UTC)
    year, month = divmod(dt.year * 12 + dt.month - 1 + (12 if duration == "YEARLY" else 1), 12)
    day = min(dt.day, calendar.monthrange(year, month + 1)[1])
    return dt.replace(year=year, month=month + 1, day=day).timestamp()


def key_status(key: sqlite3.Row, at: float) -> str:
    if key["revoked"] is not None:
        return "REVOKED"
    if key["user_id"] is None:
        return "UNUSED"
    if key["effective"] > at:
        return "PENDING"
    return "EXPIRED" if key["expires"] is not None and key["expires"] <= at else "ACTIVE"


def account(c: sqlite3.Connection, uid: int, at: float | None = None) -> dict:
    at = now() if at is None else at
    u = c.execute("SELECT id,role,enabled,trial_started,trial_expires,trial_used,legacy_access FROM studio_users WHERE id=?", (uid,)).fetchone()
    if not u:
        return {"status": "ACCOUNT_DISABLED", "production": False, "active": False}
    keys = c.execute("SELECT * FROM studio_licenses WHERE user_id=? ORDER BY effective,id", (uid,)).fetchall()
    valid = [k for k in keys if key_status(k, at) in ("ACTIVE", "PENDING")]
    current = next((k for k in valid if k["effective"] <= at), None)
    trial = u["trial_used"] and u["trial_started"] <= at < u["trial_expires"]
    plan, start, end, cap = None, None, None, None
    if not u["enabled"]:
        status = "ACCOUNT_DISABLED"
    elif u["role"] == "super_admin":
        status, plan = "UNLIMITED_OWNER", "LIFETIME"
    elif u["legacy_access"]:
        status, plan, cap = "LICENSE_ACTIVE", "LIFETIME", "creator"
    elif current:
        status, plan, cap = "LICENSE_ACTIVE", current["duration"], current["role"]
        start, end = current["effective"], current["expires"]
    elif trial:
        status, plan, cap = "TRIAL_ACTIVE", "TRIAL", "creator"
        start, end = u["trial_started"], u["trial_expires"]
    elif keys:
        last = max(keys, key=lambda k: k["revoked"] if k["revoked"] is not None else (k["expires"] or k["redeemed"]))
        status = "LICENSE_REVOKED" if last["revoked"] is not None else "LICENSE_EXPIRED"
        plan, start, end = last["duration"], last["effective"], last["expires"]
    else:
        status, plan = "TRIAL_EXPIRED", "TRIAL"
        start, end = u["trial_started"], u["trial_expires"]
    active = status in ("TRIAL_ACTIVE", "LICENSE_ACTIVE", "UNLIMITED_OWNER")
    role = u["role"] if active and cap != "viewer" else "viewer"
    last_key = valid[-1] if valid else (keys[-1] if keys else None)
    return dict(status=status, plan=plan, server_time=at, active=active, role=u["role"], access_role=role,
                production=active and role != "viewer", trial_started=u["trial_started"], trial_expires=u["trial_expires"],
                trial_used=bool(u["trial_used"]), effective=start, expires=end, activated=last_key["redeemed"] if last_key else None,
                license_expires=last_key["expires"] if last_key else None, through=valid[-1]["expires"] if valid else end,
                legacy=bool(u["legacy_access"]) or bool(current and current["duration"] == "LIFETIME"))


def denial(c: sqlite3.Connection, uid: int | None) -> str | None:
    if uid is None:  # Internal automation and pre-migration jobs have no browser principal.
        return None
    state = account(c, uid)
    if state["production"]:
        return None
    return state["status"] if not state["active"] else "LICENSE_REQUIRED"


def event(c: sqlite3.Connection, uid: int | None, kind: str, stamp: float, *, key: int | None = None,
          by: int | None = None, start: float | None = None, end: float | None = None, seen: bool = False) -> None:
    identity = f"{uid}:{key}:{kind}"
    c.execute("""INSERT INTO subscription_events(user_id,key_id,actor,event,happened,effective,expires,unique_event,seen)
                 VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(unique_event) DO NOTHING""",
              (uid, key, by, kind, stamp, start, end, identity, int(seen)))


def start_trial(c: sqlite3.Connection, uid: int) -> None:
    stamp = now()
    days = trial_days()
    if days and c.execute("""UPDATE studio_users SET trial_used=1,trial_started=?,trial_expires=?
                             WHERE id=? AND trial_used=0 AND trial_started IS NULL""",
                          (stamp, stamp + days * DAY, uid)).rowcount:
        event(c, uid, "TRIAL_ACTIVE", stamp, start=stamp, end=stamp + days * DAY, seen=True)


def notices(c: sqlite3.Connection, uid: int, state: dict) -> list[dict]:
    stamp = state["server_time"]
    periods = [(None, state["trial_started"], state["trial_expires"])] if state["trial_used"] else []
    periods.extend(tuple(row) for row in c.execute(
        "SELECT id,effective,expires FROM studio_licenses WHERE user_id=? AND revoked IS NULL AND expires IS NOT NULL", (uid,)))
    known = {r[0] for r in c.execute("SELECT unique_event FROM subscription_events WHERE user_id=?", (uid,))}
    for key, start, end in periods:
        if start > stamp:
            continue
        remaining = end - stamp
        kind = None
        if remaining <= 0:
            kind = "LICENSE_EXPIRED" if key else "TRIAL_EXPIRED"
        else:
            for seconds, label in ((3600, "ONE_HOUR"), (DAY, "ONE_DAY"), (3 * DAY, "THREE_DAYS")):
                if remaining <= seconds:
                    kind = label
                    break
        if kind and f"{uid}:{key}:{kind}" not in known:
            c.execute("""UPDATE subscription_events SET seen=1 WHERE user_id=? AND key_id IS ?
                         AND event IN ('THREE_DAYS','ONE_DAY','ONE_HOUR')""", (uid, key))
            event(c, uid, kind, stamp, key=key, start=start, end=end)
    return [dict(r) for r in c.execute("""SELECT id,event,happened,expires FROM subscription_events
                                        WHERE user_id=? AND seen=0 ORDER BY id DESC""", (uid,))]


def reschedule(c: sqlite3.Connection, uid: int, stamp: float) -> None:
    """Close a revoked period's gap without shortening any remaining purchased unit."""
    trial_end = c.execute("SELECT trial_expires FROM studio_users WHERE id=?", (uid,)).fetchone()[0]
    base = max(stamp, trial_end or 0)
    for k in c.execute("SELECT * FROM studio_licenses WHERE user_id=? AND revoked IS NULL ORDER BY effective,id", (uid,)).fetchall():
        if k["effective"] <= stamp:
            if k["expires"] is None:
                break
            base = max(base, k["expires"])
        else:
            end = end_of(base, k["duration"])
            c.execute("UPDATE studio_licenses SET effective=?,expires=? WHERE id=?", (base, end, k["id"]))
            if end is None:
                break
            base = end
