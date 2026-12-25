"""Film-wide direction for a saved dubbing project: story notes, Khmer dialogue and voice takes, scene by scene.

Every source line is sent at most once per task. Later requests carry short notes instead of the transcript.
Nothing here edits the project document: results are proposals the owner applies and saves in the editor.
"""

from __future__ import annotations

import json
import math
import re
import time
from collections import deque
from collections.abc import Callable
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from contextvars import copy_context
from dataclasses import replace
from statistics import median
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from .. import amounts, khmer_quality
from ..config import Settings, get_settings
from ..context import JobContext
from ..db import session
from ..media import khmer_dict
from ..media.ffmpeg import FFmpegError, media_info
from ..providers import ProviderError, gemini, tts, voxcpm
from ..repository import JobRepo
from . import common, devmode, voice_director
from .anime import Line, checkpoint_take, give_room, line_voice
from .movie_dubbing import (
    Character,
    Cue,
    Id,
    Movie,
    Scene,
    checkpoint,
    director,
    fingerprint,
    load_memory,
    remember,
    require_project,
    source_key,
)
from .timing import Place, arrange, paced
from .translate import wrong_letters

router = APIRouter(prefix="/api/assistant/dubbing-projects")
EDGE = {"male": "Piseth", "female": "Sreymom"}
ONLINE_AT_ONCE = 3  # requests to the free online voices; most of the time is waiting for a request that hangs
BATCH = 12
STORY_CHARS = 9000
SCENE_CHARS = 5000


class DirectorIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    task: Literal["story", "translate", "review", "fit", "speakers", "act"]
    consent: StrictBool
    authorized: StrictBool = False  # for "fit", which speaks its proposals
    ends: StrictBool = False  # for "fit": also the lines that fit, but stop clearly before or after the actor
    online_voice: StrictBool = False
    scenes: list[Id] = Field(default_factory=list, max_length=5000)
    cues: list[Id] = Field(default_factory=list, max_length=5000)


class VoicesIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    authorized: StrictBool
    online_voice: StrictBool = False
    failed_only: StrictBool = False
    character: Id | None = None
    scenes: list[Id] = Field(default_factory=list, max_length=5000)
    cues: list[Id] = Field(default_factory=list, max_length=5000)


# --- project view --------------------------------------------------------------------------------------------------


def scene_groups(movie: Movie) -> list[tuple[Scene, list[Cue]]]:
    """Every line belongs to the last scene that starts before it. Lines before the first scene belong to the first."""
    scenes = sorted(movie.scenes, key=lambda x: x.start) or [
        Scene(id="0" * 32, start=0)
    ]
    groups: list[tuple[Scene, list[Cue]]] = [(scene, []) for scene in scenes]
    at = 0
    for cue in sorted(movie.lines, key=lambda x: x.start):
        while at + 1 < len(scenes) and scenes[at + 1].start <= cue.start:
            at += 1
        groups[at][1].append(cue)
    return groups


def voice_of(cue: Cue, actor: Character) -> str:
    chosen = cue.override or actor.voice
    return EDGE.get(chosen, chosen)


def as_line(cue: Cue, actor: Character) -> Line:
    """The same line the editors submit for a render, so finished takes are found again."""
    voice = "" if cue.recording else voice_of(cue, actor)
    return Line(
        cue_id=cue.id,
        character_id=actor.id,
        generation=cue.generation,
        character_generation=actor.generation,
        speaker=actor.name,
        start=cue.start,
        end=cue.end,
        source=cue.source[:1000],
        text=cue.text,
        recording=cue.recording,
        preset=voice if len(voice) == 32 else None,
        emotion=cue.emotion or actor.emotion,
        delivery=cue.delivery,
        says={k: v for k, v in actor.says.items() if k in cue.text},
        voice=voice if voice in ("Piseth", "Sreymom") else None,
        rate=cue.rate,
    )  # type: ignore[arg-type]


def times(movie: Movie) -> dict[str, float]:
    """Seconds each line may take, with the pause behind it (anime.give_room). The same for the scene list, the takes and the render."""
    lines = [Line.model_construct(cue_id=c.id, start=c.start, end=c.end, room=0.0) for c in movie.lines]
    give_room(lines)
    return {str(x.cue_id): x.seconds for x in lines}


def placement(movie: Movie, seconds: dict[str, float]) -> dict[str, Place | None]:
    """Where the finished takes go in the film. A line without a take keeps its own time."""
    ordered = sorted(movie.lines, key=lambda x: x.start)
    places = arrange([(c.start, c.end, seconds.get(c.id)) for c in ordered], speakers=[c.character for c in ordered], syllables=[paced(c) for c in ordered])
    return {c.id: place for c, place in zip(ordered, places, strict=True)}


def take_input(line: Line, glossary: dict[str, str]) -> str:
    """Everything that makes a finished take outdated when it changes."""
    terms = sorted((k, v) for k, v in glossary.items() if k in line.text)
    return fingerprint(
        line.text,
        line.recording or line.preset or line.voice,
        line.emotion,
        line.delivery and line.delivery.model_dump(),
        line.rate,
        line.generation,
        line.character_generation,
        line.character_id,
        terms,
        *([sorted(line.says.items())] if line.says else []),
    )


def record_take(
    ctx: JobContext,
    line: Line,
    glossary: dict[str, str],
    seconds: float,
    problem: str = "",
    detail: str = "",
) -> None:
    pid = ctx.params.get("project_id")
    if not pid or not line.cue_id:
        return
    speed = max(1.0, seconds / line.seconds)
    with session(ctx.settings) as db:
        db.execute(
            "INSERT OR REPLACE INTO dub_takes VALUES(?,?,?,?,?,?,?,?,?)",
            (
                pid,
                line.cue_id,
                take_input(line, glossary),
                seconds,
                speed,
                problem,
                detail[:300],
                ctx.id,
                time.time(),
            ),
        )


def cue_states(settings: Settings, pid: str, movie: Movie) -> dict[str, dict]:
    """State of every line, compared with the saved text, voice and timing. Never a guess about how a take sounds."""
    with session(settings) as db:
        takes = {
            row["cue"]: dict(row)
            for row in db.execute("SELECT * FROM dub_takes WHERE project=?", (pid,))
        }
    actors = {c.id: c for c in movie.characters}
    allowed = times(movie)
    states = {}
    for cue in movie.lines:
        actor, take = actors[cue.character], takes.get(cue.id)
        info: dict = {"state": "waiting"}
        if not cue.text.strip():
            info["state"] = "untranslated"
        elif len(cue.text) > 500:
            info.update(state="failed", problem="text")
        elif not (cue.recording or voice_of(cue, actor)):
            info["state"] = "uncast"
        elif take:
            if take["input"] != take_input(as_line(cue, actor), movie.glossary):
                info["state"] = "outdated"
            elif take["problem"]:
                info.update(
                    state="failed", problem=take["problem"], detail=take["detail"]
                )
            else:
                info.update(state="ready", seconds=take["seconds"])
        states[cue.id] = info
    places = placement(movie, {k: x["seconds"] for k, x in states.items() if "seconds" in x})
    for key, info in states.items():
        if "seconds" in info:
            place = places[key]
            info["speed"] = place.tempo if place else round(info["seconds"] / allowed[key], 3)
            info["seconds"] = round(info["seconds"], 2)
            if not place:
                info.update(state="failed", problem="long")
    return states


@router.get("/{pid}/scenes")
def scene_board(pid: Id) -> dict:
    s = get_settings()
    movie = load_memory(s, pid)
    states = cue_states(s, pid, movie)
    names = {c.id: c.name for c in movie.characters}
    rows = []
    for scene, cues in scene_groups(movie):
        count: dict[str, int] = {}
        for cue in cues:
            count[states[cue.id]["state"]] = count.get(states[cue.id]["state"], 0) + 1
        total = len(cues)
        state = (
            "empty"
            if not total
            else (
                "failed"
                if count.get("failed")
                else (
                    "ready"
                    if count.get("ready") == total
                    else (
                        "untranslated"
                        if count.get("untranslated")
                        else "uncast" if count.get("uncast") else "waiting"
                    )
                )
            )
        )
        rows.append(
            {
                "id": scene.id,
                "start": scene.start,
                "end": max((c.end for c in cues), default=scene.start),
                "summary": scene.summary,
                "lines": total,
                "counts": count,
                "state": state,
                "review": sum(c.review for c in cues),
                "characters": list(dict.fromkeys(names[c.character] for c in cues))[
                    :12
                ],
                "problems": [
                    {
                        "cue": c.id,
                        "at": c.start,
                        **{
                            k: states[c.id].get(k)
                            for k in ("problem", "detail", "speed")
                        },
                    }
                    for c in cues
                    if states[c.id]["state"] == "failed"
                ][:20],
            }
        )
    return {"revision": movie.revision, "scenes": rows}


@router.get("/{pid}/delivery")
def delivery_suggestions(pid: Id) -> dict:
    movie = load_memory(get_settings(), pid)
    rows = [
        {
            "id": x.id,
            "character": x.character,
            "source": x.source,
            "turns": [t.model_dump() for t in x.turns],
        }
        for x in movie.lines
    ]
    return {
        "suggestions": voice_director.estimate(rows),
        "controls": voice_director.CONTROLS,
    }


@router.get("/{pid}/reports")
def reports(pid: Id) -> list[dict]:
    """Quality reports stay with the project, also after the job folder was cleaned up."""
    s = get_settings()
    load_memory(s, pid)
    with session(s) as db:
        rows = db.execute(
            "SELECT digest,payload,updated FROM dub_checkpoints WHERE project=? AND stage='quality' ORDER BY updated DESC LIMIT 10",
            (pid,),
        )
        found = [
            (row["digest"], json.loads(row["payload"]), row["updated"]) for row in rows
        ]
    return [
        {"id": digest, "job": body["job"], "updated": updated, "report": body["report"]}
        for digest, body, updated in found
        if body.get("report")
    ]


# --- jobs ----------------------------------------------------------------------------------------------------------


def _cloud(settings: Settings) -> Settings:
    settings = replace(settings, khmer_local_fallback=False)
    if not khmer_quality.can_judge(settings):
        raise ProviderError(
            "Configure Gemini for movie direction. The project keeps your own notes and dialogue meanwhile."
        )
    return settings


@router.post("/{pid}/director", status_code=201)
def start_director(pid: Id, b: DirectorIn) -> dict:
    from ..api import job_out

    if not b.consent:
        raise HTTPException(403, "Confirm sharing dialogue with Gemini")
    if b.task == "fit" and not b.authorized:
        raise HTTPException(403, "Confirm permission for the performances")
    s = get_settings()
    movie = load_memory(s, pid)
    if b.task not in ("story", "speakers") and movie.target != "km":
        raise HTTPException(
            422, "Movie direction writes Khmer. Use Translator for other languages."
        )
    try:
        _cloud(s)
    except ProviderError as exc:
        raise HTTPException(503, str(exc)) from exc
    title = {"story": "Story notes · ", "translate": "Khmer dialogue · ", "review": "Khmer review · ", "fit": "Lines that are too long · ", "speakers": "Speakers from the dialogue · ", "act": "Acting · "}[b.task] + movie.title
    return job_out(
        JobRepo(s).create(
            "dub_director",
            b.model_dump() | {"project_id": pid, "asset_id": movie.asset_id},
            title=title[:200],
        )
    )


@router.post("/{pid}/voices", status_code=201)
def start_voices(pid: Id, b: VoicesIn) -> dict:
    from ..api import job_out

    if not b.authorized:
        raise HTTPException(403, "Confirm permission for the performances")
    s = get_settings()
    movie = load_memory(s, pid)
    if movie.target != "km":
        raise HTTPException(422, "Movie voices are available for Khmer projects")
    return job_out(
        JobRepo(s).create(
            "dub_voices",
            b.model_dump() | {"project_id": pid, "asset_id": movie.asset_id},
            title=f"Movie voices · {movie.title}"[:200],
        )
    )


def run_director(ctx: JobContext) -> tuple[list[str], dict]:
    require_project(ctx.settings, ctx.params["project_id"], ctx.params["asset_id"])
    if not ctx.params.get("consent"):
        raise ProviderError("Confirm sharing dialogue with Gemini")
    from .acting import run_act

    return {"act": run_act, "story": _story, "translate": _translate, "review": _review, "fit": _fit, "speakers": _speakers}[ctx.params["task"]](ctx)


STORY_SCHEMA = {
    "type": "object",
    "required": ["plot", "genre", "tone", "scenes", "characters", "names"],
    "properties": {
        "plot": {"type": "string"},
        "genre": {"type": "string"},
        "tone": {"type": "string"},
        "scenes": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["n", "summary"],
                "properties": {"n": {"type": "integer"}, "summary": {"type": "string"}},
            },
        },
        "characters": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["name"],
                "properties": {
                    k: {"type": "string"}
                    for k in ("name", "personality", "relationships", "style", "pronouns")
                },
            },
        },
        "names": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["source", "khmer"],
                "properties": {"source": {"type": "string"}, "khmer": {"type": "string"}},
            },
        },
    },
}
NOTES = ("personality", "relationships", "style", "pronouns")
OWNER_NOTES = ("identity", "relationships", "pronouns", "style")


def _story(ctx: JobContext) -> tuple[list[str], dict]:
    """Read the dialogue once, in order. Only a short recap travels from one part of the film to the next."""
    from ..providers import llm, ollama

    # English notes with single Khmer words are not Khmer prose: the check for broken Khmer would ask three models for one answer.
    s = replace(ollama.km_settings(_cloud(ctx.settings)), text_khmer=False)
    movie = load_memory(ctx.settings, ctx.params["project_id"])
    names = {c.id: c.name for c in movie.characters}
    blocks = []
    for n, (scene, cues) in enumerate(scene_groups(movie), 1):
        text = "\n".join(
            f"{names[c.character]}: {c.source}" for c in cues if c.source.strip()
        )
        # A very long scene is read in pieces. Nothing is dropped.
        for i in range(0, len(text), SCENE_CHARS):
            blocks.append((n, scene, text[i : i + SCENE_CHARS]))
    if not blocks:
        raise ProviderError(
            "There is no source dialogue in this project yet. Detect or import it first."
        )
    parts: list[list] = [[]]
    for block in blocks:
        if (
            parts[-1]
            and sum(len(x[2]) for x in parts[-1]) + len(block[2]) > STORY_CHARS
        ):
            parts.append([])
        parts[-1].append(block)
    # Asked for "the whole story so far" the model tells only the latest part, so the parts are put together here.
    share = max(120, min(600, 3900 // len(parts)))
    recap: dict = {"plot": "", "genre": "", "tone": ""}
    summaries: dict[str, str] = {}
    people: dict[str, dict] = {}
    spellings: dict[str, str] = {}
    cast = "\n".join(
        f"{c.name}: " + " | ".join(f"{k}: {getattr(c, k)[:160]}" for k in OWNER_NOTES if getattr(c, k))
        for c in movie.characters
        if any(getattr(c, k) for k in OWNER_NOTES)
    )[:4000]
    for i, part in enumerate(parts):
        ctx.check()
        ctx.progress(2 + 96 * i / len(parts), f"Reading the story {i + 1}/{len(parts)}")
        text = "\n\n".join(f"[SCENE {n}]\n{body}" for n, _, body in part)
        key = fingerprint("story-v3", recap, text, cast, movie.glossary)
        answer = checkpoint(ctx, "story", key)
        if answer is None:
            answer = llm.generate_json(
                s,
                (
                    "You prepare notes for the translators of a film dub. Read this part of the dialogue and continue the notes in plain English. "
                    f"plot: only what happens in this part, not the earlier recap again, two or three sentences, at most {share} characters. genre and tone: a few words. "
                    "scenes: one entry per scene number, at most 250 characters, with the situation and the mood. "
                    "characters: only what the dialogue shows. relationships: who the others are to this person, age and rank when stated, "
                    "because Khmer pronouns depend on it. Leave a field empty when the dialogue does not say it. "
                    "Never conclude a gender from a label such as S1. "
                    "pronouns: for every character, how this person says I and you to each main other person, in Khmer script, for example "
                    "\"to Dara: ខ្ញុំ / លោក\". Follow the owner's notes, age, rank and closeness. When the relationship changes during the film, give both "
                    "forms and say from which moment. Use neutral forms when age or rank is unknown. "
                    "names: every person, place and invented term in the dialogue with one Khmer spelling that is easy to say aloud. Keep the spellings "
                    "of the glossary.\n\n"
                    + (common.untrusted("OWNER'S NOTES", cast, 4000) + "\n" if cast else "")
                    + common.untrusted("GLOSSARY", json.dumps(movie.glossary | spellings, ensure_ascii=False), 3000)
                    + "\n"
                    + common.untrusted(
                        "EARLIER RECAP", json.dumps(recap, ensure_ascii=False), 4600
                    )
                    + "\n"
                    + common.untrusted("DIALOGUE", text, STORY_CHARS + 2000)
                ),
                STORY_SCHEMA,
                system=common.GUARD,
                temperature=0.2,
            )
            checkpoint(ctx, "story", key, answer)
        told = str(answer.get("plot") or "").strip()
        if len(told) > share:
            told = told[:share].rpartition(". ")[0].strip() + "." if ". " in told[:share] else told[:share].rpartition(" ")[0]
        recap = {"plot": f"{recap['plot']} {told}".strip()[:4000]} | {
            k: (str(answer.get(k) or "").strip() or recap[k])[:80] for k in ("genre", "tone")
        }
        by_number = {n: scene.id for n, scene, _ in part}
        for row in answer.get("scenes") or []:
            if (
                isinstance(row, dict)
                and row.get("n") in by_number
                and str(row.get("summary") or "").strip()
            ):
                sid, summary = by_number[row["n"]], str(row["summary"]).strip()
                summaries[sid] = f"{summaries.get(sid, '')} {summary}".strip()[:1200]
        for row in answer.get("characters") or []:
            if isinstance(row, dict) and row.get("name") in names.values():
                notes = people.setdefault(row["name"], {})
                notes.update(
                    {
                        k: str(row[k]).strip()[:500]
                        for k in NOTES
                        if str(row.get(k) or "").strip()
                    }
                )
        for row in answer.get("names") or []:
            if isinstance(row, dict):
                name, km = str(row.get("source") or "").strip(), str(row.get("khmer") or "").strip()
                if 1 < len(name) <= 80 and name in text and usable(km) and len(km) <= 80:
                    spellings.setdefault(name, km)
    known = {k.casefold() for k in movie.glossary}
    ids = {c.name: c.id for c in movie.characters}
    return [], {
        "glossary": {k: v for k, v in spellings.items() if k.casefold() not in known},
        "task": "story",
        **recap,
        "scenes": summaries,
        "characters": {ids[k]: v for k, v in people.items() if v},
        "parts": len(parts),
        "requires_review": True,
    }


def _reusable(source: str) -> bool:
    """A short answer such as "Right." means something else in every scene. Only a full sentence is reused unasked."""
    return len(source.split()) >= 4 or len("".join(source.split())) >= 24


def _spelled(source: str, text: str, glossary: dict[str, str]) -> bool:
    """An earlier line is not said again with a name in Latin letters or in a spelling the owner has replaced since."""
    return not khmer_quality.latin_words(text) and not amounts.fault(source, text) and all(km in text for name, km in glossary.items() if name in source)


def _translate(ctx: JobContext) -> tuple[list[str], dict]:
    s = _cloud(ctx.settings)
    pid = ctx.params["project_id"]
    movie = load_memory(ctx.settings, pid)
    names = {c.id: c.name for c in movie.characters}
    wanted, scenes = set(ctx.params.get("cues") or []), set(
        ctx.params.get("scenes") or []
    )
    reach = devmode.allowed(ctx.settings, pid, movie.lines, wanted)
    with session(ctx.settings) as db:
        memory = {
            (r["source_key"], r["character"]): r["target"]
            for r in db.execute(
                "SELECT * FROM dub_translations WHERE project=?", (pid,)
            )
        }
    known = dict(movie.glossary)  # also collects the spellings found on the way
    texts: dict[str, str] = {}
    done = {c.id: c.text for c in movie.lines if c.text.strip()}
    reused = 0
    batches: list[tuple[Scene, list[Cue]]] = []
    for scene, cues in scene_groups(movie):
        if scenes and scene.id not in scenes:
            continue
        todo = [
            c
            for c in cues
            if c.source.strip() and c.id in reach and (c.id in wanted if wanted else not c.text.strip())
        ]
        fresh = []
        for cue in todo:
            old = memory.get((source_key(cue.source), cue.character))
            if old and not cue.text.strip() and _reusable(cue.source) and _spelled(cue.source, old, movie.glossary):
                texts[cue.id] = done[cue.id] = old
                reused += 1
            else:
                fresh.append(cue)
        batches += [(scene, fresh[i : i + BATCH]) for i in range(0, len(fresh), BATCH)]
    ordered = sorted(movie.lines, key=lambda x: x.start)
    position = {c.id: i for i, c in enumerate(ordered)}
    failed: list[dict] = []
    corrected = 0
    stopped = ""
    strikes = 0
    for number, (scene, batch) in enumerate(batches):
        if stopped:
            failed.append(
                {"scene": scene.id, "cues": [c.id for c in batch], "error": stopped}
            )
            continue
        ctx.check()
        ctx.progress(
            2 + 96 * number / len(batches),
            f"Khmer dialogue · part {number + 1}/{len(batches)}",
        )
        inputs: list[dict] = [
            {
                "source": c.source[:1000],
                "who": names[c.character],
                "seconds": round(c.end - c.start, 3),
                "emotion": tone(c),
            }
            for c in batch
        ]
        before = ordered[max(0, position[batch[0].id] - 4) : position[batch[0].id]]
        history = director(
            movie.model_copy(update={"glossary": known}),
            inputs,
            batch[0].start,
            "\n".join(
                f"{names[c.character]}: {done[c.id]}" for c in before if c.id in done
            ),
        )
        key = fingerprint("km-v5", inputs, history, [(c.id, c.text) for c in batch])
        answer = checkpoint(ctx, "translation", key)
        if answer is None:
            for cue, row in zip(batch, inputs, strict=True):
                if old := memory.get((source_key(cue.source), cue.character)):
                    row["earlier_translation"] = old
            try:
                spellings: dict[str, str] = {}
                got, issues = khmer_quality.polish_lines(
                    s, inputs, history, translate=True, names=khmer_quality.film_names(known), spellings=spellings
                )
                good_names = khmer_quality.film_names(known | spellings)
                refused = {x["line"]: x for x in issues}
                again = [i for i in range(len(batch)) if i in refused or not usable(got[i])]
                if again and len(got) == len(batch):
                    # Only the refused lines are written once more, with the reason. The rest of the scene stays as it is.
                    second = [
                        inputs[i]
                        | {"draft": str(refused.get(i, {}).get("draft") or got[i]), "problem": f"{refused[i]['why']}: {refused[i]['quote'][:120]}" if i in refused else "missing"}
                        for i in again
                    ]
                    better, issues = khmer_quality.polish_lines(s, second, history, translate=True, names=good_names, spellings=spellings)
                    still = {x["line"] for x in issues}
                    issues = [x | {"line": again[x["line"]]} for x in issues]
                    for k, i in enumerate(again):
                        got[i] = better[k] if k not in still else ""
                    corrected += len(again) - len(still)
            except gemini.QuotaExceeded as exc:
                stopped = str(exc)
                failed.append(
                    {"scene": scene.id, "cues": [c.id for c in batch], "error": stopped}
                )
                continue
            except ProviderError as exc:
                strikes += 1
                failed.append(
                    {
                        "scene": scene.id,
                        "cues": [c.id for c in batch],
                        "error": str(exc)[:300],
                    }
                )
                if strikes >= 3:
                    stopped = "Stopped after three failed requests in a row. Finished lines are kept."
                continue
            strikes = 0
            flagged = {x["line"] for x in issues}
            answer = {
                "texts": [
                    t if i not in flagged and usable(t) else ""
                    for i, t in enumerate(got)
                ],
                "names": spellings,
            }
            if all(answer["texts"]):
                checkpoint(ctx, "translation", key, answer)
        for name, km in answer.get("names", {}).items():
            if name.casefold() not in {k.casefold() for k in known}:
                known[name] = km
        good = [(c, t) for c, t in zip(batch, answer["texts"], strict=True) if t]
        for cue, text in good:
            texts[cue.id] = done[cue.id] = text
            memory.setdefault((source_key(cue.source), cue.character), text)
        with session(ctx.settings) as db:
            remember(db, pid, [(c.character, c.source, t) for c, t in good], "draft")
        if len(good) < len(batch):
            kept = {c.id for c, _ in good}
            failed.append(
                {
                    "scene": scene.id,
                    "cues": [c.id for c in batch if c.id not in kept],
                    "error": "Flagged or incomplete Khmer. Check these lines.",
                }
            )
    return [], {
        "task": "translate",
        "glossary": {k: v for k, v in known.items() if k not in movie.glossary},
        "corrected": corrected,
        "texts": texts,
        "reused": reused,
        "failed": failed,
        "requires_review": True,
    }


SPEAKER_SCHEMA = {
    "type": "object",
    "required": ["lines"],
    "properties": {
        "lines": {
            "type": "array",
            "items": {"type": "object", "required": ["id", "who"], "properties": {"id": {"type": "integer"}, "who": {"type": "string"}}},
        }
    },
}
SPEAKER_LINES = 40
VOICE_LEAD = 0.10  # with one model only, the voice must be this much closer than the next character's (docs/DUBBING_ACCEPTANCE.md)


def lonely(cues: list[Cue]) -> set[str]:
    """Short lines of somebody who says nothing else in the scene, in the middle of a conversation of others. Speaker analysis was sure of them and wrong:
    the father of a film asked one question in an office he never enters."""
    out = set()
    for c in cues:
        near = [x for x in cues if x is not c and abs(x.start - c.start) < 45]
        if c.end - c.start < 3.5 and all(x.character != c.character for x in near) and sum(abs(x.start - c.start) < 20 for x in near) >= 3:
            out.add(c.id)
    return out


def _pitches(movie: Movie) -> tuple[dict[str, float], dict[str, float]]:
    """Measured pitch of every line, and the usual one of every character."""
    line = {c.id: median(hz) for c in movie.lines if (hz := [t.pitch_hz for t in c.turns if t.pitch_hz])}
    who: dict[str, list[float]] = {}
    for c in movie.lines:
        if c.id in line and not c.review:
            who.setdefault(c.character, []).append(line[c.id])
    return line, {k: median(v) for k, v in who.items() if len(v) >= 3}


def _other_voice(cue: Cue, to: str, line: dict[str, float], usual: dict[str, float]) -> bool:
    """The line is clearly too high or too low for the proposed person. Two models that read the words cannot know that."""
    return cue.id in line and to in usual and abs(12 * math.log2(line[cue.id] / usual[to])) > 6


def _speakers(ctx: JobContext) -> tuple[list[str], dict]:
    """Who says the lines whose voice was not clear? Two models read the conversation without seeing each other's answer. Only when both name
    the same character it becomes a proposal. A voice that was recognised with confidence is never questioned here.

    ``sure``: the sound of the line names the same person as the dialogue. 129 of 131 such lines were right; nobody has to look at them."""
    from ..providers import llm, ollama
    from .movie_speakers import line_voices

    s = ollama.km_settings(_cloud(ctx.settings))
    movie = load_memory(ctx.settings, ctx.params["project_id"])
    names = {c.id: c.name for c in movie.characters}
    by_name = {c.name.casefold(): c.id for c in movie.characters}
    alone = lonely(movie.lines)
    height, usual = _pitches(movie)
    wanted, scenes = set(ctx.params.get("cues") or []), set(ctx.params.get("scenes") or [])
    chosen = {c.id for scene, cues in scene_groups(movie) if not scenes or scene.id in scenes for c in cues
              if c.source.strip() and (c.id in wanted if wanted else c.review or c.id in alone)}
    if not chosen or len(movie.characters) < 2:
        raise ProviderError("There are no uncertain lines to assign, or fewer than two characters.")
    people = [{"name": c.name, "about": " ".join(x for x in (c.identity, c.relationships) if x)[:300]} for c in movie.characters]
    ordered = [c for c in sorted(movie.lines, key=lambda x: x.start) if c.source.strip()]
    batches = []
    at = 0
    while at < len(ordered):
        batch = ordered[at : at + SPEAKER_LINES]
        if any(c.id in chosen for c in batch):
            batches.append((max(0, at - 6), at, at + len(batch)))  # some lines before, so the conversation has a beginning
        at += SPEAKER_LINES
    voices = line_voices(ctx, movie)
    sure: list[str] = []
    moves: dict[str, dict] = {}
    confirmed: list[str] = []
    undecided: list[str] = []
    failed: list[dict] = []
    for number, (first, begin, end) in enumerate(batches):
        ctx.check()
        ctx.progress(2 + 96 * number / len(batches), f"Speakers · part {number + 1}/{len(batches)}")
        cues = ordered[first:end]
        asked = {i: c for i, c in enumerate(cues) if c.id in chosen and first + i >= begin}
        rows = [{"id": i, "at": round(c.start, 1), "who": "?" if c.id in chosen else names[c.character], "says": c.source[:400]} for i, c in enumerate(cues)]
        summary = next((x.summary for x in sorted(movie.scenes, key=lambda x: -x.start) if x.start <= cues[0].start), "")
        answers = []
        try:
            for judge in (False, True):
                key = fingerprint("speakers-v1", judge, rows, people, movie.plot[:1200], summary)
                answer = checkpoint(ctx, "speakers", key)
                if answer is None:
                    answer = llm.generate_json(
                        replace(s, text_judge=True) if judge else s,
                        "These are the lines of a film conversation in order, with their time in seconds. Find out who says each line whose who is \"?\". Use names of address, answers to "
                        "questions, the story, how people talk and the known lines around it. A person does not call themself by name. who: exactly one name from CHARACTERS, or \"unknown\" "
                        "when the words fit several people or a person who is not in the list. A wrong name is worse than \"unknown\". Answer every \"?\" line once and no other line.\n\n"
                        + common.untrusted("STORY", f"{movie.plot[:1200]}\n{summary[:600]}", 2000)
                        + "\n" + common.untrusted("CHARACTERS", json.dumps(people, ensure_ascii=False), 8000)
                        + "\n" + common.untrusted("LINES", json.dumps(rows, ensure_ascii=False), 24000),
                        SPEAKER_SCHEMA, system=common.GUARD, temperature=0.0,
                    )
                    checkpoint(ctx, "speakers", key, {"lines": answer.get("lines") or []})
                answers.append({x["id"]: by_name.get(str(x.get("who") or "").strip().casefold()) for x in answer.get("lines") or [] if isinstance(x, dict) and type(x.get("id")) is int})
        except ProviderError as exc:
            failed.append({"cues": [c.id for c in asked.values()], "error": str(exc)[:300]})
            if isinstance(exc, gemini.QuotaExceeded) or len(failed) >= 3:
                failed += [{"cues": [c.id for c in ordered[b:e] if c.id in chosen], "error": "Not checked"} for _, b, e in batches[number + 1 :]]
                break
            continue
        for i, c in asked.items():
            one, two = (a.get(i) for a in answers)
            heard, lead = voices.get(c.id, ("", 0.0))
            if heard and (heard == one == two or (heard in (one, two) and lead > VOICE_LEAD)):
                sure.append(c.id)
                one = two = heard
            if not one or one != two or (one != c.character and heard != one and _other_voice(c, one, height, usual)):
                undecided.append(c.id)
            elif one == c.character:
                confirmed.append(c.id)
            else:
                moves[c.id] = {"from": c.character, "to": one}
    return [], {"task": "speakers", "speakers": moves, "confirmed": confirmed, "sure": sure, "undecided": undecided, "failed": failed, "requires_review": True}


REVIEW_KINDS = ("wrong_meaning", "missing_meaning", "unnatural", "pronoun", "name", "tone", "spelling")
REVIEW_SCHEMA = {
    "type": "object",
    "required": ["issues"],
    "properties": {
        "issues": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["id", "kind", "severity", "why", "better"],
                "properties": {
                    "id": {"type": "integer"},
                    "kind": {"type": "string", "enum": list(REVIEW_KINDS)},
                    "severity": {"type": "string", "enum": ["error", "minor"]},
                    "why": {"type": "string"},
                    "better": {"type": "string"},
                },
            },
        }
    },
}


def _review(ctx: JobContext) -> tuple[list[str], dict]:
    """The judge model reads the finished Khmer with its source, scene by scene. It proposes single corrections and changes nothing."""
    from ..providers import llm, ollama

    s = replace(ollama.km_settings(_cloud(ctx.settings)), text_judge=True)
    movie = load_memory(ctx.settings, ctx.params["project_id"])
    names = {c.id: c.name for c in movie.characters}
    spelled = khmer_quality.film_names(movie.glossary)
    wanted, scenes = set(ctx.params.get("cues") or []), set(ctx.params.get("scenes") or [])
    reach = devmode.allowed(ctx.settings, ctx.params["project_id"], movie.lines, wanted)
    batches = []
    for scene, cues in scene_groups(movie):
        todo = [
            c
            for c in cues
            if c.source.strip() and c.text.strip() and c.id in reach and (not scenes or scene.id in scenes) and (not wanted or c.id in wanted)
        ]
        batches += [(scene, todo[i : i + 20]) for i in range(0, len(todo), 20)]
    if not batches:
        raise ProviderError("There are no Khmer lines with source dialogue to review.")
    found: dict[str, dict] = {}
    failed: list[dict] = []
    checked = 0
    before = ""
    for number, (scene, batch) in enumerate(batches):
        ctx.check()
        ctx.progress(2 + 96 * number / len(batches), f"Khmer review · part {number + 1}/{len(batches)}")
        rows: list[dict] = [{"id": i, "who": names[c.character], "source": c.source[:1000], "khmer": c.text, "seconds": round(c.end - c.start, 1)} for i, c in enumerate(batch)]
        people = [dict(source=x["source"], who=x["who"]) for x in rows]
        context = director(movie, people, batch[0].start, before)
        notes = "\n".join(dict.fromkeys(f"{x['who']}: {x['character_notes']}" for x in people if x.get("character_notes")))
        before = "\n".join(f"{x['who']}: {x['khmer']}" for x in rows[-4:])
        key = fingerprint("review-v1", rows, context, notes)
        answer = checkpoint(ctx, "review", key)
        if answer is None:
            try:
                answer = llm.generate_json(
                    s,
                    "You are a strict Cambodian dubbing director. Compare each Khmer line with its source line and report only lines that a Cambodian "
                    "audience would notice: wrong_meaning, missing_meaning (a fact, name, number or negation is lost), unnatural (translated word for word, "
                    "bookish in everyday talk), pronoun (does not fit the notes, age, closeness or the moment), name (another spelling than in the notes), "
                    "tone (the emotion is lost), spelling. Read short lines in their scene: \"Let's go\" said to a companion is not \"go home\". "
                    "better: the whole corrected line in Khmer, not longer than needed for its seconds. severity error = wrong or senseless, minor = awkward. "
                    "why: one short English sentence. An empty list is a good answer.\n\n"
                    + common.untrusted("STORY AND NAMES", context, 1800)
                    + "\n"
                    + (common.untrusted("CHARACTERS", notes, 4000) + "\n" if notes else "")
                    + common.untrusted("LINES", json.dumps(rows, ensure_ascii=False), 24000),
                    REVIEW_SCHEMA,
                    system=common.GUARD,
                    temperature=0.1,
                )
            except ProviderError as exc:
                failed.append({"scene": scene.id, "cues": [c.id for c in batch], "error": str(exc)[:300]})
                if isinstance(exc, gemini.QuotaExceeded) or len(failed) >= 3:
                    failed += [{"scene": sc.id, "cues": [c.id for c in rest], "error": "Not reviewed"} for sc, rest in batches[number + 1 :]]
                    break
                continue
            checkpoint(ctx, "review", key, {"issues": answer.get("issues") or []})
        checked += len(batch)
        for x in answer.get("issues") or []:
            if not isinstance(x, dict) or type(x.get("id")) is not int or not 0 <= x["id"] < len(batch) or x.get("kind") not in REVIEW_KINDS:
                continue
            cue, better = batch[x["id"]], str(x.get("better") or "").strip()
            if better == cue.text.strip():
                continue
            if not usable(better) or amounts.fault(cue.source, better) or any(i["severity"] == "error" for i in khmer_quality.rules(better, spelled)["issues"]):
                better = ""  # the finding stays, its correction is not good Khmer either
            found[cue.id] = {
                "text": cue.text,
                "kind": x["kind"],
                "severity": "error" if x.get("severity") == "error" else "minor",
                "why": str(x.get("why") or "")[:300],
                "better": better,
            }
    for _, batch in batches:
        for c in batch:
            if wrong := amounts.fault(c.source, c.text):
                found[c.id] = {"text": c.text, "kind": "wrong_meaning", "severity": "error", "why": wrong["why"], "better": found.get(c.id, {}).get("better", "")}
    asked = {c.id for _, batch in batches for c in batch}
    states = cue_states(ctx.settings, ctx.params["project_id"], movie)
    long = [c for c in movie.lines if c.id in asked and states[c.id].get("problem") == "long" and not c.recording and c.id not in {q for f in failed for q in f["cues"]}]
    for i in range(0, len(long), BATCH):
        ctx.check()
        ctx.progress(98, f"Shorter lines · {i + 1}/{len(long)}")
        _shorten(ctx, movie, long[i : i + BATCH], states, names, found)
    skipped = {q for f in failed for q in f["cues"]}
    clean = {c.id: c.text for _, batch in batches for c in batch if c.text_open and c.id not in found and c.id not in skipped}
    return [], {"task": "review", "issues": found, "clean": clean, "checked": checked, "failed": failed, "requires_review": True}


def _shorten(ctx: JobContext, movie: Movie, cues: list[Cue], states: dict[str, dict], names: dict[str, str], found: dict[str, dict]) -> None:
    """Propose a shorter line where the finished take does not fit its time. Lines that fit are never touched."""
    from ..providers import ollama

    rows: list[dict] = []
    allowed = times(movie)
    for c in cues:
        earlier = found.get(c.id) or {}
        rows.append({
            "source": c.source[:1000], "draft": earlier.get("better") or c.text, "who": names[c.character], "emotion": c.emotion,
            "seconds": round(allowed[c.id], 2), "measured_seconds": states[c.id]["seconds"],
            "problem": f"The spoken line needs {states[c.id]['speed']:.2f} times the available time. Say the same with fewer syllables.",
        })
    history = director(movie, rows, cues[0].start, "")
    key = fingerprint("shorter-v1", rows, history)
    answer = checkpoint(ctx, "review", key)
    if answer is None:
        try:
            texts, issues = khmer_quality.polish_lines(
                ollama.km_settings(_cloud(ctx.settings)), rows, history, translate=True, names=khmer_quality.film_names(movie.glossary)
            )
        except ProviderError:
            return  # the lines stay marked as too long
        refused = {x["line"] for x in issues}
        answer = checkpoint(ctx, "review", key, {"texts": ["" if i in refused else t for i, t in enumerate(texts)]})
    for c, text in zip(cues, (answer or {}).get("texts", [])):
        if usable(text) and len("".join(text.split())) < len("".join(c.text.split())) and re.findall(r"\d+", c.text) == re.findall(r"\d+", text):
            found[c.id] = {"text": c.text, "kind": "long", "severity": "error", "better": text,
                           "why": f"The take needs {states[c.id]['seconds']:.1f} s, the line has {allowed[c.id]:.1f} s."}


OPTIONS_SCHEMA = {
    "type": "object",
    "required": ["lines"],
    "properties": {
        "lines": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["id", "options"],
                "properties": {"id": {"type": "integer"}, "options": {"type": "array", "items": {"type": "string"}}},
            },
        }
    },
}
VERDICT_SCHEMA = {
    "type": "object",
    "required": ["options"],
    "properties": {
        "options": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["id", "option", "same_meaning", "natural", "lost"],
                "properties": {
                    "id": {"type": "integer"},
                    "option": {"type": "integer"},
                    "same_meaning": {"type": "boolean"},
                    "natural": {"type": "integer"},
                    "lost": {"type": "string"},
                },
            },
        }
    },
}
FIT_BATCH = 8
FIT_ROUNDS = 2
OFF_S = 0.5  # seconds between the end of the actor and the end of the Khmer voice that are seen
FULLER = 1.35  # a longer version may have this many times the syllables. More was padding: "I found you a blind date" became "a suitable one, completely arranged already"
STRONGER = ("ខ្លាំង", "ពិតជា", "ណាស់", "ទាំងស្រុង", "រួចរាល់", "យ៉ាងខ្លាំង", "បំផុត")  # "very", "really": a longer version may not add them. The second model let "misses you very much" pass
KEPT = 0.7  # of the syllables: below this a shorter line is never applied by itself


def _fit(ctx: JobContext) -> tuple[list[str], dict]:
    """Shorter words for the lines whose voice does not fit, and with ``ends`` a better length for those that stop too early or too late. Several versions are written, judged by the second model and really spoken;
    the best one that fits its place in the film is proposed. A line without such a version is reported, never dropped or cut."""
    from ..providers import llm, ollama

    if not ctx.params.get("authorized"):
        raise ProviderError("Confirm permission for the performances")
    s = ollama.km_settings(_cloud(ctx.settings))
    judge = replace(s, text_judge=True)
    pid = ctx.params["project_id"]
    movie = load_memory(ctx.settings, pid)
    states = cue_states(ctx.settings, pid, movie)
    wanted, scenes = set(ctx.params.get("cues") or []), set(ctx.params.get("scenes") or [])
    ordered = sorted(movie.lines, key=lambda x: x.start)
    actors = {c.id: c for c in movie.characters}
    spelled = khmer_quality.film_names(movie.glossary)
    inside = {c.id for scene, cues in scene_groups(movie) if not scenes or scene.id in scenes for c in cues} & devmode.allowed(ctx.settings, pid, movie.lines, wanted)
    todo = [c for c in ordered if states[c.id].get("problem") == "long" and not c.recording and c.id in inside and (not wanted or c.id in wanted)]
    seconds: dict[str, float] = {k: x["seconds"] for k, x in states.items() if x.get("seconds")}
    room = _windows(ordered)

    def past_end(c: Cue, places: dict[str, Place | None]) -> float:
        """Seconds the Khmer voice stops after the actor; below 0 it stops before."""
        place = places.get(c.id)
        return place.start + seconds[c.id] / place.tempo - c.end if place and c.id in seconds else 0.0

    off: dict[str, float] = {}
    if ctx.params.get("ends"):
        placed = placement(movie, seconds)
        off = {c.id: x for c in ordered if c.id in inside and not c.recording and (not wanted or c.id in wanted) and c not in todo and abs(x := past_end(c, placed)) > OFF_S}
        todo = sorted(todo + [c for c in ordered if c.id in off], key=lambda c: c.start)
    notes: dict[str, str] = {}
    found: dict[str, dict] = {}
    error = ""

    helpers: set[str] = set()  # neighbours of a line without a place, asked to give way

    def fits(cue: Cue, spoken: float) -> bool:
        i = ordered.index(cue)
        near = ordered[max(0, i - 15) : i + 16]
        who = [c.character for c in near]
        places = arrange([(c.start, c.end, spoken if c is cue else seconds.get(c.id)) for c in near], speakers=who)
        if cue.id in helpers:
            now = arrange([(c.start, c.end, seconds.get(c.id)) for c in near], speakers=who)
            return sum(p is None for p in places) < sum(p is None for p in now)
        others = arrange([(c.start, c.end, None if c is cue else seconds.get(c.id)) for c in near], speakers=who)
        # The new line may not push another line out of the film.
        at = places[near.index(cue)]
        if at is None or sum(p is None for p in places) > sum(p is None for p in others):
            return False
        return cue.id not in off or abs(at.start + spoken / at.tempo - cue.end) <= min(OFF_S, abs(off[cue.id]) - 0.2)

    for turn in range(FIT_ROUNDS + 1):
        open_lines = [c for c in todo if c.id not in found]
        if turn == FIT_ROUNDS:
            # A line without a place is often not the one that takes too long. The lines around it that need more than their own time are shortened instead.
            crowd = {ordered[n].id for c in open_lines if c.id not in off for at in [ordered.index(c)] for n in range(max(0, at - 2), min(len(ordered), at + 3))}
            open_lines = [c for c in ordered if c.id in crowd and c not in todo and not c.recording and c.id in inside and seconds.get(c.id, 0) > c.end - c.start]
            helpers |= {c.id for c in open_lines}
        for at in range(0, len(open_lines), FIT_BATCH):
            ctx.check()
            batch = open_lines[at : at + FIT_BATCH]
            ctx.progress(2 + 96 * (turn + at / len(open_lines)) / FIT_ROUNDS, f"Shorter lines · {at + 1}/{len(open_lines)}")
            rows: list[dict] = []
            for i, c in enumerate(batch):
                pace = khmer_dict.syllables(c.text) / max(0.2, seconds[c.id])
                rows.append({
                    "id": i, "who": actors[c.character].name, "source": c.source[:1000], "khmer": c.text, "emotion": tone(c),
                    "syllables_now": khmer_dict.syllables(c.text), "syllables_at_most": max(1, int(khmer_dict.syllables(c.text) * 0.8) if c.id in helpers else int(pace * room[c.id] * (1.05 if not turn else 0.85))),
                    **({"wanted": "shorter" if off[c.id] > 0 else "longer", "syllables_at_most": max(2, min(round(pace * (seconds[c.id] - off[c.id] + 0.25)), int(FULLER * khmer_dict.syllables(c.text) + 0.5))),
                        "syllables_at_least": max(1, min(round(pace * (seconds[c.id] - off[c.id] - 0.3)), khmer_dict.syllables(c.text) + 1))} if c.id in off else {}),
                    **({"problem": notes[c.id]} if c.id in notes else {}),
                })
            first = ordered.index(batch[0])
            context = director(movie, rows, batch[0].start, "\n".join(f"{actors[c.character].name}: {c.text}" for c in ordered[max(0, first - 4) : first] if c.text))
            key = fingerprint("fit-v3", rows, context, turn)
            answer = checkpoint(ctx, "fit", key)
            try:
                if answer is None:
                    answer = checkpoint(ctx, "fit", key, _short_options(s, judge, movie, rows, context, spelled, llm)) or {}
            except gemini.QuotaExceeded as exc:
                error = str(exc)
                break
            except ProviderError as exc:
                error = str(exc)[:300]
                continue
            for i, c in enumerate(batch):
                for option in answer["options"].get(str(i), []):
                    ctx.check()
                    new = c.model_copy(update={"text": option["text"]})
                    line = as_line(new, actors[c.character])
                    try:
                        spec = line_voice(ctx.settings, line, bool(ctx.params.get("online_voice")))
                        spoken = media_info(checkpoint_take(ctx, spec, line.text, ctx.work / f"fit-{turn}-{at}-{i}.mp3", line)).duration
                    except (ProviderError, FFmpegError) as exc:
                        error = str(exc)[:300]
                        continue
                    if not fits(c, spoken):
                        notes[c.id] = f"{option['text']} took {spoken:.1f} s, the line has {(seconds[c.id] - off[c.id] if c.id in off else room[c.id]):.1f} s"
                        continue
                    found[c.id] = {"text": c.text, "kind": "ends" if c.id in off else "long", "severity": "warning" if c.id in off else "error", "better": option["text"], "natural": option["natural"],
                                   "seconds": round(spoken, 2), "lost": option["lost"],
                                   "why": f"Spoken in {spoken:.1f} s instead of {seconds[c.id]:.1f} s; {'it ends with the actor' if c.id in off else 'it fits its place in the film'}."
                                          + (f" It no longer says: {option['lost']}. Decide yourself." if option["lost"] else "")}
                    seconds[c.id] = spoken
                    break
        if error and "quota" in error.lower():
            break
    if helpers & set(found):
        near = placement(movie, seconds)
        todo = [c for c in todo if c.id in found or c.id in off or near[c.id] is None]  # a neighbour gave way: these have their place now
    return [], {
        "task": "fit", "issues": found, "checked": len(todo), "held": [c.id for c in todo if c.id not in found], "error": error, "requires_review": True,
    }


def _windows(ordered: list[Cue]) -> dict[str, float]:
    """The longest time each line could get if its neighbours keep their own time."""
    from .timing import GAP_S, LEAD_S, MAX_TEMPO, RUN_S, SHORTEST_S

    out = {}
    for i, c in enumerate(ordered):
        before = ordered[i - 1].end + GAP_S if i else 0.0
        after = ordered[i + 1].start - GAP_S if i + 1 < len(ordered) else math.inf
        begin = min(c.start, max(c.start - LEAD_S, before))
        out[c.id] = max(0.3, (max(c.end, min(c.end + max(RUN_S, c.start + SHORTEST_S - c.end), after)) - begin) * MAX_TEMPO)
    return out


def _short_options(s: Settings, judge: Settings, movie: Movie, rows: list[dict], context: str, spelled: tuple[str, ...], llm) -> dict:
    people = "\n".join(dict.fromkeys(f"{x['who']}: {x['character_notes']}" for x in rows if x.get("character_notes")))
    table = common.untrusted("LINES", json.dumps([{k: v for k, v in x.items() if k != "character_notes"} for x in rows], ensure_ascii=False), 16000)
    scene = common.untrusted("STORY AND NAMES", context, 1800) + "\n" + (common.untrusted("CHARACTERS", people, 4000) + "\n" if people else "")
    both = any(x.get("wanted") for x in rows)
    written = llm.generate_json(
        s,
        (("You write Khmer dialogue for a film dub. The voice must stop when the actor's mouth stops. Each line below has the wrong length: 'wanted' says whether it must become "
         "shorter or longer; without it, shorter. Write 5 different versions as a Cambodian actor would say them, between syllables_at_least and syllables_at_most. "
         "Longer: only what a Cambodian would say anyway: the usual form of address, a polite or feeling particle, or the everyday form of a clipped phrase. Give fewer versions, or none, "
         "when the line would sound padded. Never add a fact, a quality, a reason or a feeling that the source does not have, never add words like 'very', 'really' or 'completely' to fill time. Shorter: drop filler words, a subject that is clear, or a polite particle first. "
         "Keep names, amounts, numbers, negation and the fact that matters for the story. Never leave a sentence unfinished. Khmer script only. "
         "Keep numbers written as they are.\n\n") if both else
        "You write Khmer dialogue for a film dub. Each line below is too long for the picture. Write 5 different shorter versions as a Cambodian actor "
        "would say them, from closest in meaning to shortest. Stay within syllables_at_most. Drop filler words, a subject that is clear, or a polite particle first; "
        "use a shorter everyday word or idiom. Keep names, amounts, numbers, negation and the fact that matters for the story. "
        "Never leave a sentence unfinished, never add anything. Khmer script only. Keep numbers written as they are.\n\n") + scene + table,
        OPTIONS_SCHEMA, system=common.GUARD, temperature=0.6,
    )
    options: dict[int, list[str]] = {}
    for x in written.get("lines") or []:
        if not isinstance(x, dict) or type(x.get("id")) is not int or not 0 <= x["id"] < len(rows):
            continue
        row = rows[x["id"]]
        for text in x.get("options") or []:
            text = " ".join(str(text).split())
            if (usable(text) and text != row["khmer"] and not khmer_quality.latin_words(text) and not amounts.fault(row["source"], text)
                    and re.findall(r"\d+|[០-៩]+", row["khmer"]) == re.findall(r"\d+|[០-៩]+", text)
                    and not any(i["severity"] == "error" for i in khmer_quality.rules(text, spelled)["issues"])
                    and (row.get("wanted") != "longer" or (khmer_dict.syllables(text) <= FULLER * khmer_dict.syllables(row["khmer"]) + 1
                                                           and not any(text.count(w) > row["khmer"].count(w) for w in STRONGER)))):
                options.setdefault(x["id"], []).append(text)
    asked = [{"id": i, "option": k, "source": rows[i]["source"], "who": rows[i]["who"], "khmer": text} for i, texts in options.items() for k, text in enumerate(texts)]
    if not asked:
        return {"options": {}}
    verdict = llm.generate_json(
        judge,
        "You are a strict Cambodian dubbing director. Each entry is a " + ("longer or shorter Khmer version of a film line, made for its length. same_meaning: false when it "
        "adds a fact, a quality, a reason, an emphasis or a feeling that the source does not have, sounds padded, or repeats itself; otherwise true only when the audience " if both else
        "shortened Khmer version of a film line. same_meaning: true only when the audience ") +
        "still learns what the source line says in its scene: who, what, names, amounts, a negation, an order or a question. A shorter wording is fine, a lost fact is not. "
        "natural: 0 to 10, how a Cambodian would really say it aloud to this person. lost: every place, person, name, time, amount or reason of the source that the version no longer "
        "says, in a few English words, also when same_meaning is true; an empty text when nothing is missing. Judge every entry.\n\n"
        + scene + common.untrusted("VERSIONS", json.dumps(asked, ensure_ascii=False), 24000),
        VERDICT_SCHEMA, system=common.GUARD, temperature=0.1,
    )
    good: dict[str, list[dict]] = {}
    for x in verdict.get("options") or []:
        if isinstance(x, dict) and x.get("same_meaning") is True and type(x.get("natural")) is int and x["natural"] >= 6:
            texts = options.get(x.get("id"), []) if type(x.get("id")) is int else []
            if texts and rows[x["id"]].get("wanted") == "longer" and x["natural"] < 9:
                continue  # an early end is a smaller fault than an unnatural sentence
            if type(x.get("option")) is int and 0 <= x["option"] < len(texts):
                good.setdefault(str(x["id"]), []).append({"text": texts[x["option"]], "natural": min(10, x["natural"]), "lost": _missing(x.get("lost")) or _thinner(rows[x["id"]]["khmer"], texts[x["option"]])})
    for group in good.values():
        group.sort(key=lambda o: (bool(o["lost"]), -o["natural"]))  # a complete line always comes before one that says less
    return {"options": good}


def _thinner(whole: str, short: str) -> str:
    """The second model overlooks losses ("back to the office" became "back", nothing missing). A line that lost a third of its syllables is for a person."""
    return "" if khmer_dict.syllables(short) >= KEPT * khmer_dict.syllables(whole) else "about a third of the line or more"


def _missing(said: object) -> str:
    """What a shorter line no longer says, or an empty text."""
    text = " ".join(str(said or "").split())[:120]
    return "" if text.strip(" .-").lower() in ("", "none", "nothing", "nothing missing", "n/a", "no") else text


def tone(cue: Cue) -> str:
    """The delivery in words, so the dialogue fits the performance."""
    if cue.delivery is None:
        if cue.emotion in ("", "neutral") and (heard := [t for t in cue.turns if t.emotion]):
            return max(heard, key=lambda t: t.end - t.start).emotion  # only guessed: good enough for the words, not for the voice
        return cue.emotion
    return voice_director.control(cue.delivery, "voxcpm", cue.emotion).emotion


def usable(text: str) -> bool:
    return (
        0 < len(text) <= 500
        and any("ក" <= c <= "អ" for c in text)
        and not wrong_letters(text, "km")
    )


def _online(line: Line) -> bool:
    return not line.recording and not line.preset


class _OnlineLines:
    """Speaks lines of the online service a few at a time, so that one hanging request does not hold up the film.

    When the service refuses requests, the remaining lines are asked for one by one."""

    def __init__(self, ctx: JobContext, speak: Callable[[int], float], todo: list[int]) -> None:
        self.ctx, self.speak, self.todo = ctx, speak, deque(todo)
        self.limit = ONLINE_AT_ONCE
        self.running: dict[Future, int] = {}
        self.pool = ThreadPoolExecutor(ONLINE_AT_ONCE, thread_name_prefix="online-voice")

    def __enter__(self) -> _OnlineLines:
        self._fill()
        return self

    def __exit__(self, *_: object) -> None:
        self.todo.clear()
        self.pool.shutdown(wait=True, cancel_futures=True)

    def __len__(self) -> int:
        return len(self.todo) + len(self.running)

    def _one(self, i: int) -> float:
        tts.stop_check.set(self.ctx.check)
        return self.speak(i)

    def _fill(self) -> None:
        while self.todo and len(self.running) < self.limit:
            i = self.todo.popleft()
            self.running[self.pool.submit(copy_context().run, self._one, i)] = i  # the signed-in owner goes along

    def ready(self, timeout: float = 0) -> list[tuple[int, float, Exception | None]]:
        """Finished lines. A cancelled or paused job is raised here like in the main thread."""
        out: list[tuple[int, float, Exception | None]] = []
        for future in wait(self.running, timeout, FIRST_COMPLETED).done:
            i = self.running.pop(future)
            try:
                out.append((i, future.result(), None))
            except (ProviderError, FFmpegError) as exc:
                if isinstance(exc, tts.Refused):
                    self.limit = 1
                out.append((i, 0.0, exc))
        self._fill()
        return out


def run_voices(ctx: JobContext) -> tuple[list[str], dict]:
    """Prepare the takes. Online lines are spoken beside the local ones. One bad line is recorded and the film continues; a retry only repeats what is missing."""
    p = ctx.params
    pid = p["project_id"]
    require_project(ctx.settings, pid, p["asset_id"])
    if not p.get("authorized"):
        raise ProviderError("Confirm permission for the performances")
    movie = load_memory(ctx.settings, pid)
    states = cue_states(ctx.settings, pid, movie)
    allowed = times(movie)
    actors = {c.id: c for c in movie.characters}
    wanted, scenes = set(p.get("cues") or []), set(p.get("scenes") or [])
    reach = devmode.allowed(ctx.settings, pid, movie.lines, wanted)
    work = [
        (n, scene, cue)
        for n, (scene, cues) in enumerate(scene_groups(movie), 1)
        if not scenes or scene.id in scenes
        for cue in cues
        if cue.id in reach
        and (not wanted or cue.id in wanted)
        and (not p.get("character") or cue.character == p["character"])
        and states[cue.id]["state"] not in ("untranslated", "uncast")
        and (
            states[cue.id]["state"] == "failed"
            if p.get("failed_only")
            else states[cue.id]["state"] != "ready" or bool(wanted)
        )
    ]
    if any(
        not c.recording and len(voice_of(c, actors[c.character])) == 32
        for _, _, c in work
    ) and not voxcpm.status(ctx.settings).get("model_present"):
        raise ProviderError(
            "Start the local VoxCPM2 service with installed weights or supply recordings"
        )
    problems: dict[int, dict] = {}
    lines: dict[int, Line] = {}
    for i, (_, scene, cue) in enumerate(work):
        if len(cue.text) > 500 or not usable(cue.text):
            problems[i] = {"scene": scene.id, "cue": cue.id, "problem": "text", "detail": ""}
            continue
        lines[i] = as_line(cue, actors[cue.character])
        lines[i].room = allowed[cue.id] - (cue.end - cue.start)
    if ctx.settings.dub_whole_turns:
        # The neighbours come from the whole film, also when only one line is asked for. The render then finds the same recordings.
        from .turns import GIVEN, give_turns

        whole = {str(x.cue_id): x for c in movie.lines if c.character in actors and usable(c.text) and len(c.text) <= 500 for x in [as_line(c, actors[c.character])]}
        give_turns(list(whole.values()))
        for line in lines.values():
            if found := whole.get(str(line.cue_id)):
                for name in GIVEN:
                    setattr(line, name, getattr(found, name))
    done = 0
    streaks = {True: 0, False: 0}  # online and local voices fail for different reasons

    def finish(i: int, seconds: float, exc: Exception | None) -> None:
        nonlocal done
        done += 1
        n, scene, cue = work[i]
        online = _online(lines[i])
        streaks[online] = streaks[online] + 1 if exc else 0
        detail = str(exc) if exc else ""
        problem = "synthesis" if exc else ""
        record_take(ctx, lines[i], movie.glossary, seconds, detail and "synthesis", detail)
        if problem:
            problems[i] = {"scene": scene.id, "cue": cue.id, "problem": problem, "detail": detail[:300]}
        if streaks[online] >= 5:
            raise ProviderError(f"Five lines in a row could not be spoken. Finished takes are kept. Last error: {detail[:200]}")
        ctx.progress(1 + 98 * (done + len(work) - len(lines)) / len(work), f"Scene {n} · line {done}/{len(lines)}")

    def speak(i: int) -> float:
        line = lines[i]
        if line.recording:
            path = ctx.asset_path(line.recording, "audio")[1]
        else:
            spec = line_voice(ctx.settings, line, bool(p.get("online_voice")))
            path = checkpoint_take(ctx, spec, line.text, ctx.work / f"line-{i}.mp3", line)
        return media_info(path).duration

    with _OnlineLines(ctx, speak, [i for i, line in lines.items() if _online(line)]) as waiting:
        for i, line in lines.items():
            if _online(line):
                continue
            ctx.check()
            try:
                seconds, error = speak(i), None
            except (ProviderError, FFmpegError) as exc:
                seconds, error = 0.0, exc
            finish(i, seconds, error)
            for result in waiting.ready():
                finish(*result)
        while waiting:
            ctx.check()
            for result in waiting.ready(1.0):
                finish(*result)
    # Whether a take fits is known when its neighbours are spoken.
    after = cue_states(ctx.settings, pid, movie)
    for i, (_, scene, cue) in enumerate(work):
        if i not in problems and after[cue.id].get("problem") == "long":
            problems[i] = {"scene": scene.id, "cue": cue.id, "problem": "long", "detail": ""}
    skipped = sum(
        states[c.id]["state"] in ("untranslated", "uncast") for c in movie.lines
    )
    return [], {
        "ready": len(work) - len(problems),
        "problems": [problems[i] for i in sorted(problems)],
        "checked": len(work),
        "skipped": skipped,
        "requires_review": True,
    }
