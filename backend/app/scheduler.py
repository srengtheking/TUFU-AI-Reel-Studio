"""Content scheduler: generates reels before their publish slots and prepares (or, if allowed, queues) posts.

* Time zone: APP_TIMEZONE (default Asia/Phnom_Penh). Default slots 07:00, 12:00, 19:00, 3 per day.
* Each slot is a row in ``schedule_runs`` keyed by (schedule, date+time): a slot can never run twice.
* Missed slots (app was off) are only caught up within ``grace_minutes`` after the publish time; older ones are
  recorded as "missed" so there is never an uncontrolled backlog after downtime.
* DAILY_VIDEO_LIMIT caps the reels the scheduler generates per day across all schedules.
* Posts need approval unless AUTO_PUBLISH_ENABLED=true, REQUIRE_PUBLISH_APPROVAL=false and the schedule enables it.
"""

from __future__ import annotations

import json
import logging
import time
import uuid
from datetime import date, datetime, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, field_validator

from .config import Settings
from .db import immediate, session
from .repository import JobRepo

log = logging.getLogger("tufu.scheduler")


class Target(BaseModel):
    account_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    privacy: str = Field(default="", max_length=40)
    options: dict = Field(default_factory=dict)


class ScheduleConfig(BaseModel):
    times: list[str] = Field(default_factory=lambda: ["07:00", "12:00", "19:00"], min_length=1, max_length=24)
    frequency: Literal["daily", "weekly"] = "daily"
    weekdays: list[int] = Field(default_factory=lambda: [0, 1, 2, 3, 4, 5, 6])  # Monday = 0 (weekly)
    per_day: int = Field(default=3, ge=1, le=24)
    generate_minutes_before: int = Field(default=90, ge=10, le=720)
    grace_minutes: int = Field(default=120, ge=0, le=720)
    category: str = Field(default="cambodian_history", max_length=40)
    custom_topics: list[str] = Field(default_factory=list, max_length=500)
    lang: Literal["en", "km"] = "km"
    seconds: int = Field(default=30, ge=10, le=180)
    visual_source: str = Field(default="auto", max_length=20)
    voice: str = Field(default="", max_length=80)
    caption_style: str = Field(default="bold", max_length=20)
    use_llm: bool = True
    targets: list[Target] = Field(default_factory=list, max_length=10)
    auto_publish: bool = False  # still requires AUTO_PUBLISH_ENABLED=true and REQUIRE_PUBLISH_APPROVAL=false

    @field_validator("times")
    @classmethod
    def _times(cls, v: list[str]) -> list[str]:
        out = []
        for t in v:
            try:
                datetime.strptime(t, "%H:%M")
            except ValueError as e:
                raise ValueError(f"time {t!r} must be HH:MM") from e
            out.append(t)
        return sorted(set(out))


def tz(settings: Settings) -> ZoneInfo:
    try:
        return ZoneInfo(settings.app_timezone)
    except Exception:  # noqa: BLE001
        return ZoneInfo("UTC")


# ------------------------------------------------------------------ CRUD
def _decode(r) -> dict:  # type: ignore[no-untyped-def]
    d = dict(r)
    d["config"] = json.loads(d["config"] or "{}")
    d["enabled"] = bool(d["enabled"])
    return d


def list_schedules(settings: Settings) -> list[dict]:
    with session(settings) as c:
        return [_decode(r) for r in c.execute("SELECT * FROM schedules ORDER BY created_at")]


def get(settings: Settings, sid: str) -> dict | None:
    with session(settings) as c:
        r = c.execute("SELECT * FROM schedules WHERE id=?", (sid,)).fetchone()
    return _decode(r) if r else None


def save(settings: Settings, name: str, cfg: ScheduleConfig, *, sid: str | None = None, enabled: bool | None = None) -> dict:
    now = time.time()
    with session(settings) as c:
        if sid and c.execute("SELECT 1 FROM schedules WHERE id=?", (sid,)).fetchone():
            c.execute("UPDATE schedules SET name=?, config=?, updated_at=?" + (", enabled=?" if enabled is not None else "") + " WHERE id=?",
                      (name, cfg.model_dump_json(), now, *([1 if enabled else 0] if enabled is not None else []), sid))
        else:
            sid = uuid.uuid4().hex
            c.execute("INSERT INTO schedules (id, name, enabled, config, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                      (sid, name, 1 if enabled else 0, cfg.model_dump_json(), now, now))
    return get(settings, sid)  # type: ignore[return-value]


def set_enabled(settings: Settings, sid: str, on: bool) -> dict | None:
    with session(settings) as c:
        c.execute("UPDATE schedules SET enabled=?, updated_at=? WHERE id=?", (1 if on else 0, time.time(), sid))
    return get(settings, sid)


def delete(settings: Settings, sid: str) -> bool:
    with session(settings) as c:
        return c.execute("DELETE FROM schedules WHERE id=?", (sid,)).rowcount > 0


def runs(settings: Settings, *, since: float | None = None, until: float | None = None, limit: int = 500) -> list[dict]:
    q, args = "SELECT * FROM schedule_runs WHERE 1=1", []
    if since is not None:
        q += " AND slot_at>=?"
        args.append(since)
    if until is not None:
        q += " AND slot_at<?"
        args.append(until)
    with session(settings) as c:
        return [dict(r) for r in c.execute(q + " ORDER BY slot_at LIMIT ?", (*args, limit))]


# ------------------------------------------------------------------ slots
def slots_for(settings: Settings, cfg: ScheduleConfig, day: date) -> list[datetime]:
    if cfg.frequency == "weekly" and day.weekday() not in cfg.weekdays:
        return []
    z = tz(settings)
    out = []
    for t in cfg.times[: cfg.per_day]:
        hh, mm = (int(x) for x in t.split(":"))
        out.append(datetime(day.year, day.month, day.day, hh, mm, tzinfo=z))
    return out


def upcoming(settings: Settings, sched: dict, days: int = 7) -> list[dict]:
    cfg = ScheduleConfig.model_validate(sched["config"])
    today = datetime.now(tz(settings)).date()
    out = []
    for i in range(days):
        for s in slots_for(settings, cfg, today + timedelta(days=i)):
            if s.timestamp() > time.time():
                out.append({"schedule_id": sched["id"], "slot_at": s.timestamp(), "generate_at":
                            s.timestamp() - cfg.generate_minutes_before * 60, "status": "planned"})
    return out


def _generated_today(c, settings: Settings) -> int:  # type: ignore[no-untyped-def]
    z = tz(settings)
    start = datetime.now(z).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    return c.execute("SELECT COUNT(*) FROM schedule_runs WHERE created_at>=? AND status NOT IN ('missed','skipped')",
                     (start,)).fetchone()[0]


# ------------------------------------------------------------------ tick
def tick(settings: Settings, now: float | None = None) -> dict:
    from . import agent

    now = now or time.time()
    stats = {"started": 0, "missed": 0, "prepared": 0, "mode": agent.state(settings)["mode"]}
    if stats["mode"] == "stopped":
        return stats  # emergency stop: nothing starts and nothing is queued
    if stats["mode"] == "paused":
        stats["prepared"] = _advance(settings, now)  # finish what is already rendering (still gated)
        return stats
    z = tz(settings)
    today = datetime.fromtimestamp(now, z).date()
    for sched in list_schedules(settings):
        if not sched["enabled"]:
            continue
        try:
            cfg = ScheduleConfig.model_validate(sched["config"])
        except ValueError:
            continue
        for day in (today - timedelta(days=1), today):
            for slot in slots_for(settings, cfg, day):
                p = slot.timestamp()
                gen_at = p - cfg.generate_minutes_before * 60
                if now < gen_at:
                    continue
                key = slot.strftime("%Y-%m-%dT%H:%M")
                missed = now > p + cfg.grace_minutes * 60
                if missed and day != today:
                    continue  # never backfill earlier days
                stats["missed" if missed else "started"] += _start(settings, sched, cfg, key, p, missed)
    stats["prepared"] = _advance(settings, now)
    return stats


def _start(settings: Settings, sched: dict, cfg: ScheduleConfig, key: str, slot_at: float, missed: bool) -> int:
    rid = uuid.uuid4().hex
    now = time.time()
    with session(settings) as c, immediate(c):
        if c.execute("SELECT 1 FROM schedule_runs WHERE schedule_id=? AND slot_key=?", (sched["id"], key)).fetchone():
            return 0
        if missed:
            c.execute("INSERT INTO schedule_runs (id, schedule_id, slot_key, slot_at, status, message, created_at, updated_at) "
                      "VALUES (?,?,?,?, 'missed', ?, ?, ?)", (rid, sched["id"], key, slot_at,
                                                               "The studio was not running in time; not generated (no backlog)", now, now))
            return 1
        limit = settings.daily_video_limit
        status, msg = "pending", "Choosing a topic"
        if limit and _generated_today(c, settings) >= limit:
            status, msg = "skipped", f"DAILY_VIDEO_LIMIT ({limit}) reached"
        c.execute("INSERT INTO schedule_runs (id, schedule_id, slot_key, slot_at, status, message, created_at, updated_at) "
                  "VALUES (?,?,?,?,?,?,?,?)", (rid, sched["id"], key, slot_at, status, msg, now, now))
    if status == "skipped":
        return 0
    _generate(settings, sched, cfg, rid, slot_at)
    return 1


def _set_run(settings: Settings, rid: str, **f) -> None:
    f["updated_at"] = time.time()
    with session(settings) as c:
        c.execute(f"UPDATE schedule_runs SET {', '.join(f'{k}=?' for k in f)} WHERE id=?", (*f.values(), rid))


def _generate(settings: Settings, sched: dict, cfg: ScheduleConfig, rid: str, slot_at: float) -> None:
    from . import topics
    from .schemas import AutoReelRequest

    sug = topics.suggest(settings, cfg.category, cfg.lang, custom=cfg.custom_topics, n=1, use_llm=cfg.use_llm)
    if not sug["topics"]:
        _set_run(settings, rid, status="failed", message=sug["note"] or "No unused topic available")
        return
    topic = sug["topics"][0]
    body: dict = {"topic": topic, "lang": cfg.lang, "seconds": cfg.seconds,
                  "visuals": {"source": cfg.visual_source if cfg.visual_source in ("auto", "stock", "library", "ai", "template") else "auto"},
                  "options": {"captions": {"style": cfg.caption_style if cfg.caption_style in ("clean", "bold", "boxed", "highlight") else "bold"}},
                  "notes": f"Scheduled by '{sched['name']}' ({sug['source']}). {sug['note']}".strip()[:2000]}
    if cfg.voice:
        body["options"]["voice"] = {"provider": "edge", "voice": cfg.voice}
    req = AutoReelRequest.model_validate(body)
    when = datetime.fromtimestamp(slot_at, tz(settings)).strftime("%Y-%m-%dT%H:%M")
    job = JobRepo(settings).create("auto", req.model_dump(), title=topic[:80], scheduled_for=when, notes=req.notes)
    topics.record(settings, topic, category=cfg.category, lang=cfg.lang, source=sug["source"], job_id=job["id"])
    _set_run(settings, rid, status="generating", topic=topic, job_id=job["id"], message="Generating the reel")


def _advance(settings: Settings, now: float, skip_gate: set[str] | None = None) -> int:
    """Turn finished generations into publish jobs (one per target account, independent), after the quality/rights gate."""
    from . import agent, topics
    from .publish import PublishError, service

    n = 0
    repo = JobRepo(settings)
    for r in runs(settings, since=now - 3 * 86400):
        if r["status"] != "generating" or not r["job_id"]:
            continue
        job = repo.get(r["job_id"])
        if not job:
            _set_run(settings, r["id"], status="failed", message="The generated video was deleted")
            continue
        if job["status"] in ("failed", "cancelled"):
            _set_run(settings, r["id"], status="failed", message=f"Video generation {job['status']}: {job['message'][:200]}")
            continue
        if job["status"] != "done":
            continue
        released = r["id"] in (skip_gate or set())
        hold = [] if released else agent.gate(settings, job)
        if hold:
            _set_run(settings, r["id"], status="held", message=("Held for your review: " + "; ".join(hold))[:500])
            continue
        sched = get(settings, r["schedule_id"])
        cfg = ScheduleConfig.model_validate(sched["config"]) if sched else ScheduleConfig()
        script = ""
        sb = (job["result"] or {}).get("storyboard") or {}
        script = " ".join(sc.get("narration", "") for sc in sb.get("scenes", []))
        meta = topics.metadata(settings, r["topic"], script, cfg.lang, use_llm=cfg.use_llm)
        approve = cfg.auto_publish and settings.auto_publish_enabled and not settings.require_publish_approval and not released
        notes = []
        for t in cfg.targets:
            try:
                service.create(settings, video_job_id=job["id"], account_id=t.account_id, title=meta["title"],
                               description=meta["description"], hashtags=meta["hashtags"], privacy=t.privacy,
                               options=t.options | {"ai_generated": True}, scheduled_at=max(r["slot_at"], now + 60), approve=approve,
                               actor="policy:schedule")
            except PublishError as e:
                notes.append(str(e)[:200])
        status = "queued" if approve and cfg.targets else "ready"
        msg = ("Queued for publishing" if status == "queued" else
               "Video ready: review and approve the posts on the Auto Publisher page" if cfg.targets else
               "Video ready (no publishing targets set)")
        if notes:
            msg += " · " + " | ".join(notes)
        _set_run(settings, r["id"], status=status, message=msg[:500])
        n += 1
    return n
