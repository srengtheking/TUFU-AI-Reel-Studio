"""Normalized AI provider inventory (read-only).

Every entry reports, in one shape, what the existing adapter says about itself:
capabilities, languages, where it runs, hardware needs, model/version, licence, and the
*actual* state (``ready`` / ``unavailable`` / ``disabled`` / ``error``) with the reason.

Nothing here loads a model, downloads weights or runs inference. Status calls are the
adapters' own (short network timeouts, cached where the adapter caches), run in parallel
and isolated so one broken provider never hides the others.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Literal

from ..config import Settings

State = Literal["ready", "unavailable", "disabled", "error"]

# Capability names used across the inventory (keep in sync with AI_ENGINE_GUIDE.md).
CAPABILITIES = (
    "text_generation", "story_generation", "image_generation", "video_generation", "speech_synthesis",
    "voice_cloning", "speech_recognition", "voice_cleaning", "emotion_recognition", "speaker_detection",
    "music_generation", "sound_effects", "lip_sync", "media_processing",
)


def _entry(key: str, label: str, capabilities: list[str], *, languages: list[str] | str, runs: str,
           hardware: str, license: str, state: State, reason: str = "", model: str = "",
           version: str = "", details: dict | None = None) -> dict:
    return {
        "key": key, "label": label, "capabilities": capabilities,
        "languages": languages, "runs": runs, "hardware": hardware, "license": license,
        "model": model, "version": version, "state": state, "available": state == "ready",
        "reason": reason, "details": details or {},
    }


def _ffmpeg(s: Settings) -> list[dict]:
    from ..media import ffmpeg

    tools = ffmpeg.available()
    ok = bool(tools.get("ffmpeg") and tools.get("ffprobe"))
    return [_entry("ffmpeg", "FFmpeg / ffprobe", ["media_processing"], languages="any", runs="local", hardware="CPU (NVENC when verified)",
                   license="LGPL/GPL (distribution build)", state="ready" if ok else "unavailable",
                   reason="" if ok else "ffmpeg or ffprobe not found on PATH", version=tools.get("ffmpeg") or "")]


def _text(s: Settings) -> list[dict]:
    from ..providers import llm, ollama

    o = ollama.status(s)
    st: State
    if not s.ollama_url:
        st, why = "disabled", "OLLAMA_URL is empty"
    elif not o.get("reachable"):
        st, why = "unavailable", f"Ollama not reachable ({o.get('error', 'no answer')})"
    elif not o.get("model_available"):
        st, why = "unavailable", f"model {s.ollama_model} is not pulled (pull it only with your approval)"
    else:
        st, why = "ready", ""
    out = [_entry("ollama", "Ollama (local LLM)", ["text_generation", "story_generation"], languages=["en", "km"], runs="local service",
                  hardware="CPU or GPU; RAM per model size", license="per model (see the model card in Ollama)", state=st, reason=why,
                  model=s.ollama_model, details={"khmer_model": o.get("model_km"), "khmer_model_available": o.get("model_km_available"),
                                                 "installed_models": o.get("models", [])})]
    gem = llm.status(s).get("gemini", {})
    out.append(_entry("gemini", "Google Gemini (your own key, optional)", ["text_generation", "story_generation"], languages=["en", "km"],
                      runs="online (user key)", hardware="none", license="Google API terms",
                      state="ready" if gem.get("configured") else "disabled",
                      reason="" if gem.get("configured") else "no Gemini key saved (optional)", model=gem.get("model", "")))
    return out


def _speech(s: Settings) -> list[dict]:
    from ..providers import piper, transcribe, voxcpm

    out: list[dict] = []
    try:
        import edge_tts  # noqa: F401

        edge_ok = True
    except ImportError:
        edge_ok = False
    out.append(_entry("edge_tts", "Edge TTS (online, unofficial)", ["speech_synthesis"], languages=["en", "km"], runs="online",
                      hardware="none (internet)", license="unofficial Microsoft Edge service",
                      state="ready" if edge_ok and s.edge_tts_enabled else "disabled",
                      reason="" if edge_ok and s.edge_tts_enabled else ("EDGE_TTS_ENABLED=false" if edge_ok else "edge-tts package not installed"),
                      details={"note": "Availability depends on the internet; not tested by this inventory."}))
    p = piper.status(s)
    out.append(_entry("piper", "Piper (local voices)", ["speech_synthesis"], languages=["en"], runs="local", hardware="CPU",
                      license="per voice MODEL_CARD", state="ready" if p.get("ready") else "unavailable", reason=p.get("reason", ""),
                      details={"voices": p.get("voices", []), "khmer": False}))
    v = voxcpm.status(s, timeout=1.0)
    out.append(_entry("voxcpm2", "VoxCPM2 (local voice design and authorised cloning)", ["speech_synthesis", "voice_cloning"],
                      languages=["en", "km"], runs="local service (compose profile voxcpm)", hardware="CPU (slow) or NVIDIA GPU; ~5 GB RAM",
                      license="Apache-2.0", state="ready" if v.get("ready") else ("disabled" if not v.get("enabled") else "unavailable"),
                      reason=v.get("reason", ""), model="openbmb/VoxCPM2",
                      details={"note": "Khmer listed by the model; quality is recorded in VOXCPM_VOICE_CLONE_TEST_REPORT.md."}))
    t = transcribe.status(s)
    ok = bool(t.get("ready"))
    out.append(_entry("whisper", "faster-whisper (speech recognition)", ["speech_recognition"], languages=["en", "km"], runs="local",
                      hardware="CPU int8 or GPU", license="MIT (weights per model)",
                      state="ready" if ok else ("disabled" if not t.get("enabled") else "unavailable"),
                      reason="" if ok else (t.get("reason") or "not ready"),
                      model=t.get("model") or "", details={"khmer_model": t.get("khmer_model"), "khmer_model_local": t.get("khmer_model_local")}))
    return out


def _voiceclean(s: Settings) -> list[dict]:
    from ..voiceclean import client

    h = client.status(s)
    if not h.get("reachable"):
        why = h.get("reason", "voice cleaner service not reachable")
        st: State = "disabled" if "not configured" in why else "unavailable"
        return [_entry("voiceclean", "Voice cleaner service", ["voice_cleaning", "speaker_detection", "emotion_recognition"], languages="any",
                       runs="local service (compose profile voiceclean)", hardware="CPU or NVIDIA GPU; ~4 GB RAM",
                       license="Demucs MIT, ECAPA/emotion Apache-2.0", state=st, reason=why)]
    dm, sp, em = h.get("demucs", {}), h.get("speaker_model", {}), h.get("emotion_model", {})
    dev = h.get("device", "")
    return [
        _entry("demucs", "Demucs voice cleaning", ["voice_cleaning"], languages="any", runs="local service", hardware=f"device: {dev}",
               license=dm.get("license", "MIT"), model=dm.get("model", ""), state="ready" if dm.get("present") else "unavailable",
               reason="" if dm.get("present") else "Demucs checkpoint not present"),
        _entry("ecapa", "SpeechBrain ECAPA speaker detection", ["speaker_detection"], languages="any", runs="local service",
               hardware=f"device: {dev}", license=sp.get("license", "Apache-2.0"), model=sp.get("model", ""),
               state="ready" if sp.get("present") else "unavailable", reason="" if sp.get("present") else "speaker model not present"),
        _entry("emotion", "Speech emotion recognition", ["emotion_recognition"], languages=["en"], runs="local service",
               hardware=f"device: {dev}", license=em.get("license", "Apache-2.0"), model=em.get("model", ""),
               state="ready" if em.get("present") else "unavailable", reason="" if em.get("present") else "emotion model not present",
               details={"trained_on": em.get("trained_on", ""), "note": "Khmer emotion results are reported separately in tests."}),
    ]


def _image(s: Settings) -> list[dict]:
    from ..providers import aiimage

    a = aiimage.status(s)
    return [_entry("ai_image", "Local AI image (ComfyUI or image service)", ["image_generation"], languages="prompt text",
                   runs="local service", hardware="CPU (slow) or NVIDIA GPU", license="per checkpoint",
                   state="ready" if a.get("ready") else "unavailable", reason="" if a.get("ready") else (a.get("reason") or "not set up"),
                   model=a.get("backend") or "", details={"comfyui_reachable": bool((a.get("comfyui") or {}).get("reachable"))})]


def _video(s: Settings) -> list[dict]:
    from .. import videogen

    out = []
    for p in videogen.status(s):
        st: State = "ready" if p["ready"] else ("unavailable" if not p["configured"] else "disabled")
        why = "" if p["ready"] else (p.get("reason") or ("disabled in settings" if not p["enabled"]
                                                         else "video generation disabled or no allowed (free) model"))
        out.append(_entry(f"video:{p['name']}", p["label"], ["video_generation"], languages="prompt text",
                          runs="local" if p.get("local_only") else f"{p.get('kind', 'api')} (free tier / user key)",
                          hardware="see VIDEO_MODEL_COMPATIBILITY.md", license=p.get("license") or "", state=st, reason=why,
                          details={"last_error": p.get("last_error", ""), "quota": p.get("quota", ""),
                                   "models": [m.get("id") for m in p.get("models", [])]}))
    return out


def _sound(s: Settings) -> list[dict]:
    from ..sound import models

    st = models.status(s)
    out = []
    for row in st["music"]:
        caps = ["music_generation"] + (["sound_effects"] if "sfx" in row.get("kind", "") else [])
        out.append(_entry(f"sound:{row['key']}", row["name"], caps, languages="any", runs="local",
                          hardware="NVIDIA GPU" if row.get("needs_gpu") else "CPU", license=row.get("licence", ""),
                          state="ready" if row["ready"] else "unavailable", reason=row.get("why_not", ""),
                          details={"status": row.get("status"), "selected": row.get("selected")}))
    for row in st["lipsync"]:
        if row["key"] == "none":
            continue
        out.append(_entry(f"lipsync:{row['key']}", row["name"], ["lip_sync"], languages="any", runs="local",
                          hardware="NVIDIA GPU" if row.get("needs_gpu") else "CPU", license=row.get("licence", ""),
                          state="ready" if row["ready"] else "unavailable", reason=row.get("why_not", ""),
                          details={"status": row.get("status"), "selected": row.get("selected")}))
    return out


SOURCES: dict[str, Callable[[Settings], list[dict]]] = {
    "media": _ffmpeg, "text": _text, "speech": _speech, "voiceclean": _voiceclean,
    "image": _image, "video": _video, "sound": _sound,
}


def _safe(name: str, fn: Callable[[Settings], list[dict]], s: Settings) -> list[dict]:
    try:
        return fn(s)
    except Exception as e:  # noqa: BLE001 - one broken adapter must not hide the others
        return [_entry(f"{name}:status", f"{name} status", [], languages="any", runs="?", hardware="?", license="",
                       state="error", reason=f"status check failed: {type(e).__name__}: {str(e)[:160]}")]


def inventory(settings: Settings, capability: str | None = None) -> dict[str, Any]:
    """All providers in one shape. ``capability`` filters to providers offering it."""
    started = time.monotonic()
    sources = dict(SOURCES)
    with ThreadPoolExecutor(max_workers=len(sources), thread_name_prefix="ai-status") as pool:
        futures = {name: pool.submit(_safe, name, fn, settings) for name, fn in sources.items()}
        providers = [p for name in sources for p in futures[name].result()]
    if capability:
        providers = [p for p in providers if capability in p["capabilities"]]
    from ..heavy import holder

    summary = {c: any(p["available"] for p in providers if c in p["capabilities"]) for c in CAPABILITIES}
    return {
        "providers": providers,
        "capabilities": summary if not capability else {capability: summary.get(capability, False)},
        "heavy_lock_holder": holder(settings) or None,
        "checked_in_ms": round((time.monotonic() - started) * 1000),
        "note": "States come from each adapter's own status check; 'ready' means configured and reachable, not live-tested here.",
    }
