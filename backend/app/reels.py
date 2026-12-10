"""Long video -> reels in one job: import (link or library) -> analyze (cached) -> pick clips -> render -> titles/hashtags.

Stages run one after another inside the single worker, so heavy models (Whisper, then Ollama) never load at once.
A retried / restarted job re-uses the imported asset (duplicate URL or identical file) and the cached analysis.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from . import importer
from .assets import ingest_file
from .context import JobContext
from .media.ffmpeg import media_info
from .providers import ProviderError
from .schemas import AnalyzeRequest, Clip, LongRenderRequest, ReelsRequest, TranscriptSegment

ANALYSIS_VERSION = 1


# ------------------------------------------------------------------ stage 1: source video
def ensure_asset(ctx: JobContext, req: ReelsRequest) -> tuple[dict, dict]:
    """Return (asset, import_info). Links are downloaded once; duplicates re-use the existing media-library video."""
    if req.asset_id:
        a, _ = ctx.asset_path(req.asset_id, "video")
        return a, {"source": "library"}
    s = ctx.settings
    if not s.url_import_enabled:
        raise ProviderError("Video link import is disabled (URL_IMPORT_ENABLED=false). Upload the file instead.")
    src = importer.parse(req.url)
    label = importer.PLATFORM_LABELS[src.platform]
    prev = importer.history_get(s, src.key)
    if prev and prev.get("asset_id") and ctx.assets.get(prev["asset_id"]):
        importer.history_put(s, src.key, job_id=ctx.id)
        ctx.progress(100, "Link already imported: re-using the saved video")
        return ctx.assets.get(prev["asset_id"]), {"source": "url", "platform": src.platform, "duplicate": True,  # type: ignore[return-value]
                                                  "display_url": src.display, **(prev.get("meta") or {})}
    importer.history_put(s, src.key, url=src.url, display_url=src.display, platform=src.platform, status="downloading",
                         job_id=ctx.id, error="")
    ctx.progress(1, f"Importing from {label}")
    try:
        path, meta = importer.download(s, req.url, ctx.work, progress=lambda f, m: ctx.progress(2 + 88 * f, m), check=ctx.check)
        ctx.progress(92, "Validating the video (ffprobe)")
        sha = _sha256(path)
        same = ctx.assets.find_by_sha256(sha, "video")
        if same:
            path.unlink(missing_ok=True)
            asset, dup = same, True
        else:
            title = meta.get("title") or Path(path).stem
            lic = meta.get("license") or "user-confirmed permission"
            asset = ingest_file(
                path, importer.import_settings(s), original_name=f"{_safe(title)}{path.suffix.lower()}",
                source=f"url-import:{src.platform}", license=lic[:120], origin=f"url:{src.key}",
                attribution=f"{title}{' — ' + meta['uploader'] if meta.get('uploader') else ''} ({label}: {src.display}). "
                            "Imported by the user, who confirmed ownership or permission to reuse.",
                tags=f"import {src.platform}", expect={"video"})
            dup = False
    except BaseException as e:
        importer.history_put(s, src.key, status="failed", error=str(e)[:300])
        raise
    meta = {k: v for k, v in meta.items() if k not in ("key",)}
    importer.history_put(s, src.key, status="done", asset_id=asset["id"], title=(meta.get("title") or asset["original_name"])[:200],
                         meta=meta, error="")
    ctx.progress(100, "Video imported")
    return asset, {"source": "url", "duplicate": dup, **meta}


def _sha256(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _safe(name: str) -> str:
    return re.sub(r"[^\w\- ().\[\]]+", "_", name, flags=re.UNICODE).strip(" ._")[:80] or "video"


# ------------------------------------------------------------------ stage 2: analysis (cached per asset + settings)
def analysis_key(ctx: JobContext, asset: dict, req: ReelsRequest, target: int, k: int) -> str:
    raw = json.dumps([ANALYSIS_VERSION, asset["id"], asset.get("sha256", ""), req.lang, target, k, req.use_llm,
                      ctx.settings.whisper_model, ctx.settings.whisper_model_km], sort_keys=True)
    return hashlib.sha256(raw.encode()).hexdigest()[:24]


def analyze_cached(ctx: JobContext, asset: dict, req: ReelsRequest) -> tuple[dict, bool]:
    from .media.long import analyze

    target = max(10, min(180, round((req.min_seconds + req.max_seconds) / 2)))
    k = min(20, max(req.clip_count * 2, req.clip_count + 2))
    cache = ctx.settings.cache_dir / "analysis" / f"{analysis_key(ctx, asset, req, target, k)}.json"
    if cache.is_file():
        try:
            data = json.loads(cache.read_text(encoding="utf-8"))
            ctx.progress(100, "Re-using the saved analysis (transcript + highlights)")
            return data, True
        except (OSError, ValueError):
            pass
    _, res = analyze(ctx, AnalyzeRequest(video_asset_id=asset["id"], lang=req.lang, target_seconds=target, max_candidates=k,
                                         transcribe=True, use_llm=req.use_llm))
    res.pop("scene_cuts", None)
    cache.parent.mkdir(parents=True, exist_ok=True)
    tmp = cache.with_suffix(".tmp")
    tmp.write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")
    tmp.replace(cache)
    return res, False


# ------------------------------------------------------------------ stage 3: clip selection
def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[\wក-៿]+", text.lower()) if len(w) > 2}


def fit_window(start: float, end: float, duration: float, lo: float, hi: float, segments: list[dict]) -> tuple[float, float]:
    """Clamp a highlight to [lo, hi] seconds inside the video, preferring to end on a transcript sentence boundary."""
    lo, hi = min(lo, duration), min(hi, duration)
    end = min(end, start + hi)
    if end - start < lo:
        end = min(duration, start + lo)
        if end - start < lo:
            start = max(0.0, end - lo)
    ends = [float(s["end"]) for s in segments if start + lo <= float(s["end"]) <= start + hi]
    if ends:  # nearest sentence end to the current end
        end = min(ends, key=lambda e: abs(e - end))
    return round(start, 2), round(min(end, duration), 2)


MIN_RELATIVE_SCORE = 0.4  # skip weak highlights (e.g. end credits) scoring under 40 % of the best one


def clean_hashtags(raw: str, limit: int = 6) -> str:
    """Keep well-formed hashtags (Latin/Khmer letters, digits, _), at most 30 characters, no duplicates."""
    out: list[str] = []
    for tag in re.split(r"[\s,#]+", raw or ""):
        tag = re.sub(r"[^A-Za-z0-9_ក-៿]", "", tag)
        if 2 <= len(tag) <= 30 and tag.lower() not in {t.lower() for t in out}:
            out.append(tag)
        if len(out) >= limit:
            break
    return " ".join("#" + t for t in out)


def select_clips(analysis: dict, req: ReelsRequest) -> list[dict]:
    duration = float(analysis["duration"])
    segs = analysis.get("transcript") or []
    chosen: list[dict] = []
    ranked = sorted(analysis.get("candidates") or [], key=lambda c: c.get("score", 0), reverse=True)
    best = float(ranked[0].get("score", 0)) if ranked else 0.0
    for c in ranked:
        if chosen and best > 0 and float(c.get("score", 0)) < MIN_RELATIVE_SCORE * best:
            break
        s, e = fit_window(float(c["start"]), float(c["end"]), duration, req.min_seconds, req.max_seconds, segs)
        if e - s < 1.0:
            continue
        dup = False
        for o in chosen:
            overlap = max(0.0, min(e, o["end"]) - max(s, o["start"]))
            if overlap > 0.25 * min(e - s, o["end"] - o["start"]):
                dup = True
                break
            a, b = _words(c.get("transcript", "")), _words(o.get("transcript", ""))
            if a and b and len(a & b) / len(a | b) > 0.6:  # near-duplicate speech (repeated segment)
                dup = True
                break
        if dup:
            continue
        chosen.append({**c, "start": s, "end": e, "transcript": " ".join(
            str(x["text"]) for x in segs if float(x["end"]) > s and float(x["start"]) < e)[:1500] or c.get("transcript", "")})
        if len(chosen) >= req.clip_count:
            break
    if not chosen and duration >= 1.0:
        chosen = [{"start": 0.0, "end": round(min(duration, req.max_seconds), 2), "score": 0, "transcript": ""}]
    return sorted(chosen, key=lambda c: c["start"])


# ------------------------------------------------------------------ the job
def run(ctx: JobContext, req: ReelsRequest) -> tuple[list[str], dict]:
    from . import topics
    from .media.long import render_long

    notes: list[str] = []
    with ctx.stage(0, 20):
        asset, imp = ensure_asset(ctx, req)
    if imp.get("duplicate"):
        notes.append("This video was already in the media library; the saved copy was re-used (no second download).")
    _, src = ctx.asset_path(asset["id"], "video")
    info = media_info(src)
    if info.duration < 3:
        raise ProviderError("The video is shorter than 3 seconds; nothing to cut")
    with ctx.stage(20, 55):
        analysis, cached = analyze_cached(ctx, asset, req)
    notes.extend(analysis.get("notes") or [])
    if cached:
        notes.append("Analysis re-used from cache.")
    lang = analysis.get("language") if analysis.get("language") in ("en", "km") else "en"
    picks = select_clips(analysis, req)
    ctx.progress(56, f"Selected {len(picks)} clip(s)")
    segs = [TranscriptSegment(start=float(s["start"]), end=float(s["end"]), text=str(s["text"])[:2000])
            for s in analysis.get("transcript") or []]
    opts = req.options.model_copy(deep=True)
    if not segs:
        if opts.captions.enabled:
            notes.append("No transcript (Whisper not set up or no speech), so the clips have no captions.")
        opts.captions.enabled = False
    title = req.title or imp.get("title") or Path(asset["original_name"]).stem
    with ctx.stage(57, 93):
        outputs, res = render_long(ctx, LongRenderRequest(
            title=title[:200], video_asset_id=asset["id"],
            clips=[Clip(start=p["start"], end=p["end"], title=str(p.get("title", ""))[:200]) for p in picks],
            crop="track" if req.face_tracking else "center", transcript=segs, lang=lang, options=opts,
            scheduled_for=req.scheduled_for, notes=req.notes))
    notes.extend(res.get("notes") or [])
    clips: list[dict] = []
    for i, (p, v) in enumerate(zip(picks, res["clips"], strict=True)):
        ctx.progress(93 + 6 * i / max(1, len(picks)), f"Writing title and hashtags {i + 1}/{len(picks)}")
        meta = {"title": p.get("title") or f"{title} — part {i + 1}", "description": "", "hashtags": "", "source": "template"}
        if req.auto_title or req.auto_hashtags:
            m = topics.metadata(ctx.settings, title, p.get("transcript") or title, lang, use_llm=req.use_llm)
            if req.auto_title and not p.get("title"):
                meta["title"] = m["title"]
            meta["description"] = m["description"]
            if req.auto_hashtags:
                meta["hashtags"] = clean_hashtags(m["hashtags"])
            meta["source"] = m.get("source", "template")
        clips.append({"file": v["name"], "srt": v["name"].replace(".mp4", ".srt"), "start": v["start"], "end": v["end"],
                      "duration": v.get("duration"), "score": p.get("score"), "llm_score": p.get("llm_score"),
                      "transcript": (p.get("transcript") or "")[:1500], **meta,
                      "verify": {k: v.get(k) for k in ("width", "height", "vcodec", "acodec", "has_audio", "duration")}})
    report = {"source": {"asset_id": asset["id"], "name": asset["original_name"], "duration": round(info.duration, 2),
                         "license": asset.get("license"), **{k: imp.get(k) for k in ("source", "platform", "platform_label",
                                                                                         "display_url", "uploader", "duplicate")}},
              "language": lang, "clips": clips, "notes": notes,
              "disclaimer": "Highlight scores are heuristic estimates of clip quality, not predictions of views or virality."}
    (ctx.out / "reels.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    ctx.progress(99, "Done")
    return [*outputs, "reels.json"], {**res, **report, "asset_id": asset["id"]}
