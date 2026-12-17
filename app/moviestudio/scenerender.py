"""AI Movie Studio — scene rendering with a cache.

One MP4 per storyboard frame: the frame image animated with its camera move (an animated still, not generative
motion), narration in the narrator's voice and every dialogue line in its character's own voice (Edge TTS with that
character's pitch and speed; each line is cached), burned-in captions (libass + Noto Sans Khmer) and a short fade
from and to black. Every clip has the same codecs and an audio stream, so the rough cut joins them without
re-encoding.

Cache: a clip's file name holds a hash of everything that changes it (image, move, text, voices, size, renderer
version). An unchanged scene is never rendered twice, so a paused, failed or restarted job simply continues, and a
single scene can be redone on its own. Clips live in ``data/scene_cache/<project>`` (may be cleaned after 14 days:
they can always be rendered again); rough cuts in ``data/movies/<project>``.
"""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

from ..config import Settings
from ..media import captions as cap
from ..media.ffmpeg import audio_encode_args, media_info, mp4_args, video_encode_args
from ..media.render import AUDIO_NORM, image_clip
from ..providers import ProviderError, tts
from . import characters, projects, storyboard

RENDER_VERSION = 1
LEAD, GAP, TAIL, FADE = 0.4, 0.35, 0.7, 0.3
MIN_SCENE, MAX_SILENT = 3.0, 12.0
SIZES = {
    "preview": {"9:16": (720, 1280), "16:9": (1280, 720), "1:1": (720, 720)},
    "final": {"9:16": (1080, 1920), "16:9": (1920, 1080), "1:1": (1080, 1080)},
}


def cache_dir(settings: Settings, pid: str) -> Path:
    d = settings.data_dir / "scene_cache" / pid
    d.mkdir(parents=True, exist_ok=True)
    return d


def movie_dir(settings: Settings, pid: str) -> Path:
    d = settings.data_dir / "movies" / pid
    d.mkdir(parents=True, exist_ok=True)
    return d


def spoken_parts(scene: dict, cast: dict[str, dict], lang: str, genre: str = "") -> tuple[list[dict], list[str]]:
    """Narration (narrator's voice) then each dialogue line (the speaker's voice), with the voice settings used.

    A character with a saved VoxCPM2 voice (``voice.preset_id``) keeps that one voice in every scene; each line gets a
    delivery from the Director's emotion of the line and scene mood plus the project genre (``expressive.director_delivery``).
    A neutral line keeps the voice's saved delivery."""
    from ..realvideo.moviedirector import DELIVERY, line_emotion
    from ..voiceclean.expressive import director_delivery

    notes: list[str] = []
    narrator = next((c for c in cast.values() if c["kind"] == "narrator"), None)
    mood = str(scene.get("mood") or "")

    def voice_of(ch: dict | None, text: str) -> dict:
        v = (ch or {}).get("voice") or {}
        if v.get("preset_id"):  # AI voice acting: emotion → delivery text (VoxCPM2 control) and the pause after the line
            emo = line_emotion(text, mood)
            return {"voice": "", "rate": 0, "pitch": 0, "preset": str(v["preset_id"]), "emotion": emo,
                    "delivery": director_delivery(emo, genre), "pause": float(DELIVERY[emo]["pause_s"])}
        if v.get("voice_id") and v.get("lang") == lang:
            return {"voice": v["voice_id"], "rate": int(v.get("rate") or 0), "pitch": int(v.get("pitch") or 0)}
        return {"voice": "", "rate": 0, "pitch": 0}  # the language's default Edge voice

    parts = []
    if str(scene.get("narration") or "").strip():
        parts.append({"who": "Narrator", "text": scene["narration"].strip(), "en": str(scene.get("narration_en") or "").strip(),
                      **voice_of(narrator, scene["narration"])})
    for d in scene.get("dialogue") or []:
        line = str(d.get("line") or "").strip()
        if not line:
            continue
        who = str(d.get("character") or "").strip()
        ch = cast.get(who.lower())
        if not ch:
            notes.append(f"Scene {scene['seq']}: speaker {who or '?'} is not in the cast; used the narrator's voice")
        parts.append({"who": who or "?", "text": line, "en": str(d.get("line_en") or "").strip(), **voice_of(ch or narrator, line)})
    return parts, notes


def scene_key(frame: dict, parts: list[dict], size: tuple[int, int], settings: Settings) -> str:
    blob = json.dumps([RENDER_VERSION, frame.get("image_key"), frame.get("image"), frame.get("move"), size,
                       [(p["text"], p["voice"], p["rate"], p["pitch"]) + ((p["preset"], p["delivery"], p.get("pause")) if p.get("preset") else ()) for p in parts], settings.caption_font,
                       frame.get("silent_seconds")] + ([frame["picture_key"], "whole"] if frame.get("picture_key") else []),
                      ensure_ascii=False)
    return hashlib.sha256(blob.encode()).hexdigest()[:20]


def _speech(settings: Settings, parts: list[dict], lang: str) -> list[tuple[Path, float]]:
    out = []
    for p in parts:
        if p.get("preset"):  # saved VoxCPM2 voice (cached per line + delivery by voices.preview)
            from .. import voices

            try:
                spec = voices.resolve(settings, provider="voxcpm", lang=lang, preset_id=p["preset"], emotion=p.get("delivery", ""))
                path = voices.preview(settings, spec, p["text"], lang)
            except ProviderError as e:
                raise ProviderError(f"{p['who']}'s saved VoxCPM2 voice could not speak: {e}") from e
        else:
            path = tts.preview(settings, p["text"], lang, p["voice"], p["rate"], p["pitch"])  # cached per line
        out.append((path, float(media_info(path).duration or 0)))
    return out


def spans(durations: list[float], pauses: list[float | None] | None = None) -> tuple[list[tuple[float, float]], float]:
    """When each spoken part starts and ends inside its scene clip, and the clip length (speech scenes only). ``pauses``:
    the Director's pause after each line (saved-voice lines); None keeps the standard gap."""
    out, t, gap = [], LEAD, GAP
    for i, d in enumerate(durations):
        out.append((round(t, 3), round(t + d, 3)))
        gap = pauses[i] if pauses and i < len(pauses) and pauses[i] is not None else GAP
        t += d + gap
    return out, round(max(MIN_SCENE, t - (gap if durations else GAP) + TAIL), 3)


def timing(parts: list[dict], durations: list[float]) -> tuple[list[tuple[float, float]], float]:
    return spans(durations, [p.get("pause") for p in parts])


def scene_cues(settings: Settings, scene: dict, cast: dict[str, dict], lang: str, width: int, font_size: int,
               english: bool = False, genre: str = "") -> list[cap.Cue]:
    """Caption cues of one scene, relative to the scene start (same timing as the burned-in captions). With
    ``english``, the English original of each line on the same timing (lines without one are skipped)."""
    parts, _ = spoken_parts(scene, cast, lang, genre)
    speech = _speech(settings, parts, lang)  # cached per line: no new synthesis for rendered scenes
    cues: list[cap.Cue] = []
    for p, (a, b) in zip(parts, timing(parts, [d for _, d in speech])[0], strict=True):
        text = p["en"] if english else p["text"]
        if text:
            if not english:
                cues += cap.chunk_cues(text, a, b, cap.default_width(text, width, font_size))
                continue
            # English subtitle files: the usual ~42-character lines; a leftover word shorter than a second joins
            # the cue before it (live finding: "floor." alone for 0.39 s)
            part: list[cap.Cue] = []
            for c in cap.chunk_cues(text, a, b, 42):
                if part and c.end - c.start < 1.0:
                    part[-1] = cap.Cue(part[-1].start, c.end, "\n".join(cap.wrap(f"{part[-1].text} {c.text}".replace("\n", " "), 42)))
                else:
                    part.append(c)
            cues += part
    return cues


def render_scene(ctx, project: dict, frame: dict, scene: dict, cast: dict[str, dict], quality: str, aspect: str) -> dict:  # type: ignore[no-untyped-def]
    """Render (or reuse) one scene clip; returns its render info."""
    s = ctx.settings
    lang = project["lang"]
    size = SIZES[quality][aspect]
    parts, notes = spoken_parts(scene, cast, lang, project.get("genre") or "")
    frame = frame | {"silent_seconds": None if parts else max(MIN_SCENE, min(MAX_SILENT, float(scene.get("duration_s") or 5)))}
    key = scene_key(frame, parts, size, s)
    out = cache_dir(s, project["id"]) / f"scene{frame['seq']:03d}-{quality}-{key}.mp4"
    if out.is_file():
        info = media_info(out)
        return {"key": key, "file": out.name, "duration": round(float(info.duration or 0), 2), "size": list(size),
                "cached": True, "parts": len(parts), "notes": notes, "at": time.time()}
    work = ctx.work / f"scene{frame['seq']}"
    work.mkdir(parents=True, exist_ok=True)
    W, H = size

    # 1. audio: lead-in, each line with a short pause after it
    speech = _speech(s, parts, lang)
    cues: list[cap.Cue] = []
    fs = round(min(W, H) * 0.055)
    windows, total = timing(parts, [d for _, d in speech])
    for p, (a, b) in zip(parts, windows, strict=True):
        cues += cap.chunk_cues(p["text"], a, b, cap.default_width(p["text"], W, fs))
    if not parts:
        total = round(frame["silent_seconds"], 3)
    if frame.get("picture"):  # generated video is never cut to a short line: it was planned for the scene's length
        total = max(total, round(float(media_info(Path(frame["picture"])).duration or 0), 3))
    audio = work / "audio.m4a"
    if speech:
        args: list[object] = []
        for path, _ in speech:
            args += ["-i", path]
        chain = "".join(f"[{i}:a]{AUDIO_NORM},apad=pad_dur={parts[i].get('pause') if parts[i].get('pause') is not None else GAP}[a{i}];"
                        for i in range(len(speech)))
        graph = chain + "".join(f"[a{i}]" for i in range(len(speech))) + f"concat=n={len(speech)}:v=0:a=1,adelay={int(LEAD * 1000)}:all=1,apad[out]"
        ctx.ffmpeg([*args, "-filter_complex", graph, "-map", "[out]", "-t", total, *audio_encode_args(), audio])
    else:
        ctx.ffmpeg(["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-t", total, *audio_encode_args(), audio])

    # 2. picture: generated AI video shots of the scene (realistic video engine), else the frame image with its camera move
    still = work / "still.mp4"
    if frame.get("picture"):
        pic = Path(frame["picture"])
        have = float(media_info(pic).duration or 0)
        if have + 0.05 < total:
            notes.append(f"Scene {frame['seq']}: the generated shots are {have:.1f} s for {total:.1f} s of speech; "
                         f"the last frame is held for {total - have:.1f} s")
        W2, H2 = size
        ctx.ffmpeg(["-i", pic, "-vf", f"scale={W2}:{H2}:force_original_aspect_ratio=increase,crop={W2}:{H2},setsar=1,fps=30,"
                    f"tpad=stop_mode=clone:stop_duration={max(0.0, total - have) + 0.5:.3f},format=yuv420p",
                    "-an", "-t", total, *video_encode_args(), still])
    else:
        img = storyboard.frames_dir(s, project["id"]) / frame["image"]
        if not frame.get("image") or not img.is_file():
            raise ProviderError(f"Scene {frame['seq']} has no frame image")
        image_clip(ctx, img, total, frame.get("move") or "ken_burns", size, still)

    extra = {}
    if str(frame.get("picture_key", "")).endswith("-musetalk"):
        from ..api_lipsync import MAX_SECONDS, sync_scene

        if 0 < total <= MAX_SECONDS and speech:
            synced = work / "synced.mp4"
            sync_scene(still, audio, synced)
            still = synced
            notes.append(f"Scene {frame['seq']}: MuseTalk applied. Review the speaker and mouth timing before approval.")
        else:
            notes.append(f"Scene {frame['seq']}: lip sync skipped (requires speech and at most {MAX_SECONDS} seconds)")
            extra["picture_key"] = frame["picture_key"].removesuffix("-musetalk")
            key = scene_key(frame | extra, parts, size, s)
            out = cache_dir(s, project["id"]) / f"scene{frame['seq']:03d}-{quality}-{key}.mp4"
    # 3. captions + fades, final encode
    vf = [f"fade=t=in:st=0:d={FADE}", f"fade=t=out:st={max(0.0, total - FADE):.3f}:d={FADE}"]
    if still.name == "synced.mp4":
        vf.insert(0, f"scale={W}:{H},setsar=1,fps=30,tpad=stop_mode=clone:stop_duration=0.1")
    if cues:
        (work / "captions.ass").write_text(cap.to_ass(cues, size, font=s.caption_font, font_size=fs), encoding="utf-8")
        from ..media.render import ass_filter

        vf.append(ass_filter(s))
    tmp = out.with_suffix(".part.mp4")
    ctx.ffmpeg(["-i", still, "-i", audio, "-map", "0:v", "-map", "1:a", "-vf", ",".join(vf),
                "-af", f"afade=t=in:st=0:d={FADE / 2},afade=t=out:st={max(0.0, total - FADE):.3f}:d={FADE}",
                "-t", total, *video_encode_args(), *audio_encode_args(), *mp4_args(), tmp], cwd=work)
    info = media_info(tmp)
    if not info.has_audio or (info.width, info.height) != size:
        tmp.unlink(missing_ok=True)
        raise ProviderError(f"Scene {frame['seq']}: the rendered clip failed its check")
    tmp.replace(out)
    return {"key": key, "file": out.name, "duration": round(float(info.duration or 0), 2), "size": list(size),
            "cached": False, "parts": len(parts), "notes": notes, "at": time.time(), **extra}


def rough_cut(ctx, pid: str, version: int, frames: list[dict], quality: str) -> dict | None:  # type: ignore[no-untyped-def]
    """Join all scene clips in order (no re-encode). Only when every scene has a clip of this quality."""
    clips = [cache_dir(ctx.settings, pid) / str((f.get("render") or {}).get(quality, {}).get("file") or "-") for f in frames]
    if not clips or not all(c.is_file() for c in clips):
        return None
    lst = ctx.work / f"roughcut-{quality}.txt"
    lst.write_text("".join(f"file '{c.as_posix()}'\n" for c in clips), encoding="utf-8")
    out = movie_dir(ctx.settings, pid) / f"roughcut-sb{version}-{quality}.mp4"
    tmp = out.with_suffix(".part.mp4")
    ctx.ffmpeg(["-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", *mp4_args(), tmp])
    info = media_info(tmp)
    tmp.replace(out)
    return {"file": out.name, "quality": quality, "duration": round(float(info.duration or 0), 2),
            "size": [info.width, info.height], "scenes": len(clips), "at": time.time(),
            "label": "rough cut: animated stills with camera moves, voices and captions (not AI video)"}


def run(ctx) -> tuple[list[str], dict]:  # type: ignore[no-untyped-def]
    """Worker job 'scene_render': params {project_id, version, quality, seqs?}. Scenes are rendered one by one and
    saved after each; finished scenes come from the cache when the job runs again."""
    s = ctx.settings
    pid, version = ctx.params["project_id"], int(ctx.params["version"])
    quality = ctx.params.get("quality") or "preview"
    p = projects.get(s, pid)
    sb = storyboard.get(s, pid, version)
    if not p or not sb:
        raise ProviderError("Storyboard not found")
    sp = projects.screenplay(s, pid, sb["screenplay_version"]) or {}
    scenes = {sc["seq"]: sc for sc in sp.get("scenes") or []}
    aspect = sb["settings"].get("aspect", "9:16")
    cast = {c["name"].lower(): c for c in characters.list_characters(s, p["universe"])}
    want = set(ctx.params.get("seqs") or [])
    frames = sb["frames"]
    todo = [i for i, f in enumerate(frames) if (not want or f["seq"] in want) and f["seq"] in scenes]
    if bad := storyboard.unapproved(sb, [frames[i]["seq"] for i in todo]):
        raise ProviderError(f"Approve the pictures of scene(s) {', '.join(map(str, bad))} first (look at each one)")
    notes: list[str] = []
    done, cached = 0, 0
    storyboard.save(s, pid, version, status="rendering")
    try:
        for k, i in enumerate(todo):
            ctx.check()
            f = frames[i]
            ctx.progress(3 + 85 * k / max(1, len(todo)), f"Scene {f['seq']} ({k + 1}/{len(todo)})")
            info = render_scene(ctx, p, f, scenes[f["seq"]], cast, quality, aspect)
            notes += info.pop("notes")
            frames[i]["render"] = (f.get("render") or {}) | {quality: info}
            storyboard.save(s, pid, version, frames=frames)  # checkpoint after every scene
            done += 1
            cached += info["cached"]
        ctx.progress(92, "Joining the rough cut")
        cut = rough_cut(ctx, pid, version, frames, quality)
        if cut:
            storyboard.save(s, pid, version, rough_cut=(sb.get("rough_cut") or {}) | {quality: cut})
    except ProviderError as e:
        raise ProviderError(f"{e} — {done} scene(s) are saved; start the render again to continue from there") from e
    finally:
        storyboard.save(s, pid, version, status="ready", notes=list(dict.fromkeys(notes))[:30])
    return [], {"project_id": pid, "version": version, "quality": quality, "scenes": done, "from_cache": cached,
                "rough_cut": cut, "notes": notes[:30]}
