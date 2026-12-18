"""Optional Google authorization code login, linked from an existing signed-in account."""
from __future__ import annotations

import base64
import hashlib
import os
import re
import secrets
import time
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, Request
from fastapi.responses import RedirectResponse, Response

from .auth import digest, issue, throttle
from .config import get_settings
from .db import immediate, session

google = APIRouter(prefix="/api/auth")
pending: dict[str, tuple[float, str, int | None]] = {}
COOKIE = "__Host-tufu-google"


def configured(request: Request) -> bool:
    client = os.getenv("STUDIO_GOOGLE_ID", "")
    callback = os.getenv("STUDIO_GOOGLE_CALLBACK", "")
    return bool(re.fullmatch(r"[\w.-]+\.apps\.googleusercontent\.com", client) and os.getenv("STUDIO_GOOGLE_SECRET")
                and request.url.scheme == "https" and callback == f"https://{request.headers.get('host')}/api/auth/google/callback")


@google.get("/google")
async def start(request: Request) -> Response:
    if not configured(request):
        return Response(status_code=404)
    throttle(request.client.host, 30)
    now = time.monotonic()
    for k in [k for k, v in pending.items() if v[0] < now]:
        pending.pop(k)
    if len(pending) >= 256:
        return Response(status_code=429)
    state = secrets.token_urlsafe()
    verifier = secrets.token_urlsafe(48)
    actor = request.state.user
    pending[digest(state)] = (now + 300, verifier, actor["id"] if actor else None)
    query = urlencode(dict(response_type="code", scope="openid email", state=state, prompt="select_account",
                           client_id=os.environ["STUDIO_GOOGLE_ID"], redirect_uri=os.environ["STUDIO_GOOGLE_CALLBACK"],
                           code_challenge=base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("="),
                           code_challenge_method="S256"))
    response = RedirectResponse("https://accounts.google.com/o/oauth2/v2/auth?" + query, 303)
    response.set_cookie(COOKIE, state, max_age=300, httponly=True, secure=True, samesite="lax")
    return response


@google.get("/google/callback")
async def callback(request: Request, code: str = "", state: str = "") -> Response:
    error = RedirectResponse("/#/login?error=google", 303)
    if not configured(request) or not code or not state or request.cookies.get(COOKIE) != state:
        return error
    flow = pending.pop(digest(state), None)
    if not flow or flow[0] < time.monotonic():
        return error
    try:
        async with httpx.AsyncClient(timeout=10, trust_env=False) as client:
            result = await client.post("https://oauth2.googleapis.com/token", data=dict(code=code, code_verifier=flow[1],
                                       grant_type="authorization_code", client_id=os.environ["STUDIO_GOOGLE_ID"],
                                       client_secret=os.environ["STUDIO_GOOGLE_SECRET"], redirect_uri=os.environ["STUDIO_GOOGLE_CALLBACK"]))
            token = result.raise_for_status().json()["access_token"]
            info = await client.get("https://openidconnect.googleapis.com/v1/userinfo", headers={"Authorization": "Bearer " + token})
            identity = info.raise_for_status().json()
            if identity.get("email_verified") is not True or not identity.get("sub"):
                return error
    except (httpx.HTTPError, KeyError, ValueError, TypeError):
        return error
    with session(get_settings()) as c, immediate(c):
        if flow[2]:
            actor = request.state.user
            if not actor or flow[2] != actor["id"] or actor["email"].lower() != identity.get("email", "").lower():
                return error
            c.execute("UPDATE OR IGNORE studio_users SET google_sub=? WHERE id=? AND enabled=1", (identity["sub"], actor["id"]))
        row = c.execute("SELECT id FROM studio_users WHERE google_sub=? AND enabled=1", (identity["sub"],)).fetchone()
        if not row or flow[2] and flow[2] != row[0]:
            return error
        response = RedirectResponse("/#/dashboard", 303)
        response.headers.append("set-cookie", issue(c, request, row[0], False).headers["set-cookie"])
        response.delete_cookie(COOKIE, secure=True, httponly=True)
        return response
