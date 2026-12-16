"""Content agent controls: run / pause / emergency stop, and the quality + rights gate for scheduled videos.

- running: schedules generate videos at their slots (default 3 a day at 07:00, 12:00, 19:00 in APP_TIMEZONE) and
  finished videos become publish jobs that still wait for approval unless auto-publish is explicitly enabled.
- paused: no new scheduled videos start; videos already rendering still finish and are gated as usual; approved
  posts keep uploading.
- stopped (emergency stop): nothing new starts, scheduled renders are cancelled, no upload starts or retries, and
  uploads in progress are asked to cancel. Resume is a deliberate action. Nothing is deleted.

The gate holds a finished scheduled video instead of queuing it when it has rights blockers or looks like filler
(offline generic template script, too little narration, failed visuals). A held run can be released by you.
"""

from __future__ import annotations

import json
import time

from .config import Settings
from .db import session
from .repository import JobRepo

KEY = "agent_state"
MODES = ("running", "paused", "stopped")


class AgentError(ValueError):
    pass


def state(settings: Settings) -> dict:
    with session(settings) as c:
        r = c.execute(
            "SELECT value, updated_at FROM app_settings WHERE key=?", (KEY,)
        ).fetchone()
    d = json.loads(r["value"]) if r else {}
    return {
        "mode": d.get("mode", "running"),
        "reason": d.get("reason", ""),
        "since": r["updated_at"] if r else None,
    }


def _put(settings: Settings, mode: str, reason: str) -> None:
    with session(settings) as c:
        c.execute(
            "INSERT INTO app_settings (key, value, secret, updated_at) VALUES (?,?,0,?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
            (KEY, json.dumps({"mode": mode, "reason": reason[:300]}), time.time()),
        )


def can_generate(settings: Settings) -> bool:
    return state(settings)["mode"] == "running"


def can_publish(settings: Settings) -> bool:
    return state(settings)["mode"] != "stopped"


def set_mode(settings: Settings, mode: str, reason: str = "") -> dict:
    if mode not in MODES:
        raise AgentError("Mode must be running, paused or stopped")
    effects: dict = {}
    _put(settings, mode, reason)
    if mode == "stopped":
        effects = emergency_effects(settings)
        from . import master

        effects |= master.on_emergency_stop(settings)
    return state(settings) | {"effects": effects}


def emergency_effects(settings: Settings) -> dict:
    """Cancel scheduled renders that have not finished and ask in-progress uploads to stop. Nothing is deleted."""
    repo = JobRepo(settings)
    cancelled = 0
    with session(settings) as c:
        rows = c.execute(
            "SELECT id, job_id FROM schedule_runs WHERE status IN ('pending','generating') AND job_id != ''"
        ).fetchall()
    for r in rows:
        job = repo.get(r["job_id"])
        if job and job["status"] in ("queued", "running"):
            repo.request_cancel(job["id"])
            cancelled += 1
        with session(settings) as c:
            c.execute(
                "UPDATE schedule_runs SET status='cancelled', message='Emergency stop', updated_at=? WHERE id=?",
                (time.time(), r["id"]),
            )
    from .publish import service

    uploads = 0
    with session(settings) as c:
        up = [
            x["id"]
            for x in c.execute(
                "SELECT id FROM publish_jobs WHERE status='uploading'"
            ).fetchall()
        ]
    for pid in up:
        try:
            service.cancel(settings, pid)
            uploads += 1
        except service.PublishError:
            pass  # already on the platform: nothing to cancel here
    return {"renders_cancelled": cancelled, "uploads_cancel_requested": uploads}


# ------------------------------------------------------------------ quality gate
MIN_WORDS_PER_10S = {"en": 12, "km": 0}
MIN_CHARS_PER_10S_KM = 45


def quality_issues(job: dict) -> list[str]:
    res = job.get("result") or {}
    sb = res.get("storyboard") or {}
    issues = []
    if sb.get("source") == "template":
        issues.append(
            "Offline generic template script (no facts): write or generate a real script"
        )
    script = " ".join(sc.get("narration", "") for sc in sb.get("scenes", [])).strip()
    lang = sb.get("lang") or (job.get("params") or {}).get("lang", "en")
    secs = float((job.get("params") or {}).get("seconds") or 30)
    if not script:
        issues.append("No narration")
    elif lang == "km":
        if len(script) < MIN_CHARS_PER_10S_KM * secs / 10 * 0.5:
            issues.append("Very little narration for the length")
    elif len(script.split()) < MIN_WORDS_PER_10S["en"] * secs / 10 * 0.5:
        issues.append("Very little narration for the length")
    notes = " ".join(res.get("notes") or [])
    if "AI script failed" in notes or "No text AI available" in notes:
        if (
            "Offline generic template script (no facts): write or generate a real script"
            not in issues
        ):
            issues.append("Text AI was unavailable and the offline template was used")
    return issues


def empty_backgrounds(job: dict) -> list[str]:
    """Scenes for which no fitting picture was found. A coloured background with text is not a finished video (seen 2026-12-17)."""
    if ((job.get("params") or {}).get("visuals") or {}).get("source") == "template":
        return []  # chosen on purpose
    rows = ((job.get("result") or {}).get("auto") or {}).get("visuals") or []
    empty = [str(i + 1) for i, r in enumerate(rows) if r.get("source") == "template"]
    out = [f"No fitting picture for scene {', '.join(empty)} of {len(rows)} (only a coloured background): add pictures in the editor, or release it"] if empty else []
    made = [str(i + 1) for i, r in enumerate(rows) if str(r.get("source") or "").startswith("ai:")]
    if made:  # the small local image model paints odd food, hands and signs that a checking model can miss (seen 2026-12-17)
        out.append(f"AI pictures in scene {', '.join(made)}: look at them before this video is released")
    return out


def gate(settings: Settings, job: dict, file: str = "reel.mp4") -> list[str]:
    """Reasons to hold a scheduled video instead of queuing posts (empty = OK)."""
    from .assistant import rights

    out = quality_issues(job) + empty_backgrounds(job)
    try:
        out += rights.blockers(
            settings, job["id"], file, include_review=False
        )  # language check happens at approval
    except Exception as e:  # noqa: BLE001 - a check failure must hold, never pass
        out.append(f"Rights check failed: {e}")
    return out


def status(settings: Settings) -> dict:
    from . import scheduler

    st = state(settings)
    with session(settings) as c:
        held = [
            dict(r)
            for r in c.execute(
                "SELECT * FROM schedule_runs WHERE status='held' ORDER BY slot_at DESC LIMIT 50"
            ).fetchall()
        ]
        today = scheduler._generated_today(c, settings)
        queued = c.execute(
            "SELECT COUNT(*) FROM publish_jobs WHERE status IN ('queued','retry') AND approved_at IS NOT NULL"
        ).fetchone()[0]
        waiting = c.execute(
            "SELECT COUNT(*) FROM publish_jobs WHERE status='awaiting_approval'"
        ).fetchone()[0]
    scheds = scheduler.list_schedules(settings)
    return st | {
        "held": held,
        "generated_today": today,
        "daily_limit": settings.daily_video_limit,
        "timezone": settings.app_timezone,
        "schedules": {
            "total": len(scheds),
            "enabled": sum(1 for s in scheds if s["enabled"]),
        },
        "publish": {
            "approved_waiting_to_upload": queued,
            "awaiting_your_approval": waiting,
        },
        "auto_publish": settings.auto_publish_enabled
        and not settings.require_publish_approval,
    }


def release(settings: Settings, rid: str) -> dict:
    """You reviewed a held video: create its publish jobs (still awaiting approval)."""
    from . import scheduler

    with session(settings) as c:
        r = c.execute("SELECT * FROM schedule_runs WHERE id=?", (rid,)).fetchone()
    if not r or r["status"] != "held":
        raise AgentError("Only held runs can be released")
    scheduler._set_run(settings, rid, status="generating", message="Released by you")
    scheduler._advance(settings, time.time(), skip_gate={rid})
    with session(settings) as c:
        return dict(
            c.execute("SELECT * FROM schedule_runs WHERE id=?", (rid,)).fetchone()
        )
