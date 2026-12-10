"""One inventory of every AI provider the studio knows, in one normalized shape.

Each entry reuses the provider's own ``status()`` function (no duplicate checks, no model loading, no downloads) and
reports: capabilities, languages, hardware needs, model/version, licence, actual availability and the failure reason.
A provider is ``available`` only when its own status says it is ready; nothing is assumed to work.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from dataclasses import asdict, dataclass, field
from typing import Any

from ..config import Settings

# Capability names used across the studio (frontend pickers and docs use the same words).
CAPABILITIES = (
    "text_generation", "story_generation", "image_generation", "video_generation", "speech_synthesis",
    "voice_cloning", "speech_recognition", "voice_cleaning", "emotion_recognition", "music_generation",
    "sound_effects", "lip_sync", "media_processing",
)


@dataclass(frozen=True)
class ProviderSpec:
    id: str
    label: str
    capabilities: tuple[str, ...]
    languages: tuple[str, ...]  # "*" = many languages; otherwise ISO codes the studio has verified or the provider lists
    hardware: str  # requirement in plain words
    license: str  # as far as known; "see model card" when it depends on the chosen weights
    runtime: str  # "local", "local-service" (compose profile), "online"
    status_fn: Callable[[Settings], Any] = field(repr=False, compare=False)
    normalize: Callable[[Any, Settings], dict] = field(repr=False, compare=False)


def _ready(d: dict, *keys: str) -> bool:
    return any(bool(d.get(k)) for k in keys)


def _ollama_norm(st: dict, s: Settings) -> dict:
    ok = bool(st.get("reachable") and st.get("model_available"))
    reason = "" if ok else (st.get("error") and f"Ollama not reachable at {st.get('url')} ({st.get('error')})") or (
        f"Model {st.get('model')} is not installed in Ollama (approve the download: ollama pull {st.get('model')})"
        if st.get("reachable") else f"Ollama not reachable at {st.get('url')}")
    return {"available": ok, "model": st.get("model"), "reason": reason,
            "detail": {"models_installed": st.get("models", []), "model_km": st.get("model_km"),
                       "model_km_available": st.get("model_km_available")}}


def _llm_norm(st: dict, s: Settings) -> dict:
    return {"available": bool(st.get("available")), "model": st.get("primary") or None, "reason": st.get("reason", ""),
            "detail": {"mode": st.get("mode"), "chain": st.get("chain", [])}}


def _generic(ready_keys: tuple[str, ...] = ("ready",), model_key: str = "model") -> Callable[[dict, Settings], dict]:
    def norm(st: dict, s: Settings) -> dict:
        ok = _ready(st, *ready_keys)
        return {"available": ok, "model": st.get(model_key) or st.get("model_id") or None,
                "version": st.get("version") or None,
                "reason": "" if ok else (st.get("reason") or st.get("why_not") or "not ready"),
                "detail": {k: v for k, v in st.items() if k not in ("reason",) and not isinstance(v, (dict, list))}}
    return norm


def _edge_status(s: Settings) -> dict:
    try:
        import edge_tts  # noqa: F401
    except ImportError:
        return {"ready": False, "reason": "edge-tts is not installed"}
    if not s.edge_tts_enabled:
        return {"ready": False, "reason": "Edge TTS is switched off (EDGE_TTS_ENABLED=false)"}
    return {"ready": True, "note": "Online, unofficial service: availability is only known when a voice is generated."}


def _ffmpeg_status(s: Settings) -> dict:
    from ..media import ffmpeg

    tools = ffmpeg.available()
    ok = bool(tools.get("ffmpeg") and tools.get("ffprobe"))
    return {"ready": ok, "version": tools.get("ffmpeg"), "reason": "" if ok else "ffmpeg/ffprobe not found on PATH"}


def _videogen_status(s: Settings) -> dict:
    from .. import videogen

    rows = videogen.status(s)
    ready = [r for r in rows if r["ready"]]
    reason = "" if ready else "; ".join(f"{r['label']}: {r['reason'] or 'disabled'}" for r in rows)[:500] or "no provider"
    return {"ready": bool(ready), "reason": reason, "providers": [
        {"name": r["name"], "ready": r["ready"], "reason": r["reason"], "license": r["license"], "local_only": r["local_only"]}
        for r in rows]}


def _videogen_norm(st: dict, s: Settings) -> dict:
    return {"available": st["ready"], "model": None, "reason": st["reason"], "detail": {"providers": st["providers"]}}


def _sound_rows(kind: str) -> Callable[[Settings], dict]:
    def fn(s: Settings) -> dict:
        from ..sound import models

        st = models.status(s)
        rows = st[kind]
        active = st["active_music" if kind == "music" else "active_lipsync"]
        row = next((r for r in rows if r["key"] == active), None)
        ok = bool(row and row["ready"] and active not in ("none",))
        return {"ready": ok, "model": active, "reason": "" if ok else ("; ".join(st["notes"]) or
                "no model installed and tested yet (needs the NVIDIA computer and download approval)"),
                "options": [{"key": r["key"], "ready": r["ready"], "why_not": r["why_not"]} for r in rows]}
    return fn


def _sound_norm(st: dict, s: Settings) -> dict:
    return {"available": st["ready"], "model": st["model"], "reason": st["reason"], "detail": {"options": st["options"]}}


def _lazy(module: str, attr: str = "status", **kw: Any) -> Callable[[Settings], Any]:
    def fn(s: Settings) -> Any:
        import importlib

        return getattr(importlib.import_module(module, __package__), attr)(s, **kw)
    return fn


REGISTRY: tuple[ProviderSpec, ...] = (
    ProviderSpec("ollama", "Ollama (local LLM)", ("text_generation", "story_generation"), ("en", "km"),
                 "CPU works (slow); 8 GB+ RAM for 3-4B models", "Engine MIT; model licence: see model card",
                 "local-service", _lazy("..providers.ollama"), _ollama_norm),
    ProviderSpec("text_ai", "Script writer chain (Gemini → Ollama)", ("story_generation",), ("en", "km"),
                 "depends on the chosen backend", "Gemini needs the owner's own free key; Ollama as above",
                 "local-service", _lazy("..providers.llm"), _llm_norm),
    ProviderSpec("edge_tts", "Edge TTS", ("speech_synthesis",), ("*",), "none (online)",
                 "Unofficial Microsoft online voices", "online", _edge_status, _generic()),
    ProviderSpec("piper", "Piper TTS", ("speech_synthesis",), ("en",), "CPU", "Engine MIT; per-voice MODEL_CARD",
                 "local", _lazy("..providers.piper"), _generic(model_key="default")),
    ProviderSpec("voxcpm2", "VoxCPM2", ("speech_synthesis", "voice_cloning"), ("en", "km"),
                 "CPU works (slow); ~5 GB model; GPU optional", "Apache-2.0 (OpenBMB)", "local-service",
                 _lazy("..providers.voxcpm", timeout=1.5), _generic()),
    ProviderSpec("whisper", "faster-whisper", ("speech_recognition",), ("en", "km"), "CPU int8 or NVIDIA GPU",
                 "MIT (library and Whisper weights); Khmer fine-tune: see SOURCE_MODEL_CARD", "local",
                 _lazy("..providers.transcribe"), _generic()),
    ProviderSpec("voice_cleaner", "AI Voice Cleaner (Demucs/DeepFilterNet/SpeechBrain)",
                 ("voice_cleaning", "emotion_recognition"), ("*",), "CPU works; GPU optional",
                 "See services/voiceclean (per-model licences)", "local-service",
                 _lazy("..voiceclean.client", timeout=1.5), _generic(("reachable",))),
    ProviderSpec("ai_image", "AI image (local service or ComfyUI)", ("image_generation",), ("*",),
                 "CPU works (slow); NVIDIA GPU recommended", "See model card of the installed checkpoint",
                 "local-service", _lazy("..providers.aiimage"), _generic(model_key="backend")),
    ProviderSpec("video_generation", "AI video generation", ("video_generation",), ("*",),
                 "free online quotas today; local models need an NVIDIA GPU", "Per provider/model (shown in detail)",
                 "online", _videogen_status, _videogen_norm),
    ProviderSpec("music", "Sound Director music", ("music_generation", "sound_effects"), ("*",),
                 "procedural synthesiser on CPU; neural models need an NVIDIA GPU", "Procedural: studio code",
                 "local", _sound_rows("music"), _sound_norm),
    ProviderSpec("lipsync", "Lip sync", ("lip_sync",), ("*",), "NVIDIA GPU", "See model card (none installed)",
                 "local", _sound_rows("lipsync"), _sound_norm),
    ProviderSpec("ffmpeg", "FFmpeg", ("media_processing",), ("*",), "CPU; NVENC when verified", "LGPL/GPL (distribution build)",
                 "local", _ffmpeg_status, _generic(model_key="version")),
)


def _one(spec: ProviderSpec, s: Settings) -> dict:
    t0 = time.monotonic()
    try:
        norm = spec.normalize(spec.status_fn(s), s)
    except Exception as e:  # noqa: BLE001 - one broken adapter must not hide the others
        norm = {"available": False, "reason": f"status check failed: {type(e).__name__}: {str(e)[:200]}"}
    base = {k: v for k, v in asdict(spec).items() if k not in ("status_fn", "normalize")}
    base["capabilities"], base["languages"] = list(spec.capabilities), list(spec.languages)
    return {**base, "available": bool(norm.get("available")), "model": norm.get("model"), "version": norm.get("version"),
            "reason": norm.get("reason") or "", "detail": norm.get("detail") or {},
            "checked_ms": round((time.monotonic() - t0) * 1000)}


def report(settings: Settings, *, capability: str | None = None, timeout: float = 6.0) -> list[dict]:
    """Status of every registered provider, checked in parallel; a check slower than ``timeout`` is reported as such."""
    specs = [p for p in REGISTRY if capability is None or capability in p.capabilities]
    out: list[dict] = []
    with ThreadPoolExecutor(max_workers=max(1, len(specs)), thread_name_prefix="ai-status") as pool:
        futures = [(spec, pool.submit(_one, spec, settings)) for spec in specs]
        deadline = time.monotonic() + timeout
        for spec, fut in futures:
            try:
                out.append(fut.result(timeout=max(0.05, deadline - time.monotonic())))
            except FutureTimeout:
                out.append({"id": spec.id, "label": spec.label, "capabilities": list(spec.capabilities),
                            "languages": list(spec.languages), "hardware": spec.hardware, "license": spec.license,
                            "runtime": spec.runtime, "available": False, "model": None, "version": None,
                            "reason": f"status check did not answer within {timeout:.0f} s", "detail": {}, "checked_ms": None})
    return out


def summary(rows: list[dict]) -> dict:
    caps = {c: [r["id"] for r in rows if c in r["capabilities"] and r["available"]] for c in CAPABILITIES}
    return {"available_capabilities": [c for c, ids in caps.items() if ids], "by_capability": caps,
            "missing_capabilities": [c for c, ids in caps.items() if not ids]}
