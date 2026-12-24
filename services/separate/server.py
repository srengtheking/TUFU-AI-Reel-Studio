"""TUFU sound separation on Windows with the graphics card. The same model and the same calculation as ``/separate`` of
services/voiceclean, about seven times faster on an RTX 2050 than eight processor threads.

It works in the shared data folder like the container does, refuses anything outside, listens on this computer only and
downloads nothing. The studio goes back to the container when this program is off or fails.

Endpoints: GET /health, POST /separate {path, vocals, rest}, POST /unload."""

from __future__ import annotations

import gc
import os
import sys
import threading
import time
from pathlib import Path

if lib := os.getenv(
    "SEPARATE_LIB", ""
):  # demucs, einops and julius are plain Python: a folder is enough, nothing is installed
    sys.path.append(lib)

import numpy as np
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

DATA = Path(os.getenv("DATA_DIR", "data")).resolve()
MODEL = os.getenv("SEPARATE_MODEL", "htdemucs")
IDLE_UNLOAD = float(os.getenv("SEPARATE_IDLE_UNLOAD", "120"))
MIN_FREE_MB = 1200  # the model and one part of 50 s need 1.0 GB (measured)

app = FastAPI(title="TUFU sound separation")
_lock = threading.Lock()
_state: dict = {"model": None, "used": 0.0, "error": None}


def _path(p: str, must_exist: bool = True) -> Path:
    f = (DATA / p).resolve()
    if not f.is_relative_to(DATA / "voiceclean"):
        raise HTTPException(400, "path outside the voiceclean folder")
    if must_exist and not f.is_file():
        raise HTTPException(404, "file not found")
    return f


def _missing() -> str:
    """Why this program cannot work here, or nothing."""
    from importlib.util import find_spec

    if absent := [
        x
        for x in ("demucs", "einops", "julius", "soundfile", "torch")
        if find_spec(x) is None
    ]:
        return "Python packages missing: " + ", ".join(absent)
    import torch

    if not torch.cuda.is_available():
        return "no NVIDIA graphics card"
    cache = Path(os.getenv("HF_HOME", "")) / "hub"
    if not any(cache.glob("models--*demucs*/snapshots/*/*")):
        return "Demucs weights missing"
    return ""


def _load():  # type: ignore[no-untyped-def]
    if _state["model"] is None:
        import torch
        from demucs.pretrained import get_model

        if torch.cuda.mem_get_info()[0] / 1e6 < MIN_FREE_MB:
            raise HTTPException(503, "Not enough free graphics memory")
        model = get_model(MODEL)
        _state["model"] = (getattr(model, "models", None) or [model])[0].eval().cuda()
    return _state["model"]


def _free() -> bool:
    had, _state["model"] = _state["model"] is not None, None
    if had:
        import torch

        gc.collect()
        torch.cuda.empty_cache()
    return had


def _idle() -> None:
    while True:
        time.sleep(15)
        if (
            _state["model"] is not None
            and time.time() - _state["used"] > IDLE_UNLOAD
            and _lock.acquire(blocking=False)
        ):
            try:
                _free()
            finally:
                _lock.release()


threading.Thread(target=_idle, daemon=True).start()


class SeparateIn(BaseModel):
    path: str
    vocals: str
    rest: str


@app.get("/health")
def health() -> dict:
    reason = _missing()
    out: dict = {
        "status": "ok",
        "separate_ready": not reason,
        "reason": reason,
        "model": MODEL,
        "loaded": _state["model"] is not None,
        "error": _state["error"],
    }
    if not reason:
        import torch

        out |= {
            "device": torch.cuda.get_device_name(0),
            "vram_peak_mb": round(torch.cuda.max_memory_reserved() / 1e6),
        }
    return out


@app.post("/unload")
def unload() -> dict:
    with _lock:
        return {"unloaded": _free()}


@app.post("/separate")
def separate(b: SeparateIn) -> dict:
    src, vocals_to, rest_to = (
        _path(b.path),
        _path(b.vocals, False),
        _path(b.rest, False),
    )
    if reason := _missing():
        raise HTTPException(503, reason)
    import soundfile as sf
    import torch
    from demucs.apply import apply_model

    with _lock:
        started = time.time()
        try:
            model = _load()
            data, sr = sf.read(src, dtype="float32", always_2d=True)
            if sr != model.samplerate or data.shape[1] != 2:
                raise HTTPException(422, f"Expected {model.samplerate} Hz stereo")
            wav = torch.from_numpy(np.ascontiguousarray(data.T))
            ref = wav.mean(0)
            mean, std = ref.mean(), ref.std() + 1e-8
            with torch.inference_mode():
                stems = apply_model(
                    model,
                    ((wav - mean) / std)[None].cuda(),
                    device="cuda",
                    split=True,
                    overlap=0.25,
                    shifts=0,
                    progress=False,
                )[0]
            stems = (stems * std + mean).cpu()
            vocals = stems[model.sources.index("vocals")]
            for target, sound in (
                (vocals_to, vocals),
                (rest_to, stems.sum(0) - vocals),
            ):
                sf.write(target, sound.T.numpy(), sr, subtype="FLOAT")
            _state["error"] = None
        except HTTPException:
            raise
        except Exception as e:
            _state["error"] = type(e).__name__
            _free()  # after "out of memory" the next user of the card gets it back
            raise HTTPException(500, f"separation failed ({type(e).__name__})") from e
        finally:
            _state["used"] = time.time()
    return {
        "sample_rate": sr,
        "model": MODEL,
        "device": "cuda",
        "seconds": round(time.time() - started, 2),
    }
