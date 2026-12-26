"""English subtitles that are part of the picture, read by Windows (scripts/read-picture-text.ps1).

The reader sees every picture on its own and misreads some. Pictures with nearly the same text become one line and the reading most
pictures agree on wins. The result is a proposal the owner corrects before the analysis uses it; nothing is guessed or completed.
"""

from __future__ import annotations

import re
from difflib import SequenceMatcher
from typing import Annotated

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StringConstraints

from .. import hosthelper
from ..config import Settings, get_settings
from ..media import captions
from ..repository import AssetRepo
from . import movie_dubbing, permissions

STEP = 0.4  # seconds between two pictures
Id = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{32}$")]
router = APIRouter(prefix="/api/assistant/picture-text")


def _alike(a: str, b: str) -> float:
    return SequenceMatcher(None, a.lower(), b.lower()).ratio()


def _clean(text: str) -> str:
    return re.sub(
        r"\s+", " ", re.sub(r"[^A-Za-z0-9 .,?!'\"$%&:;-]", "", text.replace("’", "'"))
    ).strip()


def rows(text: str) -> list[tuple[float, str]]:
    out = []
    for line in text.splitlines():
        at, _, words = line.partition("\t")
        try:
            out.append((float(at), _clean(words)))
        except ValueError:
            continue
    return out


def cues(seen: list[tuple[float, str]]) -> list[captions.Cue]:
    runs: list[tuple[list[float], list[str]]] = []
    for at, text in seen:
        if len(re.findall("[A-Za-z]", text)) < 2:
            continue
        if (
            runs
            and at - runs[-1][0][-1] <= STEP * 2.1
            and max(_alike(text, x) for x in runs[-1][1][-3:]) > 0.55
        ):
            runs[-1][0].append(at)
            runs[-1][1].append(text)
        else:
            runs.append(([at], [text]))
    out: list[captions.Cue] = []
    for times, texts in runs:
        best = max(
            dict.fromkeys(texts),
            key=lambda x: sum(_alike(x, y) for y in texts) + len(x) / 10000,
        )
        if len(texts) < 2 and len(best) < 4:
            continue
        start, end = max(0.0, times[0] - STEP / 2), times[-1] + STEP / 2
        last = out[-1] if out else None
        if (
            last
            and start - last.end < 0.6
            and (
                _alike(last.text, best) > 0.5
                or best.lower().strip(" .") in last.text.lower()
            )
        ):
            last.end, last.text = end, max(last.text, best, key=len)
        elif (
            last
            and start - last.end < 0.45
            and last.text[-1] not in ".?!"
            and (best[0].islower() or last.text[-1] == ",")
            and end - last.start < 7
        ):
            last.end, last.text = (
                end,
                f"{last.text} {best}",
            )  # one sentence shown in two halves is spoken in one breath
        else:
            out.append(captions.Cue(round(start, 2), round(end, 2), best))
    return out


def srt(found: list[captions.Cue]) -> str:
    def clock(s: float) -> str:
        ms = round(s * 1000)
        return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"

    return "".join(
        f"{i}\n{clock(c.start)} --> {clock(c.end)}\n{c.text}\n\n"
        for i, c in enumerate(found, 1)
    )


class Area(BaseModel):
    model_config = ConfigDict(extra="forbid")
    top: int = Field(default=60, ge=0, le=95)
    bottom: int = Field(default=90, ge=5, le=100)
    authorized: StrictBool
    project_id: Id | None = None


def _video(s: Settings, asset: str) -> dict:
    row = AssetRepo(s).get(asset)
    if not row or row["kind"] != "video":
        raise HTTPException(404, "Choose a library video")
    return row


def _last_time(path) -> float:  # type: ignore[no-untyped-def]
    try:
        with path.open("rb") as f:
            f.seek(max(0, path.stat().st_size - 4000))
            tail = rows(f.read().decode("utf-8", "ignore"))
        return tail[-1][0] if tail else 0.0
    except OSError:
        return 0.0


@router.get("/{asset}")
def result(asset: Id) -> dict:
    s = get_settings()
    row = _video(s, asset)
    done = s.data_dir / "host" / f"text-{asset}.tsv"
    now = hosthelper.reading(s, asset) or {}
    state = now.get("state") or ("done" if done.is_file() else "none")
    out = {
        "state": state,
        "message": now.get("message") or "",
        "progress": 0,
        "lines": 0,
        "srt": "",
        "helper": hosthelper.report(s)["helper"],
    }
    if state == "running" and row.get("duration"):
        out["progress"] = min(
            99,
            round(
                100 * _last_time(done.with_name(done.name + ".part")) / row["duration"]
            ),
        )
    if state == "done" and done.is_file():
        found = cues(rows(done.read_text(encoding="utf-8")))
        out |= {"progress": 100, "lines": len(found), "srt": srt(found)}
    return out


@router.post("/{asset}", status_code=202)
def start(asset: Id, b: Area) -> dict:
    if not b.authorized:
        raise HTTPException(403, "Confirm permission to process this film")
    s = get_settings()
    _video(s, asset)
    movie_dubbing.require_project(s, b.project_id, asset)
    permissions.require(s, b.project_id, "media")
    try:
        hosthelper.read_text(s, asset, b.top, b.bottom)
    except ValueError as exc:
        raise HTTPException(422, "The lower edge must be below the upper edge") from exc
    except hosthelper.HelperError as exc:
        raise HTTPException(409, str(exc)) from exc
    return result(asset)
