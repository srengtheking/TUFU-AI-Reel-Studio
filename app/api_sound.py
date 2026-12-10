"""AI Sound Director API: run the sound design of a storyboard (job ``sound_design``), read and edit each scene's
sound plan (tracks, volumes, mute/solo, effect timing and replacement), regenerate dialogue/music/effects, and fetch
the stems, waveforms and mixes. Lip-sync and audio-model status for the future GPU computer."""

from __future__ import annotations

import re

from fastapi import APIRouter, HTTPException
from fastapi import Path as P
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from .api import job_out
from .api_movies import PID, _movie_busy, _project, _storyboard
from .config import get_settings
from .repository import JobRepo
from .sound import director, synth
from .sound.plan import TRACKS

router = APIRouter()
FILE_RE = re.compile(r"^(dialogue|narration|music|ambience|sfx|foley|mix)\.(wav|png)$")
EVENT_KINDS = sorted(set(synth.ONE_SHOTS) | {"footsteps", "running"})


class SoundIn(BaseModel):
    quality: str = Field(default="preview", pattern=r"^(preview|final)$")
    source: str = Field(default="stills", pattern=r"^(stills|real)$")
    seqs: list[int] | None = Field(default=None, max_length=200)
    reset: bool = False  # forget the owner's edits and plan again automatically


def _start(pid: str, version: int, params: dict, title: str) -> dict:
    if busy := _movie_busy(pid):
        raise HTTPException(409, f"Another storyboard or render job is still running ({busy})")
    s = get_settings()
    job = JobRepo(s).create("sound_design", {"project_id": pid, "version": version} | params, title=title)
    from .moviestudio import storyboard

    storyboard.save(s, pid, version, job_id=job["id"])
    return job_out(job) | {"version": version}


@router.post("/api/movie-projects/{pid}/storyboards/{version}/sound", status_code=202)
def run_sound(b: SoundIn, pid: str = PID, version: int = P(ge=1)) -> dict:
    p = _project(pid)
    _storyboard(pid, version)
    return _start(pid, version, b.model_dump(), f"Sound design v{version}: {p['title'] or p['idea'][:60]}")


def _base(pid: str, version: int, seq: int) -> str:
    return f"/api/movie-projects/{pid}/storyboards/{version}/sound/{seq}/files/"


@router.get("/api/movie-projects/{pid}/storyboards/{version}/sound")
def get_sound(pid: str = PID, version: int = P(ge=1)) -> dict:
    _storyboard(pid, version)
    s = get_settings()
    scenes = director.all_for(s, pid, version)
    out = []
    for seq, rec in sorted(scenes.items()):
        files = rec["result"].get("files") or {}
        urls = {k: _base(pid, version, seq) + v for k, v in files.items()} | {
            f"{k}_wave": _base(pid, version, seq) + v.replace(".wav", ".png") for k, v in files.items()}
        out.append({"seq": seq, **rec, "urls": urls})
    return {"scenes": out, "tracks": list(TRACKS), "event_kinds": EVENT_KINDS, "moods": list(synth.MOODS),
            "ambience_kinds": list(synth.AMBIENCE_KINDS)}


@router.get("/api/movie-projects/{pid}/storyboards/{version}/sound/{seq}/files/{name}")
def sound_file(name: str, pid: str = PID, version: int = P(ge=1), seq: int = P(ge=0)) -> FileResponse:
    if not FILE_RE.fullmatch(name):
        raise HTTPException(404, "File not found")
    f = director.scene_dir(get_settings(), pid, version, seq) / name
    if not f.is_file():
        raise HTTPException(404, "File not found")
    return FileResponse(f, media_type="image/png" if name.endswith(".png") else "audio/wav")


class TrackIn(BaseModel):
    gain_db: float = Field(default=0.0, ge=-60, le=12)
    mute: bool = False
    solo: bool = False


class EventIn(BaseModel):
    id: str = Field(pattern=r"^e[0-9]{1,4}$")
    kind: str
    start: float = Field(ge=0, le=3600)
    duration: float | None = Field(default=None, gt=0, le=600)  # trim (one-shots) or length (footsteps)
    gain_db: float = Field(default=-6.0, ge=-60, le=12)
    pan: float = Field(default=0.0, ge=-1, le=1)
    mute: bool = False


class PlanEdit(BaseModel):
    tracks: dict[str, TrackIn] | None = None
    events: list[EventIn] | None = Field(default=None, max_length=200)
    music_mood: str | None = None
    ambience: list[str] | None = Field(default=None, max_length=4)


def _rec(pid: str, version: int, seq: int) -> dict:
    rec = director.get(get_settings(), pid, version, seq)
    if not rec:
        raise HTTPException(404, "This scene has no sound design yet: run the AI Sound Director first")
    return rec


@router.put("/api/movie-projects/{pid}/storyboards/{version}/sound/{seq}")
def edit_sound(b: PlanEdit, pid: str = PID, version: int = P(ge=1), seq: int = P(ge=0)) -> dict:
    """Save the owner's edits (kept on later automatic runs until reset). Apply with 'Mix again'."""
    rec = _rec(pid, version, seq)
    plan = rec["plan"]
    if b.tracks:
        for t, v in b.tracks.items():
            if t not in TRACKS:
                raise HTTPException(422, f"unknown track {t}")
            plan["tracks"][t] = v.model_dump()
    if b.events is not None:
        old = {e["id"]: e for e in plan.get("events") or []}
        new = []
        for e in b.events:
            if e.kind not in EVENT_KINDS:
                raise HTTPException(422, f"unknown sound effect {e.kind}")
            base = old.get(e.id) or {"track": "foley" if e.kind in ("footsteps", "running", "gasp", "sigh", "breathing", "heartbeat") else "sfx",
                                     "why": "added by you", "seed": abs(hash((pid, seq, e.id))) % 2**31}
            if e.id in old and old[e.id]["kind"] != e.kind:  # replaced effect
                base = base | {"why": f"replaced ({old[e.id]['kind']} → {e.kind})"}
            new.append(base | e.model_dump())
        plan["events"] = new
    if b.music_mood is not None:
        if b.music_mood not in synth.MOODS and b.music_mood != "none":
            raise HTTPException(422, "unknown music mood")
        plan["music"]["mood"] = b.music_mood
    if b.ambience is not None:
        if any(k not in synth.AMBIENCE_KINDS for k in b.ambience):
            raise HTTPException(422, "unknown ambience")
        old_l = {x["kind"]: x for x in plan.get("ambience") or []}
        plan["ambience"] = [old_l.get(k) or {"kind": k, "gain_db": -2.0} for k in b.ambience]
    plan["edited"] = True
    director.save(get_settings(), pid, version, seq, plan, edited=True)
    return {"seq": seq, "plan": plan, "edited": True}


class RegenIn(BaseModel):
    what: str = Field(pattern=r"^(dialogue|music|sfx|automix)$")
    line: int | None = Field(default=None, ge=0, le=200)
    event: str | None = Field(default=None, pattern=r"^e[0-9]{1,4}$")
    quality: str = Field(default="preview", pattern=r"^(preview|final)$")
    source: str = Field(default="stills", pattern=r"^(stills|real)$")


@router.post("/api/movie-projects/{pid}/storyboards/{version}/sound/{seq}/regenerate", status_code=202)
def regenerate(b: RegenIn, pid: str = PID, version: int = P(ge=1), seq: int = P(ge=0)) -> dict:
    """Targeted regeneration: one dialogue line (new VoxCPM2 take, fitted to its timing), the music (new variation), one
    effect (new variation) or an automatic re-mix (default volumes, edits to effects kept)."""
    from .sound.plan import DEFAULT_GAIN, DUCK_DB

    rec = _rec(pid, version, seq)
    plan = rec["plan"]
    if b.what == "dialogue":
        if b.line is None or b.line >= len(plan["dialogue"]):
            raise HTTPException(422, "choose a dialogue line")
        d = plan["dialogue"][b.line]
        if d.get("voice") != "saved VoxCPM2 voice":
            raise HTTPException(409, "Only lines spoken by a saved VoxCPM2 voice can be regenerated (Edge voices give the same take)")
        d["seed"] = int(d.get("seed") or 0) + 1
    elif b.what == "music":
        plan["music"]["seed"] = int(plan["music"]["seed"]) + 1
    elif b.what == "sfx":
        e = next((x for x in plan.get("events") or [] if x["id"] == b.event), None)
        if not e:
            raise HTTPException(422, "choose a sound effect")
        e["seed"] = int(e["seed"]) + 1
    else:
        plan["tracks"] = {t: {"gain_db": DEFAULT_GAIN[t], "mute": False, "solo": False} for t in TRACKS}
        plan["duck_db"] = dict(DUCK_DB)
    director.save(get_settings(), pid, version, seq, plan, edited=True)
    p = _project(pid)
    return _start(pid, version, {"quality": b.quality, "source": b.source, "seqs": [seq]},
                  f"Sound ({b.what}) scene {seq} v{version}: {p['title'] or p['idea'][:40]}")


@router.get("/api/sound/models")
def sound_models() -> dict:
    """What produces the sound now, and the optional model integrations prepared for a GPU computer (not downloaded)."""
    from .sound import models

    return models.status(get_settings())
