"""Optional local AI image generation through the bundled ``imagegen`` service (``IMAGEGEN_URL``).

The service (services/imagegen) runs a diffusers SD1.5-class pipeline on CPU, by default the MIT-licensed
Latent Consistency Model ``SimianLuo/LCM_Dreamshaper_v7`` (4 steps). Not needed for normal startup: when the
service is not running or the model is not downloaded, callers get a :class:`ProviderError` and fall back.
"""

from __future__ import annotations

import hashlib
import json
import random
import shutil
import time
from pathlib import Path
from typing import Callable

import httpx

from ..config import Settings
from . import ProviderError

# Generation sizes per aspect (multiples of 64 near SD1.5's native 512 px; the renderer scales to output size)
SIZES = {"9:16": (512, 896), "4:5": (576, 720), "1:1": (640, 640), "16:9": (896, 512)}


_gpu_seen: dict[str, tuple[float, bool]] = {}  # url -> (time, answers and has the model)


def gpu_url(settings: Settings) -> str:
    """The image service running on Windows with the GPU, seen from a container; "" when there is none to look for.
    ``IMAGEGEN_GPU_URL=auto`` works like ``OLLAMA_GPU_URL``: the service itself stays bound to the PC's own localhost."""
    v = settings.imagegen_gpu_url
    if not settings.imagegen_url or v.lower() in ("off", "false", "0", "no", "none"):
        return ""
    if v.lower() == "auto":
        v = "http://host.docker.internal:8110" if Path("/.dockerenv").exists() else ""
    return "" if v == settings.imagegen_url else v


def base_url(settings: Settings, max_age: float = 20.0) -> str:
    """Where pictures are made now: the Windows GPU service while it is ready, otherwise IMAGEGEN_URL."""
    url = gpu_url(settings)
    if not url:
        return settings.imagegen_url
    hit = _gpu_seen.get(url)
    if not hit or time.monotonic() - hit[0] > max_age:
        try:
            ok = bool(httpx.get(url + "/health", timeout=3).json().get("ready"))
        except (httpx.HTTPError, ValueError, AttributeError):
            ok = False
        hit = _gpu_seen[url] = (time.monotonic(), ok)
    return url if hit[1] else settings.imagegen_url


def status(settings: Settings) -> dict:
    if not settings.imagegen_url:
        return {"configured": False, "reachable": False, "ready": False,
                "reason": "Local image service not configured (IMAGEGEN_URL is empty)"}
    url = base_url(settings)
    info: dict = {"configured": True, "url": url, "reachable": False, "ready": False}
    try:
        h = httpx.get(url + "/health", timeout=4).json()
    except (httpx.HTTPError, ValueError) as e:
        info["reason"] = (f"Local image service not running ({e.__class__.__name__}); start it with "
                          "scripts\\start-local-ai.ps1 -Services imagegen (Windows GPU) or docker compose --profile imagegen up -d (CPU)")
        return info
    info.update(reachable=True, model=h.get("model"), loaded=h.get("loaded"), model_present=h.get("model_present"),
                rss_mb=h.get("rss_mb"), busy=h.get("busy"), device=h.get("device"))
    info["ready"] = bool(h.get("ready"))
    if not info["ready"]:
        info["reason"] = (f"Image model not downloaded ({h.get('model')}, about 4.3 GB); run: "
                          "docker compose --profile imagegen run --rm imagegen python server.py download")
    return info


def generate(
    settings: Settings,
    prompt: str,
    out_dir: Path,
    *,
    aspect: str = "9:16",
    seed: int | None = None,
    steps: int | None = None,
    cfg: float | None = None,
    negative: str = "",
    progress: Callable[[float], None] | None = None,
    check: Callable[[], None] | None = None,
) -> tuple[Path, dict]:
    """Generate one image; returns (path, info). Cached by model + parameters."""
    from ..heavy import heavy

    w, h = SIZES.get(aspect, SIZES["9:16"])
    seed = seed if seed is not None else random.randint(1, 2**31 - 1)
    body = {"prompt": prompt.strip()[:1500], "negative": negative[:1000], "width": w, "height": h,
            "steps": steps or 0, "guidance": -1.0 if cfg is None else cfg, "seed": seed}
    st = status(settings)
    if not st.get("ready"):
        raise ProviderError(f"AI image generation unavailable: {st.get('reason', 'not configured')}")
    model = str(st.get("model") or "local model")
    key = hashlib.sha256(json.dumps([model, body], sort_keys=True).encode()).hexdigest()[:32]
    info = {"engine": "local", "checkpoint": model, "seed": seed, "width": w, "height": h,
            "steps": body["steps"] or None, "cache_key": key}
    cache = settings.cache_dir / "imagegen"
    cache.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)
    cached = cache / f"{key}.png"
    dest = out_dir / f"ai-{key}.png"
    if cached.exists():
        shutil.copyfile(cached, dest)
        return dest, {**info, "cached": True}
    with heavy(settings, "AI image generation", check=check, uses="imagegen"):
        _free_memory(settings)
        if check:
            check()
        if progress:
            progress(0.05)
        try:
            r = httpx.post(st["url"] + "/generate", json=body, timeout=settings.imagegen_timeout)
        except httpx.TimeoutException as e:
            raise ProviderError(f"Local image generation exceeded {settings.imagegen_timeout}s") from e
        except httpx.HTTPError as e:
            raise ProviderError(f"Local image service request failed: {e.__class__.__name__}") from e
    if r.status_code != 200 or not r.content.startswith(b"\x89PNG"):
        detail = r.text[:300] if r.headers.get("content-type", "").startswith("application/json") else ""
        raise ProviderError(f"Local image generation failed (HTTP {r.status_code}) {detail}".strip())
    cached.write_bytes(r.content)
    shutil.copyfile(cached, dest)
    info.update(gen_seconds=float(r.headers.get("x-gen-seconds", 0) or 0),
                steps=int(r.headers.get("x-steps", 0) or 0) or info["steps"], cached=False)
    if progress:
        progress(1.0)
    return dest, info


def _free_memory(settings: Settings) -> None:
    """Unload other local models first: Docker's VM cannot hold VoxCPM2/Ollama and the image model at once."""
    from . import ollama, voxcpm

    try:
        ollama.unload_models(settings)
    except Exception:  # noqa: BLE001 - best effort
        pass
    if settings.voxcpm_url:
        voxcpm.unload(settings)


def unload(settings: Settings) -> bool:
    """Both copies, when there are two: the one that is off simply does not answer."""
    done = False
    for url in {u for u in (settings.imagegen_url, gpu_url(settings)) if u}:
        try:
            done = httpx.post(url + "/unload", timeout=httpx.Timeout(30, connect=3)).status_code == 200 or done
        except httpx.HTTPError:
            pass
    return done
