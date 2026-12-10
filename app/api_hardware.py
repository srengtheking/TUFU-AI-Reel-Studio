"""Hardware dashboard API: detection, hardware profile, model unloading, encode benchmark, storage and cleanup."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from . import hardware, storage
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


@router.get("/api/storage")
def storage_usage(refresh: bool = False) -> dict:
    return storage.usage(get_settings(), max_age=0 if refresh else 120)


class CleanupIn(BaseModel):
    dry_run: bool = True


@router.post("/api/storage/cleanup")
def storage_cleanup(b: CleanupIn) -> dict:
    """Only temporary files (> 24 h) and caches (> 14 days). Videos, uploads, characters, backups and models are kept."""
    return storage.cleanup(get_settings(), dry_run=b.dry_run)


@router.get("/api/ai/providers")
def ai_providers(capability: str | None = None) -> dict:
    """Every AI provider in one shape: capabilities, languages, hardware needs, licence, actual availability, reason.

    Checks reuse each provider's own status (no model loading or downloads) and run in parallel.
    """
    from .ai import registry

    if capability is not None and capability not in registry.CAPABILITIES:
        raise HTTPException(422, f"Unknown capability {capability!r}; use one of: {', '.join(registry.CAPABILITIES)}")
    rows = registry.report(get_settings(), capability=capability)
    return {"providers": rows, **registry.summary(rows)}
