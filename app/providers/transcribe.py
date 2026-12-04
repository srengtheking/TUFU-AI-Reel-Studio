"""Optional local transcription with faster-whisper (CPU int8 by default).

The package and the model are both opt-in: install ``requirements-ml.txt`` and set WHISPER_MODEL.
Model weights are only downloaded when WHISPER_ALLOW_DOWNLOAD=true; otherwise a model must already
exist in data/models.
"""

from __future__ import annotations

from pathlib import Path
from typing import Callable

from ..config import Settings
from . import ProviderError

_model_cache: dict[str, object] = {}


def status(settings: Settings) -> dict:
    info: dict = {
        "model": settings.whisper_model or None,
        "khmer_model": settings.whisper_model_km or None,
        "installed": False,
        "enabled": bool(settings.whisper_model),
    }
    try:
        import faster_whisper  # noqa: F401

        info["installed"] = True
    except ImportError:
        info["reason"] = (
            "faster-whisper not installed (pip install -r requirements-ml.txt or build with INSTALL_ML=true)"
        )
        return info
    if not settings.whisper_model:
        info["reason"] = "Set WHISPER_MODEL (e.g. base, small) to enable transcription"
    else:
        local = _local_model_dir(settings)
        info["downloaded"] = local is not None
        info["allow_download"] = settings.whisper_allow_download
        if local is None and not settings.whisper_allow_download:
            info["reason"] = (
                "Model not present in data/models and WHISPER_ALLOW_DOWNLOAD is false"
            )
    info["ready"] = (
        info["installed"]
        and info["enabled"]
        and (info.get("downloaded") or settings.whisper_allow_download)
    )
    return info


def _local_model_dir(settings: Settings) -> Path | None:
    name = settings.whisper_model
    for cand in (
        settings.models_dir / f"faster-whisper-{name}",
        settings.models_dir / name,
    ):
        if (cand / "model.bin").exists():
            return cand
    # Hugging Face cache layout (download_root=models_dir, or an older models_dir/hub).
    for root in (settings.models_dir, settings.models_dir / "hub"):
        if root.exists():
            for p in root.glob(
                f"models--Systran--faster-whisper-{name}/snapshots/*/model.bin"
            ):
                return p.parent
    return None


def _load(settings: Settings, name: str):  # type: ignore[no-untyped-def]
    """Load (and cache) a faster-whisper model by size name, local folder, or Hugging Face repo id."""
    from faster_whisper import WhisperModel

    key = f"{name}|{settings.whisper_device}|{settings.whisper_compute_type}"
    model = _model_cache.get(key)
    if model is None:
        if Path(name).is_dir():
            src = name
        elif "/" in name:  # Hugging Face repo id with a CTranslate2 model
            src = name
        else:
            local = _local_model_dir(settings) if name == settings.whisper_model else None
            src = str(local) if local else name
        try:
            model = WhisperModel(
                src,
                device=settings.whisper_device,
                compute_type=settings.whisper_compute_type,
                download_root=str(settings.models_dir),
                local_files_only=not settings.whisper_allow_download,
            )
        except Exception as e:  # noqa: BLE001 - missing files / bad format
            raise ProviderError(f"Cannot load Whisper model '{name}': {e.__class__.__name__}: {str(e)[:160]}") from e
        _model_cache[key] = model
    return model


def _read_wav16k(path: Path):  # type: ignore[no-untyped-def]
    import wave

    import numpy as np

    with wave.open(str(path), "rb") as w:
        if w.getframerate() != 16000 or w.getnchannels() != 1 or w.getsampwidth() != 2:
            raise ProviderError("Transcription expects 16 kHz mono 16-bit WAV")
        data = w.readframes(w.getnframes())
    return np.frombuffer(data, dtype=np.int16).astype(np.float32) / 32768.0


def transcribe(
    settings: Settings,
    audio: Path,
    lang: str | None,
    progress: Callable[[float], None] | None = None,
    check: Callable[[], None] | None = None,
) -> dict:
    st = status(settings)
    if not st.get("ready"):
        raise ProviderError(
            f"Transcription unavailable: {st.get('reason', 'not configured')}"
        )
    model = _load(settings, settings.whisper_model)
    # Decode the 16 kHz mono WAV ourselves: avoids PyAV version incompatibilities inside faster-whisper.
    samples = _read_wav16k(audio)
    segments, info = model.transcribe(samples, language=lang or None, vad_filter=True, word_timestamps=False)  # type: ignore[attr-defined]
    detected = getattr(info, "language", lang)
    used_model = settings.whisper_model
    if detected == "km" and settings.whisper_model_km:
        # A Khmer fine-tuned Whisper (CTranslate2 format) writes Khmer script; the general model often
        # romanises. ``segments`` from the first call is lazy, so detection cost nothing extra.
        km_model = _load(settings, settings.whisper_model_km)
        segments, info = km_model.transcribe(samples, language="km", vad_filter=True, word_timestamps=False)  # type: ignore[attr-defined]
        used_model = settings.whisper_model_km
    out = []
    total = max(1.0, float(getattr(info, "duration", 0) or 1))
    for seg in segments:
        if check:
            check()
        out.append(
            {
                "start": round(seg.start, 2),
                "end": round(seg.end, 2),
                "text": seg.text.strip(),
            }
        )
        if progress:
            progress(min(1.0, seg.end / total))
    notes: list[str] = []
    if detected == "km" and out and khmer_ratio(" ".join(x["text"] for x in out)) < 0.5:
        notes.append(
            f"Whisper '{used_model}' returned Khmer speech mostly without Khmer script "
            "(romanized or unrelated text). Edit the transcript before using it as captions. "
            "(Whisper base and small were tested on Khmer and neither produced Khmer script.)"
        )
    return {"language": detected, "segments": out, "notes": notes, "model": used_model}


def khmer_ratio(text: str) -> float:
    """Share of letters that are in the Khmer Unicode block (U+1780-U+17FF, U+19E0-U+19FF)."""

    def is_km(c: str) -> bool:
        return 0x1780 <= ord(c) <= 0x17FF or 0x19E0 <= ord(c) <= 0x19FF

    letters = [c for c in text if c.isalpha() or is_km(c)]
    if not letters:
        return 0.0
    km = sum(1 for c in letters if is_km(c))
    return km / len(letters)
