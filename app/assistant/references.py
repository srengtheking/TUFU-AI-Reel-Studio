"""The cleanest original speech of each character, found in the film and ranked.

It is for listening: to judge a line's speaker, to compare the Khmer voice with the actor, and to show what a recording would have to sound like.
Nothing here makes a voice preset. Cloning a person needs that person's permission, recorded in the preset by the owner (``anime.line_voice``)."""

from __future__ import annotations

import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import numpy as np
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from ..config import Settings, get_settings
from ..media.ffmpeg import FFmpegError, run
from ..repository import AssetRepo
from . import take_check
from .anime import CHUNK_S
from .movie_dubbing import Cue, Id, Movie, fingerprint, load_memory, owner
from .movie_speakers import line_vectors, line_voices, unit

router = APIRouter(prefix="/api/assistant/dubbing-projects")
SR = 16000
SHORTEST, LONGEST = 2.0, 20.0
LOOKED_AT = 24  # lines of one character that are really measured
CLEAN_DB = 15.0  # speech this far over music and noise in the same moment
SAME = 0.5  # likeness to the character's other lines; two people of one film are mostly below 0.35


def chunks(s: Settings, pid: str, movie: Movie, start: float, seconds: float) -> dict[str, np.ndarray] | None:
    """The separated dialogue and the rest for one moment, from what an earlier analysis saved."""
    asset = AssetRepo(s).get(movie.asset_id)
    src = s.assets_dir / asset["id"] / asset["filename"] if asset else None
    if not src or not src.is_file():
        return None
    out: dict[str, list[np.ndarray]] = {"voice": [], "rest": []}
    first = int(start // CHUNK_S) * CHUNK_S
    for at in range(first, int(start + seconds) + 1, CHUNK_S):
        key = fingerprint("demucs-v3", str(src), src.stat().st_mtime_ns, movie.audio_index, at)
        for name, ending in (("voice", ".voice.flac"), ("rest", ".flac")):
            path = s.data_dir / "dubbing" / pid / "background" / (key + ending)
            if not path.is_file():
                return None
            raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"], capture_output=True, timeout=60)
            out[name].append(np.frombuffer(raw.stdout, "<f4"))
    a = round((start - first) * SR)
    return {k: np.concatenate(v)[a : a + round(seconds * SR)] for k, v in out.items()}


def candidates(movie: Movie, cid: str) -> list[Cue]:
    """Lines that belong to the character for certain and in which nobody else speaks."""
    out = []
    for c in movie.lines:
        if c.character != cid or c.review or not SHORTEST <= c.end - c.start <= LONGEST:
            continue
        if any(x is not c and x.start < c.end + 0.1 and x.end > c.start - 0.1 and x.character != cid for x in movie.lines):
            continue
        out.append(c)
    return out


def judge(voice: np.ndarray, rest: np.ndarray, like: float | None, named_other: bool) -> dict:
    """What was measured in one line and why it is not a good reference."""
    def level(x: np.ndarray) -> float:
        return float(10 * np.log10(np.mean(x.astype(np.float64) ** 2) + 1e-10)) if len(x) else -100.0

    frames = voice[: len(voice) // 160 * 160].reshape(-1, 160)
    db = 10 * np.log10((frames.astype(np.float64) ** 2).mean(axis=1) + 1e-10) if len(frames) else np.full(1, -100.0)
    said = db > db.max() - 25
    facts = take_check.sound(voice) if len(voice) > SR // 2 else {}
    over = level(voice) - level(rest)
    bad = []
    if over < CLEAN_DB:
        bad.append("noise")
    if db.max() < -40:
        bad.append("quiet")
    if len(voice) and float(np.mean(np.abs(voice) > 0.985)) > 1e-4:
        bad.append("clipped")
    if said.mean() < 0.5:
        bad.append("pauses")
    if named_other:
        bad.append("other_voice")
    elif like is not None and like < SAME:
        bad.append("unlike")
    spoken = float(said.sum()) / 100
    score = min(1.0, max(0.0, over / 30)) * 0.4 + min(1.0, spoken / 6) * 0.3 + (like or 0.0) * 0.3 - 0.25 * len(bad)
    return {"clean_db": round(over, 1), "spoken": round(spoken, 1), "likeness": None if like is None else round(like, 2), "hz": facts.get("hz"), "problems": bad, "score": round(score, 3)}


def rank(s: Settings, pid: str, movie: Movie, cid: str) -> list[dict]:
    ctx = SimpleNamespace(settings=s, params={"project_id": pid}, job={"studio_user_id": owner()}, deadline=0.0)
    vectors, nearest = line_vectors(ctx, movie), line_voices(ctx, movie)
    lines = candidates(movie, cid)
    own = {c.id: vectors[c.id] for c in lines if c.id in vectors}
    total = np.sum([v * w for v, w in own.values()], axis=0) if own else None
    lines.sort(key=lambda c: -min(8.0, c.end - c.start))
    out = []
    with ThreadPoolExecutor(4) as pool:
        sounds = list(pool.map(lambda c: chunks(s, pid, movie, c.start, c.end - c.start), lines[:LOOKED_AT]))
    for c, sound in zip(lines, sounds, strict=False):
        if not sound:
            continue
        like = None
        if c.id in own and len(own) > 1:  # the line itself does not vouch for itself
            v, w = own[c.id]
            like = float(v @ unit(total - v * w))
        found = nearest.get(c.id)
        out.append({"cue": c.id, "start": c.start, "seconds": round(c.end - c.start, 1), "source": c.source, **judge(sound["voice"], sound["rest"], like, bool(found and found[0] != cid and found[1] > 0.1))})
    return sorted(out, key=lambda x: (bool(x["problems"]), -x["score"]))


@router.get("/{pid}/cast/{cid}/references")
def references(pid: Id, cid: Id) -> dict:
    s = get_settings()
    movie = load_memory(s, pid)
    if cid not in {c.id for c in movie.characters}:
        raise HTTPException(404, "Character unavailable")
    rows = rank(s, pid, movie, cid)
    return {"references": rows[:5], "measured": len(rows), "good": sum(not x["problems"] for x in rows), "lines": len(candidates(movie, cid))}


@router.get("/{pid}/cast/clean/{cue}.mp3")
def hear_clean(pid: Id, cue: Id) -> FileResponse:
    """One original line without music and noise."""
    s = get_settings()
    movie = load_memory(s, pid)
    line = next((c for c in movie.lines if c.id == cue), None)
    sound = chunks(s, pid, movie, line.start, min(30.0, line.end - line.start)) if line else None
    if not line or not sound:
        raise HTTPException(404, "The dialogue of this film has not been separated yet")
    target = s.data_dir / "dubbing" / pid / "original" / f"clean-{cue}-{line.start:.2f}-{line.end:.2f}.mp3"
    if not target.is_file():
        target.parent.mkdir(parents=True, exist_ok=True)
        raw, partial = target.with_suffix(".f32le"), target.with_suffix(".part.mp3")
        sound["voice"].astype("<f4").tofile(raw)
        try:
            run(["-f", "f32le", "-ar", SR, "-ac", 1, "-i", raw, "-q:a", 4, partial], timeout=60)
        except FFmpegError as exc:
            raise HTTPException(422, "Cannot read this sound") from exc
        finally:
            Path(raw).unlink(missing_ok=True)
        partial.replace(target)
    return FileResponse(target, media_type="audio/mpeg", headers={"Cache-Control": "no-store"})
