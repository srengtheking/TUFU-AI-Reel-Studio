"""HTTP routes for the Master Agent (control center, setup wizard, decisions, notifications, daily reports),
the Payout Center and database backups."""

from __future__ import annotations

import re
import sqlite3
import time

from fastapi import APIRouter, HTTPException, Path, Query
from pydantic import BaseModel, Field

from . import agent, master
from .assistant import payouts
from .config import get_settings
from .providers import ProviderError

router = APIRouter()
ID = r"^[0-9a-f]{32}$"


def _err(e: Exception) -> HTTPException:
    return HTTPException(400, str(e))


# ------------------------------------------------------------------ Master Agent
@router.get("/api/master")
def master_status() -> dict:
    return master.status(get_settings())


@router.get("/api/master/config")
def master_config() -> dict:
    return master.config(get_settings()).model_dump()


@router.put("/api/master/config")
def master_config_put(b: master.MasterConfig) -> dict:
    s = get_settings()
    b.enabled = master.config(s).enabled  # starting/stopping goes through /start and /stop (readiness checks)
    return master.save_config(s, b, "saved by you").model_dump()


@router.get("/api/master/readiness")
def master_readiness() -> dict:
    return master.readiness(get_settings())


class StartIn(BaseModel):
    reason: str = Field(default="", max_length=300)


@router.post("/api/master/start")
def master_start(b: StartIn) -> dict:
    s = get_settings()
    try:
        cfg = master.enable(s, True)
    except master.MasterError as e:
        raise _err(e) from e
    if agent.state(s)["mode"] != "running":
        agent.set_mode(s, "running", b.reason or "Started from the AI Master Agent page")
    run = master.start_run(s)
    return {"config": cfg, "run_created": run["day"] if run else None}


@router.post("/api/master/stop")
def master_stop() -> dict:
    """Turn the Master Agent off (no new daily runs or tasks). Use the emergency stop for everything at once."""
    return {"config": master.enable(get_settings(), False)}


class ModeIn(BaseModel):
    mode: str = Field(pattern=r"^(running|paused|stopped)$")
    reason: str = Field(default="", max_length=300)


@router.post("/api/master/state")
def master_state(b: ModeIn) -> dict:
    """Pause / resume / emergency stop (shared with schedules and the publisher)."""
    s = get_settings()
    out = agent.set_mode(s, b.mode, b.reason)
    master.decide(s, "system", b.mode, f"Agent state set to {b.mode}" + (f": {b.reason}" if b.reason else ""))
    return out


@router.post("/api/master/run-now")
def master_run_now() -> dict:
    """Create the next daily run now (same rules as the automatic one: one run per day)."""
    s = get_settings()
    if not master.config(s).enabled:
        raise HTTPException(400, "Start the agent first")
    r = master.start_run(s)
    return {"created": r["day"] if r else None, "note": "" if r else "A run for the next day with free slots already exists"}


@router.get("/api/master/runs")
def master_runs() -> list[dict]:
    return master.runs(get_settings())


@router.get("/api/master/runs/{rid}")
def master_run(rid: str = Path(pattern=ID)) -> dict:
    r = master.get_run(get_settings(), rid)
    if not r:
        raise HTTPException(404, "Run not found")
    return r


@router.post("/api/master/tasks/{tid}/{action}")
def master_task(tid: str = Path(pattern=ID), action: str = Path(pattern=r"^(release|skip|retry)$")) -> dict:
    s = get_settings()
    fn = {"release": master.release, "skip": master.skip_task, "retry": master.retry_task}[action]
    try:
        return fn(s, tid)
    except master.MasterError as e:
        raise _err(e) from e


@router.get("/api/master/decisions")
def master_decisions(limit: int = Query(default=100, ge=1, le=500), run_id: str = Query(default="", pattern=r"^([0-9a-f]{32})?$")) -> list[dict]:
    return master.decisions(get_settings(), limit, run_id)


@router.get("/api/notifications")
def notes(unread: bool = False) -> dict:
    s = get_settings()
    items = master.notifications(s, unread_only=unread)
    return {"items": items, "unread": sum(1 for n in items if not n["read_at"])}


@router.post("/api/notifications/read")
def notes_read(id: str = Query(default="", pattern=r"^([0-9a-f]{32})?$")) -> dict:  # noqa: A002
    return {"marked": master.mark_read(get_settings(), id or None)}


@router.get("/api/reports/daily")
def daily_reports() -> list[dict]:
    return master.reports(get_settings())


class ReportIn(BaseModel):
    day: str = Field(default="", pattern=r"^(\d{4}-\d{2}-\d{2})?$")


@router.post("/api/reports/daily")
def daily_report_build(b: ReportIn) -> dict:
    return master.build_daily_report(get_settings(), b.day or None)


# ------------------------------------------------------------------ Payout Center
@router.get("/api/payouts")
def payout_center() -> dict:
    return payouts.center(get_settings())


@router.put("/api/payouts/profile")
def payout_profile(b: payouts.ProfileIn) -> dict:
    try:
        return payouts.save_profile(get_settings(), b)
    except ProviderError as e:
        raise _err(e) from e


@router.delete("/api/payouts/profile/{pid}")
def payout_profile_delete(pid: str = Path(pattern=ID)) -> dict:
    if not payouts.delete_profile(get_settings(), pid):
        raise HTTPException(404, "Not found")
    return {"deleted": pid}


@router.post("/api/payouts", status_code=201)
def payout_add(b: payouts.PayoutIn) -> dict:
    try:
        return payouts.add_payout(get_settings(), b)
    except ProviderError as e:
        raise _err(e) from e


@router.put("/api/payouts/{pid}")
def payout_update(b: payouts.PayoutIn, pid: str = Path(pattern=ID)) -> dict:
    try:
        return payouts.update_payout(get_settings(), pid, b)
    except ProviderError as e:
        raise HTTPException(404 if "not found" in str(e) else 400, str(e)) from e


@router.delete("/api/payouts/{pid}")
def payout_delete(pid: str = Path(pattern=ID)) -> dict:
    if not payouts.delete_payout(get_settings(), pid):
        raise HTTPException(404, "Not found")
    return {"deleted": pid}


# ------------------------------------------------------------------ backups (database only; restore is manual)
BACKUP_RE = re.compile(r"^tufu-\d{8}-\d{6}\.db$")


@router.get("/api/backups")
def backups() -> dict:
    s = get_settings()
    d = s.data_dir / "backups"
    items = sorted(({"name": p.name, "bytes": p.stat().st_size, "created_at": p.stat().st_mtime} for p in d.glob("tufu-*.db")
                    if BACKUP_RE.match(p.name)), key=lambda x: -x["created_at"]) if d.exists() else []
    return {"folder": "data/backups", "items": items,
            "note": "A backup copies the database (jobs, settings, plans, ledger, encrypted account tokens). Videos stay in data/jobs; "
                    "back up the whole data folder including data/secret.key for a full copy. Restore: stop the studio, copy a backup "
                    "over data/studio.db (keep the current file first), start again."}


@router.post("/api/backups", status_code=201)
def backup_create() -> dict:
    s = get_settings()
    d = s.data_dir / "backups"
    d.mkdir(parents=True, exist_ok=True)
    name = time.strftime("tufu-%Y%m%d-%H%M%S.db")
    dest = d / name
    src = sqlite3.connect(s.db_path)
    try:
        out = sqlite3.connect(dest)
        try:
            src.backup(out)  # consistent online copy (SQLite backup API)
        finally:
            out.close()
    finally:
        src.close()
    old = sorted((p for p in d.glob("tufu-*.db") if BACKUP_RE.match(p.name)), key=lambda p: p.stat().st_mtime)
    for p in old[:-20]:  # keep the 20 newest automatic/manual backups
        p.unlink(missing_ok=True)
    master.decide(s, "system", "backup", f"Database backup created: {name}")
    return {"name": name, "bytes": dest.stat().st_size}


# ------------------------------------------------------------------ supervisor, production trial, quality control
@router.get("/api/supervisor")
def supervisor_status() -> dict:
    from . import supervisor

    return supervisor.status(get_settings())


@router.post("/api/supervisor/check")
def supervisor_check() -> dict:
    from . import supervisor

    return supervisor.check(get_settings(), deep_db=True)


@router.get("/api/trial")
def trial_report() -> dict:
    from . import trial

    return trial.report(get_settings())


@router.post("/api/trial/start")
def trial_start() -> dict:
    from . import trial

    return trial.start(get_settings(), "web")


@router.post("/api/trial/stop")
def trial_stop() -> dict:
    from . import trial

    return trial.stop(get_settings(), "web")


@router.get("/api/qc/{job_id}")
def qc_report(job_id: str, file: str = "reel.mp4", refresh: bool = False) -> dict:
    from . import qc

    if not job_id.isalnum() or "/" in file or "\\" in file or ".." in file:
        raise HTTPException(400, "Invalid video reference")
    try:
        return qc.inspect(get_settings(), job_id, file, refresh=refresh) | {"history": qc.history(get_settings(), job_id)}
    except qc.QCError as e:
        raise HTTPException(404, str(e)) from e
