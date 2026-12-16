"""Optional AI image generation through an external ComfyUI server (``COMFYUI_URL``).

Nothing here is needed for normal startup: when the server is not configured or unreachable, callers
get a clear :class:`ProviderError` and fall back to stock or template visuals.

Protocol (ComfyUI HTTP API): POST /prompt -> prompt_id; poll GET /history/{id}; fetch the image via
GET /view. Cancellation removes the prompt from the queue (POST /queue) and interrupts the current run
(POST /interrupt). Results are cached by a hash of the workflow + parameters.
"""

from __future__ import annotations

import copy
import hashlib
import json
import random
import shutil
import time
import uuid
from pathlib import Path
from typing import Callable
from urllib.parse import urlparse

import httpx

from ..config import Settings
from . import ProviderError

NEGATIVE = (
    "text, watermark, logo, signature, blurry, low quality, deformed, extra fingers"
)

# Minimal API-format txt2img workflow (works with SD1.x/SD2.x/SDXL/SD-Turbo style checkpoints).
DEFAULT_WORKFLOW: dict = {
    "4": {
        "class_type": "CheckpointLoaderSimple",
        "inputs": {"ckpt_name": "{{checkpoint}}"},
    },
    "5": {
        "class_type": "EmptyLatentImage",
        "inputs": {"width": "{{width}}", "height": "{{height}}", "batch_size": 1},
    },
    "6": {
        "class_type": "CLIPTextEncode",
        "inputs": {"text": "{{prompt}}", "clip": ["4", 1]},
    },
    "7": {
        "class_type": "CLIPTextEncode",
        "inputs": {"text": "{{negative}}", "clip": ["4", 1]},
    },
    "3": {
        "class_type": "KSampler",
        "inputs": {
            "seed": "{{seed}}",
            "steps": "{{steps}}",
            "cfg": "{{cfg}}",
            "sampler_name": "euler",
            "scheduler": "normal",
            "denoise": 1.0,
            "model": ["4", 0],
            "positive": ["6", 0],
            "negative": ["7", 0],
            "latent_image": ["5", 0],
        },
    },
    "8": {"class_type": "VAEDecode", "inputs": {"samples": ["3", 0], "vae": ["4", 2]}},
    "9": {
        "class_type": "SaveImage",
        "inputs": {"filename_prefix": "tufu", "images": ["8", 0]},
    },
}


def _client(settings: Settings, timeout: float = 10) -> httpx.Client:
    return httpx.Client(base_url=settings.comfyui_url, timeout=timeout)


def status(settings: Settings) -> dict:
    if not settings.comfyui_url:
        return {
            "configured": False,
            "reachable": False,
            "reason": "Set COMFYUI_URL to an existing ComfyUI server",
        }
    info: dict = {"configured": True, "url": settings.comfyui_url, "reachable": False}
    try:
        with _client(settings, 4) as c:
            stats = c.get("/system_stats").json()
            info["reachable"] = True
            info["devices"] = [
                d.get("type") or d.get("name") for d in stats.get("devices", [])
            ]
            info["checkpoints"] = checkpoints(c)
    except (httpx.HTTPError, ValueError) as e:
        info["reason"] = (
            f"ComfyUI not reachable at {settings.comfyui_url} ({e.__class__.__name__})"
        )
        return info
    if not info["checkpoints"] and not settings.comfyui_workflow:
        info["reason"] = "ComfyUI has no checkpoint models installed"
    info["ready"] = info["reachable"] and bool(
        info["checkpoints"] or settings.comfyui_workflow
    )
    return info


def checkpoints(c: httpx.Client) -> list[str]:
    try:
        data = c.get("/object_info/CheckpointLoaderSimple").json()
        opts = data["CheckpointLoaderSimple"]["input"]["required"]["ckpt_name"][0]
        return [str(x) for x in opts] if isinstance(opts, list) else []
    except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError):
        return []


def _fill(node: object, values: dict) -> object:
    if isinstance(node, dict):
        return {k: _fill(v, values) for k, v in node.items()}
    if isinstance(node, list):
        return [_fill(v, values) for v in node]
    if (
        isinstance(node, str)
        and node.startswith("{{")
        and node.endswith("}}")
        and node[2:-2] in values
    ):
        return values[node[2:-2]]  # keeps numbers numeric
    if isinstance(node, str) and "{{" in node:
        for k, v in values.items():
            node = node.replace("{{" + k + "}}", str(v))
    return node


def build_workflow(settings: Settings, values: dict) -> dict:
    if settings.comfyui_workflow:
        try:
            wf = json.loads(Path(settings.comfyui_workflow).read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            raise ProviderError(f"Cannot read COMFYUI_WORKFLOW: {e}") from e
    else:
        wf = copy.deepcopy(DEFAULT_WORKFLOW)
    return _fill(wf, values)  # type: ignore[return-value]


def is_local(settings: Settings) -> bool:
    """ComfyUI runs on this PC and shares its memory and GPU with the other AI services."""
    return urlparse(settings.comfyui_url or "").hostname in ("127.0.0.1", "localhost", "::1", "host.docker.internal")


def unload(settings: Settings) -> bool:
    """Ask ComfyUI to free its models (RAM and VRAM). Only on this PC: another server's memory is not ours to manage."""
    if not is_local(settings):
        return False
    try:
        with _client(settings, 15) as c:
            return c.post("/free", json={"unload_models": True, "free_memory": True}).status_code == 200
    except httpx.HTTPError:
        return False


def generate(
    settings: Settings,
    prompt: str,
    out_dir: Path,
    *,
    size: tuple[int, int] = (576, 1024),
    seed: int | None = None,
    steps: int = 20,
    cfg: float = 7.0,
    negative: str = NEGATIVE,
    progress: Callable[[float], None] | None = None,
    check: Callable[[], None] | None = None,
) -> tuple[Path, dict]:
    """Generate one image; returns (path, info). Cached by workflow + parameters."""
    from ..heavy import heavy

    with heavy(settings, "ComfyUI image generation", check=check, uses="comfyui"):
        return _generate(settings, prompt, out_dir, size=size, seed=seed, steps=steps, cfg=cfg,
                         negative=negative, progress=progress, check=check)


def _generate(
    settings: Settings,
    prompt: str,
    out_dir: Path,
    *,
    size: tuple[int, int],
    seed: int | None,
    steps: int,
    cfg: float,
    negative: str,
    progress: Callable[[float], None] | None,
    check: Callable[[], None] | None,
) -> tuple[Path, dict]:
    st = status(settings)
    if not st.get("ready"):
        raise ProviderError(
            f"AI image generation unavailable: {st.get('reason', 'not configured')}"
        )
    ckpt = settings.comfyui_checkpoint or (st.get("checkpoints") or [""])[0]
    if (
        settings.comfyui_checkpoint
        and st.get("checkpoints")
        and ckpt not in st["checkpoints"]
    ):
        raise ProviderError(f"Checkpoint '{ckpt}' is not installed in ComfyUI")
    w, h = (max(256, size[0] // 64 * 64), max(256, size[1] // 64 * 64))
    seed = seed if seed is not None else random.randint(1, 2**31 - 1)
    values = {
        "prompt": prompt.strip()[:1500],
        "negative": negative,
        "seed": seed,
        "width": w,
        "height": h,
        "steps": steps,
        "cfg": cfg,
        "checkpoint": ckpt,
    }
    wf = build_workflow(settings, values)
    key = hashlib.sha256(
        json.dumps([settings.comfyui_url, wf], sort_keys=True).encode()
    ).hexdigest()[:32]
    info = {
        "checkpoint": ckpt,
        "seed": seed,
        "width": w,
        "height": h,
        "steps": steps,
        "cache_key": key,
    }
    cache = settings.cache_dir / "comfyui"
    cache.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)
    cached = cache / f"{key}.png"
    if cached.exists():
        dest = out_dir / f"ai-{key}.png"
        shutil.copyfile(cached, dest)
        return dest, {**info, "cached": True}

    client_id = uuid.uuid4().hex
    deadline = time.monotonic() + settings.comfyui_timeout
    with _client(settings, 30) as c:
        try:
            r = c.post("/prompt", json={"prompt": wf, "client_id": client_id})
        except httpx.HTTPError as e:
            raise ProviderError(
                f"ComfyUI request failed: {e.__class__.__name__}"
            ) from e
        if r.status_code >= 400:
            raise ProviderError(f"ComfyUI rejected the workflow: {r.text[:300]}")
        pid = r.json().get("prompt_id")
        if not pid:
            raise ProviderError("ComfyUI did not return a prompt id")
        started = time.monotonic()
        try:
            while True:
                if check:
                    check()
                if time.monotonic() > deadline:
                    raise ProviderError(
                        f"ComfyUI generation exceeded {settings.comfyui_timeout}s"
                    )
                hist = c.get(f"/history/{pid}").json()
                entry = hist.get(pid) if isinstance(hist, dict) else None
                if entry:
                    st_ = entry.get("status") or {}
                    if st_.get("status_str") == "error":
                        raise ProviderError(
                            "ComfyUI reported an error while generating"
                        )
                    img = _first_image(entry.get("outputs") or {})
                    if img:
                        break
                    if st_.get("completed"):
                        raise ProviderError("ComfyUI finished without an image output")
                if (
                    progress
                ):  # ComfyUI's HTTP API has no step progress; estimate by elapsed time
                    progress(
                        min(
                            0.95,
                            (time.monotonic() - started)
                            / max(30.0, settings.comfyui_timeout / 4),
                        )
                    )
                time.sleep(1.0)
        except BaseException:
            _cancel(c, pid)
            raise
        v = c.get(
            "/view",
            params={
                "filename": img["filename"],
                "subfolder": img.get("subfolder", ""),
                "type": img.get("type", "output"),
            },
        )
        if v.status_code >= 400 or not v.content:
            raise ProviderError("Could not download the generated image from ComfyUI")
    cached.write_bytes(v.content)
    dest = out_dir / f"ai-{key}.png"
    shutil.copyfile(cached, dest)
    if progress:
        progress(1.0)
    return dest, {**info, "cached": False}


def _first_image(outputs: dict) -> dict | None:
    for node in outputs.values():
        for img in (node or {}).get("images", []) or []:
            if img.get("filename"):
                return img
    return None


def _cancel(c: httpx.Client, pid: str) -> None:
    """Remove our prompt from the queue; interrupt only if *our* prompt is the one running."""
    try:
        c.post("/queue", json={"delete": [pid]})
        running = c.get("/queue").json().get("queue_running", [])
        if any(
            isinstance(item, list) and len(item) > 1 and item[1] == pid
            for item in running
        ):
            c.post("/interrupt")
    except (httpx.HTTPError, ValueError, AttributeError):
        pass
