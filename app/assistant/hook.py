"""Hook optimisation for the first 3-5 seconds: verified measurements, AI alternatives, and a new revision.

``analyze`` measures the opening (silence before speech, black frames, words in the first 3 s) and asks the text AI
for alternative opening lines and on-screen text. ``render_revision`` (job kind ``revision``) writes a NEW video:
it can trim the silent/slow start and burn a short text overlay. The original output is never modified.
"""

from __future__ import annotations

import shutil

from ..config import Settings
from ..context import JobContext
from . import common
from .metadata import common_llm

MAX_TRIM = 10.0


def analyze(settings: Settings, job_id: str, file: str, use_ai: bool = True) -> dict:
    from .review import measure

    ctx = common.video_context(settings, job_id, file)
    d = ctx["duration"]
    m = measure(ctx["path"], d, timeout=120)
    cues = ctx["cues"]
    first_cue = cues[0]["start"] if cues else None
    lead_sil = next((e for s, e in m.get("silence", []) if s <= 0.05), 0.0)
    black0 = next((e for s, e in m.get("black", []) if s <= 0.05), 0.0)
    opening = " ".join(c["text"] for c in cues if c["start"] < 3.5)
    words3 = len(opening.split()) if ctx["lang"] not in ("km", "th", "zh", "ja") else len(opening.replace(" ", "")) // 4
    speech_start = first_cue if first_cue is not None else (lead_sil if ctx["has_audio"] else None)
    # Trim only dead air: up to just before the first subtitle / end of leading silence/black, never into speech.
    trim = 0.0
    candidates = [x for x in (lead_sil, black0) if x and x >= 0.5]
    if candidates:
        trim = max(candidates)
        if first_cue is not None:
            trim = min(trim, max(0.0, first_cue - 0.15))
    trim = round(min(trim, MAX_TRIM, max(0.0, d - 3.5)), 2)
    facts = {
        "speech_starts_at": None if speech_start is None else round(speech_start, 2),
        "leading_silence_s": round(lead_sil, 2), "black_at_start_s": round(black0, 2),
        "opening_text": opening[:300], "words_first_3s": words3, "duration": d,
        "suggested_trim_start": trim,
    }
    issues = []
    if lead_sil >= 0.8:
        issues.append(f"{lead_sil:.1f}s of silence before anything is said")
    if black0 >= 0.3:
        issues.append(f"{black0:.1f}s of black screen at the start")
    if first_cue is not None and first_cue > 1.5:
        issues.append(f"First subtitle appears at {first_cue:.1f}s")
    if not cues:
        issues.append("No subtitles: add on-screen text so muted viewers know what the video is about")
    out = {"job_id": job_id, "file": file, "lang": ctx["lang"], "verified": facts, "issues": issues, "ai": None, "notes": []}
    if use_ai:
        schema = {"type": "object", "properties": {
            "assessment": {"type": "string"},
            "hooks": {"type": "array", "items": {"type": "object", "properties": {
                "opening_line": {"type": "string"}, "overlay_text": {"type": "string"}, "why": {"type": "string"}},
                "required": ["opening_line", "overlay_text", "why"]}},
            "best_scene_hint": {"type": "string"}},
            "required": ["assessment", "hooks"]}
        try:
            lang_label = "natural Cambodian Khmer" if ctx["lang"] == "km" else common.lang_name(ctx["lang"])
            d2 = common_llm(settings, (
                "Judge the first 3-5 seconds of this short video (the hook) and suggest 3 better alternatives. "
                f"opening_line: a spoken first sentence in {lang_label}; overlay_text: at most 8 words of on-screen "
                f"text in {lang_label}; why: one short reason in English. assessment: 1-2 sentences in English. "
                "best_scene_hint: which moment of the transcript would make a stronger opening, if any. Stay true "
                "to the content; no clickbait.\n"
                + common.untrusted("FIRST 3.5 SECONDS", opening or "(no speech)", 400) + "\n"
                + common.untrusted("TRANSCRIPT", ctx["script"], 2500)), schema, 0.7, ctx["lang"])
            out["ai"] = {"assessment": str(d2.get("assessment", ""))[:400], "best_scene_hint": str(d2.get("best_scene_hint", ""))[:300],
                         "hooks": [{"opening_line": str(h.get("opening_line", ""))[:200], "overlay_text": str(h.get("overlay_text", ""))[:80],
                                    "why": str(h.get("why", ""))[:200]} for h in d2.get("hooks", [])][:5],
                         "model": d2.get("_llm", "")}
        except common.AssistantError as e:
            out["notes"].append(str(e))
    out["note"] = ("A revision creates a new video (trim + text overlay). New spoken lines need a re-render or "
                   "re-recording; the app does not fake a voice saying them.")
    return out


# ------------------------------------------------------------------ revision job
def render_revision(ctx: JobContext) -> tuple[list[str], dict]:
    from ..media import captions as cap
    from ..media.render import ass_filter, verify_output
    from ..publish.service import video_info

    p = ctx.params
    src_job, src_path = common.video_path(ctx.settings, p["job_id"], p["file"])
    info = video_info(src_path)
    d, w, h = info["duration"], info["width"], info["height"]
    trim = max(0.0, min(float(p.get("trim_start", 0) or 0), MAX_TRIM, d - 3.0))
    text = " ".join(str(p.get("overlay_text", "") or "").split())[:80]
    secs = max(1.0, min(6.0, float(p.get("overlay_seconds", 3) or 3)))
    preview = bool(p.get("preview"))
    end = min(d, trim + 6.0) if preview else d
    ctx.progress(5, "Preparing revision")
    vf = []
    if text:
        fs = round(min(w, h) * 0.07)
        lines = cap.wrap(text, max(8, cap.default_width(text, w, round(fs * 1.25))))
        ov = [cap.Cue(0.0, secs, "\n".join(lines))]
        (ctx.work / "captions.ass").write_text(cap.to_ass([], (w, h), font=ctx.settings.caption_font, font_size=fs, overlays=ov),
                                               encoding="utf-8")
        vf.append(ass_filter(ctx.settings))
    out_size = (720, round(h * 720 / w / 2) * 2) if preview else (w, h)
    if preview:
        vf.append(f"scale={out_size[0]}:{out_size[1]}")
    name = "preview.mp4" if preview else "revision.mp4"
    args: list[object] = ["-y", "-ss", f"{trim:.3f}", "-to", f"{end:.3f}", "-i", str(src_path)]
    if vf:
        args += ["-vf", ",".join(vf)]
    args += ["-c:v", "libx264", "-preset", "veryfast" if preview else "medium", "-crf", "23" if preview else "20",
             "-pix_fmt", "yuv420p", "-r", "30", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", str(ctx.out / name)]
    ctx.ffmpeg(args, expected=end - trim, lo=10, hi=92, message="Rendering revision")
    outputs = [name]
    srt = src_path.with_suffix(".srt")
    if srt.is_file() and not preview:
        cues = []
        for c in cap.parse_subtitles(srt.read_text(encoding="utf-8")):
            s, e = c.start - trim, c.end - trim
            if e > 0.05:
                cues.append(cap.Cue(max(0.0, s), e, c.text))
        (ctx.out / "revision.srt").write_text(cap.to_srt(cues), encoding="utf-8")
        outputs.append("revision.srt")
    for extra in ("metadata.json",):
        if (src_path.parent / extra).is_file() and not preview:
            shutil.copyfile(src_path.parent / extra, ctx.out / f"source-{extra}")
    ctx.progress(98, "Verifying")
    verify_output(ctx.out / name, out_size, end - trim, expect_audio=info.get("acodec") is not None, tolerance=0.4)
    return outputs, {"revision_of": {"job_id": src_job["id"], "file": p["file"]}, "trim_start": trim, "overlay_text": text,
                     "overlay_seconds": secs if text else 0, "preview": preview, "language": common.job_language(src_job),
                     "clips": [{"file": "revision.mp4", "title": src_job["title"]}] if not preview else []}

