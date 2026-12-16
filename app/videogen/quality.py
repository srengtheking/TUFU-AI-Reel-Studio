"""Quality profiles of the local ComfyUI video model: what each one changes, and what it costs in time on this PC.

``""`` (a request without a profile) is the model's official setting and stays exactly as it was. A faster profile is only
used when somebody chose it, or chose AUTO, and the clip records which one made it. Times come from clips measured on this
hardware (``benchmarks.jsonl``, written by scripts/bench_local_video.py --record), scaled by pixels, frames and steps; without a
measurement there is no estimate.

EasyCache (part of ComfyUI) skips sampling steps whose result would hardly change; 0 = off.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..config import Settings
from . import comfy_templates as ct

NAMES = ("auto", "fast", "balanced", "high", "custom")
GROWTH = 1.5  # sampling time when a clip gets longer or larger: 1.97 x the frames took 2.75 x as long (Wan 2.1 1.3B, RTX 2050)
AUTO_HIGH_MAX_S = 2  # AUTO keeps the full setting for clips up to this length and uses BALANCED above


@dataclass(frozen=True)
class Plan:
    quality: str  # the profile really used ("auto" is resolved)
    steps: int
    cache: float
    width: int
    height: int


def _scaled(size: tuple[int, int], factor: float) -> tuple[int, int]:
    return tuple(int(round(v * factor / 16)) * 16 for v in size)  # type: ignore[return-value]


def plan(t: ct.Template, quality: str, aspect: str, seconds: float, *, steps: int = 0, cache: float = 0.0, scale: float = 1.0,
         default_steps: int = 0) -> Plan:
    """``steps``, ``cache`` and ``scale`` are read for CUSTOM only; ``default_steps`` is COMFYUI_VIDEO_STEPS."""
    size = t.sizes.get(aspect, t.sizes["9:16"])
    full = default_steps or t.steps
    if quality == "auto":
        quality = "high" if seconds <= AUTO_HIGH_MAX_S else "balanced"
    if quality == "fast":
        return Plan("fast", min(20, full), 0.1, *_scaled(size, 2 / 3))
    if quality == "balanced":
        return Plan("balanced", full, 0.1, *size)
    if quality == "custom":
        return Plan("custom", steps or full, cache, *_scaled(size, scale))
    return Plan("high", full, 0.0, *size)


def measured(settings: Settings, template: str) -> list[dict]:
    """Clips of this model timed on this PC's card, newest last (timed on Windows, also read inside the containers)."""
    from .. import hardware

    names = {g["name"] for g in hardware.ai_gpu(settings).get("gpus") or []}
    return [r for r in hardware.benchmarks(settings, 500)
            if r.get("task") == f"video_{template}" and r.get("took_s") and r.get("gpu") in names and r.get("width") and r.get("frames")]


def estimate(settings: Settings, t: ct.Template, p: Plan, seconds: float) -> dict:
    """Expected wall time and the VRAM really used, from the closest measured clip. ``None`` = never measured here."""
    rows = measured(settings, t.id)
    frames = ct.length_for(t, seconds)
    same = [r for r in rows if float(r.get("cache") or 0) == p.cache]
    if not same:
        return {"seconds": None, "vram_mb": max((r.get("vram_peak_mb") or 0 for r in rows), default=0) or None, "exact": False}

    def work(w: int, h: int, n: int) -> float:
        return w * h * n

    want = work(p.width, p.height, frames)
    best = min(reversed(same), key=lambda r: abs(work(r["width"], r["height"], r["frames"]) - want) / want + abs(r.get("steps", t.steps) - p.steps) / 30)
    ratio = want / work(best["width"], best["height"], best["frames"])
    steps = p.steps / max(1, int(best.get("steps") or t.steps))
    fixed = min(float(best.get("fixed_s") or 0), float(best["took_s"]))  # text encoder, loading and decoding: not per step
    took = fixed * ratio + (float(best["took_s"]) - fixed) * steps * (ratio**GROWTH if ratio > 1 else ratio)
    return {"seconds": round(took), "vram_mb": best.get("vram_peak_mb"), "exact": abs(ratio - 1) < 0.01 and abs(steps - 1) < 0.01}


def describe(settings: Settings, template: str, aspect: str, seconds: float, *, steps: int = 0, cache: float = 0.0, scale: float = 1.0) -> list[dict]:
    """Every profile with its real numbers, for the create pages."""
    from .. import hardware

    t = ct.TEMPLATES[template]
    gpu = hardware.ai_gpu(settings)
    frames = ct.length_for(t, seconds)
    out = []
    for q in NAMES:
        p = plan(t, q, aspect, seconds, steps=steps, cache=cache, scale=scale, default_steps=settings.comfyui_video_steps)
        e = estimate(settings, t, p, seconds)
        out.append({"id": q, "uses": p.quality, "native": [p.width, p.height], "steps": p.steps, "cache": p.cache, "frames": frames,
                    "fps": t.fps, "seconds": round(frames / t.fps, 2), "estimate_s": e["seconds"], "estimate_exact": e["exact"],
                    "vram_mb": e["vram_mb"], "model": t.label,
                    "device": gpu["gpus"][0]["name"] if gpu.get("present") and gpu.get("gpus") else None,
                    "where": gpu.get("source") or ""})
    return out
