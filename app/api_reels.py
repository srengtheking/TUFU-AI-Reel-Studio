"""Long video -> reels: link validation/import, one-job reel generation, batch links, pause/resume, scheduling."""

from __future__ import annotations

import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, field_validator

from . import importer
from .api import _check_assets, job_out
from .config import get_settings
from .db import session
from .repository import AssetRepo, JobRepo
from .schemas import ReelsRequest

router = APIRouter()


def _active_job_for(key: str) -> dict | None:
    """A queued/running import or reels job for the same (normalized) link."""
    s = get_settings()
    with session(s) as c:
        rows = c.execute("SELECT id, params FROM jobs WHERE kind IN ('import','reels') AND status IN ('queued','running')").fetchall()
    import json

    for r in rows:
        url = (json.loads(r["params"] or "{}") or {}).get("url") or ""
        if url:
            try:
                if importer.parse(url).key == key:
                    return JobRepo(s).get(r["id"])
            except importer.ImportError_:
                continue
    return None


def _http(e: importer.ImportError_) -> HTTPException:
    return HTTPException(400, str(e))


# ------------------------------------------------------------------ status / probe / import / history
@router.get("/api/import/status")
def import_status() -> dict:
    s = get_settings()
    return {"enabled": s.url_import_enabled, "ytdlp": importer.ytdlp_available(), "max_mb": s.import_max_mb,
            "max_minutes": s.import_max_seconds // 60, "timeout_s": s.import_timeout_s, "max_height": s.import_max_height,
            "platforms": [{"id": k, "label": v, "needs_ytdlp": k in importer.EXTRACTORS} for k, v in importer.PLATFORM_LABELS.items()]}


class UrlIn(BaseModel):
    url: str = Field(min_length=4, max_length=2000)


@router.post("/api/import/detect")
def detect(body: UrlIn) -> dict:
    """Offline check: link shape, platform and duplicate status (no network)."""
    try:
        src = importer.parse(body.url)
    except importer.ImportError_ as e:
        raise _http(e) from e
    prev = importer.history_get(get_settings(), src.key)
    asset = AssetRepo(get_settings()).get(prev["asset_id"]) if prev and prev.get("asset_id") else None
    return {"platform": src.platform, "platform_label": importer.PLATFORM_LABELS[src.platform], "display_url": src.display,
            "imported_asset": asset, "needs_ytdlp": src.platform in importer.EXTRACTORS}


@router.post("/api/import/probe")
def probe(body: UrlIn) -> dict:
    """Validate a link online and read title / duration / thumbnail without downloading the video."""
    s = get_settings()
    if not s.url_import_enabled:
        raise HTTPException(400, "Video link import is disabled (URL_IMPORT_ENABLED=false)")
    try:
        info = importer.probe(s, body.url)
    except importer.ImportError_ as e:
        raise _http(e) from e
    prev = importer.history_get(s, info["key"])
    asset = AssetRepo(s).get(prev["asset_id"]) if prev and prev.get("asset_id") else None
    active = _active_job_for(info["key"])
    return {**{k: v for k, v in info.items() if k != "key"}, "imported_asset": asset,
            "active_job": job_out(active) if active else None}


class ImportIn(UrlIn):
    permission_confirmed: bool = False


@router.post("/api/import", status_code=202)
def import_video(body: ImportIn) -> dict:
    s = get_settings()
    if not s.url_import_enabled:
        raise HTTPException(400, "Video link import is disabled (URL_IMPORT_ENABLED=false)")
    if not body.permission_confirmed:
        raise HTTPException(400, "Confirm that you own this video or have permission to reuse it")
    try:
        src = importer.parse(body.url)
    except importer.ImportError_ as e:
        raise _http(e) from e
    prev = importer.history_get(s, src.key)
    if prev and prev.get("asset_id") and (a := AssetRepo(s).get(prev["asset_id"])):
        return {"duplicate": True, "asset": a, "job": None}
    if active := _active_job_for(src.key):
        return {"duplicate": True, "asset": None, "job": job_out(active)}
    job = JobRepo(s).create("import", {"url": body.url.strip(), "permission_confirmed": True},
                            title=f"Import: {importer.PLATFORM_LABELS[src.platform]} {src.media_id or src.display[:60]}")
    importer.history_put(s, src.key, url=src.url, display_url=src.display, platform=src.platform, status="queued", job_id=job["id"])
    return {"duplicate": False, "asset": None, "job": job_out(job)}


@router.get("/api/imports")
def imports(limit: int = 100) -> list[dict]:
    """Download history (links shown redacted: no query strings)."""
    return [{k: v for k, v in r.items() if k != "url"} for r in importer.history(get_settings(), max(1, min(500, limit)))]


# ------------------------------------------------------------------ reels jobs (single and batch)
def _enqueue(req: ReelsRequest) -> dict:
    s = get_settings()
    o = req.options
    _check_assets([req.asset_id, o.brand.logo_asset_id, o.music.asset_id])
    if req.asset_id and (AssetRepo(s).get(req.asset_id) or {}).get("kind") != "video":
        raise HTTPException(400, "Choose a video from the media library")
    title = req.title
    if req.url:
        if not s.url_import_enabled:
            raise HTTPException(400, "Video link import is disabled (URL_IMPORT_ENABLED=false)")
        try:
            src = importer.parse(req.url)
        except importer.ImportError_ as e:
            raise _http(e) from e
        if (active := _active_job_for(src.key)) and active["kind"] == "reels":
            raise HTTPException(409, f"This link is already being turned into reels (job {active['id'][:8]})")
        title = title or f"Reels: {importer.PLATFORM_LABELS[src.platform]} {src.media_id or src.display[:60]}"
    else:
        title = title or f"Reels: {(AssetRepo(s).get(req.asset_id) or {}).get('original_name', 'video')}"  # type: ignore[arg-type]
    return job_out(JobRepo(s).create("reels", req.model_dump(), title=title[:200], scheduled_for=req.scheduled_for, notes=req.notes))


@router.post("/api/reels", status_code=202)
def create_reels(req: ReelsRequest) -> dict:
    return _enqueue(req)


class BatchIn(BaseModel):
    urls: list[str] = Field(min_length=1, max_length=50)
    permission_confirmed: bool = False
    settings: dict = Field(default_factory=dict)  # ReelsRequest fields shared by every link

    @field_validator("urls")
    @classmethod
    def _strip(cls, v: list[str]) -> list[str]:
        return [u.strip() for u in v if u.strip()]


@router.post("/api/reels/batch", status_code=202)
def create_batch(body: BatchIn) -> dict:
    """One reels job per link. Duplicate links (in the list, already queued) are skipped and reported."""
    if not body.permission_confirmed:
        raise HTTPException(400, "Confirm that you own these videos or have permission to reuse them")
    seen: set[str] = set()
    results = []
    shared = {k: v for k, v in body.settings.items() if k not in ("url", "asset_id", "permission_confirmed", "title")}
    for url in body.urls:
        try:
            src = importer.parse(url)
        except importer.ImportError_ as e:
            results.append({"url": importer.display_url(url) if "://" in url else url[:80], "ok": False, "error": str(e)})
            continue
        if src.key in seen:
            results.append({"url": src.display, "ok": False, "duplicate": True, "error": "Duplicate link in this batch"})
            continue
        seen.add(src.key)
        try:
            req = ReelsRequest.model_validate({**shared, "url": url, "permission_confirmed": True})
            results.append({"url": src.display, "ok": True, "job": _enqueue(req)})
        except HTTPException as e:
            results.append({"url": src.display, "ok": False, "duplicate": e.status_code == 409, "error": e.detail})
        except ValueError as e:
            results.append({"url": src.display, "ok": False, "error": str(e)[:300]})
    return {"results": results, "queued": sum(1 for r in results if r["ok"])}


# ------------------------------------------------------------------ pause / resume (queued jobs)
@router.post("/api/jobs/{jid}/pause")
def pause_job(jid: str) -> dict:
    job = JobRepo(get_settings()).hold(jid)
    if not job:
        raise HTTPException(409, "Only queued jobs can be paused (cancel a running job and retry it later)")
    return job_out(job)


@router.post("/api/jobs/{jid}/resume")
def resume_job(jid: str) -> dict:
    job = JobRepo(get_settings()).resume(jid)
    if not job:
        raise HTTPException(409, "Only paused (queued) jobs can be resumed")
    return job_out(job)


# ------------------------------------------------------------------ schedule reels to social accounts (approval kept)
class ScheduleTarget(BaseModel):
    account_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    privacy: str = Field(default="", max_length=40)
    options: dict = Field(default_factory=dict)


class ClipPost(BaseModel):
    file: str = Field(pattern=r"^reel-\d{1,2}\.mp4$")
    title: str = Field(default="", max_length=300)
    description: str = Field(default="", max_length=5000)
    hashtags: str = Field(default="", max_length=1000)


class ScheduleIn(BaseModel):
    clips: list[ClipPost] = Field(min_length=1, max_length=10)
    targets: list[ScheduleTarget] = Field(min_length=1, max_length=10)
    times: list[str] = Field(default_factory=lambda: ["07:00", "12:00", "19:00"], min_length=1, max_length=12)
    start_date: str = Field(default="", max_length=10)  # YYYY-MM-DD (app time zone); empty = next free slot from now
    approve: bool = False  # True only when the user pressed "Approve & schedule"

    @field_validator("times")
    @classmethod
    def _times(cls, v: list[str]) -> list[str]:
        for t in v:
            try:
                datetime.strptime(t, "%H:%M")
            except ValueError as e:
                raise ValueError(f"Bad time '{t}' (use HH:MM)") from e
        return sorted(set(v))


def plan_slots(tz: str, times: list[str], n: int, start_date: str = "", now: float | None = None) -> list[datetime]:
    """The next ``n`` publish slots (times each day, app time zone), at least 10 minutes from now."""
    z = ZoneInfo(tz)
    now_dt = datetime.fromtimestamp(now or time.time(), z) + timedelta(minutes=10)
    day = datetime.strptime(start_date, "%Y-%m-%d").date() if start_date else now_dt.date()
    out: list[datetime] = []
    for _ in range(400):
        for t in times:
            hh, mm = (int(x) for x in t.split(":"))
            slot = datetime(day.year, day.month, day.day, hh, mm, tzinfo=z)
            if slot >= now_dt:
                out.append(slot)
                if len(out) == n:
                    return out
        day += timedelta(days=1)
    return out


@router.post("/api/reels/{jid}/schedule", status_code=201)
def schedule_reels(jid: str, body: ScheduleIn) -> dict:
    """One post per clip and account, spread over the daily slots (default 07:00/12:00/19:00 Asia/Phnom_Penh).
    Without ``approve`` the posts wait for approval in the Auto Publisher; nothing is ever published automatically
    unless the user approved it (or enabled auto-publishing in settings)."""
    from . import vault
    from .publish import PublishError, service

    s = get_settings()
    job = JobRepo(s).get(jid)
    if not job or job["kind"] != "reels" or job["status"] != "done":
        raise HTTPException(404, "Choose a finished Long-video-to-reels job")
    missing = [c.file for c in body.clips if c.file not in job["outputs"]]
    if missing:
        raise HTTPException(400, f"Unknown clip file(s): {', '.join(missing)}")
    slots = plan_slots(s.app_timezone, body.times, len(body.clips), body.start_date)
    results = []
    for clip, slot in zip(body.clips, slots, strict=False):
        for t in body.targets:
            try:
                opts = dict(t.options)
                opts.pop("thumbnail_path", None)
                pj, created = service.create(s, video_job_id=jid, account_id=t.account_id, title=clip.title,
                                             description=clip.description, hashtags=clip.hashtags, privacy=t.privacy,
                                             options=opts, scheduled_at=slot.timestamp(), video_file=clip.file, approve=body.approve)
                results.append({"file": clip.file, "account_id": t.account_id, "ok": True, "duplicate": not created,
                                "scheduled_at": slot.isoformat(), "job": service.public(pj)})
            except PublishError as e:
                results.append({"file": clip.file, "account_id": t.account_id, "ok": False, "scheduled_at": slot.isoformat(),
                                "error": vault.redact(s, str(e))})
    return {"results": results, "timezone": s.app_timezone}
