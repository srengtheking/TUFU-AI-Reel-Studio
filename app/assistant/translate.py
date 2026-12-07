"""AI Video Translator (job kind ``translate``): translated subtitles + optional dubbed voice for a finished reel.

Shorts first, translation second: the input is a reel that already exists. For reels cut from a long video the
clip is re-rendered from the source asset with the translated captions (so the original-language captions are not
burned underneath); other videos keep their picture and get a translated subtitle file + dub track.
Dubbing uses Edge TTS (online, unofficial) per sentence, placed at the original sentence times and sped up
(max 1.5x) only when needed. The original output is never modified; results are labelled as AI translation.
"""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

from .. import languages, lexicon
from ..context import JobContext
from ..providers import ProviderError
from . import common
from .metadata import common_llm

MAX_TEMPO = 1.5
SENT_END = re.compile(r"[.!?។៕。！？]\s*$")


def merge_cues(cues: list[dict], max_chars: int = 220, gap: float = 0.6) -> list[dict]:
    """Subtitle cues -> sentence-like segments (better translation and natural TTS)."""
    segs: list[dict] = []
    for c in cues:
        text = " ".join(str(c["text"]).split())
        if not text:
            continue
        if segs and not SENT_END.search(segs[-1]["text"]) and c["start"] - segs[-1]["end"] <= gap \
                and len(segs[-1]["text"]) + len(text) <= max_chars:
            segs[-1]["end"] = c["end"]
            segs[-1]["text"] += " " + text
        else:
            segs.append({"start": float(c["start"]), "end": float(c["end"]), "text": text})
    return segs


def translate_segments(settings, segs: list[dict], target: str, source: str, check=None) -> tuple[list[str], str]:  # type: ignore[no-untyped-def]
    from .metadata import _language

    out: list[str] = []
    model = ""
    schema = {"type": "object", "properties": {"items": {"type": "array", "items": {"type": "object", "properties": {
        "i": {"type": "integer"}, "text": {"type": "string"}}, "required": ["i", "text"]}}}, "required": ["items"]}
    for b in range(0, len(segs), 20):
        if check:
            check()
        batch = segs[b:b + 20]
        lines = "\n".join(f"{i}: {s['text']}" for i, s in enumerate(batch))
        d = common_llm(settings, (
            f"Translate each numbered subtitle line from {common.lang_name(source)} into {_language(target)}. Keep the "
            "same numbering, one output item per input line, keep names, numbers and meaning; short spoken style that "
            "fits the same time. Do not merge or skip lines.\n" + common.untrusted("SUBTITLE LINES", lines, 8000)),
            schema, 0.2, target)
        model = d.get("_llm", model)
        got = {int(x.get("i", -1)): " ".join(str(x.get("text", "")).split()) for x in d.get("items", []) if isinstance(x, dict)}
        for i, s in enumerate(batch):
            t = got.get(i, "").strip()
            out.append(t or s["text"])  # never drop a line; untranslated lines are reported below
    return out, model


def _source(job: dict, file: str) -> tuple[str | None, dict | None, str]:
    """(source asset id, clip window, crop) when the reel can be re-rendered from its source video."""
    r, p = job.get("result") or {}, job.get("params") or {}
    asset = (r.get("source") or {}).get("asset_id") or p.get("video_asset_id") or (r.get("asset") or {}).get("id")
    clip = next((c for c in (r.get("clips") or []) if c.get("file") == file or c.get("name") == file), None)
    crop = "track" if p.get("face_tracking") else str(p.get("crop") or "center")
    if crop not in ("center", "fit", "track"):
        crop = "center"
    if job["kind"] in ("reels", "long") and asset and clip and "start" in clip and "end" in clip:
        return asset, {"start": float(clip["start"]), "end": float(clip["end"])}, crop
    return None, None, crop


def run(ctx: JobContext) -> tuple[list[str], dict]:
    from ..media import captions as cap
    from ..media.ffmpeg import media_info
    from ..providers import tts
    from ..schemas import Clip, LongRenderRequest, RenderOptions, TranscriptSegment

    p = ctx.params
    target = p["target_lang"]
    try:
        target = languages.check(target, "translation and dubbing", allowed=set(common.LANGS))
    except languages.LanguageError as e:
        raise ProviderError(str(e)) from e
    vctx = common.video_context(ctx.settings, p["job_id"], p["file"])
    src_job, src_path = vctx["job"], vctx["path"]
    source_lang = vctx["lang"]
    if not vctx["cues"]:
        raise ProviderError("This video has no subtitles/transcript to translate. Create reels with captions (Whisper) first.")
    mode = p.get("audio", "dub")  # dub | replace | subtitles
    notes: list[str] = []
    ctx.progress(3, "Preparing sentences")
    segs = merge_cues(vctx["cues"])
    ctx.progress(6, f"Translating {len(segs)} sentences to {common.lang_name(target)}")
    with ctx.stage(6, 35):
        texts, model = translate_segments(ctx.settings, segs, target, source_lang, ctx.check)
    same = sum(1 for s, t in zip(segs, texts, strict=True) if s["text"] == t)
    if same and target != source_lang:
        notes.append(f"{same} of {len(segs)} line(s) came back untranslated; edit the SRT before publishing.")
    det = common.script_lang(" ".join(texts))
    if common.lang_matches(target, det) is False:
        notes.append(f"The translation does not look like {common.lang_name(target)} (detected {det}); check it.")
    tsegs = [dict(s, text=t) for s, t in zip(segs, texts, strict=True)]
    tag = f"{Path(p['file']).stem}-{target}"
    asset_id, clip, crop = _source(src_job, p["file"])
    info = media_info(src_path)
    opts = RenderOptions.model_validate((src_job.get("params") or {}).get("options") or {})
    picture = ctx.work / "picture.mp4"
    if asset_id and clip:
        ctx.progress(36, "Re-rendering the clip with translated captions")
        off = clip["start"]
        transcript = [TranscriptSegment(start=s["start"] + off, end=s["end"] + off, text=s["text"][:2000]) for s in tsegs]
        sub = ctx.work / "render"
        sub.mkdir(exist_ok=True)
        real_out = ctx.out
        ctx.out = sub  # render_long writes reel-1.*; keep them out of this job's outputs
        try:
            with ctx.stage(36, 70):
                from ..media.long import render_long

                render_long(ctx, LongRenderRequest(title=vctx["title"][:200], video_asset_id=asset_id,
                                                   clips=[Clip(start=clip["start"], end=clip["end"])], crop=crop,  # type: ignore[arg-type]
                                                   transcript=transcript, lang="en", options=opts))
        finally:
            ctx.out = real_out
        shutil.move(str(sub / "reel-1.mp4"), picture)
        burned = opts.captions.enabled
    else:
        shutil.copyfile(src_path, picture)
        burned = False
        notes.append("This video was not cut from a long video in this app, so its picture (and any captions burned into it) "
                     "is kept; the translation is a subtitle file and dub track.")
    dur = media_info(picture).duration
    # subtitles (sidecar always; burned above when re-rendered)
    fs = round(min(opts.size) * 0.062)
    cues: list[cap.Cue] = []
    for s in tsegs:
        cues += cap.chunk_cues(s["text"], max(0.0, s["start"]), min(dur, s["end"]), cap.default_width(s["text"], opts.size[0], fs))
    (ctx.out / f"{tag}.srt").write_text(cap.to_srt(cues), encoding="utf-8")
    outputs = [f"{tag}.mp4", f"{tag}.srt"]
    voice = ""
    if mode in ("dub", "replace"):
        gender = 1 if p.get("voice_gender") == "male" else 0
        voice = p.get("voice") if p.get("voice") in {v["id"] for v in tts.VOICES.get(target, [])} else common.LANGS[target][2 + gender]
        rate = int(p.get("rate", 0) or 0)
        parts: list[tuple[float, Path, float]] = []
        for i, s in enumerate(tsegs):
            ctx.check()
            ctx.progress(70 + 20 * i / max(1, len(tsegs)), f"Dubbing sentence {i + 1}/{len(tsegs)}")
            path = ctx.work / f"dub-{i}.mp3"
            r = tts.synthesize(ctx.settings, lexicon.spoken_for(ctx.settings, s["text"], target)[0], target, voice, rate, path)
            nxt = tsegs[i + 1]["start"] if i + 1 < len(tsegs) else dur
            slot = max(0.4, nxt - s["start"] - 0.05)
            tempo = min(MAX_TEMPO, max(1.0, r.duration / slot))
            if r.duration / tempo > slot + 0.3:
                notes.append(f"Sentence {i + 1} is longer than its time slot even at {MAX_TEMPO}x; it overlaps the next one.")
            parts.append((s["start"], path, tempo))
        orig_vol = 0.0 if mode == "replace" or not info.has_audio else max(0.0, min(1.0, float(p.get("original_volume", 0.15))))
        inputs: list[object] = ["-i", str(picture)]
        fc = []
        for k, (start, path, tempo) in enumerate(parts, start=1):
            inputs += ["-i", str(path)]
            atempo = f"atempo={tempo:.3f}," if tempo > 1.001 else ""
            fc.append(f"[{k}:a]{atempo}aresample=48000,adelay={int(start * 1000)}:all=1[d{k}]")
        mix = "".join(f"[d{k}]" for k in range(1, len(parts) + 1))
        n = len(parts)
        if orig_vol > 0 and media_info(picture).has_audio:
            fc.append(f"[0:a]volume={orig_vol:.2f},aresample=48000[o]")
            mix += "[o]"
            n += 1
        fc.append(f"{mix}amix=inputs={n}:duration=longest:normalize=0,apad,atrim=0:{dur:.3f},loudnorm=I=-14:TP=-1.5:LRA=11[a]")
        ctx.progress(91, "Mixing the dubbed voice")
        ctx.ffmpeg([*inputs, "-filter_complex", ";".join(fc), "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac",
                    "-b:a", "160k", "-ar", "48000", "-t", f"{dur:.3f}", "-movflags", "+faststart", str(ctx.out / f"{tag}.mp4")])
    else:
        shutil.move(str(picture), ctx.out / f"{tag}.mp4")
    from ..media.render import verify_output

    v = verify_output(ctx.out / f"{tag}.mp4", (info.width, info.height) if not clip else opts.size, dur,
                      expect_audio=mode != "subtitles" or info.has_audio, tolerance=0.4)
    title = vctx["title"]
    try:
        from .metadata import translate_text

        title = translate_text(ctx.settings, vctx["title"], target)["text"][:150] or title
    except ProviderError:
        pass
    pairs = [{"start": round(s["start"], 2), "end": round(s["end"], 2), "source": s["text"], "translation": t}
             for s, t in zip(segs, texts, strict=True)]
    (ctx.out / f"{tag}.json").write_text(json.dumps({"pairs": pairs, "model": model, "voice": voice}, ensure_ascii=False, indent=1),
                                         encoding="utf-8")
    outputs.append(f"{tag}.json")
    return outputs, {
        "translation_of": {"job_id": src_job["id"], "file": p["file"]}, "source_lang": source_lang, "target_lang": target,
        "language": target, "audio": mode, "voice": voice, "model": model, "captions_burned": burned, "notes": notes,
        "label": "AI-translated " + ("voice and subtitles" if mode != "subtitles" else "subtitles") + " (machine translation, review before publishing)",
        "clips": [{"file": f"{tag}.mp4", "srt": f"{tag}.srt", "title": title, "transcript": " ".join(texts)[:1500],
                   "verify": v}],
        "source": vctx["source"], "segments": len(segs),
    }
