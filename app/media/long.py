"""Long video → reels: analysis (scenes, loudness, transcript, highlight candidates) and clip rendering."""

from __future__ import annotations

import json
import math
import re
import subprocess
from pathlib import Path

import numpy as np

from ..context import JobContext
from ..providers import ProviderError, ollama, transcribe
from ..schemas import AnalyzeRequest, Clip, LongRenderRequest, TranscriptSegment
from . import captions as cap
from .ffmpeg import FPS, audio_encode_args, media_info, mp4_args, video_encode_args
from .render import AUDIO_NORM, ass_filter, caption_font_size, cover, verify_output

HOOK_WORDS = {
    "en": [
        "how",
        "why",
        "what",
        "secret",
        "never",
        "always",
        "best",
        "worst",
        "mistake",
        "imagine",
        "you",
        "stop",
        "first",
        "truth",
        "need",
        "!",
        "?",
    ],
    "km": [
        "ហេតុអ្វី",
        "របៀប",
        "អ្វី",
        "សម្ងាត់",
        "កុំ",
        "ល្អបំផុត",
        "កំហុស",
        "អ្នក",
        "ការពិត",
        "ត្រូវ",
        "?",
        "!",
    ],
}


# ---------------------------------------------------------------- analysis
def detect_scenes(
    ctx: JobContext, src: Path, duration: float, threshold: float = 0.32
) -> list[float]:
    """Return scene-cut timestamps using ffmpeg's scene score on a downscaled stream."""
    out = ctx.work / "scenes.txt"
    ctx.ffmpeg(
        [
            "-i",
            src,
            "-an",
            "-sn",
            "-vf",
            f"fps=4,scale=256:-2,select='gt(scene,{threshold})',metadata=print:file=scenes.txt",
            "-f",
            "null",
            "-",
        ],
        expected=duration,
        lo=8,
        hi=30,
        message="Detecting scene changes",
    )
    times = []
    if out.exists():
        for m in re.finditer(r"pts_time:([0-9.]+)", out.read_text(errors="replace")):
            times.append(round(float(m.group(1)), 2))
    return sorted(set(times))


def audio_energy(
    ctx: JobContext, src: Path, duration: float, window: float = 1.0
) -> list[float]:
    """Per-window RMS loudness (dBFS) computed by streaming 8 kHz mono PCM."""
    rate = 8000
    cmd = [
        "ffmpeg",
        "-hide_banner",
        "-nostdin",
        "-loglevel",
        "error",
        "-i",
        str(src),
        "-vn",
        "-ac",
        "1",
        "-ar",
        str(rate),
        "-f",
        "s16le",
        "-",
    ]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    per = int(rate * window) * 2
    vals: list[float] = []
    buf = b""
    try:
        assert proc.stdout is not None
        while True:
            chunk = proc.stdout.read(per * 16)
            if not chunk:
                break
            buf += chunk
            while len(buf) >= per:
                a = (
                    np.frombuffer(buf[:per], dtype=np.int16).astype(np.float32)
                    / 32768.0
                )
                buf = buf[per:]
                vals.append(
                    float(20 * math.log10(max(1e-6, float(np.sqrt(np.mean(a * a))))))
                )
            if len(vals) % 60 == 0:
                ctx.check()
                ctx.span(30, 45, "Measuring audio energy")(
                    min(1.0, len(vals) * window / max(1.0, duration))
                )
    finally:
        proc.kill()
        proc.wait()
    return vals


def _sentences(segments: list[dict]) -> list[tuple[float, float]]:
    return [(float(s["start"]), float(s["end"])) for s in segments]


def score_window(
    start: float,
    end: float,
    energy: list[float],
    cuts: list[float],
    segments: list[dict],
    lang: str,
) -> dict:
    e = np.array(energy[int(start) : max(int(start) + 1, int(end))] or [-60.0])
    allv = np.array(energy or [-60.0])
    lo, hi = np.percentile(allv, 10), np.percentile(allv, 95)
    loud = float(np.clip((e.mean() - lo) / max(1e-3, hi - lo), 0, 1))
    # short-term variation (speech/music liveliness), not a single loud-to-quiet step
    dyn = float(np.clip(np.abs(np.diff(e)).mean() / 6.0, 0, 1)) if len(e) > 1 else 0.0
    n_cuts = sum(1 for c in cuts if start < c < end)
    per_min = n_cuts / max(1e-3, (end - start) / 60)
    visual = float(
        np.clip(1 - abs(per_min - 8) / 16, 0, 1)
    )  # moderate pacing preferred
    words = [s for s in segments if s["end"] > start and s["start"] < end]
    coverage = (
        sum(min(end, s["end"]) - max(start, s["start"]) for s in words)
        / max(1e-3, end - start)
        if segments
        else 0.0
    )
    first = " ".join(s["text"] for s in words if s["start"] < start + 5).lower()
    hook = (
        min(
            1.0, sum(first.count(w) for w in HOOK_WORDS.get(lang, HOOK_WORDS["en"])) / 3
        )
        if words
        else 0.0
    )
    starts_clean = (
        any(abs(s["start"] - start) < 0.6 for s in segments)
        or any(abs(c - start) < 0.6 for c in cuts)
        or start == 0
    )
    ends_clean = any(abs(s["end"] - end) < 0.8 for s in segments) or any(
        abs(c - end) < 0.6 for c in cuts
    )
    coherence = 0.5 * starts_clean + 0.5 * ends_clean
    if segments:
        score = (
            0.25 * loud
            + 0.1 * dyn
            + 0.15 * visual
            + 0.2 * min(1.0, coverage)
            + 0.15 * hook
            + 0.15 * coherence
        )
    else:
        score = 0.45 * loud + 0.2 * dyn + 0.25 * visual + 0.1 * coherence
    reasons = []
    if loud > 0.6:
        reasons.append("energetic audio")
    if visual > 0.6:
        reasons.append("lively visual pacing")
    if hook > 0.3:
        reasons.append("hook words in opening")
    if coverage > 0.7:
        reasons.append("continuous speech")
    if coherence == 1:
        reasons.append("clean start and end boundaries")
    return {
        "score": round(float(score) * 100, 1),
        "parts": {
            "loudness": round(loud, 2),
            "dynamics": round(dyn, 2),
            "visual_pacing": round(visual, 2),
            "speech_coverage": round(min(1.0, coverage), 2),
            "hook": round(hook, 2),
            "coherence": round(coherence, 2),
        },
        "reasons": reasons,
    }


def _snap(t: float, points: list[float], radius: float) -> float:
    best = min(points, key=lambda p: abs(p - t), default=t)
    return best if abs(best - t) <= radius else t


def candidates(
    duration: float,
    target: float,
    energy: list[float],
    cuts: list[float],
    segments: list[dict],
    lang: str,
    k: int,
) -> list[dict]:
    if duration <= target + 1:
        return [
            {
                "start": 0.0,
                "end": round(duration, 2),
                **score_window(0, duration, energy, cuts, segments, lang),
            }
        ]
    starts_pts = sorted({0.0, *cuts, *[float(s["start"]) for s in segments]})
    ends_pts = sorted({*cuts, *[float(s["end"]) for s in segments], duration})
    step = max(1.0, target / 6)
    pool = []
    t = 0.0
    while t + target <= duration + 0.01:
        s = _snap(t, starts_pts, 2.5)
        e = _snap(s + target, ends_pts, 3.0)
        e = min(duration, max(s + max(5.0, target * 0.8), min(e, s + target * 1.2)))
        pool.append(
            {
                "start": round(s, 2),
                "end": round(e, 2),
                **score_window(s, e, energy, cuts, segments, lang),
            }
        )
        t += step
    pool.sort(key=lambda c: c["score"], reverse=True)
    chosen: list[dict] = []
    for c in pool:
        if all(c["end"] <= o["start"] or c["start"] >= o["end"] for o in chosen):
            chosen.append(c)
        if len(chosen) >= k:
            break
    for c in chosen:
        c["transcript"] = " ".join(
            s["text"]
            for s in segments
            if s["end"] > c["start"] and s["start"] < c["end"]
        )[:1500]
    return chosen


def llm_rerank(ctx: JobContext, cands: list[dict], lang: str) -> list[dict]:
    if not any(c.get("transcript") for c in cands):
        return cands
    listing = "\n".join(f"{i}: {c['transcript'][:600]}" for i, c in enumerate(cands))
    schema = {
        "type": "object",
        "properties": {
            "items": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "index": {"type": "integer"},
                        "score": {"type": "number"},
                        "title": {"type": "string"},
                    },
                    "required": ["index", "score", "title"],
                },
            }
        },
        "required": ["items"],
    }
    data = ollama.generate_json(
        ctx.settings,
        (
            "Rate each transcript excerpt 0-10 for how well it works as a standalone short video (clear hook, self-contained, coherent). "
            f"Give a short title in {'Khmer' if lang == 'km' else 'English'}.\n"
            + listing
        ),
        schema,
        temperature=0.2,
    )
    for it in data.get("items", []) if isinstance(data, dict) else []:
        try:
            c = cands[int(it["index"])]
        except (KeyError, ValueError, IndexError, TypeError):
            continue
        llm = max(0.0, min(10.0, float(it.get("score", 0)))) * 10
        c["llm_score"] = round(llm, 1)
        c["score"] = round(0.5 * c["score"] + 0.5 * llm, 1)
        c["title"] = str(it.get("title", ""))[:120]
    cands.sort(key=lambda c: c["score"], reverse=True)
    return cands


def analyze(ctx: JobContext, req: AnalyzeRequest) -> tuple[list[str], dict]:
    a, src = ctx.asset_path(req.video_asset_id, "video")
    info = media_info(src)
    ctx.progress(5, "Reading video")
    cuts = detect_scenes(ctx, src, info.duration)
    energy = audio_energy(ctx, src, info.duration) if info.has_audio else []
    notes: list[str] = []
    segments: list[dict] = []
    detected_lang = None if req.lang == "auto" else req.lang
    used_model = ""
    if req.transcribe and info.has_audio:
        selected = transcribe.select_model(ctx.settings, req.transcription_model, req.lang)
        st = transcribe.status(selected)
        if req.transcription_model and not st.get("ready"):
            raise ProviderError(st.get("reason") or "Whisper is unavailable")
        if st.get("ready"):
            ctx.progress(46, "Transcribing audio (local faster-whisper)")
            wav = ctx.work / "audio16k.wav"
            ctx.ffmpeg(["-i", src, "-vn", "-ac", "1", "-ar", "16000", wav])
            tr = transcribe.transcribe(
                selected,
                wav,
                detected_lang,
                **({"subtitle_timing": True} if req.subtitle_timing else {}),
                progress=ctx.span(48, 85, "Transcribing audio"),
                check=ctx.check,
            )
            used_model = tr.get("model", selected.whisper_model)
            segments = tr["segments"]
            notes.extend(tr.get("notes", []))
            detected_lang = detected_lang or (
                tr["language"] if tr["language"] in ("en", "km") else None
            )
            wav.unlink(missing_ok=True)
        else:
            notes.append(
                f"Transcript skipped: {st.get('reason', 'unavailable')}. Highlights use audio and scene signals only."
            )
    lang = detected_lang or "en"
    ctx.progress(88, "Scoring highlight candidates")
    cands = candidates(
        info.duration,
        req.target_seconds,
        energy,
        cuts,
        segments,
        lang,
        req.max_candidates,
    )
    if req.use_llm:
        try:
            cands = llm_rerank(ctx, cands, lang)
        except ProviderError as e:
            notes.append(f"LLM ranking skipped: {e}")
    (ctx.out / "analysis.json").write_text(
        json.dumps(
            {"segments": segments, "candidates": cands, "cuts": cuts},
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    return ["analysis.json"], {
        "duration": round(info.duration, 3),
        "width": info.display_size[0],
        "height": info.display_size[1],
        "has_audio": info.has_audio,
        "language": lang,
        "scene_cuts": cuts[:2000],
        "transcription_model": used_model,
        "transcript": segments,
        "candidates": cands,
        "notes": notes,
        "disclaimer": "Scores are heuristic estimates of clip quality, not predictions of views or virality.",
    }


# ---------------------------------------------------------------- face tracking
def track_centers(
    ctx: JobContext, src: Path, start: float, end: float, sample_every: float = 0.5
) -> list[tuple[float, float]] | None:
    """Return [(t, x_center_fraction)] smoothed, or None if OpenCV/faces unavailable."""
    try:
        import cv2  # type: ignore[import-not-found]
    except ImportError:
        return None
    cascade_path = Path(cv2.data.haarcascades) / "haarcascade_frontalface_default.xml"
    if not cascade_path.exists():
        return None
    det = cv2.CascadeClassifier(str(cascade_path))
    cap_ = cv2.VideoCapture(str(src))
    if not cap_.isOpened():
        return None
    pts: list[tuple[float, float | None]] = []
    t = start
    try:
        while t < end:
            ctx.check()
            cap_.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
            ok, frame = cap_.read()
            if not ok:
                break
            h, w = frame.shape[:2]
            scale = 360 / max(h, 1)
            small = cv2.resize(frame, (max(1, int(w * scale)), 360))
            gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
            faces = det.detectMultiScale(
                gray, scaleFactor=1.15, minNeighbors=5, minSize=(24, 24)
            )
            if len(faces):
                x, _, fw, _ = max(faces, key=lambda f: f[2] * f[3])
                pts.append((t - start, (x + fw / 2) / small.shape[1]))
            else:
                pts.append((t - start, None))
            t += sample_every
    finally:
        cap_.release()
    if not any(p[1] is not None for p in pts):
        return None
    # fill gaps with last known, then exponential smoothing + dead zone
    xs: list[float] = []
    last = next(p[1] for p in pts if p[1] is not None)
    for _, x in pts:
        last = x if x is not None else last
        xs.append(last)  # type: ignore[arg-type]
    sm, cur = [], xs[0]
    for x in xs:
        if abs(x - cur) > 0.04:
            cur = cur + 0.25 * (x - cur)
        sm.append(cur)
    return [(pts[i][0], sm[i]) for i in range(len(pts))]


def piecewise_expr(
    points: list[tuple[float, float]], max_x: int, src_w: int, out_w: int
) -> str:
    """Build an ffmpeg crop x-expression (piecewise linear in t)."""
    vals = [(t, min(max_x, max(0, int(x * src_w - out_w / 2)))) for t, x in points]
    if len(vals) == 1:
        return str(vals[0][1])
    expr = str(vals[-1][1])
    for (t0, x0), (t1, x1) in reversed(list(zip(vals, vals[1:]))):
        dt = max(1e-3, t1 - t0)
        expr = f"if(lt(t,{t1:.2f}),{x0}+({x1 - x0})*(t-{t0:.2f})/{dt:.2f},{expr})"
    return expr


# ---------------------------------------------------------------- rendering
def render_long(ctx: JobContext, req: LongRenderRequest) -> tuple[list[str], dict]:
    a, src = ctx.asset_path(req.video_asset_id, "video")
    info = media_info(src)
    opts = req.options
    W, H = opts.size
    clips = list(req.clips)
    if not clips:  # manual consecutive split (fallback when AI is unavailable)
        n = min(20, math.ceil(max(0.0, info.duration - 0.5) / req.split_seconds))
        clips = [
            Clip(
                start=i * req.split_seconds,
                end=min(info.duration, (i + 1) * req.split_seconds),
            )
            for i in range(n)
            if min(info.duration, (i + 1) * req.split_seconds) - i * req.split_seconds
            >= 1.0
        ]
    for c in clips:
        if c.start >= info.duration:
            raise ValueError(
                f"Clip start {c.start:.1f}s is beyond the video length {info.duration:.1f}s"
            )
    music = None
    if opts.music.asset_id:
        _, music = ctx.asset_path(opts.music.asset_id, "audio")
    outputs: list[str] = []
    verifies = []
    notes: list[str] = []
    fs = caption_font_size(opts)
    co = opts.captions
    src_w, src_h = info.display_size
    for i, c in enumerate(clips):
        lo, hi = 5 + 90 * i / len(clips), 5 + 90 * (i + 1) / len(clips)
        ctx.progress(lo, f"Rendering clip {i + 1}/{len(clips)}")
        end = min(c.end, info.duration)
        dur = round(round((end - c.start) * FPS) / FPS, 3)
        name = f"reel-{i + 1}"
        fc: list[str] = []
        crop = req.crop
        if crop == "track":
            pts = track_centers(ctx, src, c.start, end) if src_w and src_h else None
            sw = int(round(src_w * H / src_h / 2) * 2) if src_w and src_h else 0
            if pts and sw > W:
                x = piecewise_expr(pts, sw - W, sw, W)
                fc.append(
                    f"[0:v]scale={sw}:{H}:flags=lanczos,crop={W}:{H}:x='{x}':y=0,setsar=1[vbase]"
                )
            else:
                notes.append(
                    f"Clip {i + 1}: no face found or source too narrow; used center crop"
                )
                crop = "center"
        if crop == "center":
            fc.append(f"[0:v]{cover(W, H)}[vbase]")
        elif crop == "fit":
            fc.append(
                f"[0:v]split=2[bgsrc][fgsrc];[bgsrc]scale={W // 4}:{H // 4}:force_original_aspect_ratio=increase,crop={W // 4}:{H // 4},boxblur=8:2,scale={W}:{H},setsar=1[bg];"
                f"[fgsrc]scale={W}:{H}:force_original_aspect_ratio=decrease,setsar=1[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2[vbase]"
            )
        vlast = "vbase"
        # captions from transcript
        cues: list[cap.Cue] = []
        segs = [s for s in req.transcript if s.end > c.start and s.start < end]
        for s in segs:
            text = s.text.strip()
            if not text:
                continue
            width = co.max_chars or cap.default_width(text, W, fs)
            cues += cap.chunk_cues(
                text, max(0.0, s.start - c.start), min(dur, s.end - c.start), width
            )
        burn = cues if co.enabled else []
        if burn or opts.brand.watermark_text:
            (ctx.work / "captions.ass").write_text(
                cap.to_ass(
                    burn,
                    (W, H),
                    font="Noto Sans Khmer" if ctx.params.get("target_lang") == "km" else ctx.settings.caption_font,
                    font_size=fs,
                    style=co.style,
                    position=co.position,
                    color=co.color,
                    outline_color=co.outline_color,
                    highlight_color=co.highlight_color,
                    watermark=opts.brand.watermark_text,
                    watermark_pos=opts.brand.position,
                ),
                encoding="utf-8",
            )
            fc.append(f"[{vlast}]{ass_filter(ctx.settings)}[vsub]")
            vlast = "vsub"
        fc.append(f"[{vlast}]fps={FPS},scale=out_range=tv,format=yuv420p[vout]")
        inputs: list[object] = ["-ss", f"{c.start:.3f}", "-t", f"{dur:.3f}", "-i", src]
        alast = None
        if info.has_audio:
            fc.append(f"[0:a]{AUDIO_NORM},apad,atrim=0:{dur:.3f}[orig]")
            alast = "orig"
        if music:
            inputs += ["-stream_loop", "-1", "-i", music]
            mo = opts.music
            fo = min(mo.fade_out, dur / 2)
            fc.append(
                f"[1:a]{AUDIO_NORM},volume={mo.volume:.3f},atrim=0:{dur:.3f},asetpts=N/SR/TB,afade=t=in:d={min(mo.fade_in, dur / 2):.2f},afade=t=out:st={dur - fo:.3f}:d={max(0.01, fo):.2f}[music]"
            )
            if alast:
                if mo.ducking:
                    fc.append(
                        "[orig]asplit=2[om][osc];[music][osc]sidechaincompress=threshold=0.03:ratio=8:attack=15:release=400[duck];[om][duck]amix=inputs=2:duration=first:normalize=0[mix]"
                    )
                else:
                    fc.append(
                        "[orig][music]amix=inputs=2:duration=first:normalize=0[mix]"
                    )
                alast = "mix"
            else:
                alast = "music"
        args = [*inputs, "-filter_complex", ";".join(fc), "-map", "[vout]"]
        args += ["-map", f"[{alast}]", *audio_encode_args()] if alast else ["-an"]
        args += [
            "-t",
            f"{dur:.3f}",
            *video_encode_args(crf=20 if opts.quality == "final" else 24),
            *mp4_args(),
            str(ctx.out / f"{name}.mp4"),
        ]
        ctx.ffmpeg(
            args,
            expected=dur,
            lo=lo,
            hi=hi,
            message=f"Rendering clip {i + 1}/{len(clips)}",
        )
        outputs.append(f"{name}.mp4")
        if cues:
            (ctx.out / f"{name}.srt").write_text(cap.to_srt(cues), encoding="utf-8")
            outputs.append(f"{name}.srt")
        v = verify_output(
            ctx.out / f"{name}.mp4", (W, H), dur, expect_audio=bool(alast)
        )
        verifies.append(
            {
                "name": f"{name}.mp4",
                "start": c.start,
                "end": round(c.start + dur, 3),
                "title": c.title,
                "crop": crop,
                **v,
            }
        )
    meta = {
        "title": req.title,
        "mode": "long",
        "source_asset": {
            "id": a["id"],
            "name": a["original_name"],
            "license": a["license"],
            "source": a["source"],
        },
        "clips": verifies,
        "aspect": opts.aspect,
        "scheduled_for": req.scheduled_for,
        "notes": req.notes,
    }
    (ctx.out / "metadata.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    outputs.append("metadata.json")
    return outputs, {"clips": verifies, "notes": notes, "metadata": meta}


def transcript_from(segments: list[TranscriptSegment]) -> list[dict]:
    return [s.model_dump() for s in segments]
