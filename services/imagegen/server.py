"""TUFU local image service: a Stable-Diffusion-1.5-class diffusers pipeline on CPU behind a tiny HTTP API.

Default model: SimianLuo/LCM_Dreamshaper_v7 (Latent Consistency Model, MIT licence per its model card),
which needs only ~4 denoising steps, so a 512x896 image takes tens of seconds on a laptop CPU instead of
minutes. Any diffusers SD1.x folder works (IMAGEGEN_MODEL_DIR); LCM models get the LCM scheduler.

* Lazy loading on the first /generate (or /load); idle unload after IMAGEGEN_IDLE_UNLOAD s (default 300).
* One generation at a time; the safety checker is not loaded (saves 1.2 GB); prompts are the user's own.
* No automatic download unless IMAGEGEN_ALLOW_DOWNLOAD=true, or run ``python server.py download``.

Endpoints: GET /health, POST /load, POST /generate (JSON -> image/png), POST /unload.
"""

from __future__ import annotations

import gc
import io
import os
import sys
import threading
import time
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field


def _cores() -> int:
    """CPU cores this container may really use. More threads than that fight each other: with 8 threads on 4 cores VoxCPM2 was
    4 times slower (measured)."""
    n = os.cpu_count() or 2
    try:
        quota, period = Path("/sys/fs/cgroup/cpu.max").read_text().split()[:2]
        return n if quota == "max" else max(1, min(n, int(quota) // int(period)))
    except (OSError, ValueError):
        return n


HF_ID = os.getenv("IMAGEGEN_HF_ID", "SimianLuo/LCM_Dreamshaper_v7")
MODEL_DIR = Path(os.getenv("IMAGEGEN_MODEL_DIR", "/data/models/LCM_Dreamshaper_v7"))
ALLOW_DOWNLOAD = os.getenv("IMAGEGEN_ALLOW_DOWNLOAD", "false").lower() in (
    "1",
    "true",
    "yes",
)
IDLE_UNLOAD = float(os.getenv("IMAGEGEN_IDLE_UNLOAD", "300"))
QUEUE_WAIT = float(os.getenv("IMAGEGEN_QUEUE_WAIT", "900"))
SLICING = os.getenv("IMAGEGEN_ATTENTION_SLICING", "false").lower() in (
    "1",
    "true",
    "yes",
)
THREADS = int(os.getenv("IMAGEGEN_THREADS", "0") or 0) or _cores()
# GPU (optional, compose.gpu.yaml): IMAGEGEN_DEVICE=auto|cpu|cuda. On CUDA the pipeline runs in fp16 with VAE
# slicing/tiling and IMAGEGEN_OFFLOAD (model = CPU offload per sub-model, sequential = lowest VRAM, none). An
# out-of-memory error falls back to the CPU for that image (IMAGEGEN_CPU_FALLBACK=true).
DEVICE = os.getenv("IMAGEGEN_DEVICE", "cpu").strip().lower()
OFFLOAD = os.getenv("IMAGEGEN_OFFLOAD", "model").strip().lower()
CPU_FALLBACK = os.getenv("IMAGEGEN_CPU_FALLBACK", "true").lower() in (
    "1",
    "true",
    "yes",
)
# Only the files the diffusers pipeline needs (skips the ONNX copies, safety checker and the 3.4 GB single-file
# checkpoint): ~4.3 GB for LCM_Dreamshaper_v7.
DOWNLOAD_PATTERNS = [
    "model_index.json",
    "scheduler/*",
    "tokenizer/*",
    "feature_extractor/*",
    "text_encoder/config.json",
    "text_encoder/model.safetensors",
    "unet/config.json",
    "unet/diffusion_pytorch_model.safetensors",
    "vae/config.json",
    "vae/diffusion_pytorch_model.safetensors",
]

app = FastAPI(title="TUFU image service")
_lock = threading.Lock()
_state: dict = {
    "pipe": None,
    "kind": None,
    "loaded_at": None,
    "last_used": 0.0,
    "load_s": None,
    "error": None,
}


def _rss_mb() -> float:
    try:
        import psutil

        return round(psutil.Process().memory_info().rss / 1e6, 1)
    except Exception:  # noqa: BLE001
        return -1.0


def _model_present() -> bool:
    return (MODEL_DIR / "model_index.json").exists() and (MODEL_DIR / "unet").is_dir()


def download() -> Path:
    from huggingface_hub import snapshot_download

    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    snapshot_download(HF_ID, local_dir=str(MODEL_DIR), allow_patterns=DOWNLOAD_PATTERNS)
    return MODEL_DIR


def _load() -> None:
    if _state["pipe"] is not None:
        return
    import torch
    from diffusers import DiffusionPipeline, LCMScheduler

    torch.set_num_threads(THREADS)
    if not _model_present():
        if not ALLOW_DOWNLOAD:
            raise HTTPException(
                503,
                f"Image model not found in {MODEL_DIR}. Download it first (about 4.3 GB): "
                "docker compose --profile imagegen run --rm imagegen python server.py download",
            )
        download()
    t = time.time()
    cuda = _want_cuda(torch)
    pipe = DiffusionPipeline.from_pretrained(
        str(MODEL_DIR),
        torch_dtype=torch.float16 if cuda else torch.float32,
        safety_checker=None,
        requires_safety_checker=False,
    )
    kind = "sd"
    sched = getattr(pipe, "scheduler", None)
    if sched is not None and (
        "LCM" in type(sched).__name__ or "lcm" in str(MODEL_DIR).lower()
    ):
        pipe.scheduler = LCMScheduler.from_config(pipe.scheduler.config)
        kind = "lcm"
    pipe.set_progress_bar_config(disable=True)
    if cuda:  # low-VRAM settings (RTX 2050 class, 4 GB)
        pipe.enable_attention_slicing()
        for fn in ("enable_vae_slicing", "enable_vae_tiling"):
            getattr(pipe, fn, lambda: None)()
        if OFFLOAD == "sequential":
            pipe.enable_sequential_cpu_offload()
        elif OFFLOAD == "model":
            pipe.enable_model_cpu_offload()
        else:
            pipe.to("cuda")
    elif (
        SLICING
    ):  # lower peak RAM, but measured 3x slower on CPU (20.4 s vs 6.5 s), so off by default
        pipe.enable_attention_slicing()
    _state.update(
        pipe=pipe,
        kind=kind,
        loaded_at=time.time(),
        load_s=round(time.time() - t, 1),
        error=None,
        device="cuda" if cuda else "cpu",
    )


def _want_cuda(torch) -> bool:  # type: ignore[no-untyped-def]
    if DEVICE == "cpu" or _state.get("force_cpu"):
        return False
    ok = bool(torch.cuda.is_available())
    if DEVICE == "cuda" and not ok:
        _state["error"] = (
            "IMAGEGEN_DEVICE=cuda but PyTorch sees no CUDA GPU; using the CPU"
        )
    return ok


def _unload() -> None:
    _state.update(pipe=None, kind=None, loaded_at=None)
    gc.collect()
    try:
        import torch

        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    except Exception:  # noqa: BLE001
        pass
    try:
        import ctypes

        ctypes.CDLL("libc.so.6").malloc_trim(0)
    except Exception:  # noqa: BLE001
        pass


def _idle_reaper() -> None:
    while True:
        time.sleep(15)
        if (
            IDLE_UNLOAD > 0
            and _state["pipe"] is not None
            and time.time() - _state["last_used"] > IDLE_UNLOAD
        ):
            if _lock.acquire(timeout=1):
                try:
                    if time.time() - _state["last_used"] > IDLE_UNLOAD:
                        _unload()
                finally:
                    _lock.release()


threading.Thread(target=_idle_reaper, daemon=True).start()


class GenerateRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=1500)
    negative: str = Field(default="", max_length=1000)
    width: int = Field(default=512, ge=256, le=1024)
    height: int = Field(default=896, ge=256, le=1024)
    steps: int = Field(
        default=0, ge=0, le=60
    )  # 0 = model default (4 for LCM, 25 otherwise)
    guidance: float = Field(
        default=-1.0, le=15.0
    )  # <0 = model default (8 for LCM, 7 otherwise)
    seed: int = Field(default=0, ge=0)


@app.get("/health")
def health() -> dict:
    out = {
        "ok": True,
        "model": HF_ID,
        "model_dir": str(MODEL_DIR),
        "model_present": _model_present(),
        "loaded": _state["pipe"] is not None,
        "kind": _state["kind"],
        "load_s": _state["load_s"],
        "busy": _lock.locked(),
        "rss_mb": _rss_mb(),
        "threads": THREADS,
        "error": _state["error"],
        "device_setting": DEVICE,
        "device": _state.get("device"),
        "offload": OFFLOAD,
    }
    try:
        from importlib.metadata import version

        import torch

        out.update(
            torch=torch.__version__,
            diffusers=version("diffusers"),
            cuda_available=bool(torch.cuda.is_available()),
        )
        if torch.cuda.is_available():
            free, total = torch.cuda.mem_get_info()
            out.update(
                gpu=torch.cuda.get_device_name(0),
                vram_free_mb=free // 2**20,
                vram_total_mb=total // 2**20,
            )
    except Exception as e:  # noqa: BLE001
        out["import_error"] = str(e)[:160]
    out["ready"] = out["model_present"] or ALLOW_DOWNLOAD
    if not out["ready"]:
        out["reason"] = "image model not downloaded"
    return out


@app.post("/load")
def load() -> dict:
    if not _lock.acquire(timeout=QUEUE_WAIT):
        raise HTTPException(503, "Image service busy")
    try:
        _load()
        _state["last_used"] = time.time()
    finally:
        _lock.release()
    return {"loaded": True, "load_s": _state["load_s"], "rss_mb": _rss_mb()}


@app.post("/unload")
def unload() -> dict:
    if not _lock.acquire(timeout=60):
        raise HTTPException(503, "Image service busy")
    try:
        _unload()
    finally:
        _lock.release()
    return {"loaded": False, "rss_mb": _rss_mb()}


@app.post("/generate")
def generate(req: GenerateRequest) -> Response:
    if not _lock.acquire(timeout=QUEUE_WAIT):
        raise HTTPException(503, "Image service busy")
    try:
        import torch

        _load()
        lcm = _state["kind"] == "lcm"
        steps = req.steps or (4 if lcm else 25)
        guidance = req.guidance if req.guidance >= 0 else (8.0 if lcm else 7.0)
        w, h = req.width // 8 * 8, req.height // 8 * 8
        kwargs = dict(
            prompt=req.prompt,
            width=w,
            height=h,
            num_inference_steps=steps,
            guidance_scale=guidance,
            generator=torch.Generator("cpu").manual_seed(req.seed),
            output_type="pil",
        )
        if (
            req.negative and not lcm
        ):  # LCM ignores negative prompts (guidance is embedded)
            kwargs["negative_prompt"] = req.negative
        t = time.time()
        try:
            try:
                with torch.inference_mode():
                    img = _state["pipe"](**kwargs).images[0]
            except torch.OutOfMemoryError:
                if not (CPU_FALLBACK and _state.get("device") == "cuda"):
                    raise
                _unload()  # out of VRAM: reload on the CPU once (bounded: force_cpu stays until restart)
                _state["force_cpu"] = True
                _state["error"] = (
                    "CUDA out of memory; this service now uses the CPU until it is restarted"
                )
                _load()
                with torch.inference_mode():
                    img = _state["pipe"](**kwargs).images[0]
        except Exception as e:  # noqa: BLE001
            _state["error"] = f"{type(e).__name__}: {str(e)[:200]}"
            raise HTTPException(
                500, f"Image generation failed: {_state['error']}"
            ) from e
        gen_s = time.time() - t
        _state["last_used"] = time.time()
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return Response(
            buf.getvalue(),
            media_type="image/png",
            headers={
                "X-Gen-Seconds": f"{gen_s:.2f}",
                "X-Steps": str(steps),
                "X-RSS-MB": str(_rss_mb()),
                "X-Load-Seconds": str(_state["load_s"] or 0),
                "X-Model": HF_ID,
                "X-Kind": _state["kind"] or "",
                "X-Device": _state.get("device") or "cpu",
            },
        )
    finally:
        _lock.release()


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "download":
        print("downloaded to", download())
