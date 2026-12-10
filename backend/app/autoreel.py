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
from .providers import ProviderError, llm, script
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
        st = llm.status(s)
        provider = "ollama" if st["available"] else "template"  # "ollama" = AI script via the text AI router
        if provider == "template":
            why = st["reason"] if st["gemini"]["configured"] else f"Ollama not available: {st['ollama']['reason']}; no Gemini API key"
            notes.append(f"No text AI available ({why}); used the offline template script")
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

    # 2a. generative AI video clips (only when requested; every scene is labelled with its real source)
    ai_report: list[dict] = []
    if req.ai_video != "off" and not req.image_to_video:
        with ctx.timed("ai video"):
            sb = _ai_scenes(ctx, req, sb, ai_report, notes, image_mode=False)

    # 2b. visuals for the remaining scenes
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
    if req.image_to_video and req.ai_video != "off":
        with ctx.timed("ai image-to-video"):
            sb = _ai_scenes(ctx, req, sb, ai_report, notes, image_mode=True)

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
        json.dumps({"visuals": report, "ai_video": ai_report, "notes": notes}, ensure_ascii=False, indent=2),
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
        "ai_video": ai_report,
        "notes": notes,
        "script_source": sb.source,
        "template": req.template or None,
    }
    result["storyboard"] = sb.model_dump()
    result["options"] = opts.model_dump()
    return [*outputs, "auto-report.json"], result


def _ai_scenes(ctx: JobContext, req: AutoReelRequest, sb, report: list[dict], notes: list[str], *, image_mode: bool):  # type: ignore[no-untyped-def]
    """Replace scene visuals with generated AI video clips, up to ``ai_video_scenes`` (quota guard).

    ``prefer``: a scene that cannot get a clip keeps/gets other visuals and the note says so.
    ``only``: the job fails with the provider's reason instead of silently using something else."""
    from . import videogen
    from .videogen.base import VideoRequest

    scenes = list(sb.scenes)
    done = 0
    for i, sc in enumerate(scenes):
        if done >= req.ai_video_scenes:
            if req.ai_video == "only":
                raise ProviderError(f"AI video 'only' mode: the reel has {len(scenes)} scenes but at most "
                                    f"{req.ai_video_scenes} AI clips are allowed per reel; shorten it or raise the limit")
            break
        image_path, sha = None, ""
        if image_mode:
            a = ctx.assets.get(sc.asset_id) if sc.asset_id else None
            if not a or a["kind"] != "image":
                continue
            a, image_path = ctx.asset_path(sc.asset_id, expect="image")
            sha = a.get("sha256") or ""
        prompt = (sc.visual_prompt or sc.keywords or req.topic).strip()[:1500]
        vreq = VideoRequest(mode="image" if image_mode else "text", prompt=prompt, duration=int(min(10, max(4, round(sc.duration)))),
                            aspect=req.options.aspect, style=req.ai_video_style, image_path=image_path, image_sha=sha)
        ctx.progress(12, f"AI video for scene {i + 1}/{len(scenes)}")
        try:
            asset, info = videogen.generate(ctx.settings, vreq, ctx.work, provider_name=req.ai_video_provider,
                                            job_id=f"{ctx.job['id']}:scene{i}", progress=lambda f, m, i=i: ctx.progress(12, f"Scene {i + 1}: {m}"),
                                            check=ctx.check)
        except ProviderError as e:
            if req.ai_video == "only":
                if isinstance(e, videogen.QuotaPaused):
                    raise  # the worker pauses the job until the free quota resets
                raise ProviderError(f"AI video 'only' mode: scene {i + 1} could not be generated: {e}") from e
            notes.append(f"Scene {i + 1}: AI video unavailable ({str(e)[:160]}); "
                         + ("kept the animated still image" if image_mode else "used other visuals instead"))
            report.append({"scene": i + 1, "ok": False, "error": str(e)[:300]})
            if isinstance(e, videogen.PolicyError):
                break  # nothing can run (free-only, limits, no key): do not retry for every scene
            continue
        scenes[i] = sc.model_copy(update={"asset_id": asset["id"], "motion": "none", "trim_start": 0.0,
                                          "visual_source": f"aivideo:{info['provider']}"})
        report.append({"scene": i + 1, "ok": True, "provider": info["provider"], "model": info["model"],
                       "cached": info.get("cached", False), "asset_id": asset["id"]})
        done += 1
    return sb.model_copy(update={"scenes": scenes})
