"""Project permissions: what the owner allowed for one film. Asked once, saved, and checked by the backend before every step.

``media``  work on the film: picture, sound and performances.
``cloud``  the dialogue of the film may go to Google Gemini.
``speech`` the Khmer lines may go to the free online voices (Edge).

A permission belongs to the film file it was given for. Another file needs a new answer. A project without a record has no permission.
Copying a person's voice (``consent`` of a voice preset) and publishing (rights and Telegram approval) are never part of this."""

from __future__ import annotations

import json
import time
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, StrictBool

from .. import owner as studio_owner
from ..config import Settings, get_settings
from ..db import immediate, session
from ..repository import JobRepo
from .movie_dubbing import Id, owner

Kind = Literal["media", "cloud", "speech"]
KINDS: tuple[Kind, ...] = ("media", "cloud", "speech")
NAMES = {"media": "work on this movie", "cloud": "send its dialogue to Google Gemini", "speech": "send its Khmer lines to the online voices"}
# Every job kind that works on a film project. episode_plan only finds places to cut and stays as it was.
JOBS = ("anime_dub", "analyze", "anime_auto", "anime_voices", "anime_tracks", "translate", "translate_draft", "dub_director", "dub_voices", "dub_cast", "dub_times", "dub_people",
        "episode_cut", "episode_text", "episode_look")
router = APIRouter(prefix="/api/assistant/dubbing-projects")


def _source(s: Settings, db, pid: str) -> tuple[str, str] | None:  # type: ignore[no-untyped-def]
    """(asset, fingerprint) of the film as it is now. None: no such project."""
    row = db.execute("SELECT json_extract(document,'$.asset_id') FROM dub_projects WHERE id=?", (pid,)).fetchone()
    if not row:
        return None
    asset = db.execute("SELECT filename,sha256 FROM assets WHERE id=?", (row[0],)).fetchone()
    if not asset:
        return row[0], ""
    try:
        size = (s.assets_dir / row[0] / asset["filename"]).stat().st_size
    except OSError:
        size = -1
    return row[0], f"{row[0]}:{asset['sha256']}:{size}"


def states(s: Settings, pid: str) -> dict[str, dict]:
    """state: granted, missing, revoked or changed (given for another film file)."""
    with session(s) as db:
        source = _source(s, db, pid)
        rows = db.execute("SELECT kind,source,granted,revoked FROM dub_permissions WHERE project=? ORDER BY granted", (pid,)).fetchall()
    last = {r["kind"]: r for r in rows}
    out = {}
    for kind in KINDS:
        r = last.get(kind)
        if not r or not source:
            state = "missing"
        elif r["revoked"] is not None:
            state = "revoked"
        else:
            state = "granted" if source[1] and r["source"] == source[1] else "changed"
        out[kind] = {"state": state, "granted": r["granted"] if r else None, "revoked": r["revoked"] if r else None}
    return out


def granted(s: Settings, pid: str | None, kind: Kind) -> bool:
    return bool(pid) and states(s, pid)[kind]["state"] == "granted"  # type: ignore[arg-type]


def require(s: Settings, pid: str | None, *kinds: Kind) -> None:
    """Does nothing without a project: an unsaved draft confirms every request itself."""
    if not pid:
        return
    now = states(s, pid)
    for kind in kinds:
        if now[kind]["state"] != "granted":
            why = "The original movie changed. " if now[kind]["state"] == "changed" else ""
            raise HTTPException(403, f"{why}Project permission needed: {NAMES[kind]}. Confirm it once under Project permissions.")


def needs(kind: str, p: dict) -> tuple[Kind, ...]:
    """The permissions one job uses."""
    if kind not in JOBS:
        return ()
    cloud = (kind in ("dub_director", "episode_text", "translate_draft") or kind == "anime_auto" and p.get("translate") or kind == "dub_people" and p.get("cloud")
             or kind == "anime_dub" and p.get("allow_shortening"))
    speech = kind in ("dub_voices", "dub_director") and p.get("online_voice")
    if kind == "anime_dub" and p.get("online_voice"):
        speech = any(x.get("voice") and not x.get("preset") and not x.get("recording") for x in p.get("lines") or [])
    if kind == "translate" and p.get("audio", "dub") in ("dub", "replace"):
        cloud = p.get("target_lang") == "km" and not p.get("measure_only")  # a line that is too long is shortened by Gemini
        speech = any((x.get("text") or "").strip() and not x.get("recording") and len(x.get("cast") or p.get("preset_id") or "") != 32 for x in p.get("segments") or [])
    return ("media", *(("cloud",) if cloud else ()), *(("speech",) if speech else ()))


def project_of(params: dict) -> str | None:
    return params.get("project_id") or params.get("permission_project")


def check_job(s: Settings, kind: str, params: dict) -> None:
    """Called where a job is created and again where it starts, so an old, queued or scheduled job cannot pass either."""
    if used := needs(kind, params):
        require(s, project_of(params), *used)


# --- API ------------------------------------------------------------------------------------------------------------------


class Confirm(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirmed: StrictBool


def _mine(s: Settings, pid: str) -> None:
    with session(s) as db:
        if not db.execute("SELECT 1 FROM dub_projects WHERE id=? AND owner=?", (pid, owner())).fetchone():
            raise HTTPException(404, "Movie project unavailable")


@router.get("/all/permissions")
def everything() -> list[dict]:
    """All films of the owner, for the settings page."""
    s = get_settings()
    with session(s) as db:
        rows = db.execute("SELECT id,title FROM dub_projects WHERE owner=? ORDER BY updated DESC", (owner(),)).fetchall()
    return [{"id": r["id"], "title": r["title"], "items": states(s, r["id"])} for r in rows]


@router.get("/{pid}/permissions")
def read(pid: Id) -> dict:
    s = get_settings()
    _mine(s, pid)
    with session(s) as db:
        history = [dict(r) for r in db.execute("SELECT kind,granted,revoked FROM dub_permissions WHERE project=? ORDER BY granted DESC LIMIT 30", (pid,))]
    return {"items": states(s, pid), "history": history}


@router.put("/{pid}/permissions/{kind}")
def grant(pid: Id, kind: Kind, b: Confirm) -> dict:
    if not b.confirmed:
        raise HTTPException(403, "Confirm the permission")
    s = get_settings()
    _mine(s, pid)
    if states(s, pid)[kind]["state"] == "granted":
        return read(pid)
    with session(s) as db, immediate(db):
        source = _source(s, db, pid)
        if not source or not source[1]:
            raise HTTPException(409, "The movie of this project is missing")
        now = time.time()
        db.execute("UPDATE dub_permissions SET revoked=? WHERE project=? AND kind=? AND revoked IS NULL", (now, pid, kind))
        db.execute("INSERT INTO dub_permissions(project,kind,asset,source,owner,granted) VALUES(?,?,?,?,?,?)", (pid, kind, source[0], source[1], studio_owner.actor.get(), now))
    return read(pid)


@router.delete("/{pid}/permissions/{kind}")
def revoke(pid: Id, kind: Kind) -> dict:
    """Takes a permission back. Work that uses it is put on hold; finished films, voices and texts stay."""
    s = get_settings()
    _mine(s, pid)
    now = time.time()
    held, stop = 0, []
    with session(s) as db, immediate(db):
        db.execute("UPDATE dub_permissions SET revoked=? WHERE project=? AND kind=? AND revoked IS NULL", (now, pid, kind))
        rows = db.execute(f"""SELECT id,kind,params FROM jobs WHERE status IN ('queued','running') AND cancel_requested=0 AND kind IN ({",".join("?" * len(JOBS))})
            AND ? IN (json_extract(params,'$.project_id'), json_extract(params,'$.permission_project'))""", (*JOBS, pid)).fetchall()
        for job in rows:
            params = json.loads(job["params"])
            if kind not in needs(job["kind"], params):
                continue
            held += 1
            if params.get("project_id"):
                db.execute("UPDATE jobs SET not_before=?,message='Paused: a project permission was taken back',updated_at=? WHERE id=?", (JobRepo.HOLD_UNTIL, now, job["id"]))
            else:  # these short jobs have no pause
                stop.append(job["id"])
    for jid in stop:
        JobRepo(s).request_cancel(jid)
    return read(pid) | {"held": held}
