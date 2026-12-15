"""AI image backend chooser: an external ComfyUI server (if configured and ready) or the local imagegen service.

Every result is labelled as AI-generated with the engine, model and seed, and its licence note points at the
model's own licence; nothing here is ever presented as photography or stock footage.
"""

from __future__ import annotations

from pathlib import Path
from typing import Callable

from ..config import Settings
from . import ProviderError, comfyui, imagegen

COMFY_SIZES = {"9:16": (576, 1024), "4:5": (720, 896), "1:1": (768, 768), "16:9": (1024, 576)}
MODEL_LICENSES = {"SimianLuo/LCM_Dreamshaper_v7": "MIT (per model card)"}


def status(settings: Settings) -> dict:
    c = comfyui.status(settings)
    loc = imagegen.status(settings)
    if c.get("ready"):
        backend = "comfyui"
    elif loc.get("ready"):
        backend = "local"
    else:
        backend = None
    out = {"ready": backend is not None, "backend": backend, "comfyui": c, "local": loc}
    if not backend:
        if not c.get("configured") and not loc.get("configured"):
            out["reason"] = ("not set up: start the local image service (IMAGEGEN_URL, compose profile "
                             "'imagegen') or set COMFYUI_URL to a ComfyUI server")
        else:
            out["reason"] = loc.get("reason") if loc.get("configured") else c.get("reason")
    return out


def generate(
    settings: Settings,
    prompt: str,
    out_dir: Path,
    *,
    aspect: str = "9:16",
    seed: int | None = None,
    steps: int | None = None,
    cfg: float | None = None,
    progress: Callable[[float], None] | None = None,
    check: Callable[[], None] | None = None,
    st: dict | None = None,
) -> tuple[Path, dict]:
    """Returns (path, info); info has engine, checkpoint, seed, cache_key, origin, source, license."""
    st = st or status(settings)
    if st["backend"] == "comfyui":
        path, info = comfyui.generate(settings, prompt, out_dir, size=COMFY_SIZES[aspect], seed=seed,
                                      steps=steps or 20, cfg=7.0 if cfg is None else cfg,
                                      progress=progress, check=check)
        info.update(engine="comfyui", origin=f"comfyui:{info['cache_key']}",
                    source=f"AI-generated with ComfyUI ({info['checkpoint']}, seed {info['seed']})",
                    license=f"AI-generated image; check the licence of model '{info['checkpoint']}'")
        return path, info
    if st["backend"] == "local":
        path, info = imagegen.generate(settings, prompt, out_dir, aspect=aspect, seed=seed, steps=steps, cfg=cfg,
                                       progress=progress, check=check)
        model = info["checkpoint"]
        lic = MODEL_LICENSES.get(model, "check the model card")
        info.update(origin=f"imagegen:{info['cache_key']}",
                    source=f"AI-generated locally ({model}, seed {info['seed']})",
                    license=f"AI-generated image; model licence: {lic}")
        return path, info
    raise ProviderError(f"AI image generation unavailable: {st.get('reason') or 'not configured'}")
