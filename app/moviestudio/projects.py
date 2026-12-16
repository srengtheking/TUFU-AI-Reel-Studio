"""Movie projects and their screenplay versions / scenes (SQLite)."""

from __future__ import annotations

import json
import time
import uuid

from pydantic import BaseModel, Field, field_validator

from .. import languages
from ..config import Settings
from ..db import immediate, session

GENRES = (
    "fantasy",
    "adventure",
    "folklore",
    "historical",
    "documentary",
    "educational",
    "science_fiction",
    "mystery",
    "horror",
    "drama",
    "comedy",
    "children",
    "nature",
    "technology",
    "anime",
    "custom",
)
STYLES = (
    "2d_animation",
    "3d_inspired",
    "anime_inspired",
    "cinematic_illustration",
    "realistic",
    "documentary",
    "fantasy",
    "historical",
    "custom",
)
DURATIONS = (
    1,
    3,
    5,
    10,
    15,
    20,
    30,
    45,
    60,
    90,
)  # minutes offered in the wizard; custom 1..180 also accepted
STATUSES = ("draft", "writing", "screenplay", "failed", "archived")


class ProjectIn(BaseModel):
    title: str = Field(default="", max_length=200)
    idea: str = Field(min_length=5, max_length=4000)
    genre: str = Field(default="fantasy")
    lang: str = Field(default=languages.DEFAULT_CONTENT_LANGUAGE)
    audience: str = Field(default="general", max_length=200)
    minutes: float = Field(default=3, ge=1, le=180)
    style: str = Field(default="2d_animation")
    kind: str = Field(default="movie", pattern=r"^(movie|episode)$")
    universe: str = Field(
        default="", pattern=r"^[0-9a-f]{0,32}$"
    )  # share story memory with another project (series)
    season: int = Field(default=0, ge=0, le=99)
    episode: int = Field(default=0, ge=0, le=999)
    narration: bool = True
    dialogue: bool = True
    characters: list[dict] = Field(
        default_factory=list, max_length=12
    )  # optional {name, role, look, personality, voice}

    @field_validator("lang")
    @classmethod
    def _lang(cls, v: str) -> str:
        return languages.check(v, "movies", allowed=set(languages.content_languages()))

    @field_validator("genre")
    @classmethod
    def _genre(cls, v: str) -> str:
        if v not in GENRES:
            raise ValueError(f"genre must be one of {', '.join(GENRES)}")
        return v

    @field_validator("style")
    @classmethod
    def _style(cls, v: str) -> str:
        if v not in STYLES:
            raise ValueError(f"style must be one of {', '.join(STYLES)}")
        return v

    @field_validator("characters")
    @classmethod
    def _chars(cls, v: list[dict]) -> list[dict]:
        out = []
        for c in v:
            name = str(c.get("name") or "").strip()[:60]
            if name:
                out.append(
                    {
                        k: str(c.get(k) or "").strip()[:400]
                        for k in ("role", "look", "personality", "voice")
                    }
                    | {"name": name}
                )
        return out


def _row(r) -> dict:  # type: ignore[no-untyped-def]
    d = dict(r)
    d["config"] = json.loads(d.get("config") or "{}")
    return d


def create(settings: Settings, b: ProjectIn) -> dict:
    pid = uuid.uuid4().hex
    now = time.time()
    cfg = {"narration": b.narration, "dialogue": b.dialogue, "characters": b.characters}
    with session(settings) as c:
        c.execute(
            "INSERT INTO movie_projects (id, title, idea, genre, lang, audience, minutes, style, kind, universe, season, episode, status, "
            "config, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?, 'draft', ?,?,?)",
            (
                pid,
                b.title.strip(),
                b.idea.strip(),
                b.genre,
                b.lang,
                b.audience.strip(),
                b.minutes,
                b.style,
                b.kind,
                b.universe or pid,
                b.season,
                b.episode,
                json.dumps(cfg, ensure_ascii=False),
                now,
                now,
            ),
        )
    return get(settings, pid) or {}


def get(settings: Settings, pid: str) -> dict | None:
    with session(settings) as c:
        r = c.execute("SELECT * FROM movie_projects WHERE id=?", (pid,)).fetchone()
    return _row(r) if r else None


def list_projects(settings: Settings, limit: int = 100) -> list[dict]:
    with session(settings) as c:
        rows = c.execute(
            "SELECT * FROM movie_projects WHERE status!='archived' ORDER BY updated_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [_row(r) for r in rows]


def update(settings: Settings, pid: str, **fields: object) -> None:
    allowed = {
        "title",
        "status",
        "screenplay_version",
        "audience",
        "style",
        "genre",
        "minutes",
    }
    sets = {k: v for k, v in fields.items() if k in allowed}
    if not sets:
        return
    with session(settings) as c:
        c.execute(
            f"UPDATE movie_projects SET {', '.join(f'{k}=?' for k in sets)}, updated_at=? WHERE id=?",  # noqa: S608 - fixed column names
            (*sets.values(), time.time(), pid),
        )


def new_screenplay(settings: Settings, pid: str, job_id: str = "") -> int:
    """Reserve the next screenplay version (older versions are kept)."""
    now = time.time()
    with session(settings) as c, immediate(c):
        v = (
            c.execute(
                "SELECT MAX(version) FROM movie_screenplays WHERE project_id=?", (pid,)
            ).fetchone()[0]
            or 0
        ) + 1
        c.execute(
            "INSERT INTO movie_screenplays (id, project_id, version, status, job_id, created_at, updated_at) VALUES (?,?,?,?,?,?,?)",
            (uuid.uuid4().hex, pid, v, "generating", job_id, now, now),
        )
    return v


def set_job(settings: Settings, pid: str, version: int, job_id: str) -> None:
    with session(settings) as c:
        c.execute(
            "UPDATE movie_screenplays SET job_id=? WHERE project_id=? AND version=?",
            (job_id, pid, version),
        )


def save_screenplay(
    settings: Settings,
    pid: str,
    version: int,
    *,
    status: str,
    source: str = "",
    data: dict | None = None,
    notes: list[str] | None = None,
) -> None:
    with session(settings) as c:
        c.execute(
            "UPDATE movie_screenplays SET status=?, source=?, data=?, notes=?, updated_at=? WHERE project_id=? AND version=?",
            (
                status,
                source,
                json.dumps(data or {}, ensure_ascii=False),
                json.dumps(notes or [], ensure_ascii=False),
                time.time(),
                pid,
                version,
            ),
        )


def save_scenes(settings: Settings, pid: str, version: int, scenes: list[dict]) -> None:
    now = time.time()
    with session(settings) as c, immediate(c):
        c.execute(
            "DELETE FROM movie_scenes WHERE project_id=? AND version=?", (pid, version)
        )  # this version only, while it is written
        for sc in scenes:
            c.execute(
                "INSERT INTO movie_scenes (id, project_id, version, seq, act, chapter, data, edited, created_at, updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?)",
                (
                    uuid.uuid4().hex,
                    pid,
                    version,
                    sc["seq"],
                    sc.get("act", 1),
                    sc.get("chapter", 1),
                    json.dumps({k: v for k, v in sc.items() if k != "edited"}, ensure_ascii=False),
                    int(bool(sc.get("edited"))),  # a hand-edited scene stays marked when the version is saved again
                    now,
                    now,
                ),
            )


def screenplay(settings: Settings, pid: str, version: int | None = None) -> dict | None:
    with session(settings) as c:
        if version is None:
            r = c.execute(
                "SELECT * FROM movie_screenplays WHERE project_id=? ORDER BY version DESC LIMIT 1",
                (pid,),
            ).fetchone()
        else:
            r = c.execute(
                "SELECT * FROM movie_screenplays WHERE project_id=? AND version=?",
                (pid, version),
            ).fetchone()
        if not r:
            return None
        scenes = [
            json.loads(x["data"]) | {"edited": bool(x["edited"])}
            for x in c.execute(
                "SELECT data, edited FROM movie_scenes WHERE project_id=? AND version=? ORDER BY seq",
                (pid, r["version"]),
            )
        ]
    d = dict(r)
    d["data"], d["notes"] = json.loads(d["data"] or "{}"), json.loads(
        d["notes"] or "[]"
    )
    return d | {"scenes": scenes}


def versions(settings: Settings, pid: str) -> list[dict]:
    with session(settings) as c:
        return [
            dict(r)
            for r in c.execute(
                "SELECT version, status, source, job_id, created_at, updated_at FROM movie_screenplays "
                "WHERE project_id=? ORDER BY version DESC",
                (pid,),
            )
        ]


def edit_scene(
    settings: Settings, pid: str, version: int, seq: int, changes: dict
) -> dict:
    """Manual edit of one scene (narration, dialogue, title, location, visual, camera, duration). Marked as edited."""
    keys = {
        "title",
        "summary",
        "location",
        "narration",
        "narration_en",
        "dialogue",
        "characters",
        "visual",
        "camera",
        "shot",
        "lighting",
        "mood",
        "duration_s",
    }
    with session(settings) as c:
        r = c.execute(
            "SELECT data FROM movie_scenes WHERE project_id=? AND version=? AND seq=?",
            (pid, version, seq),
        ).fetchone()
        if not r:
            raise KeyError("scene not found")
        old = json.loads(r["data"])
        if "dialogue" in changes:  # keep each line's English original (the editor only sends the Khmer text)
            prev = old.get("dialogue") or []
            for i, line in enumerate(changes["dialogue"]):
                if not line.get("line_en") and i < len(prev) and prev[i].get("line_en") and prev[i].get("character") == line.get("character"):
                    line["line_en"] = prev[i]["line_en"]
        d = old | {k: v for k, v in changes.items() if k in keys}
        c.execute(
            "UPDATE movie_scenes SET data=?, edited=1, updated_at=? WHERE project_id=? AND version=? AND seq=?",
            (json.dumps(d, ensure_ascii=False), time.time(), pid, version, seq),
        )
    return d
