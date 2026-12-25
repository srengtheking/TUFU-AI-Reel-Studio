"""Character recognition of a film project: faces, moving mouths, voices and the conversation, for every line.

The pictures stay on this computer. Gemini receives the dialogue, the character notes and the measured results as names and numbers, never a picture
or a sound. The result is a proposal. A person's decision (a face named, a line confirmed) is kept for every later analysis and always wins."""

from __future__ import annotations

import json
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Annotated
from uuid import uuid4

import numpy as np
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StringConstraints

from ..config import Settings, get_settings
from ..context import JobContext
from ..db import session
from ..media.ffmpeg import media_info
from ..providers import ProviderError, gemini
from ..repository import AssetRepo, JobRepo
from . import common, faces, who_speaks
from .movie_dubbing import Movie, checkpoint, fingerprint, load_memory, require_project, save_project

router = APIRouter(prefix="/api/assistant/dubbing-projects", tags=["dubbing"])
Id = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{32}$")]
PART_S = 120.0
SAME_PERSON = 0.5  # a new group is the person of an earlier analysis
SHOWN = 40  # people offered for naming
PICTURES = 3
BATCH, BEFORE = 40, 8


def vague(name: str) -> bool:
    return name.startswith(("Voice ", "Unclear", "Speaker "))


# --- storage ----------------------------------------------------------------------------------------------------------------------


def load(s: Settings, pid: str) -> dict:
    with session(s) as db:
        row = db.execute("SELECT payload,updated FROM dub_checkpoints WHERE project=? AND stage='people' AND digest='latest'", (pid,)).fetchone()
    empty: dict = {"people": [], "lines": {}, "confirmed": {}, "window": None, "at": None}
    return empty | json.loads(row["payload"]) | {"at": row["updated"]} if row else empty


def store(s: Settings, pid: str, record: dict) -> None:
    record = {k: v for k, v in record.items() if k != "at"}
    with session(s) as db:
        db.execute("INSERT OR REPLACE INTO dub_checkpoints(project,stage,digest,payload,updated) VALUES(?,'people','latest',?,?)", (pid, json.dumps(record, ensure_ascii=False), time.time()))


def pack(t: faces.Track) -> dict:
    assert t.vector is not None
    return {"start": round(t.start, 3), "width": round(t.width), "best": round(float(t.best), 3), "shown": [round(t.shown[0], 3), list(t.shown[1])],
            "mouth": [round(float(x), 2) for x in t.mouth], "vector": [round(float(x), 4) for x in t.vector]}


def unpack(x: dict) -> faces.Track:
    box = tuple(x["shown"][1])
    return faces.Track(x["start"], [box], x["mouth"], np.array(x["vector"], dtype=np.float32), x["best"], shown=(x["shown"][0], box))


def folder(s: Settings, pid: str) -> Path:
    return s.data_dir / "faces" / pid


# --- parts of the job -------------------------------------------------------------------------------------------------------------


def settled_as(record: dict, cue: str) -> str | None:
    """The character of a line that a person confirmed, or that the measurement and the conversation agreed on."""
    line = record["lines"].get(cue) or {}
    return record["confirmed"].get(cue) or (line.get("said") if line.get("sure") else None)


def watch(ctx: JobContext, src: Path, first: float, stop: float, height: int) -> list[faces.Track]:
    """Face tracks of the wanted part; every two minutes of film are kept, so a stopped job goes on where it was."""
    asset = ctx.params["asset_id"]
    starts = np.arange(first // PART_S * PART_S, stop, PART_S)
    length = media_info(src).duration
    tracks = []
    for n, a in enumerate(starts):
        ctx.check()
        ctx.progress(2 + 68 * n / len(starts), f"Faces and mouths · {n + 1}/{len(starts)}")
        key = fingerprint("faces-v1", asset, float(a), PART_S)
        saved = checkpoint(ctx, "faces", key)
        if saved is None:
            found = faces.scan(ctx.settings, src, float(a), min(length, float(a) + PART_S), height)
            saved = checkpoint(ctx, "faces", key, {"tracks": [pack(t) for t in found]}) or {}
        tracks += [unpack(x) for x in saved["tracks"]]
    return tracks


def people_of(tracks: list[faces.Track], members: list[list[int]], old: list[dict]) -> list[dict]:
    """One record for each face group. A group that looks like a person of an earlier analysis keeps that person's id and name."""
    out = []
    left = list(old)
    for m in members:
        v = np.sum([tracks[i].vector * min(4.0, tracks[i].end - tracks[i].start) for i in m], axis=0)
        v = v / (np.linalg.norm(v) or 1)
        hit = max(left, key=lambda p: float(np.dot(p["vector"], v)), default=None)
        if hit is not None and float(np.dot(hit["vector"], v)) >= SAME_PERSON:
            left.remove(hit)
        else:
            hit = None
        out.append({"id": hit["id"] if hit else uuid4().hex, "character": hit["character"] if hit and hit["by_owner"] else None, "by_owner": bool(hit and hit["by_owner"]),
                    "vector": [round(float(x), 4) for x in v], "seconds": round(sum(tracks[i].end - tracks[i].start for i in m), 1),
                    "first": round(min(tracks[i].start for i in m), 1), "pictures": 0})
    return out


def pictures(s: Settings, pid: str, src: Path, person: dict, tracks: list[faces.Track], size: tuple[int, int]) -> int:
    """Small pictures of the clearest moments for the owner, who names the face. They never leave this computer."""
    out = folder(s, pid)
    out.mkdir(parents=True, exist_ok=True)
    scale = size[0] / faces.WIDTH
    count = 0
    for t in sorted(tracks, key=lambda t: -t.best)[:PICTURES]:
        at, (x, y, w, h) = t.shown
        pad = w * 0.35
        left, top = max(0, (x - pad) * scale), max(0, (y - pad) * scale)
        width, height = min(size[0] - left, (w + 2 * pad) * scale), min(size[1] - top, (h + 2 * pad) * scale)
        if width < 16 or height < 16:
            continue
        target = out / f"{person['id']}-{count}.jpg"
        p = subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{max(0, at):.3f}", "-i", str(src), "-frames:v", "1", "-vf",
                            f"crop={int(width)}:{int(height)}:{int(left)}:{int(top)},scale=120:150:force_original_aspect_ratio=increase,crop=120:150", str(target)], capture_output=True, timeout=60)
        count += p.returncode == 0 and target.is_file()
    return count


def evidence(movie: Movie, lines: list[who_speaks.Spoken], result: dict[str, tuple[str, float]], named: dict[int, str]) -> dict[str, dict]:
    """What was measured for each line, by character id."""
    voices: dict[str, np.ndarray] = {}
    vague_ids = {c.id for c in movie.characters if vague(c.name)}
    for who in {r[0] for r in result.values()} - vague_ids:
        mine = [who_speaks._unit(x.vector) for x in lines if x.vector is not None and result[x.id][0] == who]
        if mine:
            voices[who] = who_speaks._unit(np.sum(mine, axis=0))
    out = {}
    for x in lines:
        moving = [named[g] for g, m in x.faces.items() if g in named and m > who_speaks.ACTIVE]
        still = [named[g] for g, m in x.faces.items() if g in named and m <= who_speaks.STILL and named[g] not in moving]
        like = sorted(((round(float(v @ who_speaks._unit(x.vector)), 2), who) for who, v in voices.items()), reverse=True)[:3] if x.vector is not None else []
        out[x.id] = {"measured": result[x.id][0], "lead": result[x.id][1], "moving": sorted(set(moving)), "still": sorted(set(still)), "like": {who: n for n, who in like}}
    return out


def judge(ctx: JobContext, movie: Movie, cues: list, seen: dict[str, dict]) -> tuple[dict[str, str], list[dict]]:
    """Gemini weighs the conversation with the measured results. line -> character id, and the parts that could not be asked."""
    from ..providers import llm, ollama
    from .movie_director import SPEAKER_SCHEMA, _cloud

    s = ollama.km_settings(_cloud(ctx.settings))
    names = {c.id: c.name for c in movie.characters}
    by_name = {c.name.casefold(): c.id for c in movie.characters}
    about = [{"name": c.name, "about": " ".join(x for x in (c.identity, c.relationships) if x)[:300]} for c in movie.characters if not vague(c.name)]
    said: dict[str, str] = {}
    failed: list[dict] = []
    total = max(1, len(cues))
    for at in range(0, len(cues), BATCH):
        ctx.check()
        ctx.progress(76 + 22 * at / total, f"Conversation · {at}/{total}")
        first = max(0, at - BEFORE)
        rows = []
        for i, c in enumerate(cues[first : at + BATCH]):
            e = seen[c.id]
            rows.append({"id": i, "at": round(c.start, 1), "to": round(c.end, 1), "says": c.source[:400], "mouth_moves": [names[x] for x in e["moving"]], "visible_silent": [names[x] for x in e["still"]],
                         "voice_like": {names[k]: v for k, v in e["like"].items()}} | ({"who": names[c.character]} if e.get("confirmed") else {}))
        until = cues[min(len(cues), at + BATCH) - 1].end
        ordered = sorted((x for x in movie.scenes if x.start < until), key=lambda x: x.start)
        scenes = " ".join(x.summary for x, after in zip(ordered, [*ordered[1:], None], strict=True) if after is None or after.start > cues[first].start)
        key = fingerprint("who-v1", rows, about, movie.plot[:1200], scenes)
        answer = checkpoint(ctx, "speakers", key)
        try:
            if answer is None:
                answer = llm.generate_json(
                    s,
                    "These are the subtitles of a film in order, with their time in seconds. Find out who says each line. There are three kinds of evidence. The conversation: names of address, "
                    "questions and answers, the story, who is on the phone. mouth_moves: people in the picture whose mouth moves during the line; this is strong, but in a reaction shot the speaker is "
                    "not in the picture. visible_silent: people in the picture whose mouth is still. voice_like: how much the voice resembles a person, 1 is most; it confuses people of the same sex and is "
                    "weak for short lines. Voices on the phone and people behind the camera are not in the picture. A sentence that runs on over several lines has one speaker. A person does not call "
                    "themself by name. A given who is confirmed. who: exactly one name from CHARACTERS, or \"unknown\" when it cannot be decided. Answer every line once.\n\n"
                    + common.untrusted("STORY", f"{movie.plot[:1200]}\n{scenes[:1500]}", 3000)
                    + "\n" + common.untrusted("CHARACTERS", json.dumps(about, ensure_ascii=False), 8000)
                    + "\n" + common.untrusted("LINES", json.dumps(rows, ensure_ascii=False), 30000),
                    SPEAKER_SCHEMA, system=common.GUARD, temperature=0.0,
                )
                checkpoint(ctx, "speakers", key, {"lines": answer.get("lines") or []})
        except ProviderError as exc:
            quota = isinstance(exc, gemini.QuotaExceeded)
            failed.append({"cues": [c.id for c in cues[at:] if quota or c in cues[at : at + BATCH]], "error": str(exc)[:300]})
            if quota:
                break  # what was answered is kept; the next run goes on from here
            continue
        for x in answer.get("lines") or []:
            if isinstance(x, dict) and type(x.get("id")) is int and at - first <= x["id"] < len(rows):
                who = by_name.get(str(x.get("who") or "").strip().casefold())
                if who:
                    said[cues[first + x["id"]].id] = who
    return said, failed


def verdicts(cues: list, seen: dict[str, dict], said: dict[str, str]) -> dict:
    """Proposal in the form of the speaker task. ``sure``: measurement and conversation name the same person, and the
    measurement has a clear lead. 166 of 170 such lines were right on labelled film lines; without the lead 182 of 195 (docs/DUBBING_ACCEPTANCE.md)."""
    out: dict = {"speakers": {}, "confirmed": [], "sure": [], "undecided": [], "open": []}
    for c in cues:
        e = seen[c.id]
        if e.get("confirmed"):
            continue
        who = said.get(c.id)
        e["said"], e["sure"] = who, who is not None and who == e["measured"] and e["lead"] >= who_speaks.SURE
        if who is None:
            out["undecided"].append(c.id)
        elif who == c.character:
            if e["sure"]:
                out["confirmed"].append(c.id)
            else:
                out["undecided"].append(c.id)
        else:
            out["speakers"][c.id] = {"from": c.character, "to": who}
            if e["sure"]:
                out["sure"].append(c.id)
        if c.id in out["undecided"] and (e["measured"] != c.character or e["lead"] < who_speaks.SURE):
            out["open"].append(c.id)  # the name in the project has no good support: it goes to the Review Center
    return out


# --- job --------------------------------------------------------------------------------------------------------------------------


def run_people(ctx: JobContext) -> tuple[list[str], dict]:
    from .movie_speakers import exact_vectors, line_vectors

    s, p = ctx.settings, ctx.params
    pid = p["project_id"]
    require_project(s, pid, p["asset_id"])
    asset = AssetRepo(s).get(p["asset_id"])
    if not asset or not p.get("authorized"):
        raise ProviderError("Confirm permission for the film")
    faces.models(s)
    src = s.assets_dir / asset["id"] / asset["filename"]
    info = media_info(src)
    if not info.display_size[0]:
        raise ProviderError("The film has no picture")
    size = info.display_size
    height = round(faces.WIDTH * size[1] / size[0] / 2) * 2
    first, stop = p["start"], min(info.duration, p.get("end") or info.duration)
    tracks = watch(ctx, src, first, stop, height)
    ctx.progress(71, "Faces that belong together")
    movie = load_memory(s, pid)
    known = {c.id for c in movie.characters}
    record = load(s, pid)
    members = who_speaks.groups(tracks)
    people = people_of(tracks, members, record["people"])
    named = {i: x["character"] for i, x in enumerate(people) if x["by_owner"] and x["character"] in known}
    nobody = {i for i, x in enumerate(people) if x["by_owner"] and not x["character"]}
    voices = line_vectors(ctx, movie) | exact_vectors(ctx, movie, src, (first, stop))
    cues = sorted((c for c in movie.lines if first <= c.start < stop), key=lambda c: c.start)
    if not cues:
        raise ProviderError("There are no lines in this part of the film")
    confirmed = {k: v for k, v in record["confirmed"].items() if v in known}
    lines = [who_speaks.Spoken(c.id, c.start, c.end, voices[c.id][0] if c.id in voices else None, confirmed.get(c.id, c.character), c.id in confirmed) for c in cues]
    who_speaks.look(lines, tracks, members)
    for x in lines:
        x.faces = {g: m for g, m in x.faces.items() if g not in nobody}
    # Lines that were settled in another part of the film show how the characters sound.
    settled = [who_speaks.Spoken(c.id, c.start, c.end, voices[c.id][0], c.character, True) for c in movie.lines
               if c.id in voices and not first <= c.start < stop and settled_as(record, c.id) == c.character]
    nameless = frozenset(c.id for c in movie.characters if vague(c.name))
    result, found = who_speaks.decide(lines + settled, named, nameless)
    seen = evidence(movie, lines, result, found)
    for x in lines:
        if x.fixed:
            seen[x.id]["confirmed"] = True
    for i, who in found.items():
        people[i]["character"] = who
    keep = [i for i, x in enumerate(people) if (i < SHOWN and x["seconds"] >= 2) or x["by_owner"] or i in found]
    ctx.progress(73, "Pictures of the people")
    with ThreadPoolExecutor(3) as pool:
        for i, n in zip(keep, pool.map(lambda i: pictures(s, pid, src, people[i], [tracks[t] for t in members[i]], size), keep), strict=True):
            people[i]["pictures"] = n
    said, failed = judge(ctx, movie, cues, seen) if p.get("cloud") else ({}, [])
    if said:  # the conversation is one more piece of evidence, together with voice, mouth and the first analysis
        result, found = who_speaks.decide(lines + settled, {**named, **found}, nameless, said)
        for x in lines:
            if not x.fixed:
                seen[x.id]["heard"], (seen[x.id]["measured"], seen[x.id]["lead"]) = seen[x.id]["measured"], result[x.id]
    out = verdicts(cues, seen, said)
    record = load(s, pid)  # the owner may have confirmed lines meanwhile
    ids = {people[i]["id"] for i in keep}
    here = {c.id for c in cues}
    store(s, pid, {"people": [people[i] for i in keep] + [x for x in record["people"] if x["id"] not in ids and x["by_owner"]], "confirmed": record["confirmed"],
                   "lines": {k: v for k, v in record["lines"].items() if k not in here} | seen, "window": [first, stop]})
    return [], {"task": "speakers", **out, "failed": failed, "faces": len(tracks), "people": len(keep), "named": len(found), "requires_review": True}


# --- routes -----------------------------------------------------------------------------------------------------------------------


class PeopleIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    authorized: StrictBool
    cloud: StrictBool = False  # the owner allows the dialogue and the measured results to go to Gemini
    start: float = Field(default=0, ge=0, le=10800)
    end: float | None = Field(default=None, gt=0, le=10800)


class NameIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    character: Id | None  # None: nobody of the film, for example a hand or an animal


class WhoIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    character: Id


@router.post("/{pid}/recognition", status_code=201)
def begin(pid: Id, b: PeopleIn) -> dict:
    from ..api import job_out

    if not b.authorized:
        raise HTTPException(403, "Confirm permission for the film")
    if b.end is not None and b.end <= b.start:
        raise HTTPException(422, "The end must be after the start")
    s = get_settings()
    movie = load_memory(s, pid)
    try:
        faces.models(s)
    except ProviderError as exc:
        raise HTTPException(409, str(exc)) from exc
    return job_out(JobRepo(s).create("dub_people", b.model_dump() | {"project_id": pid, "asset_id": movie.asset_id}, title=f"Character recognition · {movie.title}"[:200]))


@router.get("/{pid}/recognition")
def show(pid: Id) -> dict:
    s = get_settings()
    load_memory(s, pid)
    record = load(s, pid)
    return record | {"people": [{k: v for k, v in x.items() if k != "vector"} for x in record["people"]]}


@router.get("/{pid}/recognition/{person}/{n}.jpg", include_in_schema=False)
def picture(pid: Id, person: Id, n: int) -> FileResponse:
    s = get_settings()
    load_memory(s, pid)
    path = folder(s, pid) / f"{person}-{n}.jpg"
    if not 0 <= n < PICTURES or not path.is_file():
        raise HTTPException(404, "No picture")
    return FileResponse(path, media_type="image/jpeg")


@router.put("/{pid}/recognition/people/{person}")
def name_person(pid: Id, person: Id, b: NameIn) -> dict:
    s = get_settings()
    movie = load_memory(s, pid)
    if b.character and b.character not in {c.id for c in movie.characters}:
        raise HTTPException(404, "Character not found")
    record = load(s, pid)
    hit = next((x for x in record["people"] if x["id"] == person), None)
    if not hit:
        raise HTTPException(404, "Person not found")
    hit["character"], hit["by_owner"] = b.character, True
    store(s, pid, record)
    return show(pid)


@router.put("/{pid}/recognition/lines/{cue}")
def confirm_line(pid: Id, cue: Id, b: WhoIn) -> dict:
    """A person says who speaks. Only this line changes; its voice take becomes outdated when the character is another one."""
    s = get_settings()
    movie = load_memory(s, pid)
    line = next((x for x in movie.lines if x.id == cue), None)
    if not line or b.character not in {c.id for c in movie.characters}:
        raise HTTPException(404, "Line or character not found")
    changed = line.character != b.character
    line.character, line.review = b.character, False
    save_project(movie, pid)
    record = load(s, pid)
    record["confirmed"][cue] = b.character
    record["lines"].setdefault(cue, {})["confirmed"] = True
    store(s, pid, record)
    return {"id": cue, "character": b.character, "changed": changed}
