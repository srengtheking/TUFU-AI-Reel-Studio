"""Piper TTS: fast, local, CPU-only neural voices (https://github.com/OHF-Voice/piper1-gpl, GPL-3.0, PyPI ``piper-tts``).

Voices are small ONNX models (~60-80 MB for "medium") downloaded on request from the official voice repository
``rhasspy/piper-voices`` (pinned revision v1.0.0, paths and sizes from its ``voices.json``) into ``data/models/piper``.
Every voice has its own MODEL_CARD with the dataset licence; some are non-commercial (e.g. CC BY-NC-SA), so the
studio shows the card and never labels a voice as cleared for commercial use.

There is no Khmer Piper voice (checked voices.json on 2026-12-06: 190 voices, no ``km``); Khmer narration needs
Edge TTS, VoxCPM2 or uploaded audio.
"""

from __future__ import annotations

import json
import time
import wave
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ..config import Settings
from . import ProviderError

REPO = "https://huggingface.co/rhasspy/piper-voices/resolve/v1.0.0"
CATALOG_URL = f"{REPO}/voices.json"
DEFAULT_VOICE = "en_US-lessac-medium"
_loaded: dict[str, Any] = {}


def models_dir(settings: Settings) -> Path:
    return settings.data_dir / "models" / "piper"


def _module():
    try:
        import piper_tts as m  # piper-tts >= 1.9
    except ImportError:
        try:
            import piper as m  # type: ignore[no-redef]  # older piper-tts
        except ImportError:
            return None
    return m


def installed(settings: Settings) -> list[dict]:
    out = []
    d = models_dir(settings)
    for onnx in sorted(d.glob("*.onnx")) if d.exists() else []:
        cfg = onnx.with_suffix(".onnx.json")
        if not cfg.exists():
            continue
        try:
            meta = json.loads(cfg.read_text(encoding="utf-8"))
        except ValueError:
            continue
        card = onnx.with_name(onnx.stem + ".MODEL_CARD")
        lang = (meta.get("language") or {}).get("code") or onnx.stem.split("-")[0]
        out.append({"key": onnx.stem, "language": lang, "speakers": int(meta.get("num_speakers") or 1),
                    "sample_rate": (meta.get("audio") or {}).get("sample_rate"), "size_mb": round(onnx.stat().st_size / 1e6, 1),
                    "model_card": card.read_text(encoding="utf-8")[:2000] if card.exists() else ""})
    return out


def status(settings: Settings) -> dict:
    m = _module()
    voices = installed(settings)
    ready = bool(m) and bool(voices)
    reason = "" if ready else ("piper-tts is not installed" if not m else "No Piper voice downloaded yet (Voices page)")
    return {"installed": bool(m), "ready": ready, "reason": reason, "voices": [v["key"] for v in voices],
            "default": DEFAULT_VOICE, "khmer": False,
            "note": "Local CPU voices (English and 30+ other languages, no Khmer). Check each voice's MODEL_CARD licence."}


def catalog(settings: Settings, max_age: float = 86400.0) -> dict:
    """The official voices.json (cached a day). Keys like en_US-lessac-medium -> metadata incl. files and sizes."""
    import httpx

    d = models_dir(settings)
    d.mkdir(parents=True, exist_ok=True)
    cache = d / "voices.json"
    if cache.exists() and time.time() - cache.stat().st_mtime < max_age:
        try:
            return json.loads(cache.read_text(encoding="utf-8"))
        except ValueError:
            pass
    try:
        r = httpx.get(CATALOG_URL, follow_redirects=True, timeout=30)
        r.raise_for_status()
        data = r.json()
    except (httpx.HTTPError, ValueError) as e:
        if cache.exists():
            return json.loads(cache.read_text(encoding="utf-8"))
        raise ProviderError(f"Cannot load the Piper voice list ({e.__class__.__name__}); check the internet connection") from e
    tmp = cache.with_suffix(".part")
    tmp.write_text(json.dumps(data), encoding="utf-8")
    tmp.replace(cache)
    return data


def catalog_list(settings: Settings, lang_prefix: str = "") -> list[dict]:
    have = {v["key"] for v in installed(settings)}
    out = []
    for key, v in catalog(settings).items():
        code = (v.get("language") or {}).get("code", "")
        if lang_prefix and not code.lower().startswith(lang_prefix.lower()):
            continue
        onnx = next((f for f in (v.get("files") or {}) if f.endswith(".onnx")), "")
        size = (v.get("files") or {}).get(onnx, {}).get("size_bytes", 0)
        out.append({"key": key, "language": code, "name": v.get("name"), "quality": v.get("quality"),
                    "speakers": v.get("num_speakers", 1), "size_mb": round(size / 1e6, 1), "installed": key in have})
    return sorted(out, key=lambda x: (x["language"], x["name"] or "", x["quality"] or ""))


def download(settings: Settings, key: str, check: Callable[[], None] | None = None) -> dict:
    """Download one voice (.onnx, .onnx.json, MODEL_CARD) listed in the official catalog."""
    from ..net import download as fetch

    v = catalog(settings).get(key)
    if not v:
        raise ProviderError(f"'{key}' is not in the official Piper voice list")
    files: dict = v.get("files") or {}
    d = models_dir(settings)
    d.mkdir(parents=True, exist_ok=True)
    for rel, meta in files.items():
        name = Path(rel).name
        if name.endswith(".onnx"):
            dest = d / f"{key}.onnx"
        elif name.endswith(".onnx.json"):
            dest = d / f"{key}.onnx.json"
        elif name == "MODEL_CARD":
            dest = d / f"{key}.MODEL_CARD"
        else:
            continue
        size = int(meta.get("size_bytes") or 0)
        if dest.exists() and (not size or dest.stat().st_size == size):
            continue
        tmp = dest.with_name(dest.name + ".part")
        fetch(f"{REPO}/{rel}", tmp, limit_bytes=max(size, 1) + 1024 * 1024 if size else 200 * 1024 * 1024, deadline_s=900, check=check)
        if size and tmp.stat().st_size != size:
            tmp.unlink(missing_ok=True)
            raise ProviderError(f"Piper voice download incomplete ({name}); retry")
        tmp.replace(dest)
    return next(x for x in installed(settings) if x["key"] == key)


def _voice(settings: Settings, key: str):
    m = _module()
    if not m:
        raise ProviderError("Piper TTS is not installed (pip install piper-tts)")
    onnx = models_dir(settings) / f"{key}.onnx"
    if not onnx.exists() or not onnx.with_suffix(".onnx.json").exists():
        raise ProviderError(f"Piper voice '{key}' is not downloaded. Download it on the Voices page.")
    if key not in _loaded:
        _loaded.clear()  # keep one voice in memory
        _loaded[key] = m.PiperVoice.load(str(onnx))
    return m, _loaded[key]


def resolve_voice(settings: Settings, voice: str, lang: str) -> str:
    if lang == "km":
        raise ProviderError("Piper has no Khmer voice. Use Edge TTS, VoxCPM2 or upload narration audio for Khmer.")
    have = [v for v in installed(settings) if v["language"].lower().startswith(lang.lower())]
    if voice and any(v["key"] == voice for v in installed(settings)):
        return voice
    if have:
        return have[0]["key"]
    raise ProviderError(f"No Piper voice for '{lang}' is downloaded. Download one on the Voices page (e.g. {DEFAULT_VOICE}).")


def synthesize(settings: Settings, text: str, lang: str, voice: str, rate: int, path: Path,
               check: Callable[[], None] | None = None):  # type: ignore[no-untyped-def]
    """WAV narration + sentence timings (Piper yields one audio chunk per sentence)."""
    from ..media.captions import split_sentences
    from ..media.ffmpeg import media_info
    from .tts import TTSResult

    key = resolve_voice(settings, voice, lang)
    m, pv = _voice(settings, key)
    cfg = m.SynthesisConfig(length_scale=round(1.0 / max(0.5, 1 + rate / 100), 3))
    chunks = []
    rate_hz = None
    for chunk in pv.synthesize(text, syn_config=cfg):
        if check:
            check()
        rate_hz = chunk.sample_rate
        chunks.append(chunk.audio_int16_bytes)
    if not chunks or not rate_hz:
        raise ProviderError("Piper produced no audio for this text")
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate_hz)
        for b in chunks:
            w.writeframes(b)
    spans, t = [], 0.0
    for b in chunks:
        d = len(b) / 2 / rate_hz
        spans.append((t, t + d))
        t += d
    sents = split_sentences(text)
    sentences = [(a, b, s) for (a, b), s in zip(spans, sents, strict=False)] if len(sents) == len(spans) else []
    return TTSResult(path, media_info(path).duration, sentences, [])
