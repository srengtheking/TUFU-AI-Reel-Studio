"""Hardware dashboard API: detection, hardware profile, model unloading, encode benchmark, storage and cleanup."""

from __future__ import annotations

import time
from urllib.parse import urlparse

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from . import capacity, channels, hardware, hosthelper, production_modes, storage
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


_services: tuple[float, list[dict]] = (0.0, [])


def _where(url: str) -> str:
    host = urlparse(url).hostname or ""
    in_docker = hardware.docker_gpu()["in_docker"]
    if host in ("127.0.0.1", "localhost", "::1"):
        return "container" if in_docker else "windows"
    return "windows" if host == "host.docker.internal" else "container" if in_docker and "." not in host else "other"


def _ask(sid: str, url: str, path: str) -> dict:
    """One AI service: where it runs and which device it reports. ``device`` is None while it has not said (no model loaded)."""
    import httpx

    row: dict = {"id": sid, "where": _where(url), "running": False, "device": None}
    try:
        d = httpx.get(url + path, timeout=httpx.Timeout(4, connect=3)).json()
    except (httpx.HTTPError, ValueError):
        return row
    row["running"] = True
    if sid.startswith("ollama"):
        models = d.get("models") or []
        if models:
            row["device"] = "gpu" if any(m.get("size_vram") for m in models) else "cpu"
    elif sid == "comfyui":
        kinds = {str(x.get("type", "")).lower() for x in d.get("devices") or []}
        row["device"] = "gpu" if "cuda" in kinds else "cpu" if kinds else None
    elif d.get("device"):
        row["device"] = "gpu" if "cuda" in str(d["device"]).lower() else "cpu"
    return row


@router.get("/api/hardware/services")
def ai_services() -> dict:
    """Which AI service runs on Windows or in a container, and on which device. Asked in parallel, kept for 20 s."""
    global _services
    from concurrent.futures import ThreadPoolExecutor

    from .providers import imagegen, ollama, voxcpm

    if time.monotonic() - _services[0] < 20 and _services[1]:
        return {"services": _services[1]}
    s = get_settings()
    asks = [(i, u, p) for i, u, p in (
        ("ollama", s.ollama_url, "/api/ps"), ("ollama_gpu", ollama.gpu_url(s), "/api/ps"), ("imagegen", imagegen.base_url(s), "/health"),
        ("comfyui", s.comfyui_url, "/system_stats"), ("voxcpm", voxcpm.base_url(s), "/health"), ("voiceclean", s.voiceclean_url, "/health")) if u]
    with ThreadPoolExecutor(len(asks) or 1) as pool:
        rows = list(pool.map(lambda a: _ask(*a), asks))
    here = "container" if hardware.docker_gpu()["in_docker"] else "windows"
    if s.whisper_model or s.whisper_model_km:
        rows.append({"id": "whisper", "where": here, "running": True, "device": "gpu" if s.whisper_device.startswith("cuda") else "cpu"})
    rows.append({"id": "encoder", "where": here, "running": True, "device": "gpu" if hardware.encoder(s) == "h264_nvenc" else "cpu"})
    _services = (time.monotonic(), rows)
    return {"services": rows}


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
    """Free RAM/VRAM on Windows and in Docker: every AI service unloads its models (each reloads on next use)."""
    s = get_settings()
    out: dict[str, object] = {}
    from .providers import comfyui, imagegen, ollama, voxcpm
    from .voiceclean import client as voiceclean

    for name, fn in (
        ("ollama", ollama.unload_models),
        ("imagegen", imagegen.unload),
        ("voxcpm", voxcpm.unload),
        ("voiceclean", voiceclean.unload),
        ("comfyui", comfyui.unload),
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


@router.get("/api/capacity")
def production_capacity(reels: int = Query(3, ge=0, le=24), films: int = Query(0, ge=0, le=10), film_seconds: float = Query(15, ge=5, le=600),
                        clip_seconds: float = Query(5, ge=2, le=5), hours: float = Query(10, ge=1, le=24), review_minutes: float = Query(45, ge=5, le=600)) -> dict:
    """Does this day fit? Learned from finished jobs on this PC."""
    return capacity.day(get_settings(), reels, films, film_seconds, clip_seconds, hours, review_minutes)


@router.get("/api/production-modes")
def modes() -> list[dict]:
    return production_modes.modes(get_settings())


@router.get("/api/channels")
def channel_list() -> dict:
    s = get_settings()
    a = channels.active(s)
    return {"profiles": channels.profiles(s), "active": a.id if a else "", "presets": channels.presets()}


@router.post("/api/channels")
def channel_save(b: channels.Channel) -> channels.Channel:
    try:
        return channels.save(get_settings(), b)
    except KeyError as e:
        raise HTTPException(404, "Channel profile not found") from e
    except ValueError as e:
        raise HTTPException(422, str(e)) from e


class ActiveIn(BaseModel):
    id: str = Field(default="", max_length=32)


@router.put("/api/channels/active")
def channel_activate(b: ActiveIn) -> dict:
    try:
        p = channels.activate(get_settings(), b.id)
    except KeyError as e:
        raise HTTPException(404, "Channel profile not found") from e
    return {"active": p.id if p else ""}


@router.delete("/api/channels/{pid}")
def channel_delete(pid: str) -> dict:
    if not channels.delete(get_settings(), pid):
        raise HTTPException(404, "Channel profile not found")
    return {"deleted": True}


class CleanupIn(BaseModel):
    dry_run: bool = True


@router.post("/api/storage/cleanup")
def storage_cleanup(b: CleanupIn) -> dict:
    """Only temporary files (> 24 h) and caches (> 14 days). Videos, uploads, characters, backups and models are kept."""
    return storage.cleanup(get_settings(), dry_run=b.dry_run)
