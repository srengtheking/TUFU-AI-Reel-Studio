"""Film-wide direction for a saved dubbing project: story notes, Khmer dialogue and voice takes, scene by scene.

Every source line is sent at most once per task. Later requests carry short notes instead of the transcript.
Nothing here edits the project document: results are proposals the owner applies and saves in the editor.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import replace
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from .. import khmer_quality
from ..config import Settings, get_settings
from ..context import JobContext
from ..db import session
from ..media.ffmpeg import FFmpegError, media_info
from ..providers import ProviderError, gemini, voxcpm
from ..repository import JobRepo
from . import common, voice_director
from .anime import MAX_TEMPO, Line, checkpoint_take, give_room, line_voice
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
from .translate import wrong_letters

router = APIRouter(prefix="/api/assistant/dubbing-projects")
EDGE = {"male": "Piseth", "female": "Sreymom"}
BATCH = 12
STORY_CHARS = 9000
SCENE_CHARS = 5000


class DirectorIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    task: Literal["story", "translate", "review"]
    consent: StrictBool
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
        voice=voice if voice in ("Piseth", "Sreymom") else None,
        rate=cue.rate,
    )  # type: ignore[arg-type]


def times(movie: Movie) -> dict[str, float]:
    """Seconds each line may take, with the pause behind it (anime.give_room). The same for the scene list, the takes and the render."""
    lines = [Line.model_construct(cue_id=c.id, start=c.start, end=c.end, room=0.0) for c in movie.lines]
    give_room(lines)
    return {str(x.cue_id): x.seconds for x in lines}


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
                speed = max(1.0, take["seconds"] / allowed[cue.id])
                info.update(
                    state="failed" if speed > MAX_TEMPO else "ready",
                    seconds=round(take["seconds"], 2),
                    speed=round(speed, 3),
                )
                if speed > MAX_TEMPO:
                    info["problem"] = "long"
        states[cue.id] = info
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
    s = get_settings()
    movie = load_memory(s, pid)
    if b.task != "story" and movie.target != "km":
        raise HTTPException(
            422, "Movie direction writes Khmer. Use Translator for other languages."
        )
    try:
        _cloud(s)
    except ProviderError as exc:
        raise HTTPException(503, str(exc)) from exc
    title = {"story": "Story notes · ", "translate": "Khmer dialogue · ", "review": "Khmer review · "}[b.task] + movie.title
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
    return {"story": _story, "translate": _translate, "review": _review}[ctx.params["task"]](ctx)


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
        key = fingerprint("story-v2", recap, text, cast, movie.glossary)
        answer = checkpoint(ctx, "story", key)
        if answer is None:
            answer = llm.generate_json(
                s,
                (
                    "You prepare notes for the translators of a film dub. Read this part of the dialogue and continue the notes in plain English. "
                    "plot: the whole story so far, including the earlier recap, at most 1200 characters. genre and tone: a few words. "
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
                        "EARLIER RECAP", json.dumps(recap, ensure_ascii=False), 1800
                    )
                    + "\n"
                    + common.untrusted("DIALOGUE", text, STORY_CHARS + 2000)
                ),
                STORY_SCHEMA,
                system=common.GUARD,
                temperature=0.2,
            )
            checkpoint(ctx, "story", key, answer)
        limits = {"plot": 1500, "genre": 80, "tone": 80}
        recap = {
            k: (str(answer.get(k) or "").strip() or recap[k])[:size]
            for k, size in limits.items()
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


def _translate(ctx: JobContext) -> tuple[list[str], dict]:
    s = _cloud(ctx.settings)
    pid = ctx.params["project_id"]
    movie = load_memory(ctx.settings, pid)
    names = {c.id: c.name for c in movie.characters}
    wanted, scenes = set(ctx.params.get("cues") or []), set(
        ctx.params.get("scenes") or []
    )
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
            if c.source.strip() and (c.id in wanted if wanted else not c.text.strip())
        ]
        fresh = []
        for cue in todo:
            old = memory.get((source_key(cue.source), cue.character))
            if old and not cue.text.strip() and _reusable(cue.source):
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
        key = fingerprint("km-v3", inputs, history, [(c.id, c.text) for c in batch])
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
    batches = []
    for scene, cues in scene_groups(movie):
        todo = [
            c
            for c in cues
            if c.source.strip() and c.text.strip() and (not scenes or scene.id in scenes) and (not wanted or c.id in wanted)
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
            if not usable(better) or any(i["severity"] == "error" for i in khmer_quality.rules(better, spelled)["issues"]):
                better = ""  # the finding stays, its correction is not good Khmer either
            found[cue.id] = {
                "text": cue.text,
                "kind": x["kind"],
                "severity": "error" if x.get("severity") == "error" else "minor",
                "why": str(x.get("why") or "")[:300],
                "better": better,
            }
    asked = {c.id for _, batch in batches for c in batch}
    states = cue_states(ctx.settings, ctx.params["project_id"], movie)
    long = [c for c in movie.lines if c.id in asked and states[c.id].get("problem") == "long" and not c.recording and c.id not in {q for f in failed for q in f["cues"]}]
    for i in range(0, len(long), BATCH):
        ctx.check()
        ctx.progress(98, f"Shorter lines · {i + 1}/{len(long)}")
        _shorten(ctx, movie, long[i : i + BATCH], states, names, found)
    return [], {"task": "review", "issues": found, "checked": checked, "failed": failed, "requires_review": True}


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


def tone(cue: Cue) -> str:
    """The delivery in words, so the dialogue fits the performance."""
    if cue.delivery is None:
        return cue.emotion
    return voice_director.control(cue.delivery, "voxcpm", cue.emotion).emotion


def usable(text: str) -> bool:
    return (
        0 < len(text) <= 500
        and any("ក" <= c <= "អ" for c in text)
        and not wrong_letters(text, "km")
    )


def run_voices(ctx: JobContext) -> tuple[list[str], dict]:
    """Prepare takes scene by scene. One bad line is recorded and the film continues; a retry only repeats what is missing."""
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
    work = [
        (n, scene, cue)
        for n, (scene, cues) in enumerate(scene_groups(movie), 1)
        if not scenes or scene.id in scenes
        for cue in cues
        if (not wanted or cue.id in wanted)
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
    ready, streak = 0, 0
    problems: list[dict] = []
    for i, (n, scene, cue) in enumerate(work):
        ctx.check()
        ctx.progress(1 + 98 * i / len(work), f"Scene {n} · line {i + 1}/{len(work)}")
        seconds, problem, detail = 0.0, "", ""
        if len(cue.text) > 500 or not usable(cue.text):
            problems.append(
                {"scene": scene.id, "cue": cue.id, "problem": "text", "detail": ""}
            )
            continue
        line = as_line(cue, actors[cue.character])
        line.room = allowed[cue.id] - (cue.end - cue.start)
        try:
            if line.recording:
                path = ctx.asset_path(line.recording, "audio")[1]
            else:
                spec = line_voice(ctx.settings, line, bool(p.get("online_voice")))
                path = checkpoint_take(
                    ctx, spec, line.text, ctx.work / f"line-{i}.mp3", line
                )
            seconds = media_info(path).duration
            streak = 0
        except (ProviderError, FFmpegError) as exc:
            problem, detail = "synthesis", str(exc)
            streak += 1
        if not problem and seconds / line.seconds > MAX_TEMPO:
            problem = "long"
        record_take(
            ctx,
            line,
            movie.glossary,
            seconds,
            problem if problem != "long" else "",
            detail,
        )
        if problem:
            problems.append(
                {
                    "scene": scene.id,
                    "cue": cue.id,
                    "problem": problem,
                    "detail": detail[:300],
                }
            )
        else:
            ready += 1
        if streak >= 5:
            raise ProviderError(
                f"Five lines in a row could not be spoken. Finished takes are kept. Last error: {detail[:200]}"
            )
    skipped = sum(
        states[c.id]["state"] in ("untranslated", "uncast") for c in movie.lines
    )
    return [], {
        "ready": ready,
        "problems": problems,
        "checked": len(work),
        "skipped": skipped,
        "requires_review": True,
    }
