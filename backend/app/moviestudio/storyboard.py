"""AI Movie Studio — storyboard versions: one frame per screenplay scene.

A frame holds the shot, a camera move (an animated still: zoom / pan / dolly — not generative motion), a prompt built
from the scene and each character's fixed look (with the same child-safety rules as the reference sheets), a seed
and the frame image. Frame images come from the local AI image service when it runs; otherwise the reference sheet
of a character in the scene, otherwise a labelled placeholder card. The image source is always recorded.

Frame images live in ``data/movies/<project>/frames`` (never cleaned automatically).
"""

from __future__ import annotations

import hashlib
import json
import time
import uuid
from pathlib import Path

from ..config import Settings
from ..db import immediate, session
from ..providers import ProviderError
from . import characters, projects

ASPECTS = ("9:16", "16:9", "1:1")
STYLE_WORDS = {
    "2d_animation": "2D animated film still",
    "3d_inspired": "3D animated film still, soft global illumination",
    "anime_inspired": "anime-inspired film still",
    "cinematic_illustration": "cinematic illustration, painterly film still",
    "realistic": "realistic cinematic film still",
    "documentary": "documentary photograph",
    "fantasy": "fantasy film still, painterly",
    "historical": "historical drama film still",
    "custom": "film still",
}
# camera words in the screenplay -> an animated-still move the renderer supports
CAMERA_MOVES = (
    ("parallax", "parallax"),
    ("dolly", "dolly"),
    ("push", "dolly"),
    ("zoom out", "zoom_out"),
    ("pull back", "zoom_out"),
    ("wide", "zoom_out"),
    ("establishing", "zoom_out"),
    ("zoom", "zoom_in"),
    ("close", "zoom_in"),
    ("pan left", "pan_left"),
    ("pan right", "pan_right"),
    ("pan", "pan_right"),
    ("tilt up", "pan_up"),
    ("tilt", "pan_down"),
    ("tracking", "ken_burns"),
    ("static", "ken_burns"),
)
DEFAULT_MOVES = ("ken_burns", "dolly", "pan_right", "zoom_in", "pan_left", "zoom_out")


def frames_dir(settings: Settings, pid: str) -> Path:
    d = settings.data_dir / "movies" / pid / "frames"
    d.mkdir(parents=True, exist_ok=True)
    return d


def camera_move(camera: str, seq: int) -> str:
    c = (camera or "").lower()
    for word, move in CAMERA_MOVES:
        if word in c:
            return move
    return DEFAULT_MOVES[(seq - 1) % len(DEFAULT_MOVES)]


def scene_cast(scene: dict) -> list[str]:
    """Names shown in the scene: the listed characters plus every speaker, in order, without duplicates."""
    out: list[str] = []
    for n in list(scene.get("characters") or []) + [d.get("character") for d in scene.get("dialogue") or []]:
        n = str(n or "").strip()
        if n and n.lower() not in {x.lower() for x in out}:
            out.append(n)
    return out


def frame_prompt(style: str, scene: dict, cast: dict[str, dict]) -> tuple[str, str]:
    """(prompt, negative) for one frame, at most ``characters.CLIP_WORDS`` words (the image model reads only ~77
    tokens). Order = priority: style, the age/clothing words for the people in the scene, each character's look
    (short), then the scene. The negative prompt is kept for models that use it (the CPU LCM model ignores it)."""
    child, adult, looks = False, False, []
    visual = str(scene.get("visual") or "").lower()
    names = scene_cast(scene) + [c["name"] for k, c in cast.items() if k in visual]  # also people the picture mentions
    seen: set[str] = set()
    for name in [n for n in names if not (n.lower() in seen or seen.add(n.lower()))][:2]:
        ch = cast.get(name.lower())
        if not ch or ch["kind"] != "character":
            continue
        safe = characters.safety_words(ch["data"])
        child |= safe == characters.CHILD_SHORT
        adult |= safe == characters.ADULT_SHORT
        looks.append(characters.words(ch["data"].get("look") or name, 6))
    safety = []
    if child:
        safety.append("children's cartoon, a 10-year-old child with a child's body, modest loose clothes")
    safety.append("everyone fully clothed")  # always: people the scene does not list can still appear
    parts = [STYLE_WORDS.get(style, "film still"), *safety, *looks,
             characters.words(scene.get("visual") or scene.get("summary") or "", 24),
             characters.words(scene.get("shot") or "", 3), characters.words(scene.get("lighting") or "", 4), "no text"]
    prompt = characters.words(", ".join(p for p in parts if p), characters.CLIP_WORDS)
    return prompt, characters.CHILD_NEGATIVE if child else characters.NEGATIVE


def build_frames(settings: Settings, project: dict, scenes: list[dict]) -> list[dict]:
    cast = {c["name"].lower(): c for c in characters.list_characters(settings, project["universe"])}
    frames = []
    for sc in scenes:
        prompt, negative = frame_prompt(project["style"], sc, cast)
        frames.append({
            "seq": sc["seq"],
            "title": sc.get("title", ""),
            "shot": sc.get("shot", ""),
            "camera": sc.get("camera", ""),
            "move": camera_move(str(sc.get("camera") or ""), int(sc["seq"])),
            "transition": "fade" if sc["seq"] > 1 else "cut",
            "characters": scene_cast(sc),
            "prompt": prompt,
            "negative": negative,
            "seed": characters.seed_for(project["id"], f"frame{sc['seq']}"),
            "image": "",
            "image_source": "",
            "image_key": "",
            "edited": False,
            "approved": False,
            "render": {},
        })
    return frames


# ------------------------------------------------------------------ persistence
def _row(r) -> dict:  # type: ignore[no-untyped-def]
    d = dict(r)
    for k, default in (("settings", {}), ("frames", []), ("notes", []), ("rough_cut", {}), ("movie", {})):
        d[k] = json.loads(d[k] or json.dumps(default))
    return d


def get(settings: Settings, pid: str, version: int | None = None) -> dict | None:
    with session(settings) as c:
        if version is None:
            r = c.execute("SELECT * FROM movie_storyboards WHERE project_id=? ORDER BY version DESC LIMIT 1", (pid,)).fetchone()
        else:
            r = c.execute("SELECT * FROM movie_storyboards WHERE project_id=? AND version=?", (pid, version)).fetchone()
    return _row(r) if r else None


def versions(settings: Settings, pid: str) -> list[dict]:
    with session(settings) as c:
        return [dict(r) for r in c.execute(
            "SELECT version, screenplay_version, status, job_id, created_at, updated_at FROM movie_storyboards "
            "WHERE project_id=? ORDER BY version DESC", (pid,))]


def create(settings: Settings, pid: str, aspect: str = "9:16") -> dict:
    """A new storyboard version from the project's latest finished screenplay (earlier versions are kept)."""
    if aspect not in ASPECTS:
        raise ValueError(f"aspect must be one of {', '.join(ASPECTS)}")
    p = projects.get(settings, pid)
    if not p:
        raise KeyError(pid)
    sp = projects.screenplay(settings, pid)
    if not sp or sp["status"] != "ready" or not sp.get("scenes"):
        raise ValueError("Write a finished screenplay first")
    characters.sync(settings, p["universe"], p["lang"], p["style"])
    frames = build_frames(settings, p, sp["scenes"])
    now = time.time()
    with session(settings) as c, immediate(c):
        v = (c.execute("SELECT MAX(version) FROM movie_storyboards WHERE project_id=?", (pid,)).fetchone()[0] or 0) + 1
        c.execute(
            "INSERT INTO movie_storyboards (id, project_id, version, screenplay_version, status, settings, frames, notes, "
            "created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (uuid.uuid4().hex, pid, v, sp["version"], "draft", json.dumps({"aspect": aspect}),
             json.dumps(frames, ensure_ascii=False), "[]", now, now),
        )
    return get(settings, pid, v) or {}


def save(settings: Settings, pid: str, version: int, **fields) -> None:  # type: ignore[no-untyped-def]
    sets, vals = [], []
    for k, v in fields.items():
        if k not in ("status", "frames", "notes", "job_id", "rough_cut", "settings", "movie"):
            raise KeyError(k)
        sets.append(f"{k}=?")
        vals.append(v if isinstance(v, str) else json.dumps(v, ensure_ascii=False))
    with session(settings) as c:
        c.execute(f"UPDATE movie_storyboards SET {', '.join(sets)}, updated_at=? WHERE project_id=? AND version=?",
                  (*vals, time.time(), pid, version))


def update_frame(settings: Settings, pid: str, version: int, seq: int, changes: dict) -> dict:
    """Manual edit of one frame (prompt, move, transition); a changed prompt needs a new image."""
    sb = get(settings, pid, version)
    if not sb:
        raise KeyError("storyboard")
    for f in sb["frames"]:
        if f["seq"] == seq:
            for k in ("prompt", "move", "transition"):
                if k in changes and changes[k] is not None:
                    f[k] = changes[k]
                    f["edited"] = True
            if changes.get("approved") is not None:
                if changes["approved"] and not f.get("image"):
                    raise ValueError(f"Scene {seq} has no picture to approve yet")
                f["approved"] = bool(changes["approved"])
            save(settings, pid, version, frames=sb["frames"])
            return f
    raise KeyError("frame")


# ------------------------------------------------------------------ frame images
def image_key(frame: dict, aspect: str) -> str:
    return hashlib.sha256(json.dumps([frame["prompt"], frame.get("negative", ""), frame["seed"], aspect]).encode()).hexdigest()[:16]


def make_image(settings: Settings, project: dict, aspect: str, frame: dict, check=None) -> dict:  # type: ignore[no-untyped-def]
    """Frame image for one frame (cached by prompt + seed + aspect). Returns the updated frame."""
    key = image_key(frame, aspect)
    out = frames_dir(settings, project["id"]) / f"frame{frame['seq']:03d}-{key}.png"
    if frame.get("image_key") == key and out.is_file():
        return frame
    from ..providers import imagegen

    note = ""
    try:
        path, info = imagegen.generate(settings, frame["prompt"], settings.cache_dir / "imagegen", aspect=aspect,
                                       seed=int(frame["seed"]), negative=frame.get("negative", ""), check=check)
        out.write_bytes(Path(path).read_bytes())
        source = f"ai_image ({info.get('checkpoint', 'local model')})"
    except ProviderError as e:
        note = str(e)[:200]
        source = _fallback_image(settings, project, frame, out)
    # every new picture must be looked at by the owner before it is rendered (the CPU model is not reliable)
    return frame | {"image": out.name, "image_source": source, "image_key": key, "image_note": note, "image_at": time.time(),
                    "approved": False}


def unapproved(sb: dict, seqs: list[int] | None = None) -> list[int]:
    """Scenes (of ``seqs``, default all) whose picture is missing or not approved by the owner yet."""
    return [f["seq"] for f in sb["frames"] if (not seqs or f["seq"] in seqs) and not (f.get("image") and f.get("approved"))]


def approve(settings: Settings, pid: str, version: int, seqs: list[int] | None, approved: bool = True) -> list[int]:
    sb = get(settings, pid, version)
    if not sb:
        raise KeyError("storyboard")
    changed = []
    for f in sb["frames"]:
        if (not seqs or f["seq"] in seqs) and f.get("image"):
            f["approved"] = approved
            changed.append(f["seq"])
    save(settings, pid, version, frames=sb["frames"])
    return changed


def _fallback_image(settings: Settings, project: dict, frame: dict, out: Path) -> str:
    """No AI image service: the reference sheet of the first character in the scene, else a placeholder card."""
    cast = {c["name"].lower(): c for c in characters.list_characters(settings, project["universe"])}
    for name in frame.get("characters") or []:
        ch = cast.get(name.lower())
        ref = (ch or {}).get("reference") or {}
        src = characters.ref_dir(settings, project["universe"]) / str(ref.get("image") or "-")
        if ch and ref.get("image") and src.is_file():
            out.write_bytes(src.read_bytes())
            return f"character sheet of {ch['name']} ({ref.get('source') or 'unknown'})"
    characters.placeholder_card(settings, out, f"{frame['seq']}. {frame.get('title') or ''}", frame["prompt"][:300])
    return "placeholder card (no AI image)"


def bump_seed(frame: dict) -> dict:
    return frame | {"seed": (int(frame["seed"]) * 7919 + 1) % 2_147_483_647 or 1}


def run_frames(ctx) -> tuple[list[str], dict]:  # type: ignore[no-untyped-def]
    """Worker job 'storyboard': params {project_id, version, seqs?, new_seed?}. Frame images one at a time; the
    storyboard is saved after every frame, so a paused or restarted job continues where it stopped."""
    s = ctx.settings
    pid, version = ctx.params["project_id"], int(ctx.params["version"])
    p = projects.get(s, pid)
    sb = get(s, pid, version)
    if not p or not sb:
        raise ProviderError("Storyboard not found")
    aspect = sb["settings"].get("aspect", "9:16")
    want = set(ctx.params.get("seqs") or [])
    frames = sb["frames"]
    todo = [i for i, f in enumerate(frames) if not want or f["seq"] in want]
    save(s, pid, version, status="drawing")
    made, sources = 0, {}
    try:
        for k, i in enumerate(todo):
            ctx.check()
            ctx.progress(5 + 90 * k / max(1, len(todo)), f"Frame {k + 1}/{len(todo)} (scene {frames[i]['seq']})")
            if ctx.params.get("new_seed"):
                frames[i] = bump_seed(frames[i])
            before = frames[i].get("image_key")
            frames[i] = make_image(s, p, aspect, frames[i], check=ctx.check)
            made += frames[i]["image_key"] != before
            sources[frames[i]["image_source"]] = sources.get(frames[i]["image_source"], 0) + 1
            save(s, pid, version, frames=frames)
    finally:
        save(s, pid, version, status="ready" if all(f.get("image") for f in frames) else "draft")
    return [], {"project_id": pid, "version": version, "frames": len(todo), "new_images": made, "sources": sources}
