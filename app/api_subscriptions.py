"""Subscription APIs. All writes use the same SQLite transaction as the entitlement decision."""
from __future__ import annotations

import re
import secrets
import sqlite3

from fastapi import APIRouter, HTTPException, Request

from . import entitlements as access
from .auth import digest, field, require_owner, throttle
from .config import get_settings
from .db import immediate, session

router = APIRouter()


def reject(code: str, status: int = 403) -> None:
    raise HTTPException(status, code)


def public_key(row: sqlite3.Row, stamp: float, admin: bool = False) -> dict:
    fields = ["id", "suffix", "role", "duration", "units", "redeemed", "effective", "expires", "revoked", "issued"]
    if admin:
        fields += ["issuer", "user_id", "username", "note", "revoked_by"]
    return {**{name: row[name] for name in fields}, "status": access.key_status(row, stamp)}


def history(c: sqlite3.Connection, uid: int, stamp: float) -> list[dict]:
    return [public_key(row, stamp) for row in c.execute("SELECT * FROM studio_licenses WHERE user_id=? ORDER BY redeemed DESC,id DESC", (uid,))]


def summary(c: sqlite3.Connection, uid: int) -> dict:
    state = access.account(c, uid)
    state["activation_enabled"] = access.enabled("LICENSE_ACTIVATION_ENABLED")
    state["notices"] = access.notices(c, uid, state)
    state["requested"] = bool(c.execute("SELECT 1 FROM subscription_requests WHERE user_id=?", (uid,)).fetchone())
    return state


@router.get("/api/auth/subscription")
def subscription(request: Request) -> dict:
    uid = request.state.user["id"]
    with session(get_settings()) as c:
        state = summary(c, uid)
        return dict(state, history=history(c, uid, state["server_time"]))


@router.get("/api/auth/license/history")
def records(request: Request) -> list[dict]:
    with session(get_settings()) as c:
        return history(c, request.state.user["id"], access.now())


@router.post("/api/auth/subscription/read")
def read(request: Request, data: dict) -> dict:
    last = data.get("through")
    if type(last) is not int or not 0 < last < 2**63:
        reject("invalid", 400)
    with session(get_settings()) as c:
        c.execute("UPDATE subscription_events SET seen=1 WHERE user_id=? AND id<=?", (request.state.user["id"], last))
    return {"ok": True}


@router.post("/api/auth/subscription/contact")
def contact(request: Request) -> dict:
    uid = request.state.user["id"]
    throttle(f"contact:{uid}", 6)
    with session(get_settings()) as c:
        c.execute("INSERT OR IGNORE INTO subscription_requests VALUES(?,?)", (uid, access.now()))
    return {"ok": True}


@router.post("/api/admin/subscriptions/resolve")
def resolve(request: Request, data: dict) -> dict:
    with session(get_settings()) as c, immediate(c):
        require_owner(c, request)
        c.execute("DELETE FROM subscription_requests WHERE user_id=?", (data.get("id"),))
    return {"ok": True}


@router.post("/api/admin/licenses/generate", status_code=201)
@router.post("/api/auth/licenses", status_code=201)
def generate(request: Request, data: dict) -> dict:
    duration = field(data, "duration") or "MONTHLY"
    role = field(data, "role") or "creator"
    count = data.get("count", 1)
    note = field(data, "note", 160).strip()
    if duration not in access.PLANS or role not in ("viewer", "creator") or type(count) is not int or not 1 <= count <= 50:
        reject("invalid", 400)
    if re.search(r"TUFU-[0-9a-f]{40}", note, re.I):
        reject("invalid", 400)
    with session(get_settings()) as c, immediate(c):
        uid = require_owner(c, request)
        stamp = access.now()
        keys = []
        for _ in range(count):
            value = "TUFU-" + secrets.token_hex(20).upper()
            kid = c.execute("""INSERT INTO studio_licenses(digest,suffix,role,issuer,issued,duration,note)
                               VALUES(?,?,?,?,?,?,?)""", (digest(value), value[-6:], role, uid, stamp, duration, note)).lastrowid
            access.event(c, None, "GENERATED", stamp, by=uid, key=kid, seen=True)
            keys.append(value)
    return {"keys": keys, **({"key": keys[0]} if count == 1 else {})}


@router.get("/api/admin/licenses")
def licenses(request: Request) -> dict:
    with session(get_settings()) as c:
        require_owner(c, request)
        stamp = access.now()
        rows = [public_key(row, stamp, True) for row in c.execute(
            "SELECT k.*,u.username FROM studio_licenses k LEFT JOIN studio_users u ON u.id=k.user_id ORDER BY k.id DESC")]
        counts = {s: sum(row["status"] == s for row in rows) for s in ("ACTIVE", "PENDING", "EXPIRED", "REVOKED", "UNUSED")}
        counts["total"] = len(rows)
        for s, op in (("TRIAL_ACTIVE", ">"), ("TRIAL_EXPIRED", "<=")):
            counts[s] = c.execute(f"SELECT count(*) FROM studio_users WHERE trial_used=1 AND trial_expires{op}?", (stamp,)).fetchone()[0]
        return {"items": rows, "counts": counts, "server_time": stamp}


@router.get("/api/auth/licenses")
def previous_list(request: Request) -> list:
    return licenses(request)["items"]


@router.get("/api/admin/subscriptions")
def subscriptions(request: Request) -> list:
    with session(get_settings()) as c:
        require_owner(c, request)
        stamp = access.now()
        return [dict(access.account(c, r["id"], stamp), **dict(r)) for r in c.execute(
            "SELECT id,username,requested FROM studio_users LEFT JOIN subscription_requests ON user_id=id ORDER BY requested DESC,username")]


@router.post("/api/admin/licenses/revoke")
def revoke(request: Request, data: dict) -> dict:
    kid = data.get("id")
    if type(kid) is not int or not 0 < kid < 2**63:
        reject("LICENSE_INVALID", 400)
    return revoke_by_id(kid, request)


@router.post("/api/auth/licenses/{license_id}/revoke")
def revoke_by_id(license_id: int, request: Request) -> dict:
    with session(get_settings()) as c, immediate(c):
        owner = require_owner(c, request)
        key = c.execute("SELECT * FROM studio_licenses WHERE id=?", (license_id,)).fetchone()
        if not key or key["revoked"] is not None:
            reject("LICENSE_INVALID", 404)
        stamp = access.now()
        uid = key["user_id"]
        c.execute("UPDATE studio_licenses SET revoked=?,revoked_by=? WHERE id=?", (stamp, owner, license_id))
        if uid is not None:
            access.reschedule(c, uid, stamp)
            c.execute("UPDATE subscription_events SET seen=1 WHERE key_id=?", (license_id,))
        access.event(c, uid, "REVOKED_EVENT", stamp, by=owner, key=license_id, start=key["effective"], end=key["expires"])
    return {"ok": True}


def activation(request: Request, data: dict, preview: bool) -> dict:
    uid = request.state.user["id"]
    if not access.enabled("LICENSE_ACTIVATION_ENABLED"):
        reject("ACTIVATION_DISABLED")
    throttle(f"license:{uid}", 60)
    value = field(data, "key").strip().upper()
    with session(get_settings()) as c, immediate(c):
        stamp = access.now()
        state = access.account(c, uid, stamp)
        if state["status"] == "ACCOUNT_DISABLED":
            reject("ACCOUNT_DISABLED")
        key = c.execute("SELECT * FROM studio_licenses WHERE digest=?", (digest(value),)).fetchone()
        if not key:
            reject("LICENSE_INVALID", 400)
        status = access.key_status(key, stamp)
        if status != "UNUSED":
            reject({"REVOKED": "LICENSE_REVOKED", "EXPIRED": "LICENSE_EXPIRED"}.get(status, "LICENSE_ALREADY_USED"), 409)
        if state["active"] and state["through"] is None:
            reject("unlimited", 409)
        base = max(stamp, state["through"] or stamp) if state["active"] else stamp
        try:
            end = access.end_of(base, key["duration"])
        except (ValueError, OverflowError):
            reject("invalid", 400)
        event = "RENEWED" if state["activated"] is not None else "ACTIVATED"
        info = dict(effective=base, expires=end, role=key["role"], duration=key["duration"], event=event, server_time=stamp)
        if preview:
            return info
        if "expected" in data and data["expected"] != (base if base > stamp else None):
            reject("updated", 409)
        changed = c.execute("""UPDATE studio_licenses SET user_id=?,redeemed=?,effective=?,expires=?
                               WHERE id=? AND user_id IS NULL AND revoked IS NULL""", (uid, stamp, base, end, key["id"]))
        if changed.rowcount != 1:
            reject("LICENSE_ALREADY_USED", 409)
        c.execute("DELETE FROM subscription_requests WHERE user_id=?", (uid,))
        access.event(c, uid, event, stamp, key=key["id"], by=uid, start=base, end=end)
        return info


@router.post("/api/auth/license/preview")
def preview(request: Request, data: dict) -> dict:
    return activation(request, data, True)


@router.post("/api/auth/license/activate")
def activate(request: Request, data: dict) -> dict:
    return activation(request, data, False)
