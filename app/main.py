"""FastAPI application entry point: ``uvicorn app.main:app``."""

from __future__ import annotations

import logging
import threading
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncIterator

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from . import access
from .api import media_router, router
from .api_publish import router as publish_router
from .api_assistant import router as assistant_router
from .api_reels import router as reels_router
from .api_research import router as research_router
from .api_language import router as language_router
from .api_master import router as master_router
from .api_hardware import router as hardware_router
from .api_movies import router as movies_router
from .api_realvideo import router as realvideo_router
from .api_director import router as director_router
from .api_telegram import router as telegram_router
from .api_video import router as video_router
from .api_voiceclean import router as voiceclean_router
from .api_sound import router as sound_router
from .config import VERSION, get_settings
from .logging_setup import configure as configure_logging, request_id_var
from .db import migrate

log = logging.getLogger("tufu")
FRONTEND = Path(__file__).resolve().parent.parent / "frontend" / "dist"


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    s = get_settings()
    migrate(s)
    from .agent import apply_restore_hold

    if apply_restore_hold(s):
        log.warning("restored from a backup: agent held until the owner resumes it")
    worker = None
    if s.worker_mode == "embedded":
        from .worker import Worker

        worker = Worker(s)
        t = threading.Thread(target=worker.run_forever, name="tufu-worker", daemon=True)
        t.start()
        app.state.worker = worker
    try:
        yield
    finally:
        if worker:
            worker.stop.set()


def create_app() -> FastAPI:
    configure_logging("api")
    app = FastAPI(title="TUFU AI Reel Studio", version=VERSION, lifespan=lifespan)

    @app.middleware("http")
    async def security_headers(request: Request, call_next):  # type: ignore[no-untyped-def]
        request.state.request_id = uuid.uuid4().hex
        rid_token = request_id_var.set(request.state.request_id)  # every log line of this request carries it
        started = time.monotonic()
        token = get_settings().access_token  # optional LAN password (app/access.py); empty = off
        if request.url.path == "/access":
            if not token:
                resp = RedirectResponse("/", status_code=303)
            elif request.method == "POST":
                resp = await access.login(request, token)
            else:
                resp = access.page()
        elif token and not access.allowed(request, token):
            resp = access.denied(request)
        else:
            resp = await call_next(request)
        resp.headers["X-Request-ID"] = request.state.request_id
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("Referrer-Policy", "no-referrer")
        resp.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        route = getattr(request.scope.get("route"), "path", "unmatched")
        log.debug(
            "request id=%s method=%s route=%s status=%s duration_ms=%.1f",
            request.state.request_id, request.method, route, resp.status_code,
            (time.monotonic() - started) * 1000,
        )
        request_id_var.reset(rid_token)
        return resp

    @app.exception_handler(Exception)
    async def unhandled(request: Request, exc: Exception) -> JSONResponse:
        request_id = getattr(request.state, "request_id", uuid.uuid4().hex)
        route = getattr(request.scope.get("route"), "path", "unmatched")
        from .errors import classify

        # traceback stays in the server log (needed to fix bugs); the client only gets the generic message + request id
        log.error("request id=%s route=%s error_category=%s exception=%s", request_id, route, classify(exc),
                  type(exc).__name__, exc_info=exc)
        return JSONResponse(
            {"detail": "Internal server error"}, status_code=500, headers={"X-Request-ID": request_id}
        )

    app.include_router(router)
    app.include_router(video_router)
    app.include_router(publish_router)
    app.include_router(reels_router)
    app.include_router(assistant_router)
    app.include_router(research_router)
    app.include_router(language_router)
    app.include_router(master_router)
    app.include_router(telegram_router)
    app.include_router(media_router)
    app.include_router(movies_router)
    app.include_router(realvideo_router)
    app.include_router(director_router)
    app.include_router(hardware_router)
    app.include_router(voiceclean_router)
    app.include_router(sound_router)
    if FRONTEND.exists():
        app.mount(
            "/assets",
            StaticFiles(directory=FRONTEND / "assets", check_dir=False),
            name="ui-assets",
        )

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str) -> FileResponse:
            if path.startswith(("api/", "media/")):
                return JSONResponse({"detail": "Not Found"}, status_code=404)  # type: ignore[return-value]
            f = (FRONTEND / path).resolve()
            if path and f.is_file() and f.is_relative_to(FRONTEND):
                return FileResponse(f)
            return FileResponse(
                FRONTEND / "index.html", headers={"Cache-Control": "no-cache"}
            )

    return app


app = create_app()
