"""Endpoints behind the redesigned studio shell: live metrics, dashboard totals, search, waveforms, models and posters.

Every number is measured or counted; what cannot be measured here is ``null`` and the UI says so.
"""

from __future__ import annotations

import array
import json
import subprocess
import time

from fastapi import APIRouter, HTTPException, Path, Query
from pydantic import BaseModel, Field

from . import hardware, hosthelper, modelhub, poster
from .approvals import DECIDABLE
from .config import VERSION, Settings, get_settings
from .db import session
from .providers import ProviderError
from .repository import ACTIVE, AssetRepo

router = APIRouter()


def _bad(e: Exception, status: int = 400) -> HTTPException:
    return HTTPException(status, str(e))


# ------------------------------------------------------------------ live metrics
@router.get("/api/system/metrics")
def metrics() -> dict:
    """CPU, RAM, GPU and disk now. Made for polling: no model, network or database work."""
    s = get_settings()
    cpu, mem, disk, gpu = hardware.cpu(), hardware.memory(), hardware.disk(s), hardware.nvidia(ttl=2)
    card: dict | None = None
    if gpu["gpus"]:
        g = gpu["gpus"][0]
        card = {"name": g["name"], "load_pct": g["utilization_pct"], "vram_used_gb": g["vram_used_gb"], "vram_total_gb": g["vram_total_gb"],
                "temperature_c": g["temperature_c"], "live": True}
    elif not (card := hosthelper.gpu(s)):  # inside Docker: the Windows helper reads the card live
        host = hardware.host_snapshot(s)
        if host.get("available") and host.get("nvidia"):  # no helper running: the card's facts, not its live load
            g = host["nvidia"][0]
            card = {"name": g.get("name"), "load_pct": None, "vram_used_gb": None, "vram_total_gb": round((g.get("vram_total_mb") or 0) / 1024, 2),
                    "temperature_c": None, "live": False}
    return {"at": time.time(), "cpu": {"name": cpu["model"], "cores": cpu.get("cores"), "threads": cpu["threads"], "load_pct": hardware.cpu_usage()},
            "memory": {"total_gb": mem["total_gb"], "available_gb": mem["available_gb"], "used_pct": mem["used_pct"]},
            "gpu": card, "gpu_reason": "" if card else gpu["reason"],
            "disk": {"total_gb": disk["total_gb"], "free_gb": disk["free_gb"], "used_pct": round(100 * (1 - disk["free_gb"] / disk["total_gb"]), 1),
                     "low": disk["low"], "min_free_gb": disk["min_free_gb"]},
            "scope": "container" if hardware.docker_gpu()["in_docker"] else "computer"}


# ------------------------------------------------------------------ dashboard totals
VIDEO_KINDS = ("text", "image", "long", "story", "auto", "reels", "movie", "movie_assemble", "real_video", "translate", "revision", "aivideo", "movie_promo")


def _social(s: Settings) -> dict:
    """Totals of the latest official metrics per post. ``None`` = no platform has returned that number yet."""
    with session(s) as c:
        rows = c.execute("SELECT a.metrics FROM analytics a WHERE a.fetched_at = (SELECT MAX(fetched_at) FROM analytics b "
                         "WHERE b.publish_job_id = a.publish_job_id)").fetchall()
    out: dict[str, int | None] = {"views": None, "likes": None, "comments": None}
    names = {"views": ("viewCount", "view_count", "views", "video_views"), "likes": ("likeCount", "like_count", "likes"),
             "comments": ("commentCount", "comment_count", "comments")}
    for r in rows:
        m = json.loads(r["metrics"] or "{}")
        for key, options in names.items():
            v = next((m[o] for o in options if isinstance(m.get(o), int)), None)
            if v is not None:
                out[key] = (out[key] or 0) + v
    return out | {"posts_measured": len(rows)}


@router.get("/api/overview")
def overview() -> dict:
    s = get_settings()
    marks = ",".join("?" * len(VIDEO_KINDS))
    week = time.time() - 7 * 86400
    with session(s) as c:
        def one(sql: str, *args: object) -> int:
            return int(c.execute(sql, args).fetchone()[0] or 0)

        videos = f"SELECT COUNT(*) FROM jobs WHERE status='done' AND outputs LIKE '%.mp4%' AND kind IN ({marks})"
        data = {
            "videos": one(videos, *VIDEO_KINDS), "videos_week": one(videos + " AND finished_at > ?", *VIDEO_KINDS, week),
            "movies": one("SELECT COUNT(*) FROM movie_projects"), "assets": one("SELECT COUNT(*) FROM assets"),
            "active": one("SELECT COUNT(*) FROM jobs WHERE status IN (?, ?)", *ACTIVE), "failed_week": one("SELECT COUNT(*) FROM jobs WHERE status='failed' AND updated_at > ?", week),
            "published": one("SELECT COUNT(*) FROM publish_jobs WHERE status='published'"),
            "published_week": one("SELECT COUNT(*) FROM publish_jobs WHERE status='published' AND published_at > ?", week),
            "scheduled": one("SELECT COUNT(*) FROM publish_jobs WHERE status='scheduled' OR (status IN ('queued', 'retry') AND scheduled_at > ?)", time.time()),
            "approvals": one("SELECT COUNT(*) FROM approval_requests WHERE status IN (?, ?, ?)", *DECIDABLE),
            "unread": one("SELECT COUNT(*) FROM notifications WHERE read_at IS NULL"),
        }
    return data | {"social": _social(s), "version": VERSION}


# ------------------------------------------------------------------ search
@router.get("/api/search")
def search(q: str = Query(min_length=1, max_length=100), limit: int = Query(default=6, ge=1, le=20)) -> dict:
    """Projects, media and movies whose title contains the words typed."""
    s = get_settings()
    like = "%" + q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    with session(s) as c:
        jobs = c.execute("SELECT id, kind, title, status, created_at FROM jobs WHERE title LIKE ? ESCAPE '\\' ORDER BY created_at DESC LIMIT ?", (like, limit)).fetchall()
        assets = c.execute("SELECT id, kind, original_name AS title FROM assets WHERE original_name LIKE ? ESCAPE '\\' OR tags LIKE ? ESCAPE '\\' "
                           "ORDER BY created_at DESC LIMIT ?", (like, like, limit)).fetchall()
        movies = c.execute("SELECT id, title, status FROM movie_projects WHERE title LIKE ? ESCAPE '\\' OR idea LIKE ? ESCAPE '\\' "
                           "ORDER BY updated_at DESC LIMIT ?", (like, like, limit)).fetchall()
    return {"q": q, "projects": [dict(r) for r in jobs], "assets": [dict(r) for r in assets], "movies": [dict(r) for r in movies]}


# ------------------------------------------------------------------ waveforms
@router.get("/api/assets/{aid}/waveform")
def waveform(aid: str = Path(pattern=r"^[0-9a-f]{32}$"), points: int = Query(default=400, ge=50, le=2000)) -> dict:
    """Loudness peaks (0-1) of an uploaded sound or video, measured from its audio and cached next to the file."""
    s = get_settings()
    a = AssetRepo(s).get(aid)
    if not a:
        raise HTTPException(404, "Asset not found")
    if a["kind"] != "audio" and not a["has_audio"]:
        raise HTTPException(400, "This file has no sound")
    d = s.assets_dir / aid
    cached = d / f"wave-{points}.json"
    if cached.is_file():
        return json.loads(cached.read_text(encoding="utf-8"))
    duration = float(a["duration"] or 0)
    rate = 8000 if duration < 1200 else 2000  # enough for a drawing, small for long files
    p = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(d / a["filename"]), "-map", "0:a:0", "-ac", "1", "-ar", str(rate),
                        "-f", "s16le", "-"], capture_output=True, timeout=180)
    if p.returncode != 0 or not p.stdout:
        raise HTTPException(400, "The sound could not be read")
    pcm = array.array("h", p.stdout[: len(p.stdout) // 2 * 2])
    step = max(1, len(pcm) // points)
    peaks = [max(abs(min(pcm[i:i + step])), max(pcm[i:i + step])) for i in range(0, len(pcm), step)][:points]
    top = max(peaks) or 1
    data = {"duration": duration or round(len(pcm) / rate, 3), "peaks": [round(x / top, 3) for x in peaks]}
    cached.write_text(json.dumps(data), encoding="utf-8")
    return data


# ------------------------------------------------------------------ posters
@router.post("/api/posters", status_code=201)
def make_poster(req: poster.PosterRequest) -> dict:
    try:
        return poster.render(get_settings(), req)
    except ProviderError as e:
        raise _bad(e) from e


# ------------------------------------------------------------------ models
class ModelName(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class ModelRemove(ModelName):
    confirm: bool = False
    engine: str = Field(default="", max_length=40)  # the Ollama server shown on the page; a model can exist on two


class ModelChoice(BaseModel):
    name: str = Field(default="", max_length=120)  # empty = back to the .env value
    role: str = Field(default="default", pattern=r"^(default|khmer)$")


def _model(fn, *args):  # type: ignore[no-untyped-def]
    try:
        return fn(*args)
    except ProviderError as e:
        raise _bad(e) from e


@router.get("/api/models")
def models() -> dict:
    return modelhub.listing(get_settings())


@router.get("/api/models/downloads")
def model_downloads() -> list[dict]:
    return modelhub.downloads()


@router.post("/api/models/check")
def model_check(b: ModelName) -> dict:
    """Real download size, free space and memory check. Downloads nothing."""
    return _model(modelhub.check_install, get_settings(), b.name)


@router.post("/api/models/install", status_code=202)
def model_install(b: ModelName) -> dict:
    return _model(modelhub.install, get_settings(), b.name)


@router.post("/api/models/pause")
def model_pause(b: ModelName) -> dict:
    return _model(modelhub.pause, b.name)


@router.post("/api/models/load")
def model_load(b: ModelName) -> dict:
    return _model(modelhub.load, get_settings(), b.name)


@router.post("/api/models/unload")
def model_unload(b: ModelName) -> dict:
    return _model(modelhub.load, get_settings(), b.name, False)


@router.post("/api/models/test")
def model_test(b: ModelName) -> dict:
    return _model(modelhub.test, get_settings(), b.name)


@router.post("/api/models/default")
def model_default(b: ModelChoice) -> dict:
    return _model(modelhub.choose, get_settings(), b.name, b.role)


@router.post("/api/models/remove")
def model_remove(b: ModelRemove) -> dict:
    if not b.confirm:
        raise HTTPException(400, "Confirm that this model should be deleted from the disk")
    return _model(modelhub.remove, get_settings(), b.name, b.engine)
