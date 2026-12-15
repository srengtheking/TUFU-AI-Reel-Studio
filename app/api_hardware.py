"""Hardware dashboard API: detection, hardware profile, model unloading, encode benchmark, storage and cleanup."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from . import hardware, hosthelper, storage
from .config import get_settings
from .repository import JobRepo

router = APIRouter()


@router.get("/api/hardware")
def hardware_report(deep: bool = False) -> dict:
    """CPU, RAM, GPU, CUDA (``deep=true`` runs the real CUDA test once), NVENC, disk, profile and AI queue."""
    s = get_settings()
    r = hardware.report(s, deep=deep)
    jobs, _ = JobRepo(s).list(limit=200, status="queued")
    running, _ = JobRepo(s).list(limit=20, status="running")
    r["queue"] = {
        "running": [
            {
                "id": j["id"],
                "kind": j["kind"],
                "title": j["title"],
                "progress": j["progress"],
                "message": j["message"],
            }
            for j in running
        ],
        "waiting": len(jobs),
    }
    try:
        from .providers import ollama

        import httpx

        st = ollama.status(s)
        loaded = []
        if st.get("reachable"):
            ps = httpx.get(s.ollama_url + "/api/ps", timeout=2.0).json()
            loaded = [
                {
                    "name": m.get("name"),
                    "size_gb": round((m.get("size") or 0) / 1024**3, 2),
                    "vram_gb": round((m.get("size_vram") or 0) / 1024**3, 2),
                }
                for m in ps.get("models") or []
            ]
        r["ollama"] = {
            "reachable": st.get("reachable"),
            "model": s.ollama_model,
            "loaded": loaded,
        }
        g = ollama.gpu_status(s)
        if g.get("reachable"):  # native Ollama for Windows (GPU) used for models the main Ollama lacks
            ps = httpx.get(g["url"] + "/api/ps", timeout=2.0).json()
            g["loaded"] = [
                {
                    "name": m.get("name"),
                    "size_gb": round((m.get("size") or 0) / 1024**3, 2),
                    "vram_gb": round((m.get("size_vram") or 0) / 1024**3, 2),
                }
                for m in ps.get("models") or []
            ]
            g["km_route"] = s.ollama_model_km if ollama.km_settings(s).ollama_url == g["url"] else ""
        r["ollama"]["gpu"] = g
    except Exception:  # noqa: BLE001
        r["ollama"] = {"reachable": False}
    return r


class ProfileIn(BaseModel):
    profile: str


@router.post("/api/hardware/profile")
def set_profile(b: ProfileIn) -> dict:
    s = get_settings()
    try:
        hardware.choose(s, b.profile)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    return hardware.profile(s)


@router.post("/api/hardware/unload")
def unload_models() -> dict:
    """Free RAM/VRAM: unload Ollama models, the image model and VoxCPM (each reloads on next use)."""
    s = get_settings()
    out: dict[str, object] = {}
    from .providers import imagegen, ollama, voxcpm

    for name, fn in (
        ("ollama", ollama.unload_models),
        ("imagegen", imagegen.unload),
        ("voxcpm", voxcpm.unload),
    ):
        try:
            out[name] = fn(s)
        except Exception as e:  # noqa: BLE001 - report each provider separately
            out[name] = f"error: {e}"
    return out


@router.post("/api/hardware/benchmark")
def benchmark(ollama: bool = False) -> dict:
    """Measured 5-second 1080x1920 encode with libx264 and, when it works, h264_nvenc; ``ollama=true`` adds a text
    speed test (waits for the heavy-AI lock)."""
    s = get_settings()
    results = hardware.benchmark_encode(s)
    if ollama:
        results.append(hardware.benchmark_ollama(s))
    return {"results": results, "nvenc": hardware.nvenc(s)}


@router.get("/api/local-ai")
def local_ai() -> dict:
    """ComfyUI and the image service on Windows: installed, running, and the last start or stop."""
    s = get_settings()
    return hosthelper.report(s) | {"jobs_running": JobRepo(s).list(limit=1, status="running")[1]}


class LocalAIIn(BaseModel):
    action: str = Field(pattern=r"^(start|stop)$")
    services: list[str] = Field(default=list(hosthelper.SERVICES), min_length=1, max_length=2)


@router.post("/api/local-ai", status_code=202)
def local_ai_run(b: LocalAIIn) -> dict:
    try:
        return hosthelper.request(get_settings(), b.action, b.services)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    except hosthelper.HelperError as e:
        raise HTTPException(409, str(e)) from e


@router.get("/api/storage")
def storage_usage(refresh: bool = False) -> dict:
    return storage.usage(get_settings(), max_age=0 if refresh else 120)


class CleanupIn(BaseModel):
    dry_run: bool = True


@router.post("/api/storage/cleanup")
def storage_cleanup(b: CleanupIn) -> dict:
    """Only temporary files (> 24 h) and caches (> 14 days). Videos, uploads, characters, backups and models are kept."""
    return storage.cleanup(get_settings(), dry_run=b.dry_run)
