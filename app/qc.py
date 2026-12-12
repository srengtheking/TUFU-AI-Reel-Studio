"""Mandatory quality control before a video is sent for approval, and safe automatic repairs.

Objective checks come from ffprobe/FFmpeg measurements (container, codecs, duration, resolution, frame rate, audio
presence, silence, EBU R128 loudness and true peak, audio/video length, black and frozen frames, subtitle timing) and
from the app's own records (metadata, rights, duplicates). They decide pass / warn / fail. Subjective estimates (hook,
story) are labelled ``estimate`` and never decide alone. Nothing is invented: a check that could not be measured says so.

Repairs never overwrite the original: the previous file is archived as ``<stem>.qc<N>.mp4`` and every attempt is kept
in ``jobs/<id>/qc/history.json``. A changed file is a new video revision, so earlier approvals cannot carry over.
"""

from __future__ import annotations

import json
import logging
import shutil
import subprocess
import time
from pathlib import Path

from .config import Settings

log = logging.getLogger("tufu.qc")

# failure codes a repair can address -> repair action
REPAIRS = {"format": "reencode", "fps": "reencode", "loudness": "loudnorm", "clipping": "loudnorm", "too_quiet": "loudnorm",
           "av_length": "fit_audio", "no_audio": "rerender", "silent_audio": "rerender", "no_title": "metadata"}
SILENT_VOICES = ("none",)  # only an explicit "no voice" choice means silent on purpose


class QCError(Exception):
    pass


def _check(cid: str, label: str, status: str, detail: str, *, basis: str = "measured", value: object = None, code: str = "") -> dict:
    return {"id": cid, "label": label, "status": status, "detail": detail, "basis": basis, "value": value, "code": code}


def _dir(settings: Settings, job_id: str) -> Path:
    d = settings.jobs_dir / job_id / "qc"
    d.mkdir(parents=True, exist_ok=True)
    return d


def video_path(settings: Settings, job_id: str, file: str) -> Path:
    from .publish import service

    return service.video_path(settings, job_id, file)


def audio_expected(job: dict) -> tuple[bool, str]:
    """Should this video have sound? A video made with voice 'none' and no music is silent on purpose."""
    p = job.get("params") or {}
    kind = job.get("kind")
    if kind in ("aiimage", "aivideo", "visuals"):
        return False, "visual-only job"
    if kind in ("translate", "revision", "long", "reels", "movie", "auto"):
        return True, f"{kind} videos carry narration or the source audio"
    opts = p.get("options") or {}
    voice = opts.get("voice")
    provider = voice.get("provider") if isinstance(voice, dict) else voice
    music = (opts.get("music") or {}).get("asset_id") if isinstance(opts.get("music"), dict) else p.get("music")
    if provider in SILENT_VOICES and not music:
        return False, "made with voice 'none' and no music (silent on purpose)"
    return True, "narration or music was requested"


def _audio_stream_duration(path: Path) -> float | None:
    from .media.ffmpeg import probe

    d = probe(path)
    a = next((s for s in d.get("streams", []) if s.get("codec_type") == "audio"), None)
    if not a:
        return None
    try:
        return float(a.get("duration") or 0) or None
    except (TypeError, ValueError):
        return None


def _pix_fmt(path: Path) -> str:
    from .media.ffmpeg import probe

    d = probe(path)
    v = next((s for s in d.get("streams", []) if s.get("codec_type") == "video"), {})
    return str(v.get("pix_fmt") or "")


def _khmer_font_ok() -> bool | None:
    try:
        p = subprocess.run(["fc-list", ":lang=km", "family"], capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return bool(p.stdout.strip())


def _duplicates(settings: Settings, job_id: str, content_hash: str) -> list[str]:
    from .db import session

    with session(settings) as c:
        rows = c.execute("SELECT DISTINCT video_job_id FROM video_revisions WHERE content_hash=? AND video_job_id!=?", (content_hash, job_id)).fetchall()
    return [r["video_job_id"] for r in rows]


def inspect(settings: Settings, job_id: str, file: str = "reel.mp4", *, refresh: bool = False, require_title: bool = True) -> dict:
    """Full inspection of one rendered file. Media checks are cached per content hash (a repaired file is measured
    again); title, rights and duplicate checks are read fresh. ``require_title=False`` before metadata exists."""
    from . import approvals
    from .assistant import metadata, review, rights
    from .publish.service import video_info
    from .repository import JobRepo

    job = JobRepo(settings).get(job_id)
    if not job:
        raise QCError("Unknown video job")
    path = video_path(settings, job_id, file)
    if not path.is_file():
        raise QCError(f"{file} was not found")
    chash = approvals.content_hash(path)
    cache = _dir(settings, job_id) / f"{Path(file).stem}.json"
    media: list[dict] | None = None
    if not refresh and cache.is_file():
        try:
            hit = json.loads(cache.read_text(encoding="utf-8"))
            if hit.get("content_hash") == chash and hit.get("v") == 2:
                media = hit["media"]
        except (OSError, ValueError, KeyError):
            media = None
    if media is None:
        media = []
        try:
            info = video_info(path)
        except Exception as e:  # noqa: BLE001 - unreadable file = failed container check
            info = None
            media.append(_check("container", "Valid MP4", "fail", f"ffprobe cannot read the file: {str(e)[:160]}", code="format"))
        if info:
            _technical(settings, job, path, info, media)
            try:
                r = review.review(settings, job_id, file, use_ai=False, refresh=refresh)  # its cache is keyed on the video only
            except Exception as e:  # noqa: BLE001
                r = {}
                media.append(_check("review", "Frame and subtitle analysis", "warn", f"Could not run: {str(e)[:160]}"))
            _from_review(settings, job, info, r, media)
        try:
            cache.write_text(json.dumps({"v": 2, "content_hash": chash, "media": media}, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass
    checks = list(media)
    meta = metadata.load(settings, job_id, file) or {}
    title = str(meta.get("title") or "").strip()
    st = "pass" if title else "fail" if require_title else "info"
    checks.append(_check("title", "Title and metadata", st,
                         f"Title: {title[:80]}" + ("" if meta.get("hashtags") else " (no hashtags yet)") if title else "No title yet",
                         basis="records", code="no_title" if st == "fail" else ""))
    from .assistant import langreview

    try:
        deferred = langreview.in_approval(settings, job_id, file)  # the approving person checks the Khmer text
        block = rights.blockers(settings, job_id, file, include_review=not deferred)
    except Exception as e:  # noqa: BLE001
        deferred, block = False, [f"rights check failed: {str(e)[:120]}"]
    if deferred:
        checks.append(_check("langreview", "Khmer text check", "info",
                             "Not checked yet: the whole narration/caption text is in the approval message, and approving the post "
                             "confirms you checked it", basis="records"))
    checks.append(_check("rights", "Copyright and licences", "fail" if block else "pass",
                         " ".join(block) if block else "No licence blockers on record (this is not a guarantee of clearance)",
                         basis="records", code="rights" if block else ""))
    dups = _duplicates(settings, job_id, chash)
    checks.append(_check("duplicate", "Originality: identical video", "warn" if dups else "pass",
                         f"Same file as job(s) {', '.join(d[:8] for d in dups[:3])}" if dups else "No identical earlier video", basis="records"))
    failed = [c for c in checks if c["status"] == "fail"]
    out = {"v": 1, "job_id": job_id, "file": file, "content_hash": chash, "at": time.time(),
           "verdict": "fail" if failed else "warn" if any(c["status"] == "warn" for c in checks) else "pass",
           "failed": [f"{c['label']}: {c['detail']}" for c in failed],
           "codes": sorted({c["code"] for c in checks if c["code"] and c["status"] in ("fail", "warn")}),
           "checks": checks, "audio": _audio_summary(checks), "repairs": len(history(settings, job_id))}
    return out


def _technical(settings: Settings, job: dict, path: Path, info: dict, checks: list[dict]) -> None:
    w, h, d, fps = info["width"], info["height"], info["duration"], info.get("fps") or 0
    checks.append(_check("container", "Valid MP4", "pass" if w and h and d > 0 else "fail",
                         f"{w}×{h}, {d:.2f}s" if w and h else "No video stream", code="" if w and h else "format"))
    ok_codec = info.get("vcodec") == "h264" and _pix_fmt(path) in ("yuv420p", "yuvj420p")
    checks.append(_check("vcodec", "Video codec", "pass" if ok_codec else "warn", f"{info.get('vcodec')} {_pix_fmt(path)}",
                         code="" if ok_codec else "format"))
    checks.append(_check("duration", "Duration", "pass" if 3 <= d <= 180 else "fail", f"{d:.1f}s (platforms: 3 s to 3 min)", value=d))
    checks.append(_check("resolution", "Resolution", "pass" if min(w, h) >= 1080 else "warn" if min(w, h) >= 720 else "fail",
                         f"{w}×{h}", value=f"{w}x{h}"))
    checks.append(_check("aspect", "Aspect ratio", "pass" if h and abs(w / h - 9 / 16) < 0.02 else "warn",
                         f"{w}:{h}" + ("" if h and abs(w / h - 9 / 16) < 0.02 else " (Reels/Shorts/TikTok expect 9:16)")))
    checks.append(_check("fps", "Frame rate", "pass" if 23 <= fps <= 61 else "warn", f"{fps:g} fps", value=fps, code="" if 23 <= fps <= 61 else "fps"))
    need, why = audio_expected(job)
    acodec = info.get("acodec")
    if not acodec:
        checks.append(_check("audio_stream", "Audio stream", "fail" if need else "info",
                             f"No audio stream; {why}", code="no_audio" if need else ""))
        return
    checks.append(_check("audio_stream", "Audio stream", "pass" if acodec == "aac" else "warn", f"{acodec}, {info.get('sample_rate')} Hz",
                         code="" if acodec == "aac" else "format"))
    ad = _audio_stream_duration(path)
    if ad is not None:
        gap = abs(ad - d)
        checks.append(_check("av_length", "Audio/video length", "pass" if gap <= 0.3 else "warn",
                             f"audio {ad:.2f}s vs video {d:.2f}s", value=round(gap, 2), code="" if gap <= 0.3 else "av_length"))


def _from_review(settings: Settings, job: dict, info: dict, r: dict, checks: list[dict]) -> None:
    m = r.get("measurements") or {}
    d = info["duration"] or 1
    need, _ = audio_expected(job)
    if info.get("acodec"):
        lufs, tp = m.get("lufs"), m.get("true_peak")
        lo, hi = settings.loudness_target_lufs - settings.loudness_tolerance, settings.loudness_target_lufs + settings.loudness_tolerance
        silent = m.get("silence_s") or 0
        if need and silent / d > 0.6:
            checks.append(_check("silent_audio", "Narration present", "fail", f"{silent / d * 100:.0f}% of the audio is silence", code="silent_audio"))
        elif need:
            checks.append(_check("silent_audio", "Narration present", "pass" if silent / d < 0.15 else "warn", f"{silent / d * 100:.0f}% silence"))
        if lufs is None:
            checks.append(_check("loudness", "Loudness (integrated LUFS)", "info", "Could not measure"))
        elif lufs < -30 and need:
            checks.append(_check("loudness", "Loudness (integrated LUFS)", "fail", f"{lufs:.1f} LUFS: far too quiet", value=lufs, code="too_quiet"))
        else:
            ok = lo <= lufs <= hi
            checks.append(_check("loudness", "Loudness (integrated LUFS)", "pass" if ok else "warn",
                                 f"{lufs:.1f} LUFS (target {settings.loudness_target_lufs:g} ± {settings.loudness_tolerance:g})", value=lufs,
                                 code="" if ok else "loudness"))
        if tp is not None:
            ok = tp <= settings.true_peak_max_db
            checks.append(_check("clipping", "True peak / clipping", "pass" if ok else "warn",
                                 f"{tp:.1f} dBTP (max {settings.true_peak_max_db:g})", value=tp, code="" if ok else "clipping"))
    by_id = {c["id"]: c for c in r.get("checks", [])}
    for cid, label in (("black", "Black frames"), ("freeze", "Frozen frames"), ("sync", "Subtitle timing"), ("readability", "Subtitle readability"),
                       ("language", "Language consistency"), ("lead_silence", "Opening silence")):
        c = by_id.get(cid)
        if c:
            checks.append(_check(cid, label, "warn" if c["status"] in ("warn", "fail") else c["status"], c["detail"]))
    cues = "subtitles" not in by_id or by_id["subtitles"]["status"] == "pass"
    ctx_lang = r.get("lang") or ""
    if not cues and need:
        checks.append(_check("subtitles", "Subtitles", "warn", "No subtitle file (most viewers watch muted)", code="no_subtitles"))
    if ctx_lang == "km":
        f = _khmer_font_ok()
        checks.append(_check("khmer_font", "Khmer font for captions", "pass" if f else "warn" if f is None else "fail",
                             "Khmer font installed (shaping by libass/HarfBuzz)" if f else "Cannot list fonts" if f is None
                             else "No Khmer font installed: captions would show boxes"))
    sc = (r.get("score") or {})
    if sc:
        checks.append(_check("estimate", "Overall estimate", "info", f"{sc.get('overall', sc.get('total', '?'))}/100 from measured checks only",
                             basis="estimate"))


def _audio_summary(checks: list[dict]) -> dict:
    by = {c["id"]: c for c in checks}
    return {k: {"status": by[k]["status"], "detail": by[k]["detail"]} for k in ("audio_stream", "silent_audio", "loudness", "clipping", "av_length")
            if k in by}


def summary_line(qc: dict) -> str:
    """One line for cards and notifications."""
    n = {s: sum(1 for c in qc.get("checks", []) if c["status"] == s) for s in ("pass", "warn", "fail")}
    head = {"pass": "✅ passed", "warn": "⚠️ passed with warnings", "fail": "❌ failed"}[qc.get("verdict", "fail")]
    return f"{head} ({n['pass']} ok, {n['warn']} warnings, {n['fail']} failed)"


# ------------------------------------------------------------------ repairs
def history(settings: Settings, job_id: str) -> list[dict]:
    f = _dir(settings, job_id) / "history.json"
    try:
        return json.loads(f.read_text(encoding="utf-8")) if f.is_file() else []
    except (OSError, ValueError):
        return []


def _log_repair(settings: Settings, job_id: str, entry: dict) -> None:
    h = history(settings, job_id) + [entry | {"at": time.time()}]
    (_dir(settings, job_id) / "history.json").write_text(json.dumps(h, ensure_ascii=False, indent=1), encoding="utf-8")


def attempts(settings: Settings, job_id: str) -> int:
    return sum(1 for e in history(settings, job_id) if e.get("action"))


def plan(qc: dict) -> list[str]:
    """Repair actions for the problems found, most fundamental first (a re-render makes the others moot)."""
    acts = []
    for code in qc.get("codes", []):
        a = REPAIRS.get(code)
        if a and a not in acts:
            acts.append(a)
    order = ["rerender", "reencode", "fit_audio", "loudnorm", "metadata"]
    acts = sorted(acts, key=order.index)
    return ["rerender"] if "rerender" in acts else acts


def _archive(path: Path) -> Path:
    n = 1
    while (dst := path.with_name(f"{path.stem}.qc{n}{path.suffix}")).exists():
        n += 1
    shutil.copy2(path, dst)
    return dst


def _ffmpeg(args: list[str], timeout: float = 900) -> None:
    p = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "error", "-y", *args], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=timeout)
    if p.returncode != 0:
        raise QCError(f"FFmpeg failed: {p.stderr.strip()[-300:]}")


def _replace(path: Path, tmp: Path) -> None:
    from .publish.service import video_info

    info = video_info(tmp)  # the repaired file must at least be readable
    if not info["width"] or info["duration"] <= 0:
        raise QCError("The repaired file is not a valid video")
    tmp.replace(path)


def repair_file(settings: Settings, job_id: str, file: str, action: str) -> str:
    """Apply one FFmpeg repair to the file in place (original archived). Returns a short description."""
    path = video_path(settings, job_id, file)
    tmp = path.with_name(path.stem + ".qc-tmp.mp4")
    if action == "reencode":
        _ffmpeg(["-i", str(path), "-map", "0:v:0", "-map", "0:a:0?", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
                 "-pix_fmt", "yuv420p", "-r", "30", "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-movflags", "+faststart", str(tmp)])
        what = "re-encoded to H.264 yuv420p 30 fps / AAC 48 kHz with faststart"
    elif action == "loudnorm":
        t, tp = settings.loudness_target_lufs, settings.true_peak_max_db
        _ffmpeg(["-i", str(path), "-map", "0:v:0", "-map", "0:a:0", "-c:v", "copy", "-af", f"loudnorm=I={t:g}:TP={tp:g}:LRA=11",
                 "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-movflags", "+faststart", str(tmp)])
        what = f"loudness normalised to {t:g} LUFS, true peak ≤ {tp:g} dBTP (video copied unchanged)"
    elif action == "fit_audio":
        from .publish.service import video_info

        d = video_info(path)["duration"]
        _ffmpeg(["-i", str(path), "-map", "0:v:0", "-map", "0:a:0", "-c:v", "copy", "-af", "apad", "-t", f"{d:.3f}",
                 "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", str(tmp)])
        what = f"audio padded/trimmed to the video length ({d:.2f}s)"
    else:
        raise QCError(f"Unknown file repair {action}")
    arch = _archive(path)
    _replace(path, tmp)
    _log_repair(settings, job_id, {"action": action, "file": file, "archived": arch.name, "result": what})
    return what


def rerender(settings: Settings, job_id: str, reason: str) -> None:
    """Render the same job again (e.g. the online voice failed). Outputs are archived first."""
    from .repository import JobRepo

    out = settings.jobs_dir / job_id / "out"
    for f in list(out.glob("reel.mp4")):
        _archive(f)
    if not JobRepo(settings).rerun(job_id, f"Re-rendering to fix: {reason}"):
        raise QCError("The job could not be queued again")
    _log_repair(settings, job_id, {"action": "rerender", "file": "reel.mp4", "result": f"queued again: {reason}"})


def regenerate_metadata(settings: Settings, job_id: str, file: str) -> str:
    from . import approvals
    from .assistant import metadata

    d = approvals._video_meta_defaults(settings, job_id)
    if not d["title"]:
        raise QCError("No title could be derived")
    cur = metadata.load(settings, job_id, file) or {}
    metadata.save(settings, job_id, file, cur | {"title": d["title"]} | ({"hashtags": d["hashtags"]} if d["hashtags"] and not cur.get("hashtags") else {}))
    _log_repair(settings, job_id, {"action": "metadata", "file": file, "result": f"title set: {d['title'][:60]}"})
    return "title regenerated"


def auto_repair(settings: Settings, job_id: str, file: str = "reel.mp4", *, require_title: bool = True) -> dict:
    """Inspect, and if needed apply safe repairs (bounded). Returns {qc, state: pass|repaired|rendering|failed, done:[...]}."""
    qc = inspect(settings, job_id, file, require_title=require_title)
    if qc["verdict"] != "fail" and not set(qc["codes"]) & {"loudness", "clipping", "av_length", "format"}:
        return {"qc": qc, "state": "pass", "done": []}
    if not settings.auto_repair_enabled:
        return {"qc": qc, "state": "failed" if qc["verdict"] == "fail" else "pass", "done": [], "note": "AUTO_REPAIR_ENABLED=false"}
    done: list[str] = []
    for action in plan(qc):
        if attempts(settings, job_id) >= settings.max_auto_repair_attempts:
            break
        try:
            if action == "rerender":
                rerender(settings, job_id, "; ".join(qc["failed"])[:200] or "audio problem")
                return {"qc": qc, "state": "rendering", "done": ["rerender"]}
            if action == "metadata":
                done.append(regenerate_metadata(settings, job_id, file))
            else:
                done.append(repair_file(settings, job_id, file, action))
        except QCError as e:
            _log_repair(settings, job_id, {"action": action, "file": file, "error": str(e)[:300]})
            log.warning("repair %s of %s failed: %s", action, job_id, e)
    qc = inspect(settings, job_id, file, refresh=True, require_title=require_title) if done else qc
    if qc["verdict"] == "fail":
        return {"qc": qc, "state": "failed", "done": done}
    return {"qc": qc, "state": "repaired" if done else "pass", "done": done}
