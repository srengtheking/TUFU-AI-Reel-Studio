"""TUFU VoxCPM2 service: the official OpenBMB `voxcpm` package behind a tiny HTTP API.

* Lazy loading: the 2B model is loaded on the first /synthesize (or /load), not at startup.
* Memory: idle unload after VOXCPM_IDLE_UNLOAD seconds (default 600) frees the RAM; /unload on demand.
* One inference at a time (a lock); concurrent requests wait up to VOXCPM_QUEUE_WAIT seconds.
* No automatic model download unless VOXCPM_ALLOW_DOWNLOAD=true (the model is ~5 GB).

Endpoints: GET /health, POST /load, POST /synthesize (JSON -> audio/wav), POST /unload.
"""

from __future__ import annotations

import base64
import gc
import io
import os
import tempfile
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


MODEL_DIR = Path(os.getenv("VOXCPM_MODEL_DIR", "/data/models/VoxCPM2"))
HF_ID = os.getenv("VOXCPM_HF_ID", "openbmb/VoxCPM2")
ALLOW_DOWNLOAD = os.getenv("VOXCPM_ALLOW_DOWNLOAD", "false").lower() in (
    "1",
    "true",
    "yes",
)
IDLE_UNLOAD = float(os.getenv("VOXCPM_IDLE_UNLOAD", "600"))
QUEUE_WAIT = float(os.getenv("VOXCPM_QUEUE_WAIT", "1800"))
THREADS = int(os.getenv("VOXCPM_THREADS", "0") or 0) or _cores()
DEVICE = os.getenv("VOXCPM_DEVICE", "cpu")
DENOISER = os.getenv("VOXCPM_DENOISER", "false").lower() in ("1", "true", "yes")
# Low-memory mode (experimental, see lowmem.py): "" = official bf16 loader; "int8" or "int8-lm" = quantized
LOWMEM = os.getenv("VOXCPM_LOWMEM", "").strip().lower()
MAX_LENGTH = int(os.getenv("VOXCPM_MAX_LENGTH", "4096"))
# Windows ends programs when its memory (RAM + page file) is used up. A first load takes 7 GB.
# Another load in the same program takes 3, because the program keeps the rest (int8-lm on the card, measured). Loaded, the model leaves below the third limit.
LOAD_FREE_GB = float(os.getenv("VOXCPM_LOAD_FREE_GB", "8"))
AGAIN_FREE_GB = float(os.getenv("VOXCPM_AGAIN_FREE_GB", "4.5"))
KEEP_FREE_GB = float(os.getenv("VOXCPM_KEEP_FREE_GB", "1.5"))

app = FastAPI(title="TUFU VoxCPM2 service")
_lock = threading.Lock()  # one inference / load at a time
_state: dict = {
    "model": None,
    "loaded_at": None,
    "last_used": 0.0,
    "load_s": None,
    "busy": False,
    "error": None,
}


def _rss_mb() -> float:
    try:
        import psutil

        return round(psutil.Process().memory_info().rss / 1e6, 1)
    except Exception:  # noqa: BLE001
        return -1.0


def _memory() -> dict:
    """What the computer has left, in GB: RAM, and RAM with the page file (Windows: what programs may still ask for)."""
    try:
        if os.name == "nt":
            import ctypes

            class Status(ctypes.Structure):
                _fields_ = [("size", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [(n, ctypes.c_ulonglong) for n in ("ram", "ram_free", "commit", "commit_free", "virtual", "virtual_free", "extended")]

            now = Status()
            now.size = ctypes.sizeof(Status)
            if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(now)):
                return {}
            free, everything = now.ram_free, now.commit_free
        else:
            kv = {k: int(v.split()[0]) * 1024 for k, _, v in (x.partition(":") for x in Path("/proc/meminfo").read_text().splitlines())}
            free, everything = kv["MemAvailable"], kv["MemAvailable"] + kv.get("SwapFree", 0)
        return {"ram_free_gb": round(free / 1024**3, 2), "free_gb": round(everything / 1024**3, 2)}
    except (OSError, KeyError, ValueError, IndexError):
        return {}


def _need_room() -> None:
    """Refuse in words before Windows ends this program without any. The caller frees other models and asks again."""
    if os.name != "nt":
        return  # a container has its own limit
    loaded = _state["model"] is not None
    left, need = _memory().get("free_gb"), KEEP_FREE_GB if loaded else AGAIN_FREE_GB if _state["load_s"] else LOAD_FREE_GB
    if left is None or left >= need:
        return
    if loaded:
        _unload()
    raise HTTPException(503, f"Not enough free memory on this PC: {left} GB left, {need:g} GB needed. Close other programs.")


def _model_present() -> bool:
    return (MODEL_DIR / "config.json").exists() and any(MODEL_DIR.glob("*.safetensors"))


def _vram() -> dict:
    """VRAM of this process in MB (PyTorch's own count), only on the GPU."""
    if not DEVICE.startswith("cuda") or _state["model"] is None:
        return {}
    import torch

    return {"vram_mb": round(torch.cuda.memory_reserved() / 1e6), "vram_peak_mb": round(torch.cuda.max_memory_reserved() / 1e6)}


def _versions() -> dict:
    out: dict = {}
    try:
        import torch

        out["torch"] = torch.__version__
        out["threads"] = torch.get_num_threads()
        out["xpu"] = bool(getattr(torch, "xpu", None) and torch.xpu.is_available())
    except Exception as e:  # noqa: BLE001
        out["torch_error"] = str(e)[:120]
    try:
        from importlib.metadata import version

        out["voxcpm"] = version("voxcpm")
    except Exception:  # noqa: BLE001
        out["voxcpm"] = None
    return out


def _load():  # type: ignore[no-untyped-def]
    if _state["model"] is not None:
        return _state["model"]
    import torch
    from voxcpm import VoxCPM

    if THREADS:
        torch.set_num_threads(THREADS)
    if _model_present():
        src = str(MODEL_DIR)
    elif ALLOW_DOWNLOAD:
        from huggingface_hub import snapshot_download

        src = snapshot_download(HF_ID, local_dir=str(MODEL_DIR))
    else:
        raise HTTPException(
            503,
            f"VoxCPM2 model not found in {MODEL_DIR} and VOXCPM_ALLOW_DOWNLOAD is false (~5 GB download needs approval)",
        )
    t = time.time()
    # voxcpm 2.0.x: torch.compile "optimize" is CUDA-only; CPU keeps the checkpoint dtype (bf16, ~5 GB RAM)
    if LOWMEM:
        from lowmem import load_model, load_model_cuda

        _state["model"] = (load_model_cuda if DEVICE.startswith("cuda") else load_model)(src, LOWMEM, MAX_LENGTH)
    else:
        _state["model"] = VoxCPM.from_pretrained(
            src, load_denoiser=DENOISER, optimize=DEVICE == "cuda", device=DEVICE
        )
    _state["load_s"] = round(time.time() - t, 1)
    _state["loaded_at"] = time.time()
    return _state["model"]


def _unload() -> None:
    _state["model"] = None
    _state["loaded_at"] = None
    gc.collect()
    if DEVICE.startswith("cuda"):
        import torch

        torch.cuda.empty_cache()
    try:  # give the freed weights back to the OS
        import ctypes

        ctypes.CDLL("libc.so.6").malloc_trim(0)
    except OSError:
        pass


def _idle_watch() -> None:
    while True:
        time.sleep(15)
        if IDLE_UNLOAD > 0 and _state["model"] is not None and not _state["busy"]:
            if time.time() - _state["last_used"] > IDLE_UNLOAD and _lock.acquire(
                blocking=False
            ):
                try:
                    _unload()
                finally:
                    _lock.release()


threading.Thread(target=_idle_watch, daemon=True).start()


class SynthRequest(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    cfg_value: float = Field(default=2.0, ge=0.5, le=5.0)
    inference_timesteps: int = Field(default=10, ge=2, le=50)
    seed: int | None = None
    reference_wav_b64: str | None = None  # controllable cloning (timbre)
    prompt_wav_b64: str | None = (
        None  # "ultimate" cloning: continuation from this clip ...
    )
    prompt_text: str | None = None  # ... with its exact transcript
    normalize: bool = False
    denoise: bool = False


@app.get("/health")
def health() -> dict:
    return {
        "ok": True,
        "model": HF_ID,
        "model_dir": str(MODEL_DIR),
        "model_present": _model_present(),
        "loaded": _state["model"] is not None,
        "busy": _state["busy"],
        "load_s": _state["load_s"],
        "idle_unload_s": IDLE_UNLOAD,
        "rss_mb": _rss_mb(),
        "memory": _memory(),
        "device": DEVICE,
        "lowmem": LOWMEM or None,
        "allow_download": ALLOW_DOWNLOAD,
        "last_error": _state["error"],
        **_vram(),
        **_versions(),
    }


@app.post("/load")
def load() -> dict:
    if not _lock.acquire(timeout=QUEUE_WAIT):
        raise HTTPException(429, "VoxCPM2 is busy")
    try:
        _need_room()
        _load()
        _state["last_used"] = time.time()
        return {"loaded": True, "load_s": _state["load_s"], "rss_mb": _rss_mb()}
    finally:
        _lock.release()


@app.post("/unload")
def unload() -> dict:
    if not _lock.acquire(timeout=60):
        raise HTTPException(429, "VoxCPM2 is busy")
    try:
        _unload()
        return {"loaded": False, "rss_mb": _rss_mb()}
    finally:
        _lock.release()


def _tmp_wav(b64: str | None, tmpdir: str, name: str) -> str | None:
    if not b64:
        return None
    p = Path(tmpdir) / name
    p.write_bytes(base64.b64decode(b64))
    return str(p)


def _release_cache() -> None:
    """Give unused blocks back after every line. Kept blocks grew to 4.9 GB on a 4 GB card, and Windows then moved part of the
    model to shared memory: 3.6 s instead of 1 s per step."""
    import torch

    if torch.cuda.is_available():
        torch.cuda.empty_cache()


def _speak(model, seed: int | None, kwargs: dict):  # type: ignore[no-untyped-def]
    if seed is not None:  # generate() has no seed argument; seed torch's global RNG
        import torch

        torch.manual_seed(seed)
    if LOWMEM:
        from lowmem import fit_buffer, generate_lowmem

        if DEVICE.startswith("cuda"):
            fit_buffer(model, len(kwargs["text"]), MAX_LENGTH)
        return generate_lowmem(model, **kwargs)  # streaming decode: smaller audio-decoder peak
    return model.generate(**kwargs)


@app.post("/synthesize")
def synthesize(req: SynthRequest) -> Response:
    import numpy as np
    import soundfile as sf

    if not _lock.acquire(timeout=QUEUE_WAIT):
        raise HTTPException(429, "VoxCPM2 is busy with another request")
    _state["busy"] = True
    try:
        was_loaded = _state["model"] is not None
        _need_room()
        model = _load()
        with tempfile.TemporaryDirectory() as td:
            kwargs: dict = {
                "text": req.text,
                "cfg_value": req.cfg_value,
                "inference_timesteps": req.inference_timesteps,
                "normalize": req.normalize,
                "denoise": req.denoise and DENOISER,
            }
            ref = _tmp_wav(req.reference_wav_b64, td, "ref.wav")
            prompt = _tmp_wav(req.prompt_wav_b64, td, "prompt.wav")
            if ref:
                kwargs["reference_wav_path"] = ref
            if prompt and req.prompt_text:
                kwargs["prompt_wav_path"] = prompt
                kwargs["prompt_text"] = req.prompt_text
            t = time.time()
            try:
                wav = _speak(model, req.seed, kwargs)
            except Exception as e:  # noqa: BLE001
                if type(e).__name__ != "OutOfMemoryError":
                    raise
                # Another program took memory of the card for a moment. Start clean once; the caller would go on with the slow CPU for a long time.
                e.__traceback__ = None  # it holds the tensors of the failed try
                model = None
                _unload()
                model = _load()
                wav = _speak(model, req.seed, kwargs)
            gen_s = time.time() - t
        sr = int(model.tts_model.sample_rate)
        wav = np.asarray(wav, dtype=np.float32).reshape(-1)
        buf = io.BytesIO()
        sf.write(buf, wav, sr, format="WAV", subtype="PCM_16")
        _state["error"] = None
        audio_s = len(wav) / sr
        return Response(
            buf.getvalue(),
            media_type="audio/wav",
            headers={
                "X-Gen-Seconds": f"{gen_s:.2f}",
                "X-Audio-Seconds": f"{audio_s:.2f}",
                "X-RTF": f"{gen_s / max(audio_s, 1e-6):.2f}",
                "X-RSS-MB": f"{_rss_mb():.0f}",
                "X-Load-Seconds": f"{0 if was_loaded else (_state['load_s'] or 0):.1f}",
                "X-Sample-Rate": str(sr),
            },
        )
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001 - report model errors to the caller
        _state["error"] = f"{type(e).__name__}: {str(e)[:300]}"
        raise HTTPException(500, _state["error"]) from e
    finally:
        _release_cache()
        _state["busy"] = False
        _state["last_used"] = time.time()
        _lock.release()


if (
    __name__ == "__main__"
):  # python server.py download  -> fetch the weights into VOXCPM_MODEL_DIR (explicit, opt-in)
    import sys

    if sys.argv[1:] == ["download"]:
        from huggingface_hub import snapshot_download

        MODEL_DIR.mkdir(parents=True, exist_ok=True)
        print("downloading", HF_ID, "->", MODEL_DIR, flush=True)
        snapshot_download(HF_ID, local_dir=str(MODEL_DIR))
        print("done; model present:", _model_present())
    else:
        print("usage: python server.py download")
