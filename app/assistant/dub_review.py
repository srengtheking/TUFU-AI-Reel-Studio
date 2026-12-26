"""Listening to a dubbed film line by line. The machine sorts the lines, a person decides about them.

The two are kept apart: passing the technical checks never becomes an approval, and a decision ends when the text, the voice or the
direction of its line changes."""

from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path
from typing import Annotated, Literal

import numpy as np
from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from ..config import Settings, get_settings
from ..db import session
from ..media.ffmpeg import FFmpegError, run
from . import anime
from .movie_dubbing import Id, Movie, load_memory, owner, save_project

router = APIRouter(prefix="/api/assistant/dubbing-projects")
FAILED = {"silent", "long", "synthesis", "unreadable"}
LISTEN = {"similarity", "wording", "pronunciation", "distorted", "flat", "fast", "register", "unsteady"}
CLASSES = ("failed", "review", "unverified", "repaired", "passed")


def grade(row: dict) -> str:
    """One word for what the automatic checks know about a line."""
    flags = set(row.get("flags") or [])
    if flags & FAILED:
        return "failed"
    if flags & LISTEN:
        return "review"
    if not row.get("heard"):  # the words of this take were never compared
        return "unverified"
    if row.get("selected", 1) > 1 or "rewritten" in flags:
        return "repaired"
    return "passed"


def totals(rows: list[dict]) -> dict[str, int]:
    kinds = [grade(x) for x in rows]
    return {k: kinds.count(k) for k in CLASSES}


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    verdict: Literal["accepted", "rejected", ""]
    note: str = Field(default="", max_length=500)


def renders(s: Settings, pid: str) -> list[dict]:
    """Finished copies of this project with a quality report, newest first. A film or single episodes."""
    with session(s) as db:
        rows = db.execute(
            "SELECT id,params,result,finished_at FROM jobs WHERE studio_user_id=? AND kind='anime_dub' AND status='done' AND json_extract(params,'$.project_id')=?"
            " ORDER BY created_at DESC LIMIT 80",
            (owner(), pid),
        ).fetchall()
    found = []
    for x in rows:
        result = json.loads(x["result"] or "{}")
        if (
            result.get("rendered")
            and (s.jobs_dir / x["id"] / "out" / "khmer.m4a").is_file()
        ):
            found.append(
                {
                    "id": x["id"],
                    "params": json.loads(x["params"]),
                    "lines": result["quality"]["lines"],
                    "at": x["finished_at"],
                }
            )
    return found


def newest(s: Settings, pid: str) -> dict[str, dict]:
    """The latest heard version of every line, whichever copy it is in."""
    found: dict[str, dict] = {}
    for render in renders(s, pid):
        window = render["params"].get("window") or [0, 0]
        lines = render["params"]["lines"]
        for row in render["lines"]:
            cue = lines[row["number"] - 1].get("cue_id")
            if cue and cue not in found:
                found[cue] = row | {"job": render["id"], "offset": window[0], "line": lines[row["number"] - 1]}
    return found


def measured_now(row: dict, movie: Movie, take: str | None) -> bool:
    """Whether the numbers of this copy belong to the voice the line has now. The same words spoken again are another take."""
    from .movie_director import take_input

    return take is not None and take_input(anime.Line(**row["line"]), movie.glossary) == take


def overrun(row: dict, seconds: float) -> float | None:
    """How much later (+) or earlier (-) the Khmer ends than the original speech."""
    try:
        take = row["attempts"][row["selected"] - 1]
        return round(take["seconds"] / take["speed"] - seconds, 2)
    except (KeyError, IndexError, TypeError, ZeroDivisionError):
        return None


def peaks(path: Path, begin: float, seconds: float, count: int = 160) -> list[int]:
    """Loudness of a stretch of sound in ``count`` steps, 0 to 100 (0 is 48 dB below the loudest step)."""
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-ss", f"{begin:.3f}", "-t", f"{seconds:.3f}", "-i", str(path), "-ac", "1", "-ar", "8000", "-f", "s16le", "-"],
        capture_output=True,
        timeout=60,
    ).stdout
    x = np.frombuffer(raw[: len(raw) // 2 * 2], "<i2").astype(np.float32)
    if len(x) < count:
        return []
    level = np.array([np.sqrt(np.mean(p**2)) for p in np.array_split(x, count)]) + 1
    db = 20 * np.log10(level / level.max())
    return [round(float(v)) for v in np.clip((db + 48) / 48 * 100, 0, 100)]


def pace(moments: list[float]) -> float | None:
    """Seconds per voice take, measured between the latest finished ones. Breaks between two jobs do not count."""
    gaps = sorted(
        b - a for a, b in zip(moments, moments[1:], strict=False) if 0 < b - a < 180
    )
    return sum(gaps) / len(gaps) if len(gaps) >= 5 else None


@router.get("/{pid}/status")
def status(pid: Id) -> dict:
    """Where the film stands. Only counted and measured values."""
    from .movie_director import cue_states

    s = get_settings()
    movie = load_memory(s, pid)
    states = [x["state"] for x in cue_states(s, pid, movie).values()]
    since = time.time() - 86400
    with session(s) as db:
        moments = [
            x["updated"]
            for x in db.execute(
                "SELECT updated FROM dub_takes WHERE project=? AND problem='' ORDER BY updated DESC LIMIT 60",
                (pid,),
            )
        ][::-1]
        accepted = db.execute(
            "SELECT COUNT(*) FROM dub_reviews r JOIN dub_takes t ON t.project=r.project AND t.cue=r.cue AND t.input=r.input WHERE r.project=? AND verdict='accepted'",
            (pid,),
        ).fetchone()[0]
        used = db.execute(
            "SELECT COALESCE(SUM(json_extract(m.value,'$.requests')),0) FROM jobs, json_each(CASE WHEN json_valid(result) THEN result ELSE '{}' END,'$.gemini_usage') m"
            " WHERE studio_user_id=? AND finished_at>?",
            (owner(), since),
        ).fetchone()[0]
    each = pace(moments)
    open_voices = sum(x in ("waiting", "outdated", "failed") for x in states)
    return {
        "lines": len(states),
        "written": sum(x != "untranslated" for x in states),
        "spoken": states.count("ready"),
        "failed": states.count("failed"),
        "accepted": accepted,
        "characters": len(movie.characters),
        "scenes": len(movie.scenes),
        "end": max((x.end for x in movie.lines), default=0),
        "seconds_per_line": round(each, 1) if each else None,
        "voices_left_s": round(each * open_voices) if each and open_voices else None,
        "gemini_requests_24h": used,
    }


@router.get("/{pid}/review")
def review(pid: Id) -> dict:
    from .movie_director import cue_states

    s = get_settings()
    movie = load_memory(s, pid)
    states, heard = cue_states(s, pid, movie), newest(s, pid)
    with session(s) as db:
        takes = {
            x["cue"]: x["input"]
            for x in db.execute(
                "SELECT cue,input FROM dub_takes WHERE project=?", (pid,)
            )
        }
        verdicts = {
            x["cue"]: dict(x)
            for x in db.execute("SELECT * FROM dub_reviews WHERE project=?", (pid,))
        }
    names = {c.id: c.name for c in movie.characters}
    rows = []
    for cue in sorted(movie.lines, key=lambda x: x.start):
        row, state, verdict = heard.get(cue.id), states[cue.id], verdicts.get(cue.id)
        # A line that was changed after the copy was made is judged again when it is spoken and mixed again.
        current = (
            bool(row) and state["state"] == "ready" and row["original"] == cue.text and measured_now(row, movie, takes.get(cue.id))
        )
        kind = (
            "failed"
            if state["state"] == "failed"
            else grade(row) if current and row else "open"
        )
        if cue.text_open and kind in (
            "passed",
            "repaired",
            "unverified",
        ):  # good sound says nothing about words nobody has judged
            kind = "review"
        flags = (
            row["flags"]
            if current and row
            else [state["problem"]] if state.get("problem") else []
        )
        decision = (
            verdict["verdict"]
            if verdict and verdict["input"] == takes.get(cue.id)
            else ""
        )
        rows.append(
            {
                "id": cue.id,
                "start": cue.start,
                "end": cue.end,
                "speaker": names[cue.character],
                "text": cue.text,
                "source": cue.source,
                "class": kind,
                "flags": [*flags, *(["unchecked"] if cue.text_open else [])],
                "who_open": cue.review,
                "character": cue.character,
                "late": overrun(row, cue.end - cue.start) if current and row else None,
                "heard": row.get("heard", "") if current and row else "",
                "playable": current,
                "decision": decision,
                "note": verdict["note"] if verdict else "",
            }
        )
    scenes = []
    for i, scene in enumerate(movie.scenes):
        end = movie.scenes[i + 1].start if i + 1 < len(movie.scenes) else float("inf")
        inside = [x for x in rows if scene.start <= x["start"] < end]
        if inside:
            scenes.append(
                {
                    "number": i + 1,
                    "start": scene.start,
                    "lines": len(inside),
                    "accepted": sum(x["decision"] == "accepted" for x in inside),
                    "classes": {
                        k: n
                        for k in (*CLASSES, "open")
                        if (n := sum(x["class"] == k for x in inside))
                    },
                }
            )
    return {
        "revision": movie.revision,
        "lines": rows,
        "scenes": scenes,
        "classes": {k: sum(x["class"] == k for x in rows) for k in (*CLASSES, "open")},
        "pending": sum(
            not x["decision"]
            and (
                x["class"] in ("failed", "review", "unverified")
                or "unchecked" in x["flags"]
            )
            for x in rows
        ),
        "unchecked": sum("unchecked" in x["flags"] and not x["decision"] for x in rows),
        "who_open": sum(x["who_open"] for x in rows),
        "decisions": {
            k: sum(x["decision"] == k for x in rows) for k in ("accepted", "rejected")
        },
    }


class Again(BaseModel):
    model_config = ConfigDict(extra="forbid")
    authorized: StrictBool
    online_voice: StrictBool = False


@router.post("/{pid}/review/{cue}/again", status_code=201)
def again(pid: Id, cue: Id, b: Again) -> dict:
    """Speak one line anew. Every other line keeps its take."""
    from . import movie_director, permissions

    if not b.authorized:
        raise HTTPException(403, "Confirm permission for the film")
    movie = load_memory(get_settings(), pid)
    permissions.require(get_settings(), pid, "media", *(("speech",) if b.online_voice else ()))  # before the line is changed
    line = next((x for x in movie.lines if x.id == cue), None)
    if not line or not line.text.strip():
        raise HTTPException(404, "Line unavailable")
    line.generation += 1
    save_project(movie, pid)
    return movie_director.start_voices(pid, movie_director.VoicesIn(authorized=True, online_voice=b.online_voice, cues=[cue]))


def _spoken_line(movie: Movie, cue: str) -> anime.Line:
    from .movie_director import as_line

    line = next(x for x in movie.lines if x.id == cue)
    return as_line(line, next(c for c in movie.characters if c.id == line.character))


@router.put("/{pid}/review/{cue}")
def decide(pid: Id, cue: Id, b: Decision) -> dict:
    s = get_settings()
    movie = load_memory(s, pid)
    if cue not in {x.id for x in movie.lines}:
        raise HTTPException(404, "Line unavailable")
    with session(s) as db:
        take = db.execute(
            "SELECT input FROM dub_takes WHERE project=? AND cue=? AND problem=''",
            (pid, cue),
        ).fetchone()
        if not take:
            raise HTTPException(409, "This line has no finished voice to decide about")
        line = _spoken_line(movie, cue)
        key = anime.sample_key(line, line.text)
        if b.verdict == "accepted":
            row = newest(s, pid).get(cue) or {}
            # Only the take that was heard in this copy, and only while its words are still those of the line.
            if row.get("take") and measured_now(row, movie, take["input"]) and row.get("text") == line.text and row.get("voice") == (line.preset or line.voice):
                sample = {"file": row["take"], "cue": cue, "generation": line.generation}
                db.execute("INSERT OR REPLACE INTO dub_checkpoints VALUES(?,?,?,?,?)", (pid, "sample", key, json.dumps(sample), time.time()))
        else:
            db.execute("DELETE FROM dub_checkpoints WHERE project=? AND stage='sample' AND digest=? AND json_extract(payload,'$.cue')=?", (pid, key, cue))
        if b.verdict:
            db.execute(
                "INSERT OR REPLACE INTO dub_reviews(project,cue,input,verdict,note,updated) VALUES(?,?,?,?,?,?)",
                (pid, cue, take["input"], b.verdict, b.note.strip(), time.time()),
            )
        else:
            db.execute("DELETE FROM dub_reviews WHERE project=? AND cue=?", (pid, cue))
    return {"id": cue, "decision": b.verdict, "note": b.note.strip()}


@router.get("/{pid}/review/{cue}/wave")
def wave(pid: Id, cue: Id) -> dict:
    """Both sounds of a line on one time axis, with the time in which the original speech is."""
    s = get_settings()
    line = next((x for x in load_memory(s, pid).lines if x.id == cue), None)
    row = newest(s, pid).get(cue)
    if not line or not row:
        raise HTTPException(404, "No finished copy with this line")
    begin = max(0.0, line.start - row["offset"] - 0.5)
    seconds = line.end - line.start + 1.8
    out = s.jobs_dir / row["job"] / "out"
    late = overrun(row, line.end - line.start)
    return {
        "seconds": round(seconds, 2),
        "speech": [round(line.start - row["offset"] - begin, 2), round(line.end - row["offset"] - begin, 2)],
        "late": late,
        "original": peaks(out / "original.m4a", begin, seconds),
        "khmer": peaks(out / "khmer.m4a", begin, seconds),
    }


@router.get("/{pid}/review/{cue}/{sound}.mp3")
def listen(
    pid: Id,
    cue: Id,
    sound: Literal["khmer", "original"],
    job: Annotated[str | None, Query(pattern="^[0-9a-f]{32}$")] = None,
) -> FileResponse:
    """The line as the film plays it, with the sound around it. Both versions have the same length, so they can be compared."""
    s = get_settings()
    line = next((x for x in load_memory(s, pid).lines if x.id == cue), None)
    row = newest(s, pid).get(cue)
    if not line or not row or (job and job != row["job"]):
        raise HTTPException(404, "No finished copy with this line")
    folder = s.jobs_dir / row["job"]
    begin = max(0.0, line.start - row["offset"] - 0.5)
    target = folder / "listen" / f"{cue}-{sound}.mp3"
    if not target.is_file():
        target.parent.mkdir(parents=True, exist_ok=True)
        partial = target.with_suffix(".part.mp3")
        try:
            run(
                [
                    "-ss",
                    round(begin, 3),
                    "-i",
                    folder / "out" / f"{sound}.m4a",
                    "-t",
                    round(line.end - line.start + 1.8, 3),
                    "-c:a",
                    "libmp3lame",
                    "-q:a",
                    4,
                    partial,
                ],
                timeout=60,
            )
        except FFmpegError as exc:
            raise HTTPException(422, "Cannot read this sound") from exc
        partial.replace(target)
    return FileResponse(
        target, media_type="audio/mpeg", headers={"Cache-Control": "no-store"}
    )
