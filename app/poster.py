"""Poster Generator: a picture from the library (or a flat colour) with a title, subtitle and footer.

Text is drawn with FFmpeg + libass, the same engine as the captions, so Khmer shaping and line breaks are correct.
The result is a new library image; the source picture is never changed. Nothing here generates a picture.
"""

from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from .assets import check_quota, ingest_file
from .config import Settings
from .media import captions as cap
from .providers import ProviderError
from .repository import AssetRepo

SIZES = {"9:16": (1080, 1920), "4:5": (1080, 1350), "1:1": (1080, 1080), "16:9": (1920, 1080), "2:3": (1200, 1800)}
COLOR = r"^#[0-9a-fA-F]{6}$"


class PosterRequest(BaseModel):
    asset_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")
    aspect: Literal["9:16", "4:5", "1:1", "16:9", "2:3"] = "9:16"
    title: str = Field(default="", max_length=120)
    subtitle: str = Field(default="", max_length=200)
    footer: str = Field(default="", max_length=120)
    position: Literal["top", "center", "bottom"] = "bottom"
    align: Literal["left", "center"] = "center"
    size: float = Field(default=1.0, ge=0.5, le=1.8)
    color: str = Field(default="#FFFFFF", pattern=COLOR)
    accent: str = Field(default="#FFFFFF", pattern=COLOR)  # subtitle and footer
    outline: str = Field(default="#000000", pattern=COLOR)
    background: str = Field(default="#111827", pattern=COLOR)  # used without a picture, and for the panel
    panel: bool = False  # solid block behind the text
    darken: int = Field(default=0, ge=0, le=80)  # percent, evenly over the picture


def _lines(text: str, width: int, fs: int, font_factor: float = 1.0) -> list[str]:
    text = " ".join(text.split())
    return cap.wrap(text, max(6, int(cap.default_width(text, width, fs) * font_factor))) if text else []


def _ass(req: PosterRequest, size: tuple[int, int], font: str) -> tuple[str, tuple[int, int] | None]:
    """ASS document and the (y, height) of the text block."""
    w, h = size
    base = min(w, h)
    blocks = []  # (lines, font size, colour, bold)
    for text, scale, color, bold in ((req.title, 0.1, req.color, -1), (req.subtitle, 0.05, req.accent, 0)):
        fs = round(base * scale * req.size)
        if lines := _lines(text, w, fs):
            blocks.append((lines, fs, color, bold))
    margin = round(base * 0.07)
    height = sum(round(len(ls) * fs * 1.35) for ls, fs, _, _ in blocks) + (round(base * 0.02) if len(blocks) == 2 else 0)
    footer_h = round(base * 0.1) if req.footer.strip() else 0
    y = {"top": margin, "center": (h - height) // 2, "bottom": h - margin - footer_h - height}[req.position]
    y = max(margin // 2, y)
    block = (y, height) if blocks else None
    styles, events = [], []
    an, x = (8, w // 2) if req.align == "center" else (7, margin)
    at = y
    for i, (lines, fs, color, bold) in enumerate(blocks):
        styles.append(f"Style: S{i},{font},{fs},{cap._ass_color(color)},{cap._ass_color(color)},{cap._ass_color(req.outline)},{cap._ass_color(req.outline)},"
                      f"{bold},0,0,0,100,100,0,0,1,{0 if req.panel else max(2, fs // 18)},0,{an},0,0,0,1")
        for line in lines:
            events.append(f"Dialogue: 1,0:00:00.00,0:00:10.00,S{i},,0,0,0,,{{\\an{an}\\pos({x},{at})}}{cap._ass_escape(line)}")
            at += round(fs * 1.35)
        at += round(base * 0.02)
    if footer_h:
        fs = round(base * 0.032 * req.size)
        styles.append(f"Style: F,{font},{fs},{cap._ass_color(req.accent)},{cap._ass_color(req.accent)},{cap._ass_color(req.outline)},"
                      f"{cap._ass_color(req.outline)},0,0,0,0,100,100,0,0,1,{max(1, fs // 16)},0,2,0,0,0,1")
        events.append(f"Dialogue: 1,0:00:00.00,0:00:10.00,F,,0,0,0,,{{\\an2\\pos({w // 2},{h - margin // 2})}}{cap._ass_escape(' '.join(req.footer.split()))}")
    doc = (f"[Script Info]\nScriptType: v4.00+\nPlayResX: {w}\nPlayResY: {h}\nWrapStyle: 2\nScaledBorderAndShadow: yes\n\n[V4+ Styles]\n"
           "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, "
           "ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
           + "\n".join(styles) + "\n\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n" + "\n".join(events) + "\n")
    return doc, block


def render(settings: Settings, req: PosterRequest) -> dict:
    from .media.render import ass_filter, cover

    w, h = SIZES[req.aspect]
    src = None
    origin_asset = None
    if req.asset_id:
        origin_asset = AssetRepo(settings).get(req.asset_id)
        if not origin_asset or origin_asset["kind"] != "image":
            raise ProviderError("Choose a picture from the media library")
        d = settings.assets_dir / req.asset_id
        src = d / "render.jpg" if (d / "render.jpg").is_file() else d / origin_asset["filename"]
    elif not (req.title.strip() or req.subtitle.strip()):
        raise ProviderError("Choose a picture or write a title")
    check_quota(settings, 5_000_000)
    doc, block = _ass(req, (w, h), settings.caption_font)
    with tempfile.TemporaryDirectory(dir=settings.data_dir) as tmp:
        work = Path(tmp)
        (work / "captions.ass").write_text(doc, encoding="utf-8")
        vf = [cover(w, h)] if src else []
        if src and req.darken:
            vf.append(f"drawbox=x=0:y=0:w=iw:h=ih:color=black@{req.darken / 100:.2f}:t=fill")
        if req.panel and block:
            pad = round(min(w, h) * 0.035)
            y = max(0, block[0] - pad)
            vf.append(f"drawbox=x=0:y={y}:w=iw:h={min(h - y, block[1] + 2 * pad)}:color=0x{req.background[1:]}:t=fill")
        vf.append(ass_filter(settings))
        source = ["-i", str(src)] if src else ["-f", "lavfi", "-i", f"color=c=0x{req.background[1:]}:s={w}x{h}"]
        p = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *source, "-vf", ",".join(vf), "-frames:v", "1", "-q:v", "2", "poster.jpg"],
                           cwd=work, capture_output=True, text=True, timeout=90)
        out = work / "poster.jpg"
        if p.returncode != 0 or not out.is_file():
            raise ProviderError(f"The poster could not be drawn: {p.stderr.strip()[-200:]}")
        name = " ".join((req.title or "poster").split())[:60]
        return ingest_file(out, settings, original_name=f"{name} ({req.aspect.replace(':', 'x')}).jpg", expect={"image"}, tags="poster",
                           source=f"poster from {origin_asset['original_name']}" if origin_asset else "poster made in this studio",
                           license=(origin_asset or {}).get("license") or "own work", attribution=(origin_asset or {}).get("attribution") or "")
