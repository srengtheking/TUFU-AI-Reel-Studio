"""The studio has one user: the owner of this computer. There is no login, so it only answers on this computer.

Projects, jobs and dubbing notes belong to the owner's row in studio_users. Accounts and keys of earlier versions stay in the database, unused."""

from __future__ import annotations

import os
import time
from contextvars import ContextVar

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from .config import Settings, get_settings
from .db import immediate, session

LOCAL = {"localhost", "127.0.0.1", "::1"}
actor: ContextVar[int | None] = ContextVar("studio_actor", default=None)


def owner_id(settings: Settings) -> int:
    """The existing owner, or a new row on a fresh installation."""
    find = "SELECT id FROM studio_users WHERE role='super_admin' ORDER BY enabled DESC, id LIMIT 1"
    with session(settings) as c:
        if row := c.execute(find).fetchone():
            return int(row[0])
        with immediate(c):
            if row := c.execute(find).fetchone():
                return int(row[0])
            # no password can match an empty hash; the names cannot be taken by an account of an earlier version
            return int(c.execute("INSERT INTO studio_users(username,email,full_name,lang,role,enabled,password_hash,created) VALUES(?,?,?,?,?,1,'',?)",
                                 ("@owner", "@owner", "Owner", "en", "super_admin", time.time())).lastrowid or 0)


def on_this_computer(request: Request) -> bool:
    """The address must be this computer (also stops DNS rebinding) and the port must not be open to a network."""
    return request.url.hostname in LOCAL and os.getenv("STUDIO_BIND", "127.0.0.1").strip("[]") in LOCAL


def install(app: FastAPI) -> None:
    @app.middleware("http")
    async def guard(request: Request, call_next):  # type: ignore[no-untyped-def]
        if not on_this_computer(request):
            return JSONResponse({"detail": "The studio has no login, so it only opens on the computer it runs on: http://localhost:8090"}, 403)
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            if (request.headers.get("origin") != f"{request.url.scheme}://{request.headers.get('host')}"
                    or request.headers.get("sec-fetch-site") == "cross-site"):
                return JSONResponse({"detail": "Requests from other websites are refused"}, 403)
        path = request.url.path
        if not path.startswith(("/api/", "/media/")):
            return await call_next(request)
        token = actor.set(await run_in_threadpool(owner_id, get_settings()))
        try:
            response = await call_next(request)
        finally:
            actor.reset(token)
        response.headers["Cache-Control"] = "private, no-store"
        return response
