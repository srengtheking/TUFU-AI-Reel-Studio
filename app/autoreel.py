"""One-click reel: topic -> script -> storyboard -> visuals -> voice -> captions -> music -> MP4.

Every stage has a fallback so the pipeline completes without API keys or models:
script (Ollama -> offline template), visuals (AI -> stock -> library -> template), voice (Edge TTS, or
silent with captions when the user chose "none"), music (built-in generated track).
"""

from __future__ import annotations

import json

from . import music, presets
from .context import JobContext
from .media.render import render_story
from .providers import ProviderError, ollama, script
from .schemas import AutoReelRequest, StoryboardRequest, StoryRenderRequest
from .visuals import auto_visuals


def run(ctx: JobContext, req: AutoReelRequest) -> tuple[list[str], dict]:
    s = ctx.settings
    notes: list[str] = []

    # 1. script + storyboard
    ctx.progress(1, "Writing script")
    provider = req.script_provider
    if req.script.strip():
        provider = "manual"
    elif provider == "auto":
        st = ollama.status(s)
        provider = (
            "ollama"
            if st.get("reachable") and st.get("model_available")
            else "template"
        )
        if provider == "template":
            notes.append(
                f"Ollama not available ({st.get('reason') or 'model not installed'}); used the offline template script"
            )
    sreq = StoryboardRequest(
        topic=req.script if provider == "manual" else req.topic,
        lang=req.lang,
        seconds=req.seconds,
        provider=provider,  # type: ignore[arg-type]
        khmer_strategy=req.khmer_strategy,
    )
    with ctx.timed("script"):
        try:
            sb = script.generate(s, sreq)
        except ProviderError as e:
            if provider != "ollama":
                raise
            notes.append(f"AI script failed ({e}); used the offline template script")
            sb = script.generate(s, sreq.model_copy(update={"provider": "template"}))
    if not sb.title:
        sb = sb.model_copy(update={"title": req.title or req.topic[:80]})
    notes += sb.warnings
    ctx.progress(12, f"Script ready ({len(sb.scenes)} scenes, source: {sb.source})")

    # 2. visuals
    with ctx.stage(12, 40), ctx.timed("visuals"):
        sb, report = auto_visuals(
            s,
            sb,
            req.visuals,
            req.options.aspect,
            progress=lambda f, m: ctx.progress(f * 100, m),
            check=ctx.check,
        )
    for r in report:
        notes += [f"Scene {r['scene']}: {n}" for n in r.get("notes", [])[:2]]

    # 3. template preset + music
    opts = req.options
    mood = None
    if req.template:
        sb, opts, mood = presets.apply(req.template, sb, opts)
    if req.music == "auto":
        tid = mood or music.track_for_mood(req.topic)
        ctx.progress(41, f"Preparing music ({music.TRACKS[tid]['name']})")
        track = music.ensure_track(s, tid)
        opts = opts.model_copy(
            update={"music": opts.music.model_copy(update={"asset_id": track["id"]})}
        )
    elif req.music != "none":
        opts = opts.model_copy(
            update={"music": opts.music.model_copy(update={"asset_id": req.music})}
        )
    (ctx.out / "auto-report.json").write_text(
        json.dumps({"visuals": report, "notes": notes}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    # One-click: scenes follow the narration (no silent stretches) unless the caller chose otherwise
    if opts.pacing == "auto":
        opts = opts.model_copy(update={"pacing": "fit_voice"})

    # 4. voice, captions, music mix, encode (existing renderer)
    rreq = StoryRenderRequest(
        mode="text",
        title=req.title or sb.title,
        storyboard=sb,
        options=opts,
        scheduled_for=req.scheduled_for,
        notes=req.notes,
    )
    with ctx.stage(42, 100), ctx.timed("render (voice, clips, captions, encode)"):
        outputs, result = render_story(ctx, rreq)
    # keep the rendered scene lengths in the storyboard, so "open in editor" re-renders the same pacing
    lengths = {t["id"]: t["duration"] for t in result.get("timeline", [])}
    sb = sb.model_copy(
        update={"scenes": [sc.model_copy(update={"duration": round(lengths.get(sc.id, sc.duration), 2)}) for sc in sb.scenes]}
    )
    total = float(result.get("verify", {}).get("duration") or 0)
    if opts.pacing == "fit_voice" and total and total < 0.75 * req.seconds:
        notes.append(
            f"Paced to the narration: {total:.1f} s instead of the {req.seconds} s target "
            "(the script is shorter than planned; write a longer script or use fixed pacing to keep the length)"
        )
    result["auto"] = {
        "visuals": report,
        "notes": notes,
        "script_source": sb.source,
        "template": req.template or None,
    }
    result["storyboard"] = sb.model_dump()
    result["options"] = opts.model_dump()
    return [*outputs, "auto-report.json"], result
