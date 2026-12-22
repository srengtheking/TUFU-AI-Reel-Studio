"""FastAPI application entry point: ``uvicorn app.main:app``."""

from __future__ import annotations

import logging
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncIterator

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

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
from .api_lipsync import router as lipsync_router
from .api_director import router as director_router
from .api_telegram import router as telegram_router
from .api_video import router as video_router
from .api_voiceclean import router as voiceclean_router
from .api_sound import router as sound_router
from .api_studio import router as studio_router
from .config import VERSION, get_settings
from .db import migrate

log = logging.getLogger("tufu")
FRONTEND = Path(__file__).resolve().parent.parent / "frontend" / "dist"


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    s = get_settings()
    migrate(s)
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
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    app = FastAPI(title="TUFU AI Reel Studio", version=VERSION, lifespan=lifespan)

    @app.middleware("http")
    async def same_site_only(request: Request, call_next):  # type: ignore[no-untyped-def]
        """Prevent cross-site changes even when the browser caches credentials."""
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            origin = request.headers.get("origin")
            other = origin is not None and origin.partition("://")[2].lower() != request.headers.get("host", "").lower()
            if other or request.headers.get("sec-fetch-site") == "cross-site":
                return JSONResponse({"detail": "Requests from other websites are refused"}, status_code=403)
        return await call_next(request)

    from .owner import install
    install(app)

    @app.middleware("http")
    async def security_headers(request: Request, call_next):  # type: ignore[no-untyped-def]
        resp = await call_next(request)
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("Referrer-Policy", "no-referrer")
        resp.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        return resp

    @app.exception_handler(Exception)
    async def unhandled(request: Request, exc: Exception) -> JSONResponse:
        log.exception("unhandled error on %s", request.url.path)
        return JSONResponse({"detail": "Internal server error"}, status_code=500)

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
    app.include_router(lipsync_router)
    app.include_router(director_router)
    app.include_router(hardware_router)
    app.include_router(voiceclean_router)
    app.include_router(sound_router)
    app.include_router(studio_router)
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
