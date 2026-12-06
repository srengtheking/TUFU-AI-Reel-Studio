"""Covers/thumbnails: best-frame candidates, text covers (Khmer/English via libass), platform capabilities.

Candidates are real frames of the video scored by sharpness, exposure and whether a face is visible (OpenCV).
Text covers are rendered with FFmpeg + libass (correct Khmer shaping) onto a chosen frame. Files live in
``jobs/<id>/covers/`` and are served only through the strict assistant endpoint.
"""

from __future__ import annotations

import hashlib
import re
import subprocess
from pathlib import Path

from ..config import Settings
from . import common

CAPABILITIES = {
    "youtube": {"custom_image": True, "how": "Custom thumbnail through the YouTube Data API (thumbnails.set). Needs a "
                "verified channel; YouTube may still show a video frame in the Shorts feed."},
    "tiktok": {"custom_image": False, "how": "TikTok's Content Posting API only accepts a cover frame time "
               "(video_cover_timestamp_ms, direct post). A designed image with text cannot be uploaded; put the text in the video."},
    "facebook": {"custom_image": False, "how": "This app does not set Facebook Reels covers through the API. Pick or upload "
                 "a cover in Facebook / Meta Business Suite after upload."},
}
NAME = re.compile(r"(cand|cover)-[0-9a-f]{6,16}-\d{1,2}\.jpg|cover-[0-9a-f]{12}\.jpg")


def cover_dir(settings: Settings, job_id: str, file: str) -> Path:
    stem = re.sub(r"[^\w-]", "_", Path(file).stem)[:40]
    d = settings.jobs_dir / job_id / "covers" / stem
    d.mkdir(parents=True, exist_ok=True)
    return d


def _frame(video: Path, t: float, out: Path) -> bool:
    p = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{t:.2f}", "-i", str(video),
                        "-frames:v", "1", "-q:v", "3", str(out)], capture_output=True, timeout=60)
    return p.returncode == 0 and out.is_file()


def _score(path: Path) -> dict:
    import cv2

    img = cv2.imread(str(path))
    if img is None:
        return {"score": 0, "sharpness": 0, "brightness": 0, "faces": 0}
    small = cv2.resize(img, (360, int(360 * img.shape[0] / img.shape[1])))
    g = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
    sharp = float(cv2.Laplacian(g, cv2.CV_64F).var())
    bright = float(g.mean())
    contrast = float(g.std())
    faces = 0
    try:
        casc = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
        faces = len(casc.detectMultiScale(g, 1.1, 5, minSize=(30, 30)))
    except (AttributeError, cv2.error):
        pass
    exposure = max(0.0, 1 - abs(bright - 125) / 125)
    s = min(1.0, sharp / 400) * 45 + exposure * 25 + min(1.0, contrast / 60) * 15 + (15 if faces else 0)
    return {"score": round(s), "sharpness": round(sharp), "brightness": round(bright), "faces": faces}


def candidates(settings: Settings, job_id: str, file: str, n: int = 6) -> dict:
    ctx = common.video_context(settings, job_id, file)
    d = cover_dir(settings, job_id, file)
    fp = hashlib.sha1(common.fingerprint(ctx["path"]).encode()).hexdigest()[:8]
    n = max(3, min(10, n))
    dur = ctx["duration"]
    out = []
    for i in range(n):
        t = round(min(dur - 0.2, 0.5 + i * (dur - 1.0) / max(1, n - 1)), 2)
        name = f"cand-{fp}-{i}.jpg"
        p = d / name
        if p.is_file() or _frame(ctx["path"], max(0, t), p):
            out.append({"name": name, "time": t} | _score(p))
    if not out:
        raise common.AssistantError("Could not extract frames from the video")
    best = max(out, key=lambda c: c["score"])
    for c in out:
        c["best"] = c is best
    return {"job_id": job_id, "file": file, "candidates": out, "best": best["name"], "capabilities": CAPABILITIES,
            "basis": "Scored by sharpness, exposure, contrast and detected faces (OpenCV); not an AI judgement."}


def render_text_cover(settings: Settings, job_id: str, file: str, frame: str, text: str, *, position: str = "top",
                      color: str = "#FFFFFF", outline: str = "#000000", style: str = "bold", size: float = 1.0) -> dict:
    from ..media import captions as cap
    from ..media.render import filter_escape

    ctx = common.video_context(settings, job_id, file)
    d = cover_dir(settings, job_id, file)
    if not NAME.fullmatch(frame or "") or not (d / frame).is_file():
        raise common.AssistantError("Choose a candidate frame first")
    text = " ".join(str(text or "").split())[:90]
    if position not in ("top", "center", "bottom") or not re.fullmatch(r"#[0-9A-Fa-f]{6}", color) or not re.fullmatch(r"#[0-9A-Fa-f]{6}", outline):
        raise common.AssistantError("Invalid text position or colour")
    style = style if style in ("bold", "boxed", "plain") else "bold"
    w, h = ctx["width"] or 1080, ctx["height"] or 1920
    key = hashlib.sha1(f"{frame}|{text}|{position}|{color}|{outline}|{style}|{size}".encode()).hexdigest()[:12]
    name = f"cover-{key}.jpg"
    out = d / name
    if not out.is_file():
        fs = round(min(w, h) * 0.085 * max(0.6, min(1.6, size)))
        lines = cap.wrap(text, max(6, cap.default_width(text, w, fs))) if text else []
        cues = [cap.Cue(0, 10, "\n".join(lines))] if lines else []
        ass = d / f"{key}.ass"
        ass.write_text(cap.to_ass(cues, (w, h), font=settings.caption_font, font_size=fs, style=style, position=position,
                                  color=color, outline_color=outline), encoding="utf-8")
        vf = f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}"
        if cues:
            vf += f",ass={filter_escape(ass.name)}"
            if settings.fonts_dir:
                vf += f":fontsdir={filter_escape(Path(settings.fonts_dir).as_posix())}"
        p = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-loop", "1", "-i", frame, "-vf", vf,
                            "-frames:v", "1", "-q:v", "2", name], cwd=d, capture_output=True, text=True, timeout=60)
        ass.unlink(missing_ok=True)
        if p.returncode != 0 or not out.is_file():
            raise common.AssistantError(f"Cover rendering failed: {p.stderr.strip()[-200:]}")
        if out.stat().st_size > 2_000_000:  # YouTube thumbnail limit
            subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", name, "-q:v", "6", name + ".jpg"],
                           cwd=d, capture_output=True, timeout=60)
            (d / (name + ".jpg")).replace(out)
    return {"name": name, "frame": frame, "text": text, "size_bytes": out.stat().st_size, "width": w, "height": h,
            "capabilities": CAPABILITIES}


def file_for(settings: Settings, job_id: str, file: str, name: str) -> Path:
    common.video_path(settings, job_id, file)
    if not NAME.fullmatch(name or ""):
        raise common.AssistantError("Unknown cover")
    p = (cover_dir(settings, job_id, file) / name).resolve()
    if not p.is_relative_to(settings.jobs_dir.resolve()) or not p.is_file():
        raise common.AssistantError("Unknown cover")
    return p


def frame_time(settings: Settings, job_id: str, file: str, frame: str) -> float | None:
    """The time of a candidate frame (for TikTok's cover timestamp)."""
    m = re.fullmatch(r"cand-[0-9a-f]+-(\d+)\.jpg", frame or "")
    if not m:
        return None
    try:
        return next(c["time"] for c in candidates(settings, job_id, file)["candidates"] if c["name"] == frame)
    except StopIteration:
        return None
