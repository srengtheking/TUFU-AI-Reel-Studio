"""HTTP routes for social accounts (OAuth), publish jobs, history and analytics. Tokens are never returned."""

from __future__ import annotations

import html
import json
import time
from datetime import datetime
from urllib.parse import parse_qs, urlparse
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, Field

from . import vault
from .assistant import report
from .config import get_settings
from .db import session
from .publish import PLATFORMS, PublishError, accounts, platform, service

router = APIRouter()

NOTES = {
    "youtube": ["Uploads from unverified Google API projects stay private until Google audits the project.",
                "About 100 uploads/day with the default quota. YouTube decides whether a video is a Short."],
    "facebook": ["Standard Access: only people with a role on your Meta app can connect. Others need App Review.",
                 "At most 30 API-published Reels per Page per 24 h. HTTPS redirect URI required."],
    "tiktok": ["Until TikTok audits your app, posts are private (SELF_ONLY) and limited to 5 users/day.",
               "HTTPS redirect URI required. Draft mode sends the video to the TikTok inbox to finish in the app."],
}


def _err(e: Exception) -> HTTPException:
    msg = vault.redact(get_settings(), str(e))
    if isinstance(e, PublishError) and e.transient:
        return HTTPException(503, msg)
    return HTTPException(400, msg)


@router.get("/api/publish/platforms")
def platforms() -> list[dict]:
    s = get_settings()
    out = []
    for name in PLATFORMS:
        p = platform(s, name)
        ok, why = p.configured()
        _, _, redirect = p.client_values()
        out.append({"name": name, "label": p.label, "configured": ok, "reason": why, "scopes": p.scopes,
                    "privacy_options": p.privacy_options, "default_privacy": p.default_privacy, "docs_url": p.docs_url,
                    "redirect_uri": redirect, "config_names": list(p.config_names()), "notes": NOTES.get(name, []),
                    "accounts": len(accounts.list_accounts(s, name))})
    return out


@router.post("/api/publish/oauth/{name}/start")
def oauth_start(name: str, comments: bool = Query(default=False)) -> dict:
    """``comments=true`` (YouTube only) also asks for the comment permission used by the reply assistant."""
    s = get_settings()
    if name not in PLATFORMS:
        raise HTTPException(404, "Unknown platform")
    p = platform(s, name)
    if comments and name == "youtube":
        from .assistant.comments import FORCE_SSL

        p.scopes = [*p.scopes, FORCE_SSL]
    ok, why = p.configured()
    if not ok:
        raise HTTPException(409, why)
    state, verifier = accounts.new_state(s, name)
    return {"url": p.authorize_url(state, verifier), "redirect_uri": p.client_values()[2],
            "manual_completion": p.https_redirect_required}


def _complete(name: str, code: str, state: str) -> list[dict]:
    s = get_settings()
    verifier = accounts.consume_state(s, name, state)  # CSRF check before any token request
    infos = platform(s, name).exchange(code, verifier)
    return [accounts.save(s, name, a) for a in infos]


@router.get("/api/publish/oauth/{name}/callback", include_in_schema=False)
def oauth_callback(name: str, code: str = "", state: str = "", error: str = "", error_description: str = "") -> HTMLResponse:
    if name not in PLATFORMS:
        raise HTTPException(404, "Unknown platform")
    if error:
        msg = f"{name}: {error} {error_description}".strip()
    else:
        try:
            saved = _complete(name, code, state)
            msg = f"Connected {len(saved)} {name} account(s)"
        except Exception as e:  # noqa: BLE001 - show the reason on the page instead of a 500
            msg = f"Connection failed: {vault.redact(get_settings(), str(e))}"
    safe = html.escape(msg)
    return HTMLResponse(f"<!doctype html><meta charset=utf-8><title>TUFU</title><p>{safe}</p>"
                        f"<p><a href='/#/accounts'>Back to Social Accounts</a></p>"
                        f"<script>setTimeout(()=>location.replace('/#/accounts'),1500)</script>")


class CompleteIn(BaseModel):
    url: str = Field(min_length=10, max_length=4000)


@router.post("/api/publish/oauth/{name}/complete")
def oauth_complete(name: str, body: CompleteIn) -> dict:
    """Finish sign-in by pasting the redirect URL (HTTPS redirect URIs that do not point at this local app)."""
    if name not in PLATFORMS:
        raise HTTPException(404, "Unknown platform")
    q = parse_qs(urlparse(body.url).query)
    if q.get("error"):
        raise HTTPException(400, f"{name} returned an error: {q['error'][0]} {q.get('error_description', [''])[0]}")
    code, state = (q.get("code") or [""])[0], (q.get("state") or [""])[0]
    if not code or not state:
        raise HTTPException(400, "The pasted URL has no code/state parameters")
    try:
        return {"accounts": _complete(name, code, state)}
    except PublishError as e:
        raise _err(e) from e


@router.get("/api/publish/accounts")
def list_accounts(platform_name: str | None = Query(default=None, alias="platform")) -> list[dict]:
    return accounts.list_accounts(get_settings(), platform_name)


@router.delete("/api/publish/accounts/{aid}")
def delete_account(aid: str) -> dict:
    if not accounts.delete(get_settings(), aid):
        raise HTTPException(404, "Unknown account")
    return {"deleted": True, "note": "Removed locally. To revoke access completely, also remove the app in the platform's settings."}


class LangsIn(BaseModel):
    langs: list[str] = Field(default_factory=list, max_length=10)


@router.patch("/api/publish/accounts/{aid}")
def account_langs(aid: str, b: LangsIn) -> dict:
    acc = accounts.set_langs(get_settings(), aid, b.langs)
    if not acc:
        raise HTTPException(404, "Unknown social account")
    return acc


@router.post("/api/publish/accounts/{aid}/test")
def test_account(aid: str) -> dict:
    s = get_settings()
    acc = accounts.get(s, aid)
    if not acc:
        raise HTTPException(404, "Unknown account")
    try:
        tok = accounts.token(s, aid)
        if acc["platform"] == "tiktok":
            info = platform(s, "tiktok").creator_info(tok)  # type: ignore[attr-defined]
            return {"ok": True, "message": f"Token valid; TikTok creator: {info.get('creator_nickname', '')}"}
        return {"ok": True, "message": "Token valid (refreshed if it was close to expiry)"}
    except PublishError as e:
        return {"ok": False, "message": vault.redact(s, str(e))}


@router.get("/api/publish/accounts/{aid}/creator_info")
def creator_info(aid: str) -> dict:
    s = get_settings()
    acc = accounts.get(s, aid)
    if not acc or acc["platform"] != "tiktok":
        raise HTTPException(404, "Not a TikTok account")
    try:
        return platform(s, "tiktok").creator_info(accounts.token(s, aid))  # type: ignore[attr-defined]
    except PublishError as e:
        raise _err(e) from e


# ------------------------------------------------------------------ publish jobs
class Target(BaseModel):
    account_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    privacy: str = Field(default="", max_length=40)
    options: dict = Field(default_factory=dict)


class PublishIn(BaseModel):
    video_job_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    video_file: str = Field(default="reel.mp4", max_length=120)
    title: str = Field(default="", max_length=300)
    description: str = Field(default="", max_length=5000)
    hashtags: str = Field(default="", max_length=1000)
    scheduled_at: str = Field(default="", max_length=40)  # ISO local time (app time zone) or empty = now
    approve: bool = False  # the user pressed "Publish"/"Schedule" (explicit approval)
    targets: list[Target] = Field(min_length=1, max_length=20)


def parse_when(value: str) -> float | None:
    if not value:
        return None
    s = get_settings()
    try:
        dt = datetime.fromisoformat(value)
    except ValueError as e:
        raise HTTPException(400, "scheduled_at must be an ISO date-time") from e
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=ZoneInfo(s.app_timezone))
    ts = dt.timestamp()
    if ts < time.time() - 60:
        raise HTTPException(400, "The scheduled time is in the past")
    return ts


@router.post("/api/publish/jobs", status_code=201)
def create_jobs(body: PublishIn, request: Request) -> dict:
    s = get_settings()
    when = parse_when(body.scheduled_at)
    results = []
    for t in body.targets:  # each target independent: one platform failing does not block the others
        try:
            opts = dict(t.options)
            opts.pop("thumbnail_path", None)  # server-side only
            job, created = service.create(s, video_job_id=body.video_job_id, account_id=t.account_id, title=body.title,
                                          description=body.description, hashtags=body.hashtags, privacy=t.privacy,
                                          options=opts, scheduled_at=when, video_file=body.video_file, approve=body.approve,
                                          require_approval=request.state.user["role"] != "super_admin")
            results.append({"account_id": t.account_id, "ok": True, "duplicate": not created, "job": service.public(job)})
        except PublishError as e:
            results.append({"account_id": t.account_id, "ok": False, "error": vault.redact(s, str(e))})
    return {"results": results}


@router.get("/api/publish/jobs")
def list_jobs(video_job_id: str | None = None, status: str | None = None,
              platform_name: str | None = Query(default=None, alias="platform"), limit: int = 200) -> list[dict]:
    rows = service.list_jobs(get_settings(), video_job_id=video_job_id, status=status, platform_name=platform_name,
                             limit=max(1, min(500, limit)))
    names = {a["id"]: a["name"] for a in accounts.list_accounts(get_settings())}
    return [service.public(r) | {"account_name": names.get(r["account_id"], "(disconnected)")} for r in rows]


def _act(fn, pid: str) -> dict:  # type: ignore[no-untyped-def]
    try:
        return service.public(fn(get_settings(), pid))
    except PublishError as e:
        raise _err(e) from e


@router.post("/api/publish/jobs/{pid}/approve")
def approve_job(pid: str) -> dict:
    return _act(service.approve, pid)


@router.post("/api/publish/jobs/{pid}/cancel")
def cancel_job(pid: str) -> dict:
    return _act(service.cancel, pid)


@router.post("/api/publish/jobs/{pid}/retry")
def retry_job(pid: str) -> dict:
    return _act(service.retry, pid)


@router.delete("/api/publish/jobs/{pid}")
def delete_job(pid: str) -> dict:
    try:
        if not service.delete(get_settings(), pid):
            raise HTTPException(404, "Unknown publish job")
    except PublishError as e:
        raise _err(e) from e
    return {"deleted": True}


# ------------------------------------------------------------------ analytics (official APIs only)
@router.post("/api/publish/jobs/{pid}/metrics")
def fetch_metrics(pid: str) -> dict:
    try:
        return report.fetch_and_store(get_settings(), pid)
    except report.ReportError as e:
        raise HTTPException(400, str(e)) from e


@router.get("/api/analytics")
def analytics() -> list[dict]:
    """Latest metrics per published post, exactly as returned by the platform (never estimated)."""
    s = get_settings()
    with session(s) as c:
        rows = c.execute("SELECT a.publish_job_id, a.fetched_at, a.metrics, p.platform, p.title, p.remote_url FROM analytics a "
                         "JOIN publish_jobs p ON p.id=a.publish_job_id WHERE a.fetched_at = (SELECT MAX(fetched_at) FROM analytics "
                         "b WHERE b.publish_job_id=a.publish_job_id) ORDER BY a.fetched_at DESC").fetchall()
    return [dict(r) | {"metrics": json.loads(r["metrics"])} for r in rows]


# ------------------------------------------------------------------ automatic refresh + weekly report
@router.get("/api/analytics/status")
def analytics_status() -> dict:
    return report.status(get_settings())


@router.post("/api/analytics/refresh")
def analytics_refresh() -> dict:
    """Fetch official metrics for all tracked posts now (at most 50 per click)."""
    return report.refresh_due(get_settings(), force=True, limit=50)


@router.get("/api/reports/weekly")
def weekly_reports() -> list[dict]:
    return report.list_reports(get_settings())


class WeeklyIn(BaseModel):
    week_start: str | None = Field(default=None, max_length=10)
    refresh: bool = True


@router.post("/api/reports/weekly")
def weekly_generate(b: WeeklyIn) -> dict:
    s = get_settings()
    try:
        return report.generate(s, report.parse_week(s, b.week_start), refresh=b.refresh)
    except report.ReportError as e:
        raise HTTPException(400, str(e)) from e


def _stored(week: str) -> dict:
    s = get_settings()
    try:
        report.parse_week(s, week)
    except report.ReportError as e:
        raise HTTPException(400, str(e)) from e
    d = report.get(s, week)
    if not d:
        raise HTTPException(404, "No report for that week yet")
    return d


@router.get("/api/reports/weekly/{week}")
def weekly_get(week: str) -> dict:
    return _stored(week)


@router.get("/api/reports/weekly/{week}/markdown")
def weekly_markdown(week: str, lang: str = Query(default="en", pattern=r"^(en|km)$")) -> Response:
    md = report.markdown(_stored(week), lang)
    return Response(md, media_type="text/markdown; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="tufu-weekly-{week}-{lang}.md"'})


# ------------------------------------------------------------------ topics, metadata, scheduler, calendar
class TopicsIn(BaseModel):
    category: str = Field(default="cambodian_history", max_length=40)
    lang: str = Field(default="km", pattern=r"^(en|km)$")
    custom: list[str] = Field(default_factory=list, max_length=500)
    n: int = Field(default=5, ge=1, le=20)
    use_llm: bool = True


@router.get("/api/topics/categories")
def topic_categories() -> list[dict]:
    from . import topics

    return [{"id": k, "en": v[0], "km": v[1]} for k, v in topics.CATEGORIES.items()]


@router.post("/api/topics/suggest")
def topic_suggest(body: TopicsIn) -> dict:
    from . import topics

    return topics.suggest(get_settings(), body.category, body.lang, custom=body.custom, n=body.n, use_llm=body.use_llm)


@router.get("/api/topics/history")
def topic_history(limit: int = 100) -> list[dict]:
    from . import topics

    return topics.history(get_settings(), max(1, min(500, limit)))


class MetadataIn(BaseModel):
    video_job_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    use_llm: bool = True


@router.post("/api/publish/metadata")
def post_metadata(body: MetadataIn) -> dict:
    """Suggested title / description / hashtags for a finished video (editable before publishing)."""
    from . import topics
    from .repository import JobRepo

    s = get_settings()
    job = JobRepo(s).get(body.video_job_id)
    if not job:
        raise HTTPException(404, "Unknown video job")
    p, res = job["params"], job["result"] or {}
    sb = res.get("storyboard") or p.get("storyboard") or {}
    script = " ".join(sc.get("narration", "") for sc in sb.get("scenes", []))
    topic = p.get("topic") or p.get("prompt") or job["title"] or sb.get("title") or "Video"
    lang = p.get("lang") or sb.get("lang") or "en"
    meta = topics.metadata(s, topic, script, lang, use_llm=body.use_llm)
    files = [n for n in job["outputs"] if n.endswith(".mp4")]
    meta |= {"lang": lang, "video_files": files, "ai_generated": job["kind"] in ("auto", "aivideo", "story", "movie"),
             "thumbnail_url": f"/api/publish/thumbnail/{job['id']}" if files else ""}
    return meta


@router.get("/api/publish/thumbnail/{jid}")
def publish_thumbnail(jid: str):  # type: ignore[no-untyped-def]
    from fastapi.responses import FileResponse

    from .repository import JobRepo

    s = get_settings()
    job = JobRepo(s).get(jid)
    files = [n for n in (job or {}).get("outputs", []) if n.endswith(".mp4")]
    if not job or not files:
        raise HTTPException(404, "No video")
    try:
        p = service.thumbnail(s, jid, service.video_path(s, jid, files[0]))
    except Exception as e:  # noqa: BLE001
        raise HTTPException(404, f"Thumbnail unavailable: {e.__class__.__name__}") from e
    return FileResponse(p, media_type="image/jpeg")


class ScheduleIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    enabled: bool = False
    config: dict = Field(default_factory=dict)


@router.get("/api/schedules")
def schedules() -> dict:
    from . import scheduler

    s = get_settings()
    items = scheduler.list_schedules(s)
    return {"timezone": s.app_timezone, "daily_video_limit": s.daily_video_limit, "auto_publish_enabled": s.auto_publish_enabled,
            "require_publish_approval": s.require_publish_approval, "defaults": scheduler.ScheduleConfig().model_dump(),
            "schedules": [x | {"upcoming": scheduler.upcoming(s, x, 3)[:6]} for x in items]}


@router.post("/api/schedules", status_code=201)
def create_schedule(body: ScheduleIn) -> dict:
    from . import scheduler

    try:
        cfg = scheduler.ScheduleConfig.model_validate(body.config)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    return scheduler.save(get_settings(), body.name, cfg, enabled=body.enabled)


@router.put("/api/schedules/{sid}")
def update_schedule(sid: str, body: ScheduleIn) -> dict:
    from . import scheduler

    if not scheduler.get(get_settings(), sid):
        raise HTTPException(404, "Unknown schedule")
    try:
        cfg = scheduler.ScheduleConfig.model_validate(body.config)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    return scheduler.save(get_settings(), body.name, cfg, sid=sid, enabled=body.enabled)


@router.post("/api/schedules/{sid}/{action}")
def pause_resume(sid: str, action: str) -> dict:
    from . import scheduler

    if action not in ("pause", "resume"):
        raise HTTPException(404, "Unknown action")
    r = scheduler.set_enabled(get_settings(), sid, action == "resume")
    if not r:
        raise HTTPException(404, "Unknown schedule")
    return r


@router.delete("/api/schedules/{sid}")
def delete_schedule(sid: str) -> dict:
    from . import scheduler

    if not scheduler.delete(get_settings(), sid):
        raise HTTPException(404, "Unknown schedule")
    return {"deleted": True}


@router.get("/api/content-calendar")
def content_calendar(start: str = "", days: int = 31) -> dict:
    """Planned slots, scheduler runs and publish jobs between start (YYYY-MM-DD, app time zone) and start+days."""
    from . import scheduler

    s = get_settings()
    z = ZoneInfo(s.app_timezone)
    try:
        d0 = datetime.fromisoformat(start).replace(tzinfo=z) if start else datetime.now(z).replace(hour=0, minute=0, second=0, microsecond=0)
    except ValueError as e:
        raise HTTPException(400, "start must be YYYY-MM-DD") from e
    t0, t1 = d0.timestamp(), d0.timestamp() + max(1, min(92, days)) * 86400
    names = {x["id"]: x["name"] for x in scheduler.list_schedules(s)}
    acc = {a["id"]: a["name"] for a in accounts.list_accounts(s)}
    items = []
    for r in scheduler.runs(s, since=t0, until=t1):
        items.append({"type": "run", "at": r["slot_at"], "status": r["status"], "title": r["topic"] or names.get(r["schedule_id"], ""),
                      "schedule": names.get(r["schedule_id"], ""), "job_id": r["job_id"], "message": r["message"]})
    seen = {(i["schedule"], i["at"]) for i in items}
    for sc in scheduler.list_schedules(s):
        if not sc["enabled"]:
            continue
        for u in scheduler.upcoming(s, sc, 92):
            if t0 <= u["slot_at"] < t1 and (sc["name"], u["slot_at"]) not in seen:
                items.append({"type": "planned", "at": u["slot_at"], "status": "planned", "title": "", "schedule": sc["name"]})
    for j in service.list_jobs(s, limit=500):
        at = j["scheduled_at"] or j["published_at"] or j["created_at"]
        if t0 <= at < t1:
            items.append({"type": "post", "at": at, "status": j["status"], "title": j["title"], "platform": j["platform"],
                          "account": acc.get(j["account_id"], ""), "publish_id": j["id"], "job_id": j["video_job_id"],
                          "url": j["remote_url"]})
    items.sort(key=lambda i: i["at"])
    return {"timezone": s.app_timezone, "start": t0, "end": t1, "items": items}
