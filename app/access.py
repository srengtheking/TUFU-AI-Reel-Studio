"""Optional shared-password gate for LAN access (STUDIO_ACCESS_TOKEN).

The studio is a single-user local app with no accounts. By default it listens on localhost only and this
gate is off. When the owner opens it to the private network (``setup.ps1 -Lan``), a shared access password
is required: every request needs either the ``tufu_access`` cookie (set by the /access page) or an
``Authorization: Bearer <token>`` header. ``/api/health`` stays open for Docker health checks.

The cookie holds an HMAC of the token, never the token itself; comparisons are constant-time.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import html

from fastapi import Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

COOKIE = "tufu_access"
OPEN_PATHS = ("/api/health", "/access")
MAX_AGE = 30 * 86400


def cookie_value(token: str) -> str:
    return hmac.new(token.encode(), b"tufu-access-cookie-v1", hashlib.sha256).hexdigest()


def allowed(request: Request, token: str) -> bool:
    if request.url.path in OPEN_PATHS:
        return True
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer ") and hmac.compare_digest(auth[7:].strip().encode(), token.encode()):
        return True
    got = request.cookies.get(COOKIE, "")
    return bool(got) and hmac.compare_digest(got.encode(), cookie_value(token).encode())


def denied(request: Request) -> Response:
    if request.url.path.startswith("/api/") or request.method != "GET":
        return JSONResponse({"detail": "Access password required (open /access in the browser)."}, status_code=401)
    return RedirectResponse("/access", status_code=303)


_PAGE = """<!doctype html><html lang="km"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>TUFU AI Studio</title><style>body{{font-family:system-ui,'Noto Sans Khmer',sans-serif;display:grid;place-items:center;min-height:100vh;margin:0;background:#0f1115;color:#e8e8ea}}
form{{background:#1a1d24;padding:28px;border-radius:12px;width:min(92vw,360px)}}input,button{{width:100%;box-sizing:border-box;padding:10px;margin-top:10px;border-radius:8px;border:1px solid #333;font-size:16px}}
button{{background:#e0b64a;border:0;font-weight:600;cursor:pointer}}.err{{color:#ff8080}}</style></head><body>
<form method="post" action="/access"><h2>TUFU AI Studio</h2><label for="t">Access password / ពាក្យសម្ងាត់ចូលប្រើ</label>
<input id="t" name="token" type="password" autocomplete="current-password" autofocus required>{error}<button type="submit">Open / បើក</button></form></body></html>"""


def page(error: str = "") -> HTMLResponse:
    msg = f'<p class="err" role="alert">{html.escape(error)}</p>' if error else ""
    return HTMLResponse(_PAGE.format(error=msg), status_code=401 if error else 200)


async def login(request: Request, token: str) -> Response:
    form = await request.form()
    given = str(form.get("token", ""))
    if not hmac.compare_digest(given.encode(), token.encode()):
        await asyncio.sleep(1.0)  # slow down guessing
        return page("Wrong password / ពាក្យសម្ងាត់មិនត្រឹមត្រូវ")
    resp = RedirectResponse("/", status_code=303)
    resp.set_cookie(COOKIE, cookie_value(token), max_age=MAX_AGE, httponly=True, samesite="lax",
                    secure=request.url.scheme == "https")
    return resp
