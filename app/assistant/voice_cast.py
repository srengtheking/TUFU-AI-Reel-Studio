"""Character voices of a film: one lasting designed voice per character, kept in the project and used in every episode.

A voice is *designed*: a description is written from what was measured in the original dialogue (pitch, pace, loudness, liveliness) and from the
owner's character notes (age, temperament). VoxCPM2 speaks one Khmer sentence with it, and that recording is the voice for every line
(``anime.anchored``). No recording of an actor goes into it. A voice cloned from a person needs a preset with a recorded permission.

Several versions are made; the one that is clear, near the original pitch and least like the voices already cast is proposed. These are measurements,
not a judgement about how pleasant or natural a voice is."""

from __future__ import annotations

import json
import math
import re
import shutil
import time
from difflib import SequenceMatcher
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from .. import voices
from ..config import Settings, get_settings
from ..context import JobContext
from ..db import session
from ..heavy import heavy
from ..media.ffmpeg import FFmpegError, media_info, run
from ..providers import ProviderError, transcribe, voxcpm
from ..repository import AssetRepo, JobRepo, VoicePresetRepo
from ..voiceclean import client, measure, pipeline
from . import take_check
from .anime import ANCHOR, anchored
from .movie_dubbing import Character, Id, Movie, load_memory, owner, require_project, save_project

router = APIRouter(prefix="/api/assistant/dubbing-projects")
STOCK = {"male": "Piseth", "female": "Sreymom", "Piseth": "Piseth", "Sreymom": "Sreymom"}
ALIKE = 0.75  # ECAPA likeness of two test sentences from which characters are reported as hard to tell apart (one voice with different lines: about 0.65)
CLEAR = 0.6  # share of the test sentence that speech recognition must find again
MAX_SHIFT = 5.0  # semitones between the original and the designed voice
MAN_TOP, WOMAN_LOW = 175, 165  # Hz; a designed voice beyond these is heard as the other sex
TEXTURES = ("clear", "slightly husky", "smooth", "bright", "warm", "slightly nasal", "resonant", "breathy", "crisp", "velvety")
TEMPERS = ("confident", "shy", "cold", "warm", "gentle", "proud", "cheerful", "serious", "arrogant", "calm", "kind", "playful", "strict", "polite", "nervous", "anxious",
           "tough", "sarcastic", "elegant", "curious", "gossipy", "teasing", "persistent", "authoritative", "boastful", "awkward", "vindictive", "professional", "energetic")


# --- measured traits -------------------------------------------------------------------------------------------------


def _spread(values: list[float]) -> float:
    ordered = sorted(values)
    return ordered[len(ordered) * 3 // 4] - ordered[len(ordered) // 4]


def traits(movie: Movie, actor: Character) -> dict:
    """What the original lines of a character sound like, compared with the rest of the film. Uncertain lines are used only when there are no others."""
    mine = [c for c in movie.lines if c.character == actor.id and c.turns]
    sure = [c for c in mine if not c.review] or mine
    turns = [t for c in sure for t in c.turns]
    everyone = [t for c in movie.lines for t in c.turns]
    pitches = [t.pitch_hz for t in turns if t.pitch_hz]
    paces = [t.pace for t in turns if t.pace]
    levels, all_levels, all_paces = [t.level_db for t in turns], [t.level_db for t in everyone], [t.pace for t in everyone if t.pace]
    moods: dict[str, int] = {}
    for t in turns:
        if t.emotion:
            moods[t.emotion] = moods.get(t.emotion, 0) + 1
    notes = f"{actor.identity} {actor.personality} {actor.style}"
    age = re.search(r"\b(?:about|aged?|around)?\s*(\d{2})\b(?!\s*(?:Hz|lines))", actor.identity)
    word = re.search(r"\b(?:(woman|girl|female|lady)|(man|boy|male|gentleman))\b", actor.identity, re.I)
    return {
        "lines": len(mine), "sure": len([c for c in mine if not c.review]),
        "pitch_hz": round(median(pitches)) if pitches else None,
        "pitch_spread": round(12 * math.log2((median(pitches) + _spread(pitches) / 2) / max(50.0, median(pitches) - _spread(pitches) / 2)), 1) if len(pitches) >= 4 else None,
        "pace": round(median(paces) / median(all_paces), 2) if paces and all_paces else None,
        "level": round(median(levels) - median(all_levels), 1) if levels else None,
        "pause": round(median(t.pause for t in turns), 2) if turns else None,
        "moods": dict(sorted(moods.items(), key=lambda x: -x[1])[:3]),
        "age": int(age[1]) if age and 5 <= int(age[1]) <= 99 else None,  # from the notes; a voice does not tell an age reliably
        "person": ("woman" if word[1] else "man") if word else "",  # from the notes too, never from a speaker number
        "temper": [x for x in TEMPERS if re.search(rf"\b{x}\b", notes, re.I)][:2],
    }


def describe(x: dict, version: int = 0) -> str:
    """An English voice description for VoxCPM2. Only things that were measured or noted, and a texture that makes the versions different."""
    hz, person = x["pitch_hz"], x["person"]
    if not person:  # unknown: the register of the voice, not a statement about the person
        person = "person with a " + ("feminine" if hz and hz >= 180 else "masculine" if hz and hz <= 150 else "neutral") + " voice"
    female = "woman" in person or "feminine" in person
    if not hz:
        depth = "medium"
    elif female:
        depth = "low" if hz < 195 else "medium" if hz < 225 else "medium high" if hz < 250 else "high"
    else:
        depth = "very deep" if hz < 95 else "deep" if hz < 115 else "medium low" if hz < 135 else "medium" if hz < 155 or (x["age"] or 0) >= 40 or (x["pitch_spread"] or 0) >= 7 else "light, higher"
    words = [f"A {person}" + (f" of {x['age']}" if x["age"] else ""), f"{TEXTURES[version % len(TEXTURES)]} {depth} {'male ' if person == 'man' else ''}voice"]
    if x["temper"]:
        words.append(" and ".join(x["temper"]))
    if x["pace"] and x["pace"] >= 1.15:
        words.append("speaks quickly")
    elif x["pace"] and x["pace"] <= 0.85:
        words.append("speaks slowly")
    if x["level"] is not None and x["level"] >= 2.5:
        words.append("energetic")
    elif x["level"] is not None and x["level"] <= -2.5:
        words.append("soft-spoken")
    if x["pitch_spread"] is not None and x["pitch_spread"] >= 7:
        words.append("lively intonation")
    return ", ".join(words)


# --- measuring designed voices ------------------------------------------------------------------------------------------


def shift(a: float | None, b: float | None) -> float | None:
    return round(12 * math.log2(a / b), 1) if a and b else None


def listen_to(ctx: JobContext, files: list[Path]) -> list[dict]:
    """Pitch and speaker vector of finished recordings, in one request.

    The pitch is measured here: the service also counts frames without a voice, and a voice of 239 Hz was reported as 135."""
    import numpy as np

    root = ctx.settings.data_dir / "voiceclean"
    root.mkdir(exist_ok=True)
    sounds = [measure.load(f)[: 30 * measure.SR] for f in files]
    spans, at, gap = [], 0.0, np.zeros(measure.SR // 2, dtype=np.float32)
    for x in sounds:
        spans.append({"start": at, "end": at + len(x) / measure.SR})
        at += (len(x) + len(gap)) / measure.SR
    with TemporaryDirectory(dir=root) as folder:
        wav = Path(folder) / "all.wav"
        pipeline.write_wav(np.concatenate([y for x in sounds for y in (x, gap)]), measure.SR, wav)
        with heavy(ctx.settings, "Compare character voices", check=ctx.check, uses="voiceclean"):
            found = client.call(ctx.settings, "/speakers", {"path": client.rel(ctx.settings, wav), "method": "ecapa", "segments": spans, "include_embeddings": True, "min_seconds": 0.3})["segments"]
    return [{"pitch_hz": take_check.sound(y)["hz"], "vector": x.get("embedding")} for x, y in zip(found, sounds, strict=True)]


def wrong_register(found: dict, hz: float | None) -> bool:
    """A man who sounds like a woman or the other way round. The description of a voice promises nothing, so the finished voice is measured."""
    if not hz or (found["age"] or 99) < 15:
        return False
    person, actor = found["person"], found["pitch_hz"] or 0
    if person == "man" or not person and 0 < actor <= 150:
        return hz > MAN_TOP
    if person == "woman" or not person and actor >= 200:
        return hz < WOMAN_LOW
    return False


def likeness(a: list[float] | None, b: list[float] | None) -> float | None:
    if not a or not b:
        return None
    size = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(x * x for x in b))
    return round(sum(x * y for x, y in zip(a, b, strict=True)) / size, 3) if size else None


def clearness(ctx: JobContext, wav: Path, text: str) -> float | None:
    """How much of a sentence speech recognition finds again."""
    from .dub_quality import _compact

    settings = ctx.settings
    if not transcribe.status(settings).get("ready"):
        return None
    heard = " ".join(s["text"] for s in transcribe.transcribe(settings, wav, "km", check=ctx.check, use_dictionary=False)["segments"])
    return round(SequenceMatcher(None, _compact(text), _compact(heard), autojunk=False).ratio(), 3)


def choose(rows: list[dict], taken: list[tuple[str, list[float]]]) -> int | None:
    """Clear, near the original pitch, and unlike everyone who is cast already. ``None``: no version is usable."""
    best: tuple[float, int] | None = None
    for i, row in enumerate(rows):
        near = [(likeness(row["vector"], v) or 0.0, name) for name, v in taken]
        row["nearest"], row["nearest_name"] = max(near) if near else (None, "")
        far = abs(row["shift"]) if row["shift"] is not None else 0.0
        if row["clear"] is not None and row["clear"] < CLEAR or far > MAX_SHIFT or row.get("wrong"):
            continue
        score = (row["nearest"] or 0.0) + 0.03 * far - 0.4 * (row["clear"] or 0.0)
        if best is None or score < best[0]:
            best = (score, i)
    return best[1] if best else None


# --- the job --------------------------------------------------------------------------------------------------------------


class CastIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    authorized: StrictBool
    characters: list[Id] = Field(default_factory=list, max_length=200)  # empty = everyone with a stock voice or none
    versions: int = Field(default=3, ge=1, le=6)
    apply: StrictBool = False  # use the best version at once; otherwise it is only proposed


def wanted(movie: Movie) -> list[str]:
    used = {c.character for c in movie.lines}
    return [c.id for c in movie.characters if c.id in used and not c.locked and len(c.voice) != 32]


@router.post("/{pid}/cast", status_code=201)
def start(pid: Id, b: CastIn) -> dict:
    from ..api import job_out

    if not b.authorized:
        raise HTTPException(403, "Confirm permission for the performances")
    s = get_settings()
    movie = load_memory(s, pid)
    known = {c.id: c for c in movie.characters}
    chosen = b.characters or wanted(movie)
    if any(x not in known for x in chosen):
        raise HTTPException(422, "Choose characters of this film")
    if locked := [known[x].name for x in chosen if known[x].locked]:
        raise HTTPException(409, "Unlock first: " + ", ".join(locked[:5]))
    if not chosen:
        raise HTTPException(409, "Every character already has an own voice")
    return job_out(JobRepo(s).create("dub_cast", b.model_dump() | {"characters": chosen, "project_id": pid, "asset_id": movie.asset_id}, title=f"Character voices · {movie.title}"[:200]))


def run_cast(ctx: JobContext) -> tuple[list[str], dict]:
    p = ctx.params
    s, pid = ctx.settings, p["project_id"]
    require_project(s, pid, p["asset_id"])
    if not p.get("authorized"):
        raise ProviderError("Confirm permission for the performances")
    if not voxcpm.status(s).get("model_present"):
        raise ProviderError("Start the local VoxCPM2 service first. Stock voices are never used instead.")
    movie = load_memory(s, pid)
    count = dict.fromkeys((c.id for c in movie.characters), 0)
    for c in movie.lines:
        count[c.character] += 1
    actors = sorted((c for c in movie.characters if c.id in set(p["characters"]) and not c.locked), key=lambda c: -count[c.id])
    round_ = _rounds(s, pid)
    rows: dict[str, list[dict]] = {}
    total = max(1, len(actors) * p["versions"])
    for i, actor in enumerate(actors):
        found = traits(movie, actor)
        first = (round_.get(actor.id, 0) * p["versions"] + i) % len(TEXTURES)  # another try gives other voices, two similar people start differently
        rows[actor.id] = []
        for n in range(p["versions"]):
            ctx.check()
            ctx.progress(2 + 58 * (i * p["versions"] + n) / total, f"{actor.name} · voice {n + 1}/{p['versions']}")
            design = describe(found, first + n)
            seed = 1000 + 7919 * ((round_.get(actor.id, 0) * p["versions"] + n) * 31 + i) % 1_000_000
            spec = anchored(s, voices.VoiceSpec("voxcpm", design=design, cfg=2.0, steps=10, seed=seed), ctx.check)
            assert spec.ref_path
            name = f"{actor.id}-{n + 1}.wav"
            shutil.copyfile(spec.ref_path, ctx.out / name)
            rows[actor.id].append({"design": design, "seed": seed, "file": name, "path": spec.ref_path, "seconds": round(media_info(spec.ref_path).duration, 2)})
    others = [c for c in movie.characters if c.id not in rows and len(c.voice) == 32 and count[c.id]]
    known = [(c, anchor_of(s, c.voice, ctx)) for c in others]
    known = [(c, f) for c, f in known if f]
    ctx.progress(62, "Comparing voices")
    flat = [x for group in rows.values() for x in group]
    heard = listen_to(ctx, [*(x["path"] for x in flat), *(f for _, f in known)])
    for x, h in zip(flat, heard, strict=False):
        x |= h
    taken = [(c.name, h["vector"]) for (c, _), h in zip(known, heard[len(flat) :], strict=True) if h["vector"]]
    for i, x in enumerate(flat):
        ctx.check()
        ctx.progress(66 + 30 * i / len(flat), f"Checking pronunciation {i + 1}/{len(flat)}")
        try:
            x["clear"] = clearness(ctx, x["path"], ANCHOR)
        except (ProviderError, FFmpegError):
            x["clear"] = None
    result: dict[str, dict] = {}
    for actor in actors:
        found, group = traits(movie, actor), rows[actor.id]
        for x in group:
            x["shift"] = shift(x["pitch_hz"], found["pitch_hz"])
            x["wrong"] = wrong_register(found, x["pitch_hz"])
        best = choose(group, taken)
        if best is not None:
            taken.append((actor.name, group[best]["vector"]))
        entry: dict = {"name": actor.name, "before": actor.voice, "traits": found, "best": best, "preset": None,
                       "versions": [{k: v for k, v in x.items() if k not in ("path", "vector")} for x in group]}
        if best is not None and p.get("apply"):
            entry["preset"] = _keep(s, pid, actor, entry, best, "voice director")
        result[actor.id] = entry
    ctx.progress(97, "Comparing all voices")
    voicemap = compare(ctx, load_memory(s, pid))
    with session(s) as db:
        db.execute("INSERT OR REPLACE INTO dub_checkpoints(project,stage,digest,payload,updated) VALUES(?,'voicemap','latest',?,?)", (pid, json.dumps(voicemap), time.time()))
        for actor in actors:
            db.execute("INSERT INTO dub_voice_log(project,character,preset,why,facts,at) VALUES(?,?,?,?,?,?)", (pid, actor.id, "", "versions", json.dumps({"job": ctx.id}), time.time()))
    return sorted(x["file"] for x in flat), {"task": "cast", "characters": result, "requires_review": True}


def _rounds(s: Settings, pid: str) -> dict[str, int]:
    with session(s) as db:
        return {r[0]: r[1] for r in db.execute("SELECT character,COUNT(*) FROM dub_voice_log WHERE project=? AND why='versions' GROUP BY character", (pid,))}


def anchor_of(s: Settings, preset: str, ctx: JobContext | None = None) -> Path | None:
    """The recording a preset speaks from. Made on first use, only inside a job."""
    try:
        spec = voices.resolve(s, provider="voxcpm", lang="km", preset_id=preset)
        if spec.engine != "voxcpm":
            return None
        if spec.ref_path:
            return spec.ref_path if spec.consent.strip() else None
        if ctx is None:
            from .anime import anchor_file

            path = anchor_file(s, spec)
            return path if path.is_file() else None
        return anchored(s, spec, ctx.check).ref_path
    except ProviderError:
        return None


def _keep(s: Settings, pid: str, actor: Character, entry: dict, n: int, why: str) -> str:
    """Save a version as a voice preset and give it to the character."""
    x = entry["versions"][n]
    profile = {"voice_director": 1, "project": pid, "character": actor.id, "model": voxcpm.MODEL_ID, "traits": entry["traits"],
               "measured": {k: x.get(k) for k in ("pitch_hz", "shift", "clear", "nearest", "nearest_name")}}
    repo = VoicePresetRepo(s)
    old = next((v for v in repo.list() if v["design"] == x["design"] and v["seed"] == x["seed"] and v["profile"].get("character") == actor.id), None)
    preset = old or repo.add({"name": f"{actor.name} · {x['design'].split(', ')[1]}"[:80], "engine": "voxcpm", "lang": "km", "design": x["design"], "cfg": 2.0, "steps": 10, "seed": x["seed"], "profile": profile})
    assign(s, pid, actor.id, preset["id"], why)
    return str(preset["id"])


def assign(s: Settings, pid: str, character: str, voice: str | None, why: str = "", locked: bool | None = None) -> None:
    """Change one character in the newest saved version of the project."""
    for attempt in range(6):
        movie = load_memory(s, pid)
        actor = next((c for c in movie.characters if c.id == character), None)
        if not actor:
            raise HTTPException(404, "Character unavailable")
        if voice is not None and voice != actor.voice:
            if actor.locked:
                raise HTTPException(409, f"The voice of {actor.name} is locked")
            actor.voice = voice
        if locked is not None:
            if locked and len(actor.voice) != 32:
                raise HTTPException(409, "Give this character an own voice before you lock it")
            actor.locked = locked
        try:
            save_project(movie, pid)
            if voice is not None and why:
                with session(s) as db:
                    db.execute("UPDATE dub_voice_log SET why=? WHERE rowid=(SELECT MAX(rowid) FROM dub_voice_log WHERE project=? AND character=? AND preset=?)", (why, pid, character, voice))
            return
        except HTTPException as exc:
            if exc.status_code != 409 or attempt == 5 or "Newer changes" not in str(exc.detail):
                raise


# --- Character Voice Manager ------------------------------------------------------------------------------------------------


def source_of(voice: str, preset: dict | None) -> dict:
    """What really speaks: provider, model and kind of a voice."""
    if voice in STOCK:
        return {"provider": "Edge TTS (online)", "model": f"km-KH-{STOCK[voice]}Neural", "kind": "stock", "preset": None, "preset_name": STOCK[voice]}
    if len(voice) == 32 and preset:
        return {"provider": "VoxCPM2 (this computer)", "model": voxcpm.MODEL_ID, "kind": "cloned" if preset["ref_asset_id"] else "designed", "preset": preset["id"], "preset_name": preset["name"]}
    return {"provider": "", "model": "", "kind": "missing" if voice else "none", "preset": None, "preset_name": ""}


@router.get("/{pid}/cast")
def manager(pid: Id) -> dict:
    """Every character with the voice that speaks now. Likeness comes from the last comparison and is dropped when a voice has changed since."""
    from . import recognition
    from .dub_review import newest
    from .movie_director import cue_states

    s = get_settings()
    movie = load_memory(s, pid)
    presets = {p["id"]: p for p in VoicePresetRepo(s).list()}
    states, heard = cue_states(s, pid, movie), newest(s, pid)
    with session(s) as db:
        log = [dict(r) for r in db.execute("SELECT character,preset,why,facts,at FROM dub_voice_log WHERE project=? ORDER BY at", (pid,))]
        row = db.execute("SELECT payload FROM dub_checkpoints WHERE project=? AND stage='voicemap' AND digest='latest'", (pid,)).fetchone()
    voicemap = json.loads(row[0]) if row else {"voices": {}, "pairs": []}
    current = {c.id: c.voice for c in movie.characters}
    faces = {x["character"]: f"{x['id']}/0.jpg" for x in sorted(recognition.load(s, pid)["people"], key=lambda x: (x["by_owner"], x["seconds"])) if x["character"] and x["pictures"]}
    rows = []
    for actor in movie.characters:
        cues = [c for c in movie.lines if c.character == actor.id]
        if not cues:
            continue
        speaks = source_of(actor.voice, presets.get(actor.voice))
        ready = [c for c in cues if states[c.id]["state"] == "ready"]
        takes = [heard[c.id] for c in cues if c.id in heard]
        likes = [a["cosine"] for t in takes for a in [t["attempts"][t.get("selected", 1) - 1]] if t.get("attempts") and a.get("cosine") is not None]
        example = sorted((c for c in cues if c.text.strip() and 1.5 <= c.end - c.start <= 8), key=lambda c: (c.review, c.id not in heard, abs(c.end - c.start - 4)))[:3]
        rows.append({
            "id": actor.id, "name": actor.name, "lines": len(cues), "seconds": round(sum(c.end - c.start for c in cues), 1), "voice": actor.voice, "locked": actor.locked, **speaks,
            "design": (presets.get(actor.voice) or {}).get("design", ""), "consent": (presets.get(actor.voice) or {}).get("consent", ""), "own_lines": sum(bool(c.override) for c in cues),
            "traits": traits(movie, actor), "face": faces.get(actor.id), "ready": len(ready), "failed": sum(states[c.id]["state"] == "failed" for c in cues), "to_listen": sum(bool(t["flags"]) for t in takes),
            "consistency": {"takes": len(likes), "median": round(median(likes), 3), "lowest": min(likes)} if likes else None,
            "history": [{"at": x["at"], "why": x["why"], "voice": x["preset"], "name": (presets.get(x["preset"]) or {}).get("name", STOCK.get(x["preset"], ""))} for x in log if x["character"] == actor.id and x["why"] != "versions"][-8:],
            "examples": [{"cue": c.id, "start": c.start, "text": c.text, "source": c.source, "finished": heard[c.id]["job"] if c.id in heard else None} for c in example],
        })
    for r in rows:
        hz = voicemap.get("pitch", {}).get(r["id"]) if voicemap["voices"].get(r["id"]) == r["voice"] else None
        r["voice_hz"], r["wrong_register"] = hz, wrong_register(r["traits"], hz)
    names = {r["id"]: r["name"] for r in rows}
    same: dict[str, list[str]] = {}
    for r in rows:
        if r["voice"]:
            same.setdefault(STOCK.get(r["voice"], r["voice"]), []).append(r["id"])
    alike = [{"a": a, "b": b, "names": [names[a], names[b]], "likeness": 1.0} for ids in same.values() for i, a in enumerate(ids) for b in ids[i + 1 :]]
    alike += [{"a": x["a"], "b": x["b"], "names": [names[x["a"]], names[x["b"]]], "likeness": x["likeness"]} for x in voicemap["pairs"]
              if x["likeness"] >= ALIKE and all(k in names and current.get(k) == voicemap["voices"].get(k) for k in (x["a"], x["b"]))]
    with session(s) as db:
        job = db.execute("SELECT id FROM jobs WHERE studio_user_id=? AND kind='dub_cast' AND json_extract(params,'$.project_id')=? ORDER BY created_at DESC LIMIT 1", (owner(), pid)).fetchone()
    lines = sum(r["lines"] for r in rows)
    stock = sum(r["lines"] for r in rows if r["kind"] == "stock")
    return {
        "characters": sorted(rows, key=lambda r: -r["lines"]), "alike": sorted(alike, key=lambda x: -x["likeness"]), "compared": len(voicemap["voices"]), "threshold": ALIKE,
        "job": JobRepo(s).get(job["id"]) and _job_view(s, job["id"]) if job else None, "voxcpm": bool(voxcpm.status(s).get("model_present")),
        "totals": {"characters": len(rows), "voices": len({STOCK.get(r["voice"], r["voice"]) for r in rows if r["voice"]}), "lines": lines, "stock_lines": stock, "locked": sum(r["locked"] for r in rows)},
        "presets": [{"id": p["id"], "name": p["name"], "cloned": bool(p["ref_asset_id"])} for p in presets.values() if p["engine"] == "voxcpm" and (not p["ref_asset_id"] or (p["consent"] or "").strip())],
    }


def _job_view(s: Settings, jid: str) -> dict:
    job = JobRepo(s).get(jid) or {}
    return {k: job.get(k) for k in ("id", "status", "progress", "message", "error")} | {"characters": (job.get("result") or {}).get("characters", {}), "files": {x: f"/media/{jid}/{x}" for x in job.get("outputs") or []}}


class VoiceIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    job: Id | None = None  # a version of this job ...
    version: int | None = Field(default=None, ge=0, le=20)
    voice: str | None = Field(default=None, pattern="^(Piseth|Sreymom|[a-f0-9]{32})$")  # ... or a saved voice; a stock voice only when it is named here
    design: str | None = Field(default=None, min_length=8, max_length=300)  # ... or the owner's own description
    locked: StrictBool | None = None


@router.put("/{pid}/cast/{cid}")
def change(pid: Id, cid: Id, b: VoiceIn) -> dict:
    s = get_settings()
    movie = load_memory(s, pid)
    actor = next((c for c in movie.characters if c.id == cid), None)
    if not actor:
        raise HTTPException(404, "Character unavailable")
    if sum(x is not None for x in (b.job, b.voice, b.design)) > 1:
        raise HTTPException(422, "Choose one voice")
    if actor.locked and b.locked is not False and (b.job or b.voice or b.design):
        raise HTTPException(409, f"The voice of {actor.name} is locked")
    if b.locked is False and actor.locked:
        assign(s, pid, cid, None, locked=False)
    if b.job:
        job = JobRepo(s).get(b.job)
        entry = ((job or {}).get("result") or {}).get("characters", {}).get(cid)
        if not job or job["kind"] != "dub_cast" or job["params"].get("project_id") != pid or not entry or b.version is None or b.version >= len(entry["versions"]):
            raise HTTPException(404, "This version is not available")
        _keep(s, pid, actor, entry, b.version, "chosen")
    elif b.design:
        text = " ".join(b.design.split())
        preset = VoicePresetRepo(s).add({"name": f"{actor.name} · own"[:80], "engine": "voxcpm", "lang": "km", "design": text, "cfg": 2.0, "steps": 10, "seed": 4242,
                                         "profile": {"voice_director": 1, "project": pid, "character": cid, "model": voxcpm.MODEL_ID, "traits": traits(movie, actor)}})
        assign(s, pid, cid, preset["id"], "described")
    elif b.voice:
        assign(s, pid, cid, b.voice, "chosen")
    if b.locked:
        assign(s, pid, cid, None, locked=True)
    return manager(pid)


@router.get("/{pid}/cast/lines")
def line_report(pid: Id, start: Annotated[float, Query(ge=0)] = 0, end: Annotated[float, Query(gt=0)] = 10800) -> dict:
    """Who really speaks every line: provider, model, voice, state, and what the checks of the finished copy found."""
    from .dub_review import grade, newest
    from .movie_director import cue_states

    s = get_settings()
    movie = load_memory(s, pid)
    presets = {p["id"]: p for p in VoicePresetRepo(s).list()}
    actors, states, heard = {c.id: c for c in movie.characters}, cue_states(s, pid, movie), newest(s, pid)
    rows = []
    for c in sorted(movie.lines, key=lambda c: c.start):
        if not start <= c.start < end:
            continue
        voice = c.override or actors[c.character].voice
        speaks = {"provider": "Recording", "model": "", "kind": "recording", "preset": None, "preset_name": ""} if c.recording else source_of(voice, presets.get(voice))
        row, state = heard.get(c.id), states[c.id]
        inside = _spoken_by(s, row) if row else None
        rows.append({"id": c.id, "start": c.start, "speaker": actors[c.character].name, **speaks, "state": state["state"], "problem": state.get("problem", ""), "detail": state.get("detail", ""),
                     "seconds": state.get("seconds"), "in_copy": inside, "copy_is_current": bool(row) and inside == (speaks["preset"] or speaks["preset_name"]),
                     "class": grade(row) if row else "open", "flags": row["flags"] if row else []})
    kinds: dict[str, int] = {}
    for r in rows:
        kinds[r["kind"]] = kinds.get(r["kind"], 0) + 1
    return {"lines": rows, "kinds": kinds, "states": {k: sum(r["state"] == k for r in rows) for k in {r["state"] for r in rows}}}


_params: dict[str, list] = {}


def _spoken_by(s: Settings, row: dict) -> str | None:
    """The voice in the finished copy, from the parameters it was made with."""
    if row["job"] not in _params:
        if len(_params) > 60:
            _params.clear()
        _params[row["job"]] = [x.get("preset") or x.get("voice") for x in ((JobRepo(s).get(row["job"]) or {}).get("params") or {}).get("lines", [])]
    lines = _params[row["job"]]
    return lines[row["number"] - 1] if row["number"] <= len(lines) else None


@router.get("/{pid}/cast/{cid}/voice.wav")
def hear_voice(pid: Id, cid: Id) -> FileResponse:
    s = get_settings()
    actor = next((c for c in load_memory(s, pid).characters if c.id == cid), None)
    path = anchor_of(s, actor.voice) if actor and len(actor.voice) == 32 else None
    if not path:
        raise HTTPException(404, "This voice has not spoken yet")
    return FileResponse(path, media_type="audio/wav", headers={"Cache-Control": "no-store"})


@router.get("/{pid}/cast/original/{cue}.mp3")
def hear_original(pid: Id, cue: Id) -> FileResponse:
    """The line in the original film, also before anything was rendered."""
    s = get_settings()
    movie = load_memory(s, pid)
    line = next((c for c in movie.lines if c.id == cue), None)
    asset = AssetRepo(s).get(movie.asset_id)
    if not line or not asset:
        raise HTTPException(404, "Line unavailable")
    target = s.data_dir / "dubbing" / pid / "original" / f"{cue}-{line.start:.2f}-{line.end:.2f}.mp3"
    if not target.is_file():
        target.parent.mkdir(parents=True, exist_ok=True)
        partial = target.with_suffix(".part.mp3")
        try:
            run(["-ss", max(0.0, line.start - 0.2), "-i", s.assets_dir / asset["id"] / asset["filename"], "-map", f"0:a:{movie.audio_index}", "-t", min(30.0, line.end - line.start + 0.5), "-ac", 1, "-q:a", 4, partial], timeout=60)
        except FFmpegError as exc:
            raise HTTPException(422, "Cannot read this sound") from exc
        partial.replace(target)
    return FileResponse(target, media_type="audio/mpeg", headers={"Cache-Control": "no-store"})


def compare(ctx: JobContext, movie: Movie) -> dict:
    """Likeness of all own voices of the film to each other."""
    actors = [c for c in movie.characters if len(c.voice) == 32 and any(x.character == c.id for x in movie.lines)]
    found = [(c, f) for c in actors if (f := anchor_of(ctx.settings, c.voice, ctx))]
    heard = listen_to(ctx, [f for _, f in found]) if len(found) > 1 else []
    pairs = [{"a": found[i][0].id, "b": found[j][0].id, "likeness": x} for i in range(len(heard)) for j in range(i + 1, len(heard)) if (x := likeness(heard[i]["vector"], heard[j]["vector"])) is not None]
    return {"voices": {c.id: c.voice for c, _ in found}, "pairs": sorted(pairs, key=lambda x: -x["likeness"]), "pitch": {c.id: h["pitch_hz"] for (c, _), h in zip(found, heard, strict=False)}}
