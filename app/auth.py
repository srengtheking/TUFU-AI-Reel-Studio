"""Local authentication for the single shared Studio workspace."""
from __future__ import annotations

import base64
import hashlib
import os
import re
import secrets
import sqlite3
import threading
import time
from collections import deque
from pathlib import Path

from cryptography.exceptions import InvalidKey
from cryptography.hazmat.primitives.kdf.argon2 import Argon2id
from fastapi import APIRouter, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from . import entitlements as access
from .config import get_settings
from .db import immediate, session

TLS = Path("/run/tufu-tls")
ROLES = ("super_admin", "admin", "creator", "viewer")
PUBLIC = "id,username,email,full_name,role,lang,enabled"
router = APIRouter(prefix="/api/auth")
slots = threading.BoundedSemaphore(2)
attempts: dict[str, deque[float]] = {}
lock = threading.Lock()


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def fail(code: int, key: str) -> None:
    raise HTTPException(code, key)


def throttle(key: str, limit: int) -> None:
    now = time.monotonic()
    with lock:
        if len(attempts) > 4096:
            for k in [k for k, v in attempts.items() if v[-1] < now - 300]:
                del attempts[k]
            if len(attempts) > 4096 and key not in attempts:
                fail(429, "limited")
        bucket = attempts.setdefault(key, deque())
        while bucket and bucket[0] < now - 300:
            bucket.popleft()
        if len(bucket) >= limit:
            fail(429, "limited")
        bucket.append(now)


def field(data: dict, key: str, limit: int = 256) -> str:
    v = data.get(key, "")
    if not isinstance(v, str) or len(v) > limit or any(0xD800 <= ord(c) <= 0xDFFF for c in v):
        fail(400, "invalid")
    return v


def encode(data: dict) -> str:
    password = field(data, "password")
    if len(password.strip()) < 12 or password != field(data, "confirm"):
        fail(400, "policy")
    with slots:
        return Argon2id(salt=os.urandom(16), length=32, iterations=3, lanes=1, memory_cost=32768).derive_phc_encoded(password.encode())


def matches(value: str, encoded: str) -> bool:
    try:
        with slots:
            Argon2id.verify_phc_encoded(value.encode(), encoded)
        return True
    except InvalidKey:
        return False


def lookup(c: sqlite3.Connection, name: str) -> sqlite3.Row | None:
    return c.execute("SELECT * FROM studio_users WHERE username=? OR email=?", (name, name)).fetchone()


def add(c: sqlite3.Connection, data: dict, role: str, password: str, enabled: bool = True) -> int:
    username = field(data, "username").strip()
    email = field(data, "email", 254).strip().lower()
    full = field(data, "full_name", 100).strip()
    if not full or not re.fullmatch(r"[a-zA-Z0-9_.-]{3,48}", username) or not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email) or not email.isascii():
        fail(400, "invalid")
    try:
        return c.execute("INSERT INTO studio_users(username,email,full_name,lang,role,enabled,password_hash,created) VALUES(?,?,?,?,?,?,?,?)",
                         (username, email, full, "km" if data.get("lang") == "km" else "en", role, enabled, password, time.time())).lastrowid
    except sqlite3.IntegrityError:
        fail(409, "duplicate")


def cookie_name(request: Request) -> str:
    return "__Host-tufu" if request.url.scheme == "https" else "tufu-local"


def current(request: Request) -> sqlite3.Row | None:
    cookie = request.cookies.get(cookie_name(request))
    if not cookie:
        return None
    with session(get_settings()) as c:
        return c.execute(f"SELECT {PUBLIC} FROM studio_sessions JOIN studio_users ON user_id=id WHERE digest=? AND expires>? AND enabled=1",
                         (digest(cookie), time.time())).fetchone()


def issue(c: sqlite3.Connection, request: Request, uid: int, remember: bool) -> JSONResponse:
    now = time.time()
    token = secrets.token_urlsafe(32)
    lifetime = (30 * 86400) if remember else (12 * 3600)
    c.execute("DELETE FROM studio_sessions WHERE expires<=? OR digest=?", (now, digest(request.cookies.get(cookie_name(request), ""))))
    c.execute("DELETE FROM studio_logins WHERE happened<?", (now - 90 * 86400,))
    c.execute("INSERT INTO studio_sessions VALUES(?,?,?)", (digest(token), uid, now + lifetime))
    c.execute("INSERT INTO studio_logins VALUES(?,?,1,?)", (uid, now, request.client.host))
    user = c.execute(f"SELECT {PUBLIC} FROM studio_users WHERE id=?", (uid,)).fetchone()
    response = JSONResponse({"user": dict(user)})
    response.set_cookie(cookie_name(request), token, max_age=lifetime if remember else None, secure=request.url.scheme == "https",
                        httponly=True, samesite="lax")
    return response


def revoke(c: sqlite3.Connection, uid: int) -> None:
    c.execute("DELETE FROM studio_sessions WHERE user_id=?", (uid,))
    c.execute("UPDATE studio_users SET reset_hash=NULL,reset_until=NULL WHERE id=?", (uid,))


def setup_needed(c: sqlite3.Connection) -> bool:
    return not c.execute("SELECT 1 FROM studio_users WHERE role='super_admin'").fetchone()


def registration() -> bool:
    # Preserve closed registration on upgrades until the operator explicitly opts in.
    return os.getenv("STUDIO_PUBLIC_REGISTRATION", os.getenv("STUDIO_LICENSE_REGISTRATION", "1")) == "1"


@router.get("/setup-status")
@router.get("/me")
def status(request: Request) -> dict:
    from .auth_google import configured
    from .api_subscriptions import summary
    with session(get_settings()) as c:
        setup = setup_needed(c)
        sub = summary(c, request.state.user["id"]) if request.state.user else None
    return {"setup": setup, "legacy": setup and (TLS / "studio.auth").is_file(), "registration": not setup and registration(),
            "subscription": sub, "trial_days": access.trial_days(), "google": not setup and configured(request), "user": request.state.user}


@router.post("/setup")
def setup(request: Request, data: dict) -> JSONResponse:
    throttle(request.client.host, 30)
    proof = field(data, "proof")
    legacy = TLS / "studio.auth"
    valid = False
    if legacy.is_file():
        header = "Basic " + base64.b64encode(("studio:" + proof).encode()).decode()
        valid = secrets.compare_digest(digest(header), legacy.read_text("ascii").strip().lower())
    with session(get_settings()) as c:
        if not setup_needed(c):
            fail(409, "closed")
        if not valid and not c.execute("SELECT 1 FROM studio_setup WHERE digest=? AND expires>?", (digest(proof), time.time())).fetchone():
            fail(403, "proof")
        password = encode(data)
        with immediate(c):
            if not setup_needed(c):
                fail(409, "closed")
            uid = add(c, data, "super_admin", password)
            c.execute("DELETE FROM studio_setup")
            return issue(c, request, uid, False)


@router.post("/login")
def login(request: Request, data: dict) -> JSONResponse:
    name = field(data, "username").strip()
    throttle(request.client.host, 40)
    throttle(request.client.host + "/" + name.casefold(), 8)
    with session(get_settings()) as c:
        user = lookup(c, name)
        if user:
            valid = matches(field(data, "password"), user["password_hash"])
        else:
            with slots:
                Argon2id(salt=os.urandom(16), length=32, iterations=3, lanes=1, memory_cost=32768).derive(b"dummy")
            valid = False
        if not valid:
            c.execute("INSERT INTO studio_logins VALUES(?,?,0,?)", (user["id"] if user else None, time.time(), request.client.host))
            fail(401, "credentials")
        with immediate(c):
            fresh = lookup(c, name)
            if not fresh["enabled"] or fresh["password_hash"] != user["password_hash"]:
                fail(403, "ACCOUNT_DISABLED")
            return issue(c, request, user["id"], data.get("remember") is True)


@router.post("/logout")
def logout(request: Request) -> JSONResponse:
    with session(get_settings()) as c:
        c.execute("DELETE FROM studio_sessions WHERE digest=?", (digest(request.cookies.get(cookie_name(request), "")),))
    response = JSONResponse({"ok": True})
    response.delete_cookie(cookie_name(request), secure=request.url.scheme == "https", httponly=True, samesite="lax")
    return response


@router.post("/change-password")
def change(request: Request, data: dict) -> dict:
    throttle(request.client.host, 40)
    uid = request.state.user["id"]
    with session(get_settings()) as c:
        old = c.execute("SELECT password_hash FROM studio_users WHERE id=?", (uid,)).fetchone()[0]
        if not matches(field(data, "current"), old):
            fail(403, "credentials")
        new = encode(data)
        with immediate(c):
            if not c.execute("UPDATE studio_users SET password_hash=? WHERE id=? AND password_hash=?", (new, uid, old)).rowcount:
                fail(409, "expired")
            revoke(c, uid)
    return {"ok": True}


@router.post("/forgot-password")
def forgot(request: Request) -> dict:
    throttle(request.client.host, 40)
    return {"assistance": "admin"}


@router.post("/reset-password")
def reset(request: Request, data: dict) -> dict:
    throttle(request.client.host, 30)
    proof = digest(field(data, "proof").strip())
    with session(get_settings()) as c, immediate(c):
        user = c.execute("SELECT id FROM studio_users WHERE reset_hash=? AND reset_until>? AND enabled=1", (proof, time.time())).fetchone()
        if not user:
            fail(403, "proof")
        c.execute("UPDATE studio_users SET password_hash=?,google_sub=NULL WHERE id=?", (encode(data), user["id"]))
        revoke(c, user["id"])
    return {"ok": True}


def can_manage(actor: str, role: str) -> bool:
    return role in ROLES and (actor == "super_admin" or actor == "admin" and role in ("creator", "viewer"))


@router.get("/users")
def users(request: Request) -> list:
    actor = request.state.user["role"]
    if not can_manage(actor, "viewer"):
        fail(403, "denied")
    with session(get_settings()) as c:
        rows = c.execute(f"SELECT {PUBLIC} FROM studio_users ORDER BY username")
        return [dict(u) for u in rows if can_manage(actor, u["role"])]


def require_owner(c: sqlite3.Connection, request: Request) -> int:
    uid = request.state.user["id"]
    if not c.execute("SELECT 1 FROM studio_users WHERE id=? AND role='super_admin' AND enabled=1", (uid,)).fetchone():
        fail(403, "denied")
    return uid


@router.post("/register")
def register(request: Request, data: dict) -> dict:
    if request.state.user or not registration():
        fail(403, "closed")
    throttle("register/" + request.client.host, 10)
    with session(get_settings()) as c:
        if setup_needed(c):
            fail(403, "closed")
        password = encode(data)
        with immediate(c):
            uid = add(c, data, "creator", password)
            access.start_trial(c, uid)
    return {"ok": True}


@router.post("/users/{uid}")
def manage(uid: int, request: Request, data: dict) -> dict:
    actor = request.state.user
    with session(get_settings()) as c, immediate(c):
        fresh = c.execute("SELECT role FROM studio_users WHERE id=? AND enabled=1", (actor["id"],)).fetchone()
        if not fresh or fresh["role"] != actor["role"]:
            fail(403, "denied")
        user = c.execute("SELECT role,enabled FROM studio_users WHERE id=?", (uid,)).fetchone()
        if not user or uid == actor["id"] or not can_manage(actor["role"], user["role"]):
            fail(403, "denied")
        role = field(data, "role") or user["role"]
        enabled = data.get("enabled", bool(user["enabled"]))
        if not can_manage(actor["role"], role) or not isinstance(enabled, bool):
            fail(403, "denied")
        if role != user["role"] and role not in ("creator", "viewer"):
            fail(403, "denied")
        if enabled != bool(user["enabled"]) and actor["role"] != "super_admin":
            fail(403, "denied")
        revoke(c, uid)
        c.execute("UPDATE studio_users SET role=?,enabled=? WHERE id=?", (role, enabled, uid))
        if data.get("reset") is True:
            code = secrets.token_urlsafe(24)
            c.execute("UPDATE studio_users SET reset_hash=?,reset_until=? WHERE id=?", (digest(code), time.time() + 900, uid))
            return {"code": code}
    return {"ok": True}


@router.get("/history")
def history(request: Request) -> list:
    with session(get_settings()) as c:
        return [dict(row) for row in c.execute("SELECT happened,success,client FROM studio_logins WHERE user_id=? ORDER BY happened DESC LIMIT 25",
                                              (request.state.user["id"],))]


OPEN = {"setup-status", "me", "setup", "login", "logout", "forgot-password", "reset-password", "register", "google", "google/callback"}
READ = re.compile(r"/(?:media/[^/]+/[^/]+|api/(?:overview|system/metrics|jobs(?:/[^/]+)?|movie-projects(?:/[^/]+(?:/(?:movie-files|rough-cuts|scene-clips|frames)/[^/]+)?)?|assistant/videos))")
TOOLS = re.compile(
    r"/api/(?:jobs|assets|movies|reels(?:/batch)?|video/generate|storyboard|tts/preview|render/(?:long|story)|transcript/realign|voices/presets|"
    r"analyze|captions/parse|import(?:/probe|/detect)?|generate|"
    r"assistant/(?:anime(?:/auto|/dialogue|/voices|/tracks|/original|/preview)?|translate-text|translate(?:/draft|/render)?|titles|descriptions|hashtags)|"
    r"assistant/(?:chat|covers|covers/text|hook|organic|revision)|music/[^/]+|"
    r"movie-projects/[^/]+/storyboards/[0-9]+/sound(?:/[0-9]+/regenerate)?|"
    r"voice-cleaner/(?:clean|auto-clone)|publish/(?:jobs|metadata)|movie-projects|movie-projects/[^/]+/screenplay)"
)


def permitted(role: str, method: str, path: str) -> bool:
    if role == "super_admin":
        return True
    if role in ("admin", "creator") and method in ("GET", "POST", "PUT") and re.fullmatch(
        r"/api/assistant/dubbing-projects(?:/[a-f0-9]{32}(?:/jobs/[a-f0-9]{32}/(?:pause|resume|retry)|/scenes|/delivery|/reports|/director|/voices)?)?", path
    ):
        return True
    if method in ("GET", "HEAD"):
        if READ.fullmatch(path):
            return True
        if role == "viewer":
            return False
        return bool(re.fullmatch(
            r"/api/(?:assets(?:/[^/]+(?:/thumbnail|/content)?)?|voices/(?:presets|status|piper)|video/(?:providers|generations)|"
            r"capabilities|languages|import/status|imports|download\.zip|jobs/[^/]+/download\.zip|"
            r"lexicon(?:/page)?|anime/(?:channels|search)|music|sound/models|assistant/(?:preview|meta|status|chat|posting-times|covers/[^/]+/[^/]+)|"
            r"publish/(?:accounts|platforms)|voice-cleaner/status|"
            r"movie-projects/[^/]+/.*)", path)) or role == "admin" and path == "/api/publish/jobs"
    if method == "PUT" and role in ("admin", "creator"):
        return bool(re.fullmatch(r"/api/movie-projects/[^/]+/storyboards/[0-9]+/sound/[0-9]+", path))
    if method == "POST" and role in ("admin", "creator"):
        return bool(TOOLS.fullmatch(path)) or role == "admin" and bool(re.fullmatch(
            r"/api/(?:jobs/[^/]+/(?:cancel|duplicate)|movie-projects/[^/]+/archive|assistant/review)", path))
    return False


def check_access(uid: int) -> dict:
    with session(get_settings()) as c:
        return access.account(c, uid)


def install(app: FastAPI) -> None:
    from .auth_google import google
    app.include_router(router)
    from . import api_subscriptions
    app.include_router(google)
    app.include_router(api_subscriptions.router)

    @app.middleware("http")
    async def guard(request: Request, call_next):  # type: ignore[no-untyped-def]
        path = request.url.path
        if request.method in ("GET", "HEAD") and (path in ("/", "/index.html", "/logo_tufu_ai_reel_studio.jpeg", "/logo_tufu_ai_reel_studio.png")
                                                 or path.startswith("/assets/")):
            return await call_next(request)
        if request.url.scheme != "https" and request.url.hostname not in {"localhost", "127.0.0.1", "::1", "testserver"}:
            if path == "/api/health" and request.method == "GET":
                return JSONResponse({"status": "ok"})
            return JSONResponse({"detail": "https"}, 403)
        api = path.startswith("/api/auth/")
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            origin = request.headers.get("origin")
            if origin != f"{request.url.scheme}://{request.headers.get('host')}" or request.headers.get("sec-fetch-site") == "cross-site":
                return JSONResponse({"detail": "origin"}, 403)
            if (api or path.startswith("/api/admin/")) and (request.headers.get("x-tufu-session") != "1" or not request.headers.get("content-type", "").startswith("application/json")):
                return JSONResponse({"detail": "origin"}, 403)
        user = await run_in_threadpool(current, request)
        request.state.user = dict(user) if user else None
        if not user:
            if path == "/api/health" and request.method == "GET":
                return JSONResponse({"status": "ok"})
            if not api or path.removeprefix("/api/auth/") not in OPEN:
                return JSONResponse({"detail": "expired"}, 401)
        elif not api:
            state = await run_in_threadpool(check_access, user["id"])
            if not state["active"] and not (request.method in ("GET", "HEAD") and READ.fullmatch(path)):
                return JSONResponse({"detail": state["status"], "code": state["status"]}, 403)
            if not permitted(state["access_role"], request.method, path):
                return JSONResponse({"detail": "denied", "code": "LICENSE_REQUIRED" if state["access_role"] == "viewer" else "denied"}, 403)
        token = access.actor.set(user["id"] if user else None)
        try:
            response = await call_next(request)
        finally:
            access.actor.reset(token)
        response.headers["Cache-Control"] = "private, no-store"
        return response


def recovery(username: str = "") -> None:
    """Console-only owner bootstrap or recovery. Never log the one-time code."""
    from .db import migrate
    settings = get_settings()
    migrate(settings)
    code = secrets.token_urlsafe(24)
    with session(settings) as c, immediate(c):
        if setup_needed(c):
            c.execute("DELETE FROM studio_setup")
            c.execute("INSERT INTO studio_setup VALUES (?,?)", (digest(code), time.time() + 900))
        else:
            user = lookup(c, username)
            if not user or not user["enabled"]:
                raise SystemExit("Supply an enabled username for recovery.")
            revoke(c, user["id"])
            c.execute("UPDATE studio_users SET reset_hash=?,reset_until=? WHERE id=?", (digest(code), time.time() + 900, user["id"]))
    print("One-time code, expires in 15 minutes:", code)


if __name__ == "__main__":
    import sys
    recovery(sys.argv[1] if len(sys.argv) > 1 else "")
