"""One film, many episodes. A plan keeps the boundaries, texts and review; every episode is made by its own job.

The film's project stays shared: characters, voices, story, names and finished takes are the same in every episode.
Nothing here publishes anything."""

from __future__ import annotations

import json
import re
import subprocess
import time
import unicodedata
import uuid
import zipfile
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from .. import khmer_quality
from .. import owner as studio_owner
from ..config import Settings, get_settings
from ..context import JobContext
from ..db import immediate, session
from ..media import captions
from ..media.ffmpeg import FFmpegError, media_info
from ..providers import ProviderError
from ..repository import AssetRepo, JobRepo
from . import common, devmode
from .dub_review import totals
from .episode_look import Look
from .episode_split import (
    Cut,
    Facts,
    Splitter,
    copy_part,
    keyframes,
    parts,
    pictures,
    silences,
    speech_from,
)
from .movie_dubbing import (
    Id,
    Movie,
    checkpoint,
    fingerprint,
    load_memory,
    owner,
    require_project,
)

router = APIRouter(prefix="/api/assistant/episodes")
MODES = Literal["fixed", "smart", "manual", "full"]
Seconds = Annotated[float, Field(ge=0, le=10800, allow_inf_nan=False)]
MAX_PARTS = 400


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Part(Strict):
    id: Id
    start: Seconds
    end: Seconds
    pictures: int = Field(ge=0)
    crosses: bool = False  # somebody is speaking at the end of this episode
    asked: Seconds = 0
    title: str = Field(default="", max_length=160)
    description: str = Field(default="", max_length=3000)
    summary: str = Field(default="", max_length=1500)
    hashtags: list[Annotated[str, Field(max_length=60)]] = Field(
        default_factory=list, max_length=20
    )
    text_note: str = Field(default="", max_length=300)
    review: Literal["", "approved", "rejected"] = ""
    note: str = Field(default="", max_length=500)
    job: Id | None = None
    look: Id | None = None  # job of the copy with picture options
    look_sample: Id | None = None
    source: Literal["", "original", "film", "project"] = ""


class Plan(Strict):
    title: str = Field(min_length=1, max_length=160, pattern=r"\S")
    asset_id: Id
    project_id: Id | None = None
    audio_index: int = Field(default=0, ge=0, le=63)
    film_job: Id | None = None  # a finished Khmer film of this project
    mode: MODES = "smart"
    minutes: float = Field(default=10, ge=0.5, le=180)
    cuts: list[Seconds] = Field(default_factory=list, max_length=MAX_PARTS)
    parts: list[Part] = Field(default_factory=list, max_length=MAX_PARTS)
    look: Look = Field(default_factory=Look)
    revision: int = 0


class NewPlan(Strict):
    title: str = Field(min_length=1, max_length=160, pattern=r"\S")
    asset_id: Id
    project_id: Id | None = None
    audio_index: int = Field(default=0, ge=0, le=63)
    mode: MODES = "smart"
    minutes: float = Field(default=10, ge=0.5, le=180)
    cuts: list[Seconds] = Field(default_factory=list, max_length=MAX_PARTS)


class Division(Strict):
    revision: int
    mode: MODES
    minutes: float = Field(default=10, ge=0.5, le=180)
    cuts: list[Seconds] = Field(default_factory=list, max_length=MAX_PARTS)


class Edit(Strict):
    title: str | None = Field(default=None, max_length=160)
    description: str | None = Field(default=None, max_length=3000)
    summary: str | None = Field(default=None, max_length=1500)
    hashtags: list[Annotated[str, Field(max_length=60)]] | None = Field(
        default=None, max_length=20
    )
    review: Literal["", "approved", "rejected"] | None = None
    note: str | None = Field(default=None, max_length=500)


class Make(Strict):
    source: Literal["original", "film", "project"]
    parts: list[Id] = Field(default_factory=list, max_length=MAX_PARTS)
    film_job: Id | None = None
    authorized: StrictBool
    online_voice: StrictBool = False
    volume: float = Field(default=1.0, ge=0, le=1)


class LookIn(Strict):
    look: Look
    parts: list[Id] = Field(min_length=1, max_length=MAX_PARTS)
    sample: StrictBool = False  # a short piece first
    authorized: StrictBool


class TextIn(Strict):
    consent: StrictBool
    parts: list[Id] = Field(default_factory=list, max_length=MAX_PARTS)


# --- storage --------------------------------------------------------------------------------------------------------


def _load(s: Settings, eid: str) -> tuple[Plan, Facts | None]:
    with session(s) as db:
        row = db.execute(
            "SELECT document,facts,revision FROM episode_plans WHERE id=? AND owner=?",
            (eid, owner()),
        ).fetchone()
    if not row:
        raise HTTPException(404, "Episode plan unavailable")
    plan = Plan.model_validate_json(row["document"])
    plan.revision = row["revision"]
    return plan, Facts.model_validate_json(row["facts"]) if row["facts"] else None


def _store(s: Settings, eid: str, plan: Plan, facts: Facts | None = None) -> Plan:
    """Fails when somebody (a job, another window) saved in between."""
    before = plan.revision
    plan.revision += 1
    with session(s) as db, immediate(db):
        done = db.execute(
            "UPDATE episode_plans SET title=?,revision=?,updated=?,document=?,facts=COALESCE(?,facts) WHERE id=? AND owner=? AND revision=?",
            (
                plan.title,
                plan.revision,
                time.time(),
                plan.model_dump_json(),
                facts.model_dump_json() if facts else None,
                eid,
                owner(),
                before,
            ),
        )
        if not done.rowcount:
            raise HTTPException(
                409, "The episodes were changed meanwhile. Reload them."
            )
    return plan


def _change(s: Settings, eid: str, change) -> Plan:  # type: ignore[no-untyped-def]
    """Apply a small change to the newest version."""
    for attempt in range(5):
        plan, _ = _load(s, eid)
        change(plan)
        try:
            return _store(s, eid, plan)
        except HTTPException:
            if attempt == 4:
                raise
    raise AssertionError


def slug(title: str) -> str:
    plain = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode()
    return re.sub(r"[^A-Za-z0-9]+", "_", plain).strip("_")[:50] or "Movie"


def file_name(plan: Plan, number: int) -> str:
    return f"{slug(plan.title)}_EP{number:0{max(2, len(str(len(plan.parts))))}d}"


# --- division -------------------------------------------------------------------------------------------------------


def divide(plan: Plan, facts: Facts, movie: Movie | None) -> None:
    """New boundaries. An episode whose two ends stay where they were keeps its texts, its review and its finished file."""
    speech = (
        [(x.start, x.end) for x in movie.lines]
        if movie and movie.lines
        else speech_from(facts.quiet, facts.duration)
    )
    splitter = Splitter(
        facts, speech, [x.start for x in movie.scenes] if movie else None
    )
    cuts: list[Cut] = {
        "fixed": lambda: splitter.fixed(plan.minutes * 60),
        "smart": lambda: splitter.smart(plan.minutes * 60),
        "manual": lambda: splitter.manual(plan.cuts),
        "full": lambda: [],
    }[plan.mode]()
    pieces = parts(facts, cuts)
    if len(pieces) > MAX_PARTS:
        raise HTTPException(422, f"At most {MAX_PARTS} episodes. Choose longer ones.")
    old = {(round(x.start, 2), round(x.end, 2)): x for x in plan.parts}
    made = []
    for i, (start, end, count) in enumerate(pieces):
        cut = cuts[i] if i < len(cuts) else None
        part = old.get((round(start, 2), round(end, 2))) or Part(
            id=uuid.uuid4().hex, start=start, end=end, pictures=count
        )
        made.append(
            part.model_copy(
                update={
                    "crosses": bool(cut and cut.crosses),
                    "asked": cut.asked if cut else 0.0,
                }
            )
        )
    plan.parts = made
    plan.cuts = [c.at for c in cuts]


def _movie(s: Settings, plan: Plan) -> Movie | None:
    return load_memory(s, plan.project_id) if plan.project_id else None


def known_facts(s: Settings, asset: str) -> Facts | None:
    """What an earlier plan has found in the pictures of the same video. The pauses depend on the sound track and are looked for again."""
    with session(s) as db:
        row = db.execute("SELECT facts FROM episode_plans WHERE asset=? AND owner=? AND facts<>'' ORDER BY updated DESC LIMIT 1", (asset, owner())).fetchone()
    return Facts.model_validate_json(row["facts"]).model_copy(update={"quiet": []}) if row else None


def run_plan(ctx: JobContext) -> tuple[list[str], dict]:
    s, eid = ctx.settings, ctx.params["plan_id"]
    plan, facts = _load(s, eid)
    movie = _movie(s, plan)
    src = ctx.asset_path(plan.asset_id, "video")[1]
    if not facts:
        facts = known_facts(s, plan.asset_id)
    if not facts:
        ctx.progress(3, "Reading the pictures")
        keys, packets, total = keyframes(src)
        facts = Facts(
            duration=media_info(src).duration, keys=keys, packets=packets, total=total
        )
    if not facts.change:
        ctx.progress(20, "Looking for scene changes")
        facts.change, facts.dark = pictures(src, len(facts.keys))
    if not facts.quiet and not (movie and movie.lines) and media_info(src).has_audio:
        ctx.progress(50, "Looking for pauses in the sound")
        command = [
            "ffmpeg",
            "-nostdin",
            "-hide_banner",
            "-nostats",
            "-i",
            str(src),
            "-map",
            f"0:a:{plan.audio_index}",
            "-vn",
            "-af",
            "aresample=8000,silencedetect=n=-32dB:d=0.4",
            "-f",
            "null",
            "-",
        ]
        try:
            facts.quiet = silences(
                subprocess.run(
                    command,
                    capture_output=True,
                    text=True,
                    errors="replace",
                    timeout=1800,
                    check=True,
                ).stderr,
                facts.duration,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise FFmpegError("Cannot read the sound of this video") from exc
    ctx.check()
    plan, _ = _load(s, eid)
    divide(plan, facts, movie)
    _store(s, eid, plan, facts)
    return [], {
        "plan_id": eid,
        "episodes": len(plan.parts),
        "duration": facts.duration,
        "scene_changes": bool(facts.change),
    }


# --- making ---------------------------------------------------------------------------------------------------------


def clip(
    ctx: JobContext,
    film: Path,
    window: tuple[float, float],
    count: int,
    audio_index: int,
) -> Path:
    """The episode's pictures and its original sound, copied from the film."""
    target = ctx.work / "clip.mp4"
    if not target.is_file():
        partial = ctx.work / "clip.part.mp4"
        ctx.ffmpeg(
            copy_part(
                film,
                partial,
                *window,
                count or 10_000_000,
                ["0:V:0", f"0:a:{audio_index}"],
            )
        )
        partial.replace(target)
    return target


def cover(ctx: JobContext, video: Path, duration: float) -> list[str]:
    """A typical picture of the episode. Missing it is no reason to lose the episode."""
    target = ctx.out / "cover.jpg"
    try:
        ctx.ffmpeg(
            [
                "-ss",
                round(duration * 0.3, 2),
                "-i",
                video,
                "-map",
                "0:V:0",
                "-vf",
                "thumbnail=150",
                "-frames:v",
                1,
                "-q:v",
                2,
                "-update",
                1,
                target,
            ]
        )
    except FFmpegError:
        return []
    return [target.name] if target.is_file() else []


def _packets(path: Path) -> int:
    command = [
        "ffprobe",
        "-v",
        "error",
        "-select_streams",
        "v:0",
        "-count_packets",
        "-show_entries",
        "stream=nb_read_packets",
        "-of",
        "csv=p=0",
        str(path),
    ]
    return int(
        subprocess.run(command, capture_output=True, text=True, timeout=900, check=True)
        .stdout.strip()
        .strip(",")
    )


def run_cut(ctx: JobContext) -> tuple[list[str], dict]:
    """Copy one episode out of the original film or out of a finished Khmer film."""
    p = ctx.params
    start, end, count = p["window"][0], p["window"][1], p["pictures"]
    name = p["file_name"]
    files: list[str] = []
    ctx.progress(5, "Copying the episode")
    if p["source"] == "film":
        job = JobRepo(ctx.settings).get(p["film_job"])
        if not job or job["status"] != "done":
            raise ProviderError("The Khmer film is no longer available")
        folder = ctx.settings.jobs_dir / job["id"] / "out"
        src = folder / next(
            (x for x in job["outputs"] if x.endswith((".mp4", ".mkv"))), ""
        )
    else:
        job, folder = None, None
        src = ctx.asset_path(p["asset_id"], "video")[1]
    if not src.is_file():
        raise ProviderError("The video file is missing")
    video = ctx.out / f"{name}.mp4"
    ctx.ffmpeg(copy_part(src, video, start, end, count, ["0:V:0", "0:a?"]))
    got = _packets(video)
    if got != count:
        raise ProviderError(
            f"The episode has {got} pictures instead of {count}. It was not accepted."
        )
    files.append(video.name)
    result: dict = {
        "plan_id": p["plan_id"],
        "part": p["part"],
        "pictures": got,
        "duration": media_info(video).duration,
        "source": p["source"],
        "requires_review": True,
    }
    if folder and job:
        ctx.progress(60, "Copying sound and subtitles")
        for index, sound in enumerate(("khmer.m4a", "original.m4a")):
            ctx.ffmpeg(
                ["-i", video, "-map", f"0:a:{index}", "-c", "copy", ctx.out / sound]
            )
            files.append(sound)
        for subtitle in ("khmer.srt", "dual.srt"):
            if (folder / subtitle).is_file():
                cues = captions.parse_subtitles(
                    (folder / subtitle).read_text(encoding="utf-8")
                )
                here = [
                    captions.Cue(
                        max(0.0, c.start - start), min(c.end, end) - start, c.text
                    )
                    for c in cues
                    if start <= c.start < end
                ]
                if here:
                    (ctx.out / subtitle).write_text(
                        captions.to_srt(here), encoding="utf-8"
                    )
                    files.append(subtitle)
        report = (job["result"] or {}).get("quality") or {}
        lines = job["params"].get("lines") or []
        inside = {i for i, x in enumerate(lines, 1) if start <= x["start"] < end}
        if report.get("lines"):
            rows = [x for x in report["lines"] if x["number"] in inside]
            result["quality"] = {
                "requires_review": True,
                "blocked": 0,
                "retried": 0,
                "rewrite_requests": 0,
                "missing": [
                    x
                    | {
                        "start": round(x["start"] - start, 2),
                        "end": round(x["end"] - start, 2),
                    }
                    for x in report.get("missing", [])
                    if start <= x["start"] < end
                ],
                "classes": totals(rows),
                "lines": rows,
            }
            result["lines"] = len(rows)
            (ctx.out / "quality.json").write_text(
                json.dumps(result["quality"], ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            files.append("quality.json")
    ctx.progress(90, "Choosing a cover picture")
    return files + cover(ctx, video, result["duration"]), result


# --- texts ----------------------------------------------------------------------------------------------------------

TEXT_SCHEMA = {
    "type": "object",
    "required": ["title", "description", "summary", "hashtags"],
    "properties": {
        "title": {"type": "string"},
        "description": {"type": "string"},
        "summary": {"type": "string"},
        "hashtags": {"type": "array", "items": {"type": "string"}},
    },
}


def _dialogue(movie: Movie, part: Part, limit: int = 16000) -> str:
    """The words of one episode. Of a very long one only whole blocks are left out, so conversations stay readable."""
    names = {c.id: c.name for c in movie.characters}
    rows = [
        f"{names[x.character]}: {x.source or x.text}"
        for x in sorted(movie.lines, key=lambda x: x.start)
        if part.start <= x.start < part.end and (x.source or x.text).strip()
    ]
    size = sum(map(len, rows)) + len(rows)
    if size <= limit:
        return "\n".join(rows)
    keep = limit / size
    return "\n".join(
        x
        for i in range(0, len(rows), 20)
        for x in (*rows[i : i + max(1, int(20 * keep) - 1)], "[...]")
    )[:limit]


CHECK_SCHEMA = {
    "type": "object",
    "required": ["not_in_dialogue"],
    "properties": {"not_in_dialogue": {"type": "array", "items": {"type": "string"}}},
}


def _written(
    s: Settings,
    movie: Movie,
    dialogue: str,
    before: str,
    names: dict[str, str] | tuple | list | set,
) -> dict:
    """One proposal. Another model looks for statements the episode does not show; they are written once more, then only reported."""
    from ..providers import llm, ollama

    writer = ollama.km_settings(s)
    people = "\n".join(f"{c.name}: {c.identity[:160]}" for c in movie.characters)
    wrong: list[str] = []
    answer: dict = {}
    for _ in range(2):
        answer = llm.generate_json(
            writer,
            "Write the texts for one episode of a dubbed film series, in natural Khmer for a Cambodian audience. title: at most 60 characters, a hook from this "
            "episode, without the episode number. description: two or three short sentences, without giving away how the episode ends. "
            "summary: what really happens in this episode, at most 500 characters. hashtags: 5 to 8, Khmer or English, without spaces. "
            "Use only what the DIALOGUE of this episode shows. EPISODE BEFORE is only there so you understand it; do not tell it again. Do not judge a character more harshly than the "
            "dialogue does. Spell names as listed. Write no other names in Latin letters.\n\n"
            + common.untrusted(
                "FILM", f"{movie.title}\n{movie.genre} {movie.tone}\n{people}", 5000
            )
            + "\n"
            + common.untrusted(
                "NAMES", json.dumps(movie.glossary, ensure_ascii=False), 2500
            )
            + "\n"
            + common.untrusted("EPISODE BEFORE", before[:500], 700)
            + (
                "\n"
                + common.untrusted(
                    "NOT IN THE DIALOGUE, LEAVE OUT", "\n".join(wrong), 1500
                )
                if wrong
                else ""
            )
            + "\n"
            + common.untrusted("DIALOGUE", dialogue, 17000),
            TEXT_SCHEMA,
            system=common.GUARD,
            temperature=0.4,
        )
        texts = {
            k: str(answer.get(k) or "").strip()
            for k in ("title", "description", "summary")
        }
        found = llm.generate_json(
            replace(writer, text_judge=True),
            "Compare the Khmer texts with the dialogue of the episode. List in English every statement about an event, place, person or relationship that the dialogue does not show "
            "or contradicts. Wording, style and fair conclusions are not your concern. An empty list is a good answer.\n\n"
            + common.untrusted(
                "KHMER TEXTS", json.dumps(texts, ensure_ascii=False), 6000
            )
            + "\n"
            + common.untrusted("DIALOGUE", dialogue, 17000),
            CHECK_SCHEMA,
            system=common.GUARD,
            temperature=0.0,
        )
        wrong = [
            str(x)[:200] for x in found.get("not_in_dialogue") or [] if str(x).strip()
        ][:8]
        if not wrong:
            break
    checked = {
        k: khmer_quality.improve(
            s,
            str(answer.get(k) or "").strip(),
            topic=movie.title,
            names=names,
            kind="caption",
        )
        for k in ("title", "description", "summary")
    }
    note = [
        f"{k}: {v['status']}" for k, v in checked.items() if v["status"] != "pass"
    ] + [f"not in the dialogue: {x}" for x in wrong]
    return {
        **{k: v["text"] for k, v in checked.items()},
        "hashtags": answer.get("hashtags") or [],
        "note": "; ".join(note),
    }


def run_text(ctx: JobContext) -> tuple[list[str], dict]:
    """Khmer title and description per episode, from its own dialogue and the film's notes. Proposals for the owner."""
    from ..providers import gemini

    s = replace(ctx.settings, khmer_local_fallback=False)
    if not khmer_quality.can_judge(s):
        raise ProviderError(
            "Configure Gemini for episode texts, or write them yourself"
        )
    eid = ctx.params["plan_id"]
    plan, _ = _load(s, eid)
    movie = _movie(s, plan)
    if not movie:
        raise ProviderError("Episode texts need the dialogue of a movie project")
    names = khmer_quality.film_names(movie.glossary)
    wanted = set(ctx.params.get("parts") or [])
    done, failed = 0, []
    before = ""
    for number, part in enumerate(plan.parts, 1):
        if wanted and part.id not in wanted:
            before = part.summary or before
            continue
        ctx.progress(
            2 + 96 * (number - 1) / len(plan.parts),
            f"Episode {number}/{len(plan.parts)}",
        )
        dialogue = _dialogue(movie, part)
        if not dialogue:
            failed.append({"part": part.id, "error": "No dialogue in this episode"})
            continue
        key = fingerprint("episode-text-v2", dialogue, before[:500], movie.glossary)
        answer = checkpoint(ctx, "episode_text", key)
        try:
            if answer is None:
                answer = _written(s, movie, dialogue, before, names)
                checkpoint(ctx, "episode_text", key, answer)
        except gemini.QuotaExceeded as exc:
            failed.append({"part": part.id, "error": str(exc)[:300]})
            break
        except ProviderError as exc:
            failed.append({"part": part.id, "error": str(exc)[:300]})
            if len(failed) >= 3:
                break
            continue
        before = answer["summary"]
        tags = [
            "#" + re.sub(r"[\s#]+", "", str(x))[:50]
            for x in answer["hashtags"]
            if str(x).strip(" #")
        ][:10]

        def put(
            current: Plan,
            pid: str = part.id,
            text: dict = answer,
            tags: list[str] = tags,
        ) -> None:
            for x in current.parts:
                if x.id == pid:
                    x.title, x.description, x.summary = (
                        text["title"][:160],
                        text["description"][:3000],
                        text["summary"][:1500],
                    )
                    x.hashtags, x.text_note = tags, text.get("note", "")[:300]

        _change(s, eid, put)
        done += 1
    return [], {
        "plan_id": eid,
        "written": done,
        "failed": failed,
        "requires_review": True,
    }


# --- API ------------------------------------------------------------------------------------------------------------


def _look(repo: JobRepo, plan: Plan, part: Part, jid: str | None) -> dict | None:
    """The copy with picture options, only while it was made from the present file of this episode."""
    job = repo.get(jid) if jid else None
    if not job or job["params"]["episode_job"] != part.job:
        return None
    return {
        "id": job["id"],
        "state": job["status"],
        "progress": job["progress"],
        "message": job["message"],
        "error": job["error"],
        "video": f"/media/{job['id']}/{job['outputs'][0]}" if job["outputs"] else None,
        "current": job["params"]["look"] == plan.look.model_dump(),
    }


def view(s: Settings, eid: str) -> dict:
    plan, facts = _load(s, eid)
    repo = JobRepo(s)
    rows = []
    movie = (
        _movie(s, plan)
        if any(x.job and x.source == "project" for x in plan.parts)
        else None
    )
    for number, part in enumerate(plan.parts, 1):
        job = repo.get(part.job) if part.job else None
        row = part.model_dump() | {
            "number": number,
            "file": file_name(plan, number),
            "state": "planned",
        }
        if job:
            result = job["result"] or {}
            made = job["params"].get("lines") or []
            marked = {
                made[x["number"] - 1].get("cue_id") or x["number"]
                for x in (result.get("quality") or {}).get("lines", [])
                if x.get("flags") and x["number"] <= len(made)
            }
            inside = (
                [c for c in movie.lines if part.start <= c.start < part.end]
                if movie and part.source == "project"
                else []
            )
            marked |= {c.id for c in inside if c.text_open}
            row |= {
                "state": job["status"],
                "progress": job["progress"],
                "message": job["message"],
                "error": job["error"],
                "downloads": {x: f"/media/{job['id']}/{x}" for x in job["outputs"]},
                "flags": len(marked),
                "who_open": sum(c.review for c in inside),
                "held": bool(
                    job["status"] == "done" and result.get("rendered") is False
                ),
            }
        row["looks"] = {
            key: found
            for key, jid in (("full", part.look), ("sample", part.look_sample))
            if (found := _look(repo, plan, part, jid))
        }
        rows.append(row)
    with session(s) as db:
        work = db.execute(
            "SELECT id,kind,status,progress,message,error FROM jobs WHERE studio_user_id=? AND kind IN ('episode_plan','episode_text') AND json_extract(params,'$.plan_id')=?"
            " ORDER BY created_at DESC LIMIT 1",
            (owner(), eid),
        ).fetchone()
        films = [
            x["id"]
            for x in db.execute(
                "SELECT id FROM jobs WHERE studio_user_id=? AND kind='anime_dub' AND status='done' AND json_extract(params,'$.asset_id')=? AND json_extract(params,'$.window') IS NULL"
                " AND json_extract(result,'$.rendered') IS NOT 0 ORDER BY created_at DESC LIMIT 20",
                (owner(), plan.asset_id),
            )
        ]
    return plan.model_dump() | {
        "id": eid,
        "films": films,
        "parts": rows,
        "duration": facts.duration if facts else None,
        "work": dict(work) if work else None,
    }


@router.get("")
def plans() -> list[dict]:
    with session(get_settings()) as db:
        rows = db.execute(
            "SELECT id,title,project,updated,json_array_length(document,'$.parts') AS episodes FROM episode_plans WHERE owner=? ORDER BY updated DESC",
            (owner(),),
        )
        return [dict(x) for x in rows]


@router.post("", status_code=201)
def create(b: NewPlan) -> dict:
    s = get_settings()
    asset = AssetRepo(s).get(b.asset_id)
    if not asset or asset["kind"] != "video":
        raise HTTPException(422, "Choose a library video")
    require_project(s, b.project_id, b.asset_id, b.audio_index)
    eid = uuid.uuid4().hex
    plan = Plan(**b.model_dump())
    with session(s) as db, immediate(db):
        db.execute(
            "INSERT INTO episode_plans(id,owner,asset,project,title,revision,updated,document) VALUES(?,?,?,?,?,0,?,?)",
            (
                eid,
                owner(),
                b.asset_id,
                b.project_id,
                b.title,
                time.time(),
                plan.model_dump_json(),
            ),
        )
    JobRepo(s).create(
        "episode_plan",
        {"plan_id": eid, "asset_id": b.asset_id, "project_id": b.project_id},
        title=f"Episodes · {b.title}"[:200],
    )
    return view(s, eid)


@router.get("/{eid}")
def read(eid: Id) -> dict:
    return view(get_settings(), eid)


@router.post("/{eid}/divide")
def redivide(eid: Id, b: Division) -> dict:
    s = get_settings()
    plan, facts = _load(s, eid)
    if not facts:
        raise HTTPException(409, "The film is still being read. Wait for it to finish.")
    if plan.revision != b.revision:
        raise HTTPException(409, "The episodes were changed meanwhile. Reload them.")
    plan.mode, plan.minutes, plan.cuts = b.mode, b.minutes, b.cuts
    divide(plan, facts, _movie(s, plan))
    _store(s, eid, plan)
    return view(s, eid)


@router.patch("/{eid}/parts/{part}")
def edit(eid: Id, part: Id, b: Edit) -> dict:
    s = get_settings()
    if part not in {x.id for x in _load(s, eid)[0].parts}:
        raise HTTPException(404, "Episode unavailable")
    if b.review == "approved":
        finished(s, eid, part)

    def put(plan: Plan) -> None:
        for x in plan.parts:
            if x.id == part:
                for key, value in b.model_dump(exclude_none=True).items():
                    setattr(x, key, value)

    _change(s, eid, put)
    return view(s, eid)


def finished(s: Settings, eid: str, part: str) -> dict:
    row = next((x for x in view(s, eid)["parts"] if x["id"] == part), None)
    if not row:
        raise HTTPException(404, "Episode unavailable")
    if row["state"] != "done" or row["held"]:
        raise HTTPException(409, "Make this episode before approving it")
    return row


@router.post("/{eid}/parts/{part}/telegram", status_code=202)
def ask_on_telegram(eid: Id, part: Id) -> dict:
    """A text card with two buttons for the paired owner. The film itself stays on this computer."""
    from ..telegram import outbox
    from ..telegram.config import active, recipients

    s = get_settings()
    row = finished(s, eid, part)
    if not active(s) or not recipients(s):
        raise HTTPException(
            409, "Telegram is not connected. Switch the bot on and pair it in Settings."
        )
    outbox.queue_episode(
        s, {"plan": eid, "part": part, "job": row["job"], "owner": owner()}
    )
    return {"queued": True}


def telegram_card(s: Settings, ask: dict, lang: str) -> str:
    """Empty when the question is no longer valid: made again, decided or deleted meanwhile."""
    token = studio_owner.actor.set(ask["owner"])
    try:
        plan, _ = _load(s, ask["plan"])
        row = finished(s, ask["plan"], ask["part"])
    except HTTPException:
        return ""
    finally:
        studio_owner.actor.reset(token)
    if row["job"] != ask["job"] or row["review"]:
        return ""
    km = lang == "km"
    minutes = f"{int((row['end'] - row['start']) // 60)}:{int((row['end'] - row['start']) % 60):02d}"
    text = [
        f"🎬 {plan.title[:100]} · EP{row['number']:02d} · {minutes}",
        row["title"],
        row["description"][:1500],
        " ".join(row["hashtags"]),
    ]
    if row["flags"]:
        text.append(
            f"{row['flags']} ឃ្លាត្រូវស្ដាប់ពិនិត្យ"
            if km
            else f"{row['flags']} lines should be listened to"
        )
    text.append(
        "វីដេអូនៅក្នុងកុំព្យូទ័ររបស់អ្នក។ សូមមើលក្នុង Studio មុនសម្រេច។ ការអនុម័តមិនផ្សាយវីដេអូទេ។"
        if km
        else "The video stays on your computer: watch it in the studio before you decide. Approving does not publish it."
    )
    return "\n\n".join(x for x in text if x)


def decide_on_telegram(s: Settings, ask: dict, approve: bool) -> str:
    """Returns the episode's label, or nothing when the card is outdated."""
    token = studio_owner.actor.set(ask["owner"])
    try:
        row = finished(s, ask["plan"], ask["part"])
        if row["job"] != ask["job"] or row["review"]:
            return ""

        def put(plan: Plan) -> None:
            for x in plan.parts:
                if x.id == ask["part"] and x.job == ask["job"]:
                    x.review, x.note = (
                        ("approved", "") if approve else ("rejected", "Telegram")
                    )

        _change(s, ask["plan"], put)
        return f"EP{row['number']:02d}"
    except HTTPException:
        return ""
    finally:
        studio_owner.actor.reset(token)


@router.post("/{eid}/make", status_code=201)
def make(eid: Id, b: Make) -> dict:
    from .movie_director import as_line, cue_states

    if not b.authorized:
        raise HTTPException(403, "Confirm permission to process this film")
    s = get_settings()
    plan, _ = _load(s, eid)
    wanted = [
        (n, x) for n, x in enumerate(plan.parts, 1) if not b.parts or x.id in b.parts
    ]
    if not wanted:
        raise HTTPException(422, "Choose at least one episode")
    if b.source == "project" and any(x.end > devmode.until(s, plan.project_id) + 1 for _, x in wanted):
        raise HTTPException(403, devmode.STOP)
    repo = JobRepo(s)
    busy = [
        f"EP{n:02d}"
        for n, x in wanted
        if x.job and (repo.get(x.job) or {}).get("status") in ("queued", "running")
    ]
    if busy:
        raise HTTPException(409, "Already being made: " + ", ".join(busy))
    movie = None
    if b.source == "film":
        film = repo.get(b.film_job or plan.film_job or "")
        if (
            not film
            or film["kind"] != "anime_dub"
            or film["status"] != "done"
            or film["params"].get("asset_id") != plan.asset_id
            or film["params"].get("window")
        ):
            raise HTTPException(409, "Choose a finished Khmer film of this video")
        plan.film_job = film["id"]
    if b.source == "project":
        movie = _movie(s, plan)
        if not movie:
            raise HTTPException(422, "Khmer episodes need a movie project")
        states = cue_states(s, plan.project_id or "", movie)
        open_lines = {
            n: sum(
                states[c.id]["state"] != "ready"
                for c in movie.lines
                if x.start <= c.start < x.end
            )
            for n, x in wanted
        }
        if any(open_lines.values()):
            # Said before any work starts: an episode is never made with a line left out.
            raise HTTPException(
                409,
                "These episodes still have lines without a fitting voice: "
                + ", ".join(f"EP{n:02d} ({k})" for n, k in open_lines.items() if k),
            )
    made = {}
    for number, part in wanted:
        title = f"{plan.title} EP{number:02d}"[:120]
        base = {
            "plan_id": eid,
            "part": part.id,
            "asset_id": plan.asset_id,
            "window": [part.start, part.end],
            "pictures": part.pictures,
            "file_name": file_name(plan, number),
        }
        lines = []
        if movie:
            actors = {c.id: c for c in movie.characters}
            lines = [
                as_line(c, actors[c.character]).model_dump()
                for c in sorted(movie.lines, key=lambda c: c.start)
                if part.start <= c.start < part.end
            ]
        if movie and lines:
            body = base | {
                "project_id": plan.project_id,
                "title": title,
                "authorized": True,
                "online_voice": b.online_voice,
                "quality": True,
                "volume": b.volume,
                "audio_index": plan.audio_index,
                "bed": movie.bed,
                "demucs": not movie.bed,
                "lines": lines,
            }
            made[part.id] = repo.create(
                "anime_dub", body, title="Khmer episode · " + title
            )["id"]
        else:  # an episode without dialogue is the original
            kind = "original" if movie else b.source
            made[part.id] = repo.create(
                "episode_cut",
                base
                | {
                    "source": kind,
                    "film_job": plan.film_job,
                    "project_id": plan.project_id,
                },
                title="Episode · " + title,
            )["id"]

    def put(current: Plan) -> None:
        current.film_job = plan.film_job
        for x in current.parts:
            if x.id in made:
                x.job, x.source, x.review, x.note = made[x.id], b.source, "", ""

    _change(s, eid, put)
    return view(s, eid)


@router.post("/{eid}/look", status_code=201)
def make_look(eid: Id, b: LookIn) -> dict:
    """Keep the picture options and make copies of finished episodes with them. The episodes themselves stay as they are."""
    if not b.authorized:
        raise HTTPException(403, "Confirm permission to process this film")
    if b.look.empty:
        raise HTTPException(422, "Turn on at least one picture option")
    s = get_settings()
    plan, _ = _load(s, eid)
    if b.look.logo and (AssetRepo(s).get(b.look.logo) or {}).get("kind") != "image":
        raise HTTPException(422, "Choose a logo image from the library")
    rows = {x["id"]: x for x in view(s, eid)["parts"]}
    key = "look_sample" if b.sample else "look"
    for pid in b.parts:
        row = finished(s, eid, pid)
        name = f"EP{row['number']:02d}"
        if plan.project_id and row["end"] > devmode.until(s, plan.project_id) + 1:
            raise HTTPException(403, devmode.STOP)
        if b.look.captions and "khmer.srt" not in row["downloads"]:
            raise HTTPException(409, f"{name} has no Khmer subtitles. Turn the captions off or make the Khmer episode first.")
        if any(x["state"] in ("queued", "running") for x in rows[pid]["looks"].values()):
            raise HTTPException(409, f"Already being made: {name}")
    made = {
        pid: JobRepo(s).create(
            "episode_look",
            {
                "plan_id": eid,
                "part": pid,
                "project_id": plan.project_id,
                "asset_id": plan.asset_id,
                "window": [rows[pid]["start"], rows[pid]["end"]],
                "episode_job": rows[pid]["job"],
                "file_name": rows[pid]["file"],
                "look": b.look.model_dump(),
                "sample": b.sample,
            },
            title=f"Picture options · {plan.title} EP{rows[pid]['number']:02d}"[:200],
        )["id"]
        for pid in dict.fromkeys(b.parts)
    }

    def put(current: Plan) -> None:
        current.look = b.look
        for x in current.parts:
            if x.id in made:
                setattr(x, key, made[x.id])

    _change(s, eid, put)
    return view(s, eid)


@router.post("/{eid}/texts", status_code=201)
def texts(eid: Id, b: TextIn) -> dict:
    from ..api import job_out

    if not b.consent:
        raise HTTPException(403, "Confirm sharing dialogue with Gemini")
    s = get_settings()
    plan, _ = _load(s, eid)
    if not plan.project_id:
        raise HTTPException(422, "Episode texts need the dialogue of a movie project")
    return job_out(
        JobRepo(s).create(
            "episode_text",
            {
                "plan_id": eid,
                "parts": b.parts,
                "project_id": plan.project_id,
                "asset_id": plan.asset_id,
            },
            title=f"Episode texts · {plan.title}"[:200],
        )
    )


@router.delete("/{eid}")
def remove(eid: Id) -> dict:
    """The plan only. Finished episodes stay in the job list."""
    s = get_settings()
    _load(s, eid)
    with session(s) as db:
        db.execute("DELETE FROM episode_plans WHERE id=? AND owner=?", (eid, owner()))
    return {"deleted": eid}


class _Pipe:
    """Collects what the archive writes, so a download of many gigabytes needs neither memory nor a second copy on disk."""

    def __init__(self) -> None:
        self.data = bytearray()
        self.at = 0

    def write(self, chunk: bytes) -> int:
        self.data += chunk
        self.at += len(chunk)
        return len(chunk)

    def tell(self) -> int:
        return self.at

    def flush(self) -> None:
        pass

    def take(self) -> bytes:
        out = bytes(self.data)
        self.data.clear()
        return out


def archive(files: list[tuple[str, Path]]) -> Iterator[bytes]:
    pipe = _Pipe()
    with zipfile.ZipFile(pipe, "w", zipfile.ZIP_STORED, allowZip64=True) as z:  # type: ignore[call-overload]
        for name, path in files:
            info = zipfile.ZipInfo.from_file(path, name, strict_timestamps=False)
            with (
                path.open("rb") as source,
                z.open(info, "w", force_zip64=True) as target,
            ):
                while chunk := source.read(1 << 20):
                    target.write(chunk)
                    yield pipe.take()
        yield pipe.take()
    yield pipe.take()


@router.get("/{eid}/zip")
def download(eid: Id) -> StreamingResponse:
    s = get_settings()
    plan, _ = _load(s, eid)
    files = []
    for row in view(s, eid)["parts"]:
        if row["state"] != "done" or row["held"]:
            continue
        folder = (s.jobs_dir / row["job"] / "out").resolve()
        for name in row["downloads"]:
            path = folder / name
            if name != "quality.json" and path.is_file():
                files.append(
                    (name if name.endswith(".mp4") else f"{row['file']}/{name}", path)
                )
        if (look := row["looks"].get("full")) and look["state"] == "done":
            path = s.jobs_dir / look["id"] / "out" / Path(look["video"]).name
            if path.is_file():
                files.append((path.name, path))
    if not files:
        raise HTTPException(409, "No finished episode yet")
    return StreamingResponse(
        archive(files),
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{slug(plan.title)}_episodes.zip"'
        },
    )
