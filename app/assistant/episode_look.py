"""An extra copy of a finished episode with the owner's picture options: caption area covered, Khmer captions, own logo.

The episode itself is only read. Covering a caption changes nothing about who owns the film, and nothing here publishes anything."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator

from ..context import JobContext
from ..media import captions
from ..media.ffmpeg import media_info, mp4_args, probe, video_encode_args
from ..media.render import ass_filter
from ..providers import ProviderError
from ..repository import JobRepo
from . import devmode
from .translate import picture_filter

SAMPLE_S = 20.0
TEXT = {"small": 0.045, "medium": 0.055, "large": 0.068}  # of the shorter side of the picture
LINE = 1.6  # height of a line of Khmer with its signs above and below, in font sizes


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Region(Strict):
    """In percent of the picture."""

    mode: Literal["box", "blur"] = "box"
    x: float = Field(ge=0, lt=100)
    y: float = Field(ge=0, lt=100)
    w: float = Field(gt=0, le=100)
    h: float = Field(gt=0, le=100)

    @model_validator(mode="after")
    def bounds(self) -> Region:
        if self.x + self.w > 100.000001 or self.y + self.h > 100.000001:
            raise ValueError("Select a rectangle inside the video.")
        return self


class Look(Strict):
    region: Region | None = None
    captions: StrictBool = False
    text: Literal["small", "medium", "large"] = "medium"
    logo: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$|^[0-9a-f]{12}$")
    corner: Literal["top-left", "top-right", "bottom-left", "bottom-right"] = "top-right"
    logo_width: int = Field(default=12, ge=4, le=30)  # percent of the picture's width

    @property
    def empty(self) -> bool:
        return not (self.region or self.captions or self.logo)


def one_at_a_time(cues: list[captions.Cue]) -> list[captions.Cue]:
    """Captions share one place. When two people speak at once their words are shown together, never one on top of the other or left out."""
    out: list[captions.Cue] = []
    for c in sorted(cues, key=lambda c: c.start):
        last = out[-1] if out else None
        if last and c.start < last.end:
            if c.start - last.start >= 0.7:
                last.end = c.start
            else:
                last.end, last.text = max(last.end, c.end), f"{last.text}\n{c.text}"
                continue
        out.append(captions.Cue(c.start, c.end, c.text))
    return out


def on_screen(cues: list[captions.Cue], look: Look, size: tuple[int, int]) -> tuple[list[captions.Cue], int, tuple[int, int] | None]:
    """Short captions, their font size and, on a covered area, their centre."""
    w, h = size
    font = round(min(size) * TEXT[look.text])
    area = look.region
    room = w * area.w / 100 if area and area.w >= 40 else w
    rows = 2 if not area or h * area.h / 100 >= 2 * LINE * font else 1
    out = []
    for c in one_at_a_time(cues):
        out += captions.chunk_cues(c.text, c.start, c.end, captions.default_width(c.text, int(room), font), rows)
    at = (round(w * (area.x + area.w / 2) / 100), round(h * (area.y + area.h / 2) / 100)) if area and area.w >= 40 else None
    return out, font, at


def _count(path: Path) -> int:
    from .episodes import _packets

    return _packets(path)


def run(ctx: JobContext) -> tuple[list[str], dict]:
    p = ctx.params
    look = Look.model_validate(p["look"])
    if p.get("project_id"):
        devmode.check_render(ctx)
    job = JobRepo(ctx.settings).get(p["episode_job"])
    folder = ctx.settings.jobs_dir / p["episode_job"] / "out"
    src = folder / next((x for x in (job or {}).get("outputs", []) if x.endswith(".mp4")), "")
    if not job or job["status"] != "done" or not src.is_file():
        raise ProviderError("The finished episode is no longer available")
    info = media_info(src)
    if not info.width or not info.height:
        raise ProviderError("The episode has no picture")
    size = (info.width // 2 * 2, info.height // 2 * 2)
    cues = captions.parse_subtitles((folder / "khmer.srt").read_text(encoding="utf-8")) if look.captions else []
    begin, length = 0.0, info.duration
    if p.get("sample"):
        first = min((c.start for c in cues), default=info.duration * 0.3)
        begin = max(0.0, min(first - 1, info.duration - SAMPLE_S))
        length = min(SAMPLE_S, info.duration)
        cues = [captions.Cue(max(0.0, c.start - begin), min(length, c.end - begin), c.text) for c in cues if c.end > begin and c.start < begin + length]
    burn = ""
    if cues:
        shown, font, at = on_screen(cues, look, size)
        solid = look.region and look.region.mode == "box"
        (ctx.work / "captions.ass").write_text(
            captions.to_ass(shown, size, font="Noto Sans Khmer", font_size=font, style="bold" if solid else "boxed", at=at), encoding="utf-8")
        burn = ass_filter(ctx.settings)
    region = look.region.model_dump() if look.region else None
    graph = f"[0:v:0]{picture_filter(size, region, burn)}"
    inputs: list[object] = [*(["-ss", begin, "-t", length] if p.get("sample") else []), "-i", src]
    if look.logo:
        asset, _ = ctx.asset_path(look.logo, "image")
        inputs += ["-i", ctx.settings.assets_dir / look.logo / asset["filename"]]  # the original keeps a transparent background
        edge = round(min(size) * 0.03)
        x = edge if "left" in look.corner else f"W-w-{edge}"
        y = edge if "top" in look.corner else f"H-h-{edge}"
        graph += f"[film];[1:v]scale={round(size[0] * look.logo_width / 100)}:-1,format=rgba[logo];[film][logo]overlay={x}:{y},format=yuv420p"
    encode = video_encode_args(crf=19)
    encode = encode[: encode.index("-r")]  # every picture keeps its own time; no change of frame rate
    sound = ["-c:a", "aac", "-b:a", "192k"] if p.get("sample") else ["-c:a", "copy"]
    video = ctx.out / f"{p['file_name']}_{'sample' if p.get('sample') else 'KH'}.mp4"
    ctx.ffmpeg([*inputs, "-filter_complex", graph + "[out]", "-map", "[out]", "-map", "0:a?", *encode, "-fps_mode", "passthrough", *sound, *mp4_args(), video],
               expected=length, lo=3, hi=95, message="Drawing the picture options")
    tracks = [sum(x["codec_type"] == "audio" for x in probe(f)["streams"]) for f in (src, video)]
    if tracks[0] != tracks[1]:
        raise ProviderError("A sound track is missing in the new copy. It was not accepted.")
    if not p.get("sample") and (got := _count(video)) != (want := _count(src)):
        raise ProviderError(f"The new copy has {got} pictures instead of {want}. It was not accepted.")
    return [video.name], {"plan_id": p["plan_id"], "part": p["part"], "episode_job": p["episode_job"], "sample": bool(p.get("sample")),
                          "captions": len(cues), "duration": media_info(video).duration, "requires_review": True}


