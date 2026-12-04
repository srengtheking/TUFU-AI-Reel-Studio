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
    hub = settings.models_dir / "hub"
    if hub.exists():
        for p in hub.glob(
            f"models--Systran--faster-whisper-{name}/snapshots/*/model.bin"
        ):
            return p.parent
    return None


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
    from faster_whisper import WhisperModel

    key = f"{settings.whisper_model}|{settings.whisper_device}|{settings.whisper_compute_type}"
    model = _model_cache.get(key)
    if model is None:
        local = _local_model_dir(settings)
        model = WhisperModel(
            str(local) if local else settings.whisper_model,
            device=settings.whisper_device,
            compute_type=settings.whisper_compute_type,
            download_root=str(settings.models_dir),
            local_files_only=not settings.whisper_allow_download,
        )
        _model_cache[key] = model
    segments, info = model.transcribe(str(audio), language=lang or None, vad_filter=True, word_timestamps=False)  # type: ignore[attr-defined]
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
    return {"language": getattr(info, "language", lang), "segments": out}
