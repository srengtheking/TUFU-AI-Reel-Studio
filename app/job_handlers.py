"""Dispatch persisted job kinds to their feature implementations."""

from __future__ import annotations

import shutil

from .context import JobContext
from .providers import ProviderError
from .schemas import AnalyzeRequest, LongRenderRequest, StoryRenderRequest


def handle(ctx: JobContext) -> tuple[list[str], dict]:
    kind = ctx.job["kind"]
    if kind == "voice_auto_clone":
        from .voiceclean import autoclone

        return autoclone.run(ctx)
    if kind in ("voice_clean", "voice_clone_compare"):
        from .voiceclean import pipeline as voiceclean

        return voiceclean.run(ctx) if kind == "voice_clean" else voiceclean.run_compare(ctx)
    if kind == "story":
        from .media.render import render_story

        params = dict(ctx.params)
        if "storyboard" not in params and "storyboard_request" in params:
            # Legacy API path: generate the storyboard inside the worker (may call Ollama)
            from .providers import script
            from .schemas import StoryboardRequest

            ctx.progress(1, "Writing script")
            sb = script.generate(
                ctx.settings,
                StoryboardRequest.model_validate(params.pop("storyboard_request")),
            )
            params["storyboard"] = sb.model_dump()
        return render_story(ctx, StoryRenderRequest.model_validate(params))
    if kind == "long":
        from .media.long import render_long

        return render_long(ctx, LongRenderRequest.model_validate(ctx.params))
    if kind == "analyze":
        from .media.long import analyze

        return analyze(ctx, AnalyzeRequest.model_validate(ctx.params))
    if kind == "auto":
        from .autoreel import run
        from .schemas import AutoReelRequest

        return run(ctx, AutoReelRequest.model_validate(ctx.params))
    if kind == "reels":
        from .reels import run as run_reels
        from .schemas import ReelsRequest

        return run_reels(ctx, ReelsRequest.model_validate(ctx.params))
    if kind == "import":
        from .reels import ensure_asset
        from .schemas import ReelsRequest

        asset, info = ensure_asset(ctx, ReelsRequest.model_validate(ctx.params))
        return [], {"asset": asset, "import": info}
    if kind == "character_refs":
        from .moviestudio.characters import run_references

        return run_references(ctx)
    if kind == "screenplay":
        from .moviestudio.screenplay import run as run_screenplay

        return run_screenplay(ctx)
    if kind == "storyboard":
        from .moviestudio.storyboard import run_frames

        return run_frames(ctx)
    if kind == "scene_render":
        from .moviestudio.scenerender import run as run_scenes

        return run_scenes(ctx)
    if kind == "movie_qc":
        from .moviestudio.movieqc import run as run_movie_qc

        return run_movie_qc(ctx)
    if kind == "movie_promo":
        from .moviestudio.promo import run as run_movie_promo

        return run_movie_promo(ctx)
    if kind == "sound_design":
        from .sound import director as sound_director

        return sound_director.run(ctx)
    if kind == "movie_assemble":
        from .moviestudio.assembly import run as run_assembly

        return run_assembly(ctx)
    if kind == "real_video":
        from .realvideo.production import run as run_real

        return run_real(ctx)
    if kind == "movie":
        from .movie import run as run_movie
        from .schemas import MovieRequest

        return run_movie(ctx, MovieRequest.model_validate(ctx.params))
    if kind == "visuals":
        from .schemas import AutoVisualsRequest
        from .visuals import auto_visuals

        req = AutoVisualsRequest.model_validate(ctx.params)
        sb, report = auto_visuals(ctx.settings, req.storyboard, req.options, req.aspect,
                                  progress=lambda f, m: ctx.progress(2 + f * 96, m), check=ctx.check)
        return [], {"storyboard": sb.model_dump(), "visuals": report}
    if kind == "aiimage":
        from .assets import ingest_file
        from .providers import aiimage
        from .schemas import AIImageRequest

        req = AIImageRequest.model_validate(ctx.params)
        st = aiimage.status(ctx.settings)
        ctx.progress(2, f"Generating AI image ({'ComfyUI' if st.get('backend') == 'comfyui' else 'local model'})")
        path, info = aiimage.generate(ctx.settings, req.prompt, ctx.work, aspect=req.aspect, seed=req.seed,
                                      steps=req.steps, cfg=req.cfg, progress=ctx.span(5, 95, "Generating AI image"),
                                      check=ctx.check, st=st)
        existing = ctx.assets.find_by_origin(info["origin"])
        asset = existing or ingest_file(
            path, ctx.settings, original_name=f"ai-{info['cache_key'][:12]}.png", source=info["source"],
            license=info["license"], origin=info["origin"], tags=req.prompt[:300], expect={"image"})
        return [], {"asset": asset, "generation": info}
    if kind == "aivideo":
        return _aivideo(ctx)
    if kind == "translate":
        from .assistant.translate import run as run_translate

        return run_translate(ctx)
    if kind == "revision":
        from .assistant.hook import render_revision

        return render_revision(ctx)
    raise ValueError(f"Unknown job kind: {kind}")


def _aivideo(ctx: JobContext) -> tuple[list[str], dict]:
    """Generative AI video. A fallback (animated still / stock) runs only when the request chose one, and is labelled."""
    from . import videogen
    from .schemas import AIVideoRequest
    from .videogen.base import VideoRequest

    req = AIVideoRequest.model_validate(ctx.params)
    image_path, image_sha = None, ""
    if req.image_asset_id:
        a, image_path = ctx.asset_path(req.image_asset_id, expect="image")
        image_sha = a.get("sha256") or ""
    vreq = VideoRequest(mode=req.mode, prompt=req.prompt, model=req.model, negative_prompt=req.negative_prompt,
                        duration=req.duration, aspect=req.aspect, resolution=req.resolution, style=req.style,
                        camera=req.camera, motion=req.motion, seed=req.seed, image_path=image_path, image_sha=image_sha)
    try:
        asset, info = videogen.generate(ctx.settings, vreq, ctx.work, provider_name=req.provider, model=req.model,
                                        approve_cost=req.approve_cost, job_id=ctx.job["id"],
                                        progress=lambda f, m: ctx.progress(2 + f * 96, m), check=ctx.check)
    except ProviderError as e:
        if req.fallback == "none":
            raise
        return _aivideo_fallback(ctx, req, str(e))
    shutil.copyfile(ctx.settings.assets_dir / asset["id"] / asset["filename"], ctx.out / "video.mp4")
    return ["video.mp4"], {"asset": asset, "generation": info, "kind": "ai_video", "fallback_used": False,
                           "label": f"AI-generated video ({info.get('provider_label') or info.get('provider')}, "
                                    f"{info.get('model')}; generative motion)"}


def _aivideo_fallback(ctx: JobContext, req, reason: str) -> tuple[list[str], dict]:  # type: ignore[no-untyped-def]
    """The explicitly selected non-generative fallback. Never labelled as AI video."""
    from .media.render import render_story
    from .schemas import AutoVisualsOptions, CaptionOptions, RenderOptions, Scene, Storyboard, StoryRenderRequest, VoiceOptions
    from .visuals import auto_visuals

    motion = {"zoom_out": "zoom_out", "pan_left": "pan_left", "pan_right": "pan_right"}.get(req.camera, "zoom_in")
    scene = Scene(id="s1", narration="", visual_prompt=req.prompt[:1000], duration=float(req.duration),
                  motion=motion, transition="cut", keywords=req.prompt[:200])  # type: ignore[arg-type]
    if req.fallback == "animated_image" and req.image_asset_id:
        scene.asset_id = req.image_asset_id
        scene.visual_source = "upload"
        label = "Animated still image (pan/zoom), NOT generative AI video"
    else:
        source = "stock" if req.fallback == "stock" else "ai"
        ctx.progress(5, "AI video unavailable: finding a fallback visual")
        sb, _ = auto_visuals(ctx.settings, Storyboard(title=req.prompt[:200], scenes=[scene]),
                             AutoVisualsOptions(source=source, media="video" if source == "stock" else "image",
                                                replace_existing=True),
                             req.aspect, progress=lambda f, m: ctx.progress(5 + f * 40, m), check=ctx.check)
        scene = sb.scenes[0]
        if not scene.asset_id:
            raise ProviderError(f"AI video failed ({reason}) and the {req.fallback} fallback found no visual either")
        a = ctx.assets.get(scene.asset_id)
        if a and a["kind"] == "video":
            label = f"Stock footage ({scene.visual_source}), NOT AI-generated video"
        elif (scene.visual_source or "").startswith("ai"):
            label = "Local AI image animated with pan/zoom, NOT generative AI video"
        else:
            label = f"Still image ({scene.visual_source or 'library'}) animated with pan/zoom, NOT generative AI video"
    ctx.progress(50, "Rendering the fallback clip")
    files, result = render_story(ctx, StoryRenderRequest(
        mode="image", title=req.prompt[:200], storyboard=Storyboard(title=req.prompt[:200], scenes=[scene]),
        options=RenderOptions(aspect=req.aspect, voice=VoiceOptions(provider="none"), captions=CaptionOptions(enabled=False))))
    result.update({"kind": "fallback", "fallback_used": req.fallback, "fallback_reason": reason, "label": label})
    return files, result
