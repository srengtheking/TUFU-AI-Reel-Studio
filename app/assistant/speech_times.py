"""When does somebody really speak? Exact times for the lines of a film, and dialogue that has no line yet.

Many series carry the original language as a second subtitle in the picture. It appears and disappears phrase by phrase with the voice, while the
translated subtitle often starts early and stays through a silence. Only the changes of the white letters are measured; nothing is read and nothing
leaves the computer. This puts a Khmer voice at the right moment. It does not make the mouth shapes match Khmer words."""

from __future__ import annotations

import json
import re
import subprocess
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import NamedTuple
from uuid import uuid4

import cv2
import numpy as np
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from ..config import get_settings
from ..context import JobContext
from ..db import session
from ..media.ffmpeg import media_info
from ..providers import ProviderError
from ..repository import AssetRepo, JobRepo
from .movie_dubbing import Cue, Id, Movie, load_memory, require_project, save_project

router = APIRouter(prefix="/api/assistant/dubbing-projects")
FPS = 25
WIDTH, HEIGHT = 180, 16
PART_S = 145
LETTERS = 0.0097  # share of the band that is letter when at least one character stands there
SAME = 0.6
SHORTEST_S = 0.2
VOICE_AFTER_S = 0.1  # the letters come a little before the voice (measured: 0.23 s in the middle, against a detector that itself is late)
MOVE_S = 3.0
SNAP_START_S, SNAP_END_S = 0.35, 0.45  # the letters stay a little longer than the voice, and differently for every sentence
VOICED_DB = -36.0
SPLIT_GAP_S = 0.35


class Phrase(NamedTuple):
    start: float
    end: float


# --- the picture --------------------------------------------------------------------------------------------------------------


def _masks(video: Path, start: float, seconds: float, top: float, bottom: float) -> np.ndarray:
    """White letters with a dark edge, one small black-and-white picture per frame."""
    w, h = 360, 32
    crop = f"fps={FPS},crop=iw*0.75:ih*{(bottom - top) / 100:.4f}:iw*0.125:ih*{top / 100:.4f},scale={w}:{h}"
    done = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{start:.3f}", "-t", f"{seconds:.3f}", "-i", str(video), "-map", "0:v:0", "-vf", crop, "-f", "rawvideo", "-pix_fmt", "bgr24", "-"],
                          capture_output=True, check=False, timeout=900)
    if done.returncode:
        raise ProviderError("The picture of this film could not be read")
    out = []
    for f in np.frombuffer(done.stdout, np.uint8).reshape(-1, h, w, 3):
        low, high = f.min(2), f.max(2)
        white = (low > 205) & (high - low < 30)
        edge = cv2.dilate((high < 90).astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
        out.append(cv2.resize((white & edge).astype(np.uint8) * 255, (WIDTH, HEIGHT), interpolation=cv2.INTER_AREA).ravel() > 60)
    return np.array(out).reshape(-1, WIDTH * HEIGHT)


def runs(masks: np.ndarray, offset: float = 0.0) -> list[Phrase]:
    """Times in which the same letters stand in the band."""
    count = masks.sum(1)
    least = LETTERS * masks.shape[1]
    found: list[Phrase] = []
    first, ref = None, 0
    for i in range(len(masks) + 1):
        on = i < len(masks) and count[i] >= least
        same = on and first is not None and (masks[i] & masks[ref]).sum() / max(1, min(count[i], count[ref])) > SAME
        if first is not None and not same:
            if i - first >= SHORTEST_S * FPS:
                found.append(Phrase(round(offset + first / FPS, 2), round(offset + i / FPS, 2)))
            first = None
        if on and first is None:
            first, ref = i, min(i + 2, len(masks) - 1)
    return found


def phrases(video: Path, seconds: float, top: float, bottom: float, begin: float = 0.0, check: Callable[[float], None] | None = None) -> list[Phrase]:
    parts = [begin + x for x in np.arange(0, seconds, PART_S)]
    out: list[Phrase] = []
    with ThreadPoolExecutor(4) as pool:
        for i in range(0, len(parts), 4):  # four at a time: a long film never fills the memory
            for part, found in zip(parts[i : i + 4], pool.map(lambda a: runs(_masks(video, a, min(PART_S, begin + seconds - a), top, bottom), a), parts[i : i + 4]), strict=True):
                if out and found and abs(found[0].start - part) < 0.05 and abs(out[-1].end - part) < 0.05:
                    out[-1], found = Phrase(out[-1].start, found[0].end), found[1:]  # cut only by the part
                out += found
            if check:
                check(min(1.0, (i + 4) / len(parts)))
    return out


# --- lines ------------------------------------------------------------------------------------------------------------------------


def match(lines: list[Cue], found: list[Phrase]) -> tuple[dict[str, list[Phrase]], list[Phrase]]:
    """Which phrases belong to which line, and phrases no line covers. ``lines`` are sorted by start."""
    own: dict[str, list[Phrase]] = {}
    alone = []
    starts = [c.start for c in lines]
    for p in found:
        at = int(np.searchsorted(starts, p.end))
        best = max(((min(p.end, c.end + 0.3) - max(p.start, c.start + 0.05), c.id) for c in lines[max(0, at - 8) : at + 2]), default=(0.0, ""))
        if best[0] > 0.1:
            own.setdefault(best[1], []).append(p)
        else:
            alone.append(p)
    return own, alone


def sentences(text: str) -> list[str]:
    return [x.strip() for x in re.findall(r"[^។!?៕]+[។!?៕]*\s*", text) if x.strip()]


def retime(movie: Movie, found: list[Phrase], begin: float = 0.0, end: float = float("inf")) -> dict:
    """Moves lines to the phrases that belong to them; a line whose Khmer has one sentence for each spoken part is cut at the pause. Works on ``movie``."""
    lines = sorted((c for c in movie.lines if begin <= c.start < end), key=lambda c: c.start)
    own, alone = match(lines, found)
    moved, cut, without, extra = [], [], [], []
    for c in lines:
        mine = own.get(c.id)
        if not mine:
            without.append(c.id)
            continue
        groups: list[list[Phrase]] = [[mine[0]]]
        for p in mine[1:]:
            if p.start - groups[-1][-1].end >= SPLIT_GAP_S:
                groups.append([p])
            else:
                groups[-1].append(p)
        start, stop = mine[0].start + VOICE_AFTER_S, mine[-1].end
        if abs(start - c.start) > MOVE_S or abs(stop - c.end) > MOVE_S or stop - start < 0.15:
            without.append(c.id)
            continue
        parts = sentences(c.text)
        if len(groups) > 1 and len(parts) == len(groups) and not c.recording:
            cut.append(c.id)
            sources = [x for x in re.split(r"(?<=[.?!])\s+", c.source) if x]
            whole, stop_all = c.text, c.unchecked
            for n, (g, words) in enumerate(zip(groups, parts, strict=True)):
                target = c if not n else c.model_copy(deep=True, update={"id": uuid4().hex, "turns": []})
                target.start, target.end, target.text = round(g[0].start + VOICE_AFTER_S, 2), round(max(g[-1].end, g[0].start + VOICE_AFTER_S + 0.15), 2), words
                target.unchecked = words if stop_all == whole else ""
                target.source = sources[n] if len(sources) == len(groups) else target.source
                if n:
                    extra.append(target)
            continue
        moved.append({"id": c.id, "from": [c.start, c.end], "to": [round(start, 2), round(stop, 2)]})
        c.start, c.end = round(start, 2), round(stop, 2)
    movie.lines += extra
    movie.lines.sort(key=lambda c: c.start)
    return {"moved": moved, "cut": cut, "without": without, "missing": [list(p) for p in alone if p.end - p.start >= 0.3]}


def snap(movie: Movie, level: np.ndarray, begin: float = 0.0, end: float = float("inf")) -> int:
    """Moves the edges of the lines to where the separated voice really starts and stops, when that is close and not another line.

    ``level``: dB of every 10 ms of the dialogue track, starting at ``begin``. A voice under music without a clear edge changes nothing."""
    said = np.convolve(level > VOICED_DB, np.ones(15), "same") > 4
    ons, offs = begin + np.flatnonzero(~said[:-1] & said[1:]) / 100, begin + np.flatnonzero(said[:-1] & ~said[1:]) / 100
    lines = sorted((c for c in movie.lines if begin <= c.start < end), key=lambda c: c.start)
    spans = [(c.start, c.end) for c in lines]
    moved = 0
    for i, c in enumerate(lines):
        a, b = c.start, c.end
        before = spans[i - 1][1] if i else -1.0
        after = spans[i + 1][0] if i + 1 < len(lines) else float("inf")
        if len(ons):
            on = float(ons[np.argmin(np.abs(ons - a))])
            a = on if abs(on - a) <= SNAP_START_S and on >= before - 0.05 else a
        if len(offs):
            off = float(offs[np.argmin(np.abs(offs - b))])
            b = off if abs(off - b) <= SNAP_END_S and off <= after + 0.05 else b
        if b - a > 0.15 and (a, b) != (c.start, c.end):
            c.start, c.end = round(a, 2), round(b, 2)
            moved += 1
    movie.lines.sort(key=lambda c: c.start)
    return moved


def add_missing(movie: Movie, missing: list[dict]) -> list[str]:
    """New lines for speech that has a readable subtitle but no line. The speaker is a guess (the line before) and stays open for review;
    the Khmer text is empty until it is translated. Speech without a readable subtitle stays on the list of missing dialogue."""
    from .picture_text import _alike

    new = []
    for x in missing:
        text = " ".join(str(x.get("text") or "").split())
        near = [c for c in movie.lines if c.start < x["end"] + 1.5 and c.end > x["start"] - 1.5]
        if len(re.findall("[A-Za-z]", text)) < 2 or any(_alike(text, c.source) > 0.7 or text.lower().strip(" .") in c.source.lower() for c in near):
            continue  # the reader still saw the subtitle of a neighbour
        earlier = [c for c in movie.lines if c.start < x["start"]]
        who = (max(earlier, key=lambda c: c.start) if earlier else min(movie.lines, key=lambda c: c.start)).character
        cue = Cue(id=uuid4().hex, character=who, start=round(x["start"] + VOICE_AFTER_S, 2), end=round(x["end"], 2), source=text, review=True, confidence=0.0)
        movie.lines.append(cue)
        new.append(cue.id)
    movie.lines.sort(key=lambda c: c.start)
    return new


def words_at(rows: list[tuple[float, str]], p: Phrase) -> str:
    """What the reader of the translated subtitle saw during a phrase, also when it was too short to become a line."""
    from .picture_text import _alike

    seen = [t for at, t in rows if p.start - 0.1 <= at <= p.end + 0.1 and len(re.findall("[A-Za-z]", t)) >= 2]
    return max(seen, key=lambda t: sum(_alike(t, x) for x in seen)) if seen else ""


# --- job --------------------------------------------------------------------------------------------------------------------------


class TimesIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    authorized: StrictBool
    top: float = Field(ge=0, le=98)  # percent of the picture height, the band of the original-language subtitle only
    bottom: float = Field(ge=2, le=100)
    start: float = Field(default=0, ge=0, le=10800)
    end: float | None = Field(default=None, gt=0, le=10800)
    apply: StrictBool = False
    voice: StrictBool = True  # also use the separated dialogue for the exact edges, when the film has been separated
    add: StrictBool = False  # make lines of speech that has a subtitle but no line


@router.post("/{pid}/speech-times", status_code=201)
def begin(pid: Id, b: TimesIn) -> dict:
    from ..api import job_out

    if not b.authorized:
        raise HTTPException(403, "Confirm permission for the film")
    if not 1 <= b.bottom - b.top <= 15 or b.end is not None and b.end <= b.start:
        raise HTTPException(422, "Give the band of one subtitle line")
    s = get_settings()
    movie = load_memory(s, pid)
    return job_out(JobRepo(s).create("dub_times", b.model_dump() | {"project_id": pid, "asset_id": movie.asset_id, "audio_index": movie.audio_index}, title=f"Speech times · {movie.title}"[:200]))


@router.get("/{pid}/speech-times")
def last(pid: Id) -> dict:
    s = get_settings()
    load_memory(s, pid)
    with session(s) as db:
        row = db.execute("SELECT payload,updated FROM dub_checkpoints WHERE project=? AND stage='times' AND digest='latest'", (pid,)).fetchone()
    return json.loads(row["payload"]) | {"at": row["updated"]} if row else {"at": None}


def _voice(ctx: JobContext, src: Path, length: float, window: tuple[float, float]) -> np.ndarray | None:
    """Loudness of the separated dialogue. Only parts that were separated before are used, or separated now if the local program is there."""
    from . import scene_sound
    from .anime import separate

    target = ctx.work / "dialogue-original.wav"
    try:
        separate(ctx, src, length, ctx.params.get("audio_index", 0), target, (62, 94), window)
    except ProviderError:
        return None  # the subtitle alone is still better than the translated one
    return scene_sound.levels(scene_sound.read(target))


def run_times(ctx: JobContext) -> tuple[list[str], dict]:
    from .picture_text import rows

    s, p = ctx.settings, ctx.params
    pid = p["project_id"]
    require_project(s, pid, p["asset_id"])
    asset = AssetRepo(s).get(p["asset_id"])
    if not asset or not p.get("authorized"):
        raise ProviderError("Confirm permission for the film")
    src = s.assets_dir / asset["id"] / asset["filename"]
    length = media_info(src).duration
    first, stop = p["start"], min(length, p.get("end") or length)

    def step(share: float) -> None:
        ctx.check()
        ctx.progress(2 + 60 * share, "Reading when people speak")

    found = phrases(src, stop - first, p["top"], p["bottom"], first, step)
    level = _voice(ctx, src, length, (first, stop)) if p.get("voice", True) else None
    seen = s.data_dir / "host" / f"text-{asset['id']}.tsv"
    read = rows(seen.read_text(encoding="utf-8", errors="ignore")) if seen.is_file() else []
    for attempt in range(6):
        movie = load_memory(s, pid)
        lines = [c for c in movie.lines if first <= c.start < stop]
        if len(found) < 0.3 * len(lines):
            raise ProviderError("There is no second subtitle in this band. Check the upper and lower edge.")
        result = retime(movie, found, first, stop)
        result["missing"] = [{"start": a, "end": b, "text": words_at(read, Phrase(a, b))} for a, b in result["missing"]]
        result["added"] = add_missing(movie, result["missing"]) if p.get("add") else []
        result["snapped"] = snap(movie, level, first, stop) if level is not None else None
        if not p.get("apply"):
            break
        try:
            save_project(movie, pid)
            break
        except HTTPException as exc:
            if exc.status_code != 409 or attempt == 5:
                raise ProviderError(str(exc.detail)) from exc
    result |= {"phrases": len(found), "applied": bool(p.get("apply")), "window": [first, stop]}
    with session(s) as db:
        db.execute("INSERT OR REPLACE INTO dub_checkpoints(project,stage,digest,payload,updated) VALUES(?,'times','latest',?,?)", (pid, json.dumps(result, ensure_ascii=False), time.time()))
    return [], {"task": "times", **{k: len(result[k]) for k in ("moved", "cut", "without", "missing", "added")}, "snapped": result["snapped"], "phrases": len(found), "applied": result["applied"]}

