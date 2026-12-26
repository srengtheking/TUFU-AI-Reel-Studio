"""Private dubbing documents and reusable processing records. Permissions are resolved at use time."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import time
import uuid
from typing import Annotated, Literal, Self

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .. import owner as studio_owner
from ..config import Settings, get_settings
from ..context import DUBBING_KINDS as KINDS
from ..context import JobContext
from ..db import immediate, session
from ..repository import AssetRepo, VoicePresetRepo
from .voice_director import Delivery

router = APIRouter(prefix="/api/assistant/dubbing-projects")
Id = Annotated[str, Field(pattern="^[a-f0-9]{32}$")]
Note = Annotated[str, Field(max_length=500)]
Name = Annotated[str, Field(max_length=80)]
Cast = Annotated[str, Field(pattern="^(male|female|Piseth|Sreymom|[a-f0-9]{32})?$")]


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class VoiceLink(Record):
    """A voice group of one speaker analysis that belongs to this character. Merged characters keep several."""

    analysis_id: Id
    group: int = Field(ge=1, le=256)


class Character(Record):
    id: Id
    name: Name
    identity: Note = ""
    personality: Note = ""
    relationships: Note = ""
    pronouns: Note = ""
    style: Note = ""
    emotion: Name = ""
    voice: Cast = ""
    characteristics: Note = ""
    # The vector is private to the analysis checkpoint. Never copy it to browser storage.
    analysis_id: Id | None = None
    group: int | None = Field(default=None, ge=1, le=256)
    engine: Name = ""
    links: list[VoiceLink] = Field(default_factory=list, max_length=16)
    generation: int = Field(default=0, ge=0)
    locked: bool = False  # the owner approved this voice; nothing replaces it until it is unlocked
    says: dict[Name, Name] = Field(default_factory=dict, max_length=100)  # how this character pronounces a word: written -> spoken. Comes before the film's list


class Proposal(Record):
    pace: float | None = None
    pause: float = 0
    style: Name = ""
    start: float = Field(ge=0)
    end: float = Field(gt=0)
    label: int | None = None
    confidence: float = Field(ge=0, le=1)
    pitch_hz: float | None = None
    level_db: float
    emotion: Name = ""
    inferred: bool = False


class Cue(Record):
    turns: list[Proposal] = Field(default_factory=list, max_length=32)
    id: Id
    character: Id
    start: float = Field(ge=0, le=10800)
    end: float = Field(gt=0, le=10800)
    source: str = Field(default="", max_length=2000)
    text: str = Field(default="", max_length=2000)
    emotion: Name = ""
    rate: int = Field(default=0, ge=-30, le=30)
    delivery: Delivery | None = None
    override: Cast = ""
    recording: Id | None = None
    fromVideo: bool = False
    generation: int = Field(default=0, ge=0)
    confidence: float | None = Field(default=None, ge=0, le=1)
    review: bool = True
    # The Khmer text that no second model has judged. It counts only as long as it is still the text of the line.
    unchecked: str = Field(default="", max_length=2000)

    @property
    def text_open(self) -> bool:
        return bool(self.text.strip()) and self.unchecked == self.text


class Scene(Record):
    id: Id
    start: float = Field(ge=0, le=10800)
    summary: str = Field(default="", max_length=1200)


class Movie(Record):
    title: str = Field(min_length=1, max_length=160, pattern=r"\S")
    asset_id: Id
    audio_index: int = Field(default=0, ge=0, le=63)
    bed: Id | None = None
    target: Name = "km"
    plot: str = Field(default="", max_length=4000)
    genre: Name = ""
    tone: Name = ""
    glossary: dict[Name, Note] = Field(default_factory=dict, max_length=500)
    characters: list[Character] = Field(max_length=5000)
    scenes: list[Scene] = Field(default_factory=list, max_length=5000)
    lines: list[Cue] = Field(max_length=5000)
    revision: int = Field(default=0, ge=0)
    production: bool = False  # the owner accepted the quality; until then see devmode.py

    @model_validator(mode="after")
    def validate_links(self) -> Self:
        ids = {x.id for x in self.characters}
        for collection in (self.lines, self.scenes, self.characters):
            if len({x.id for x in collection}) != len(collection):
                raise ValueError("Duplicate movie identifier")
        if any(not x.name.strip() for x in self.characters) or len(
            {x.name.strip() for x in self.characters}
        ) != len(ids):
            raise ValueError("Use distinct character names")
        for line in self.lines:
            if line.character not in ids or line.end <= line.start:
                raise ValueError("Check character and dialogue timing")
            if line.fromVideo and len(line.override) != 32:
                raise ValueError(
                    "Source references must remain linked to an explicit preset"
                )
        return self


def owner() -> int:
    uid = studio_owner.actor.get()
    if not uid:
        raise HTTPException(401, "Movie projects need the studio owner")
    return uid


def require_project(
    s: Settings, project: str | None, asset: str | None, audio_index: int | None = None
) -> None:
    if not project:
        return
    with session(s) as db:
        row = db.execute(
            "SELECT document FROM dub_projects WHERE id=? AND owner=?",
            (project, owner()),
        ).fetchone()
    if not row:
        raise HTTPException(404, "Movie project unavailable")
    doc = json.loads(row[0])
    if doc["asset_id"] != asset or (
        audio_index is not None and doc["audio_index"] != audio_index
    ):
        raise HTTPException(409, "Save this video and track as a separate project")


def require_open(s: Settings, project: str | None) -> None:
    if project:
        load_memory(s, project)


@router.get("")
def projects() -> list[dict]:
    with session(get_settings()) as db:
        return [
            dict(row)
            for row in db.execute(
                "SELECT id,title,revision,updated,json_extract(document,'$.asset_id') AS asset_id,json_extract(document,'$.audio_index') AS audio_index FROM dub_projects WHERE owner=? ORDER BY updated DESC",
                (owner(),),
            )
        ]


@router.get("/{pid}")
def open_project(pid: Id, history_only: bool = False) -> dict:
    with session(get_settings()) as db:
        column = "id" if history_only else "document"
        row = db.execute(
            f"SELECT {column} FROM dub_projects WHERE id=? AND owner=?", (pid, owner())
        ).fetchone()
        if not row:
            raise HTTPException(404, "Movie project unavailable")
        history = db.execute(
            f"""SELECT id,kind,status,progress,updated_at,not_before FROM jobs WHERE studio_user_id=?
            AND kind IN ({",".join("?" * len(KINDS))}) AND json_extract(params,'$.project_id')=?
            ORDER BY created_at DESC LIMIT 30""",
            (owner(), *KINDS, pid),
        )
        stages = db.execute(
            "SELECT stage,count(*) FROM dub_checkpoints WHERE project=? GROUP BY stage",
            (pid,),
        )
        jobs = [dict(job) for job in history]
        for job in jobs:
            job["held"] = job.pop("not_before") == 4102444800.0
        return {
            "id": pid,
            "movie": None if history_only else json.loads(row[0]),
            "jobs": jobs,
            "stages": dict(stages),
        }


@router.post("")
@router.put("/{pid}")
def save_project(movie: Movie, pid: Id | None = None) -> dict:
    s = get_settings()
    uid = owner()
    require_project(s, pid, movie.asset_id, movie.audio_index)
    assets = AssetRepo(s)
    if (assets.get(movie.asset_id) or {}).get("kind") != "video":
        raise HTTPException(422, "Choose a library video")
    for aid in {movie.bed, *(x.recording for x in movie.lines)} - {None}:
        if aid and (assets.get(aid) or {}).get("kind") != "audio":
            raise HTTPException(422, "Missing audio asset")
    analyses: dict[str, dict] = {}
    with session(s) as db:

        def analysis_of(aid: str, group: int) -> dict:
            if aid not in analyses:
                row = db.execute(
                    "SELECT payload FROM dub_checkpoints WHERE project=? AND stage='centers' AND digest=?",
                    (pid, fingerprint(aid)),
                ).fetchone()
                if not row:
                    raise HTTPException(
                        422, "Check the speaker analysis for this project"
                    )
                analyses[aid] = json.loads(row[0])
            if group > len(analyses[aid]["vectors"]):
                raise HTTPException(422, "Check the speaker group")
            return analyses[aid]

        claimed: dict[tuple[str, int], str] = {}
        for actor in movie.characters:
            if not pid:
                actor.links = []  # a copy has its own analyses
            if not actor.analysis_id or not actor.group or not pid:
                actor.analysis_id = actor.group = None
                actor.engine = ""
            else:
                actor.engine = analysis_of(actor.analysis_id, actor.group)["method"]
            for link in voice_links(actor):
                analysis_of(*link)
                if claimed.setdefault(link, actor.id) != actor.id:
                    raise HTTPException(
                        422, "One detected voice cannot belong to two characters"
                    )
    presets = VoicePresetRepo(s)
    for key in {x.voice for x in movie.characters} | {x.override for x in movie.lines}:
        if len(key) != 32:
            continue
        profile = presets.get(key)
        if (
            not profile
            or profile["engine"] != "voxcpm"
            or (profile["ref_asset_id"] and not (profile["consent"] or "").strip())
        ):
            raise HTTPException(
                422, "Choose a valid designed voice or an authorized reference"
            )
    before: dict[str, dict] = {}
    if pid:
        with session(s) as db:
            row = db.execute("SELECT json_extract(document,'$.characters') FROM dub_projects WHERE id=? AND owner=?", (pid, uid)).fetchone()
        before = {c["id"]: c for c in json.loads(row[0])} if row else {}
        for actor in movie.characters:
            old = before.get(actor.id, {})
            if old.get("locked") and actor.locked and old["voice"] != actor.voice:
                raise HTTPException(409, f"The voice of {actor.name} is locked. Unlock it first.")
    # Production Mode has one switch, which asks for the owner's approval (devmode.change). Saving a document never changes it.
    with session(s) as db:
        row = db.execute("SELECT json_extract(document,'$.production') FROM dub_projects WHERE id=? AND owner=?", (pid, uid)).fetchone() if pid else None
    movie = movie.model_copy(update={"production": bool(row and row[0])})
    revision = movie.revision + 1 if pid else 1
    body = movie.model_copy(update={"revision": revision}).model_dump_json()
    if len(body.encode()) > 32 * 1024 * 1024:
        raise HTTPException(413, "Movie document exceeds 32 MiB")
    with session(s) as db, immediate(db):
        if pid:
            changed = db.execute(
                """UPDATE dub_projects SET title=?,updated=?,revision=?,document=?
                WHERE id=? AND owner=? AND revision=?""",
                (movie.title, time.time(), revision, body, pid, uid, movie.revision),
            )
            if not changed.rowcount:
                raise HTTPException(
                    409,
                    "Newer changes exist. Reopen the project or save a separate copy.",
                )
        else:
            pid = uuid.uuid4().hex
            db.execute(
                "INSERT INTO dub_projects(id,owner,title,revision,updated,document) VALUES(?,?,?,?,?,?)",
                (pid, uid, movie.title, revision, time.time(), body),
            )
        db.executemany(
            "INSERT INTO dub_voice_log(project,character,preset,why,at) VALUES(?,?,?,'saved',?)",
            [(pid, c.id, c.voice, time.time()) for c in movie.characters if c.voice and before.get(c.id, {}).get("voice", "") != c.voice],
        )
        remember(
            db,
            pid,
            [(x.character, x.source, x.text) for x in movie.lines],
            "saved",
        )
    return {"id": pid, "revision": revision}


def fingerprint(*parts: object) -> str:
    return hashlib.sha256(
        json.dumps(parts, sort_keys=True, default=str, ensure_ascii=False).encode()
    ).hexdigest()


def voice_links(actor: Character) -> list[tuple[str, int]]:
    links = [(x.analysis_id, x.group) for x in actor.links]
    if actor.analysis_id and actor.group:
        links.insert(0, (actor.analysis_id, actor.group))
    return list(dict.fromkeys(links))


def source_key(source: str) -> str:
    """The same words with other spacing, case or closing punctuation are the same line."""
    return fingerprint(" ".join(source.casefold().split()).strip(" .!?…\"'"))


def remember(
    db: sqlite3.Connection, pid: str, rows: list[tuple[str, str, str]], origin: str
) -> None:
    """Translation memory. A text the owner saved replaces a machine draft, never the other way round."""
    now = time.time()
    verb = "INSERT OR REPLACE" if origin == "saved" else "INSERT OR IGNORE"
    db.executemany(
        f"{verb} INTO dub_translations VALUES(?,?,?,?,?,?,?)",
        [
            (pid, source_key(source), character, source, text, origin, now)
            for character, source, text in rows
            if source.strip() and text.strip()
        ],
    )


def checkpoint(
    ctx: JobContext, stage: str, digest: str, payload: dict | None = None
) -> dict | None:
    pid = getattr(ctx, "params", {}).get("project_id")
    if not pid:
        return None
    with session(ctx.settings) as db:
        uid = ctx.job.get("studio_user_id")
        if (
            not uid
            or not db.execute(
                "SELECT 1 FROM dub_projects WHERE id=? AND owner=?", (pid, uid)
            ).fetchone()
        ):
            raise PermissionError("Movie project unavailable")
        if payload is None:
            row = db.execute(
                "SELECT payload FROM dub_checkpoints WHERE project=? AND stage=? AND digest=?",
                (pid, stage, digest),
            ).fetchone()
            return json.loads(row[0]) if row else None
        db.execute(
            "INSERT OR REPLACE INTO dub_checkpoints VALUES(?,?,?,?,?)",
            (pid, stage, digest, json.dumps(payload), time.time()),
        )
    # A film takes longer than one job limit. The limit counts from the last finished piece of work.
    ctx.deadline = max(ctx.deadline, time.monotonic() + ctx.settings.job_timeout_s)
    return payload


@router.post("/{pid}/jobs/{jid}/{action}")
def control(pid: Id, jid: Id, action: Literal["pause", "resume", "retry"]) -> dict:
    from ..repository import JobRepo

    s = get_settings()
    repo = JobRepo(s)
    uid = owner()
    job = repo.get(jid)
    if (
        not job
        or job["studio_user_id"] != uid
        or job["params"].get("project_id") != pid
        or job["kind"] not in KINDS
    ):
        raise HTTPException(404, "Job unavailable")
    require_project(s, pid, job["params"].get("asset_id"))
    if action == "pause":
        with session(s) as db:
            changed = db.execute(
                """UPDATE jobs SET not_before=?,message='Pause requested',updated_at=?
                WHERE id=? AND status IN ('running','queued') AND cancel_requested=0""",
                (repo.HOLD_UNTIL, time.time(), jid),
            )
            if changed.rowcount:
                return {"id": jid}
    elif repo.retry(jid) if action == "retry" else repo.resume(jid):
        return {"id": jid}
    raise HTTPException(409, "Job state changed. Refresh the project.")


def director(movie: Movie, inputs: list[dict], start: float, history: str) -> str:
    """Restrict the Gemini request to this scene, matching terms and four prior lines."""
    scene = max(
        (x for x in movie.scenes if x.start <= start),
        key=lambda x: x.start,
        default=None,
    )
    actors = {c.name: c for c in movie.characters}
    source = " ".join(x["source"] for x in inputs).casefold()
    terms = [f"{k} = {v}" for k, v in movie.glossary.items() if k.casefold() in source]
    for line in inputs:
        actor = actors.get(line.get("who", ""))
        if actor:
            line["character_notes"] = " | ".join(
                f"{key}: {getattr(actor, key)[:120]}"
                for key in (
                    "pronouns",
                    "relationships",
                    "style",
                    "personality",
                    "identity",
                    "emotion",
                )
                if getattr(actor, key)
            )[:650]
    parts = [
        f"{movie.genre} / {movie.tone}",
        movie.plot[:360],
        scene.summary[:300] if scene else "",
        "Pronunciation: " + ", ".join(terms)[:300],
        history[-600:],
    ]
    return "\n".join(parts)[:1800]


def load_memory(s: Settings, pid: str) -> Movie:
    with session(s) as db:
        row = db.execute(
            "SELECT document FROM dub_projects WHERE id=? AND owner=?", (pid, owner())
        ).fetchone()
        if not row:
            raise HTTPException(404, "Movie project unavailable")
        return Movie.model_validate_json(row[0])


def pronunciation(text: str, glossary: dict[str, str]) -> str:
    """Apply movie readings to synthesis only. The shared Studio dictionary runs afterwards."""
    from ..lexicon import to_spoken

    entries = [
        {"term": k, "spoken": v} for k, v in glossary.items() if k.strip() and v.strip()
    ]
    return to_spoken(text, entries)[0] if entries else text


def render_memory(ctx: JobContext) -> dict:
    """Keep glossary and scene cut points stable through worker restarts."""
    pid = ctx.params["project_id"]
    if not hasattr(ctx, "movie_memory"):
        key = fingerprint(ctx.id, "glossary")
        record = checkpoint(ctx, "glossary", key)
        if record is None:
            doc = load_memory(ctx.settings, pid)
            record = {
                "terms": doc.glossary,
                "cuts": sorted({scene.start for scene in doc.scenes}),
            }
            checkpoint(ctx, "glossary", key, record)
        ctx.movie_memory = record
    return ctx.movie_memory


def spoken(ctx: JobContext, text: str) -> str:
    if (
        not getattr(ctx, "params", {}).get("project_id")
        or ctx.params.get("target_lang", "km") != "km"
    ):
        return text
    return pronunciation(text, render_memory(ctx)["terms"])
