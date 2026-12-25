"""Development Mode: how far into a film dubbing work may go before the owner has approved the quality.

It is on for every movie project until the owner turns it off. Translation, voices and renders then stop after the third episode, and never go further
than ``MINUTES``. The check stands in the jobs themselves, so a job queued earlier, a schedule and a restart are held back too."""

from __future__ import annotations

import json
import math
import time

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, StrictBool

from ..config import Settings, get_settings
from ..context import JobContext
from ..db import session
from ..media.ffmpeg import media_info
from ..providers import ProviderError
from .movie_dubbing import Id, load_memory, owner

EPISODES = 3
MINUTES = 35
STOP = f"Development Mode is on: only episodes 1 to {EPISODES} may be worked on. The owner can turn on Production Mode for this film."
router = APIRouter(prefix="/api/assistant/dubbing-projects")


def until(s: Settings, pid: str | None) -> float:
    """Seconds into the film that may be worked on. Endless in Production Mode."""
    if pid and load_memory(s, pid).production:
        return math.inf
    limit = MINUTES * 60.0
    if pid:
        with session(s) as db:
            row = db.execute("SELECT document FROM episode_plans WHERE project=? ORDER BY updated DESC LIMIT 1", (pid,)).fetchone()
        parts = json.loads(row[0])["parts"] if row else []
        if len(parts) > EPISODES:
            limit = min(limit, parts[EPISODES - 1]["end"])
    return limit


def allowed(s: Settings, pid: str | None, cues: list, wanted: set[str]) -> set[str]:
    """Ids of the lines a job may touch. Lines asked for by name beyond the limit are refused, a whole film is worked on up to the limit."""
    end = until(s, pid)
    inside = {c.id for c in cues if c.start < end}
    if wanted and not wanted & inside:
        raise ProviderError(STOP)
    return inside


def check_render(ctx: JobContext) -> None:
    end = until(ctx.settings, ctx.params.get("project_id"))
    if math.isinf(end):
        return
    window = ctx.params.get("window")
    if window:
        if window[1] > end + 1:
            raise ProviderError(STOP)
    elif media_info(ctx.asset_path(ctx.params["asset_id"], "video")[1]).duration > MINUTES * 60:
        raise ProviderError(STOP)


class Mode(BaseModel):
    model_config = ConfigDict(extra="forbid")
    production: StrictBool
    approved: StrictBool = False


@router.get("/{pid}/mode")
def read(pid: Id) -> dict:
    s = get_settings()
    end = until(s, pid)
    return {"production": math.isinf(end), "until": None if math.isinf(end) else end, "episodes": EPISODES}


@router.put("/{pid}/mode")
def change(pid: Id, b: Mode) -> dict:
    s = get_settings()
    if b.production and not b.approved:
        raise HTTPException(403, "Confirm that you listened to the test episodes and accept their quality")
    movie = load_memory(s, pid)
    with session(s) as db:  # the only place that writes this; a saved document keeps the value (movie_dubbing.save_project)
        changed = db.execute(
            "UPDATE dub_projects SET document=json_set(document,'$.production',json(?),'$.revision',revision+1),revision=revision+1,updated=? WHERE id=? AND owner=? AND revision=?",
            ("true" if b.production else "false", time.time(), pid, owner(), movie.revision),
        ).rowcount
    if not changed:
        raise HTTPException(409, "Newer changes exist. Reopen the project.")
    revision = movie.revision + 1
    return read(pid) | {"revision": revision}
