"""HTTP routes for generative AI video and UI-saved credentials (never returns secret values)."""

from __future__ import annotations

import json
import re

from fastapi import APIRouter, HTTPException, Query, Response

from . import vault, videogen
from .config import get_settings
from .providers import ProviderError, gemini, llm
from .repository import AssetRepo, JobRepo
from .schemas import AIVideoRequest, KeySetting
from .videogen.base import CAMERA, STYLES, VideoRequest

router = APIRouter()


def _vreq(req: AIVideoRequest) -> VideoRequest:
    return VideoRequest(mode=req.mode, prompt=req.prompt, model=req.model, negative_prompt=req.negative_prompt,
                        duration=req.duration, aspect=req.aspect, resolution=req.resolution, style=req.style,
                        camera=req.camera, motion=req.motion, seed=req.seed,
                        quality=req.quality, steps=req.steps, cache=req.cache, scale=req.scale)


def _provider_or_404(name: str):  # type: ignore[no-untyped-def]
    if name not in videogen.PROVIDERS:
        raise HTTPException(404, f"Unknown video provider: {name}")
    return videogen.provider(get_settings(), name)


@router.get("/api/video/providers")
def video_providers() -> dict:
    s = get_settings()
    return {
        "enabled": s.video_generation_enabled,
        "free_only": s.free_only,
        "daily_budget_usd": s.daily_ai_budget_usd,
        "spent_today_usd": round(videogen.spent_today(s), 4),
        "daily_limit": s.video_daily_limit,
        "default_provider": s.video_provider,
        "providers": videogen.status(s),
        "styles": list(STYLES),
        "cameras": list(CAMERA),
        "fallbacks": {
            "none": "Fail clearly if no AI video provider can run",
            "animated_image": "Animate the chosen/local AI image with pan/zoom (labelled: NOT AI video)",
            "stock": "Licensed stock footage matching the prompt (labelled: stock, NOT AI video)",
        },
    }


@router.post("/api/video/providers/{name}/enable")
def video_provider_enable(name: str, body: dict) -> dict:
    _provider_or_404(name)
    videogen.set_enabled(get_settings(), name, bool(body.get("enabled", True)))
    return next(p for p in videogen.status(get_settings()) if p["name"] == name)


@router.post("/api/video/providers/{name}/test")
def video_provider_test(name: str) -> dict:
    """Checks the key and reachability. Never submits a generation (no quota or cost used)."""
    p = _provider_or_404(name)
    res = p.test_connection()
    res["message"] = vault.redact(get_settings(), str(res.get("message", "")))
    return res


@router.get("/api/video/profiles")
def video_profiles(aspect: str = Query("9:16", pattern=r"^(9:16|16:9|1:1|4:5)$"), seconds: float = Query(2, ge=2, le=12),
                   steps: int = Query(0, ge=0, le=50), cache: float = Query(0, ge=0, le=0.5), scale: float = Query(1, ge=0.5, le=1)) -> dict:
    """Quality profiles of the local video model with native size, frames and the time expected from clips measured on this PC."""
    from .videogen import comfy_templates, quality
    from .videogen.comfyui_video import local_vram_gb

    s = get_settings()
    prov = videogen.provider(s, "comfyui")
    problems = prov.template_problems() if prov.configured()[0] else None  # type: ignore[attr-defined]
    usable = [t.id for t in comfy_templates.ordered(local_vram_gb(s)) if problems is not None and not problems.get(t.id) and "text" in t.modes]
    tid = usable[0] if usable else "wan21-1.3b"
    return {"model": tid, "ready": bool(usable),
            "profiles": quality.describe(s, tid, aspect, seconds, steps=steps, cache=cache, scale=scale)}


@router.post("/api/video/estimate")
def video_estimate(req: AIVideoRequest) -> dict:
    """Which provider/model would run, and at what estimated cost. No API call to any provider."""
    s = get_settings()
    try:
        cands = videogen.choose(s, _vreq(req), req.provider, req.model, req.approve_cost)
    except videogen.PolicyError as e:
        return {"ok": False, "message": str(e), "fallback": req.fallback}
    p, m = cands[0]
    vr = _vreq(req)
    vr.model = m.id
    return {"ok": True, "provider": p.name, "provider_label": p.label, "model": m.id, "model_label": m.label,
            "cost_class": m.cost_class, "estimate_usd": p.estimate_usd(vr), "price_note": m.price_note,
            "alternatives": [{"provider": q.name, "model": n.id} for q, n in cands[1:]]}


@router.post("/api/video/generate", status_code=202)
def video_generate(req: AIVideoRequest) -> dict:
    from .api import job_out

    s = get_settings()
    if req.image_asset_id:
        a = AssetRepo(s).get(req.image_asset_id)
        if not a or a["kind"] != "image":
            raise HTTPException(400, "image_asset_id must be an image in the media library")
    if req.fallback == "none":
        # fail fast and clearly (nothing queued) when no provider may take the request
        try:
            videogen.choose(s, _vreq(req), req.provider, req.model, req.approve_cost)
        except videogen.QuotaPaused:
            pass  # queued; the worker keeps it paused until the free quota resets
        except videogen.PolicyError as e:
            raise HTTPException(409, str(e)) from e
    title = ("Image to video: " if req.mode == "image" else "Text to video: ") + req.prompt[:60]
    return job_out(JobRepo(s).create("aivideo", req.model_dump(), title=title))


@router.get("/api/video/generations")
def video_generations(limit: int = 50) -> list[dict]:
    return videogen.list_generations(get_settings(), max(1, min(200, limit)))


# ------------------------------------------------------------------ credentials (write-only)
@router.get("/api/settings")
def settings_view() -> dict:
    s = get_settings()
    return {
        "keys": vault.describe(s),
        "flags": {
            "free_only": s.free_only, "video_generation_enabled": s.video_generation_enabled,
            "daily_ai_budget_usd": s.daily_ai_budget_usd, "video_daily_limit": s.video_daily_limit,
            "auto_publish_enabled": s.auto_publish_enabled, "require_publish_approval": s.require_publish_approval,
            "timezone": s.app_timezone, "daily_video_limit": s.daily_video_limit, "public_base_url": s.public_base_url,
        },
        "note": "Flags are read from .env (restart to change). Keys saved here are encrypted at rest and never shown again; "
                ".env values take precedence.",
    }


@router.put("/api/settings/keys")
def settings_set_key(body: KeySetting) -> dict:
    s = get_settings()
    if body.name not in vault.CONFIGURABLE:
        raise HTTPException(400, f"{body.name} cannot be set from the UI")
    value = body.value.strip()
    if not value or any(ch in value for ch in "\r\n\t"):
        raise HTTPException(400, "Invalid value")
    if body.name == "TEXT_PROVIDER":
        value = value.lower()
        if value not in llm.MODES:
            raise HTTPException(400, "TEXT_PROVIDER must be auto, gemini or ollama")
    if body.name == "HF_SPACES_ENABLED":
        value = "true" if value.lower() in ("1", "true", "yes", "on") else "false"
    if body.name == "KAGGLE_WEEKLY_GPU_H":
        try:
            hours = float(value)
        except ValueError:
            raise HTTPException(400, "Enter the weekly GPU hours as a number, e.g. 30") from None
        if not 0 <= hours <= 168:
            raise HTTPException(400, "Weekly GPU hours must be between 0 and 168")
        value = f"{hours:g}"
    if body.name == "KAGGLE_USERNAME" and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,48}", value):
        raise HTTPException(400, "Invalid Kaggle username")
    if body.name == "GEMINI_MODEL" and not re.fullmatch(r"(models/)?[a-z0-9][a-z0-9.\-]{1,80}", value):
        raise HTTPException(400, "Invalid Gemini model id")
    try:
        vault.set_value(s, body.name, value, secret=body.name not in vault.PUBLIC_VALUES)
    except ProviderError as e:
        raise HTTPException(503, str(e)) from e
    src = vault.source(s, body.name)
    msg = "Saved (encrypted)." if body.name not in vault.PUBLIC_VALUES else "Saved."
    if src == "env":
        msg += " Note: a value in .env takes precedence over this one."
    return {"name": body.name, "configured": True, "source": src, "message": msg}


@router.delete("/api/settings/keys/{name}")
def settings_delete_key(name: str) -> dict:
    s = get_settings()
    if name not in vault.CONFIGURABLE:
        raise HTTPException(404, "Unknown setting")
    vault.delete_value(s, name)
    return {"name": name, "configured": bool(vault.source(s, name)), "source": vault.source(s, name)}


# ------------------------------------------------------------------ text AI (scripts, topics, post text)
@router.get("/api/text-ai")
def text_ai_status() -> dict:
    return llm.status(get_settings())


@router.post("/api/text-ai/test")
def text_ai_test() -> dict:
    """Checks the Gemini key and model with a model-list call (no text generated, nothing billed)."""
    return gemini.test_connection(get_settings())


# ------------------------------------------------------------------ Google Colab (manual, user runs it)
@router.post("/api/video/colab-notebook")
def colab_notebook(body: dict) -> Response:
    """Builds an .ipynb that generates one clip with LTX-Video on Colab's free GPU. Nothing is sent anywhere: the
    user opens it in Colab, runs it, downloads video.mp4 and uploads it to the media library."""
    from .videogen import notebook

    s = get_settings()
    prompt = str(body.get("prompt") or "").strip()
    if not 3 <= len(prompt) <= 1500:
        raise HTTPException(400, "prompt must be 3-1500 characters")
    mode = "image" if body.get("mode") == "image" else "text"
    aspect = body.get("aspect") if body.get("aspect") in notebook.SIZES else "9:16"
    try:
        seconds = max(2.0, min(8.0, float(body.get("seconds") or 4)))
        seed = None if body.get("seed") in (None, "") else int(body["seed"])
    except (TypeError, ValueError) as e:
        raise HTTPException(400, "seconds and seed must be numbers") from e
    img = ""
    if mode == "image":
        a = AssetRepo(s).get(str(body.get("image_asset_id") or ""))
        if not a or a["kind"] != "image":
            raise HTTPException(400, "image_asset_id must be an image in the media library")
        img = notebook.image_b64(s.assets_dir / a["id"] / a["filename"])
    nb = notebook.colab_notebook(prompt, mode=mode, aspect=aspect, seconds=seconds, seed=seed, image_b64_data=img)
    return Response(json.dumps(nb, ensure_ascii=False, indent=1), media_type="application/x-ipynb+json",
                    headers={"Content-Disposition": 'attachment; filename="tufu-colab-ltx-video.ipynb"'})


@router.post("/api/video/providers/{name}/quota/reset")
def video_provider_quota_reset(name: str) -> dict:
    """Clear the studio's local quota counter (e.g. after the provider's allowance has reset). Changes nothing remotely."""
    from .videogen import quota

    _provider_or_404(name)
    quota.reset(get_settings(), name)
    return next(p for p in videogen.status(get_settings()) if p["name"] == name)
