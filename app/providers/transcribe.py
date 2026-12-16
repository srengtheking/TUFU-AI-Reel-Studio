"""Optional local transcription with faster-whisper (CPU int8 by default).

The package and the model are both opt-in: install ``requirements-ml.txt`` and set WHISPER_MODEL.
Model weights are only downloaded when WHISPER_ALLOW_DOWNLOAD=true; otherwise a model must already
exist in data/models.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Callable

from ..config import Settings
from . import ProviderError

log = logging.getLogger(__name__)

_model_cache: dict[str, object] = {}


def unload(settings: Settings) -> bool:
    """Free the Whisper models held by this process."""
    had = bool(_model_cache)
    _model_cache.clear()
    return had


def status(settings: Settings) -> dict:
    info: dict = {
        "model": settings.whisper_model or None,
        "khmer_model": settings.whisper_model_km or None,
        "khmer_model_local": bool(settings.whisper_model_km and (settings.models_dir / settings.whisper_model_km).is_dir()),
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
            broken = any(settings.models_dir.glob(f"models--Systran--faster-whisper-{settings.whisper_model}/snapshots/*/config.json"))
            info["reason"] = (
                "Model folder is incomplete (model.bin is missing). Run: python scripts/repair_model_links.py"
                if broken
                else "Model not present in data/models and WHISPER_ALLOW_DOWNLOAD is false"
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
        def build(device: str, compute: str):  # type: ignore[no-untyped-def]
            return WhisperModel(src, device=device, compute_type=compute, download_root=str(settings.models_dir),
                                local_files_only=not settings.whisper_allow_download)

        try:
            model = build(settings.whisper_device, settings.whisper_compute_type)
        except Exception as e:  # noqa: BLE001 - missing files / bad format / CUDA libraries missing
            if settings.whisper_device != "cpu" and settings.cpu_fallback:
                log.warning("Whisper on %s failed (%s); falling back to CPU int8", settings.whisper_device, str(e)[:160])
                try:
                    model = build("cpu", "int8")
                except Exception as e2:  # noqa: BLE001
                    raise ProviderError(f"Cannot load Whisper model '{name}': {e2.__class__.__name__}: {str(e2)[:160]}") from e2
            else:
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
    from ..heavy import heavy

    with heavy(settings, "Whisper transcription", check=check, uses="whisper"):
        return _transcribe(settings, audio, lang, progress, check)


def _transcribe(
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
    # Decode the 16 kHz mono WAV ourselves: avoids PyAV version incompatibilities inside faster-whisper.
    samples = _read_wav16k(audio)
    from .. import lexicon

    hint = {"initial_prompt": p} if (p := lexicon.whisper_prompt(settings, lang)) else {}  # your vocabulary
    km_ref = _km_model_ref(settings)
    if lang == "km" and km_ref:
        segments, info, detected = None, None, "km"  # user chose Khmer: skip the general model
    else:
        model = _load(settings, settings.whisper_model)
        segments, info = model.transcribe(samples, language=lang or None, vad_filter=True, word_timestamps=False, **hint)  # type: ignore[attr-defined]
        detected = getattr(info, "language", lang)
    from .. import languages

    if languages.is_disabled(detected) or languages.is_disabled(lang):
        raise ProviderError("Thai speech detected: Thai transcription and translation are not supported by TUFU AI Studio "
                            "(application language policy). Use a video in Khmer, English or another supported language.")
    used_model = settings.whisper_model
    if detected == "km" and km_ref:
        # A Khmer fine-tuned Whisper (CTranslate2 format) writes Khmer script; the general model romanises.
        # ``segments`` from the first call is lazy, so detection cost nothing extra. The fine-tune spends
        # roughly one token per byte of Khmer, so 30 s windows hit Whisper's 448-token limit and the text
        # is cut off; 6 s windows were best in our benchmark (CER 0.18 vs 0.73 at 30 s).
        km_model = _load(settings, km_ref)
        # No vocabulary prompt here: this model spends ~1 token per byte of Khmer, and a prompt would take tokens
        # from the 448-token window (the cause of the cut-off output measured before). Dictionary corrections
        # below still apply.
        segments, info = km_model.transcribe(  # type: ignore[attr-defined]
            samples, language="km", vad_filter=True, word_timestamps=False,
            chunk_length=settings.whisper_km_chunk,
        )
        used_model = settings.whisper_model_km
    out = []
    fixes = 0
    vocab = lexicon.entries(settings, detected) if detected in lexicon.LANGS else []
    total = max(1.0, float(getattr(info, "duration", 0) or 1))
    for seg in segments:
        if check:
            check()
        text = seg.text.strip()
        if used_model == settings.whisper_model_km and used_model:
            text = khmer_unspace(text)
        if vocab:
            text, hits = lexicon.correct(text, vocab)
            fixes += len(hits)
        out.append(
            {
                "start": round(seg.start, 2),
                "end": round(seg.end, 2),
                "text": text,
            }
        )
        if progress:
            progress(min(1.0, seg.end / total))
    notes: list[str] = []
    if fixes:
        notes.append(f"Your dictionary corrected {fixes} word(s) in the transcript.")
    from ..textcheck import loops

    looped = [x for x in out if loops(x["text"])]
    if looped:
        at = ", ".join(f"{int(x['start'] // 60)}:{int(x['start'] % 60):02d}" for x in looped[:5])
        notes.append(f"Repeated syllables at {at}: the recognizer looped there (often at the end of a clip). Check and edit those lines.")
    if used_model and used_model == settings.whisper_model_km:
        notes.append(
            f"Khmer transcript from '{used_model}'. In our tests about 1 in 5 characters was wrong on clean synthetic "
            "speech and about half on real read speech (similar-sounding spellings, names, numbers): review it in "
            "Language check, add recurring names to your dictionary, or paste the correct script to keep the timing."
        )
    if detected == "km" and out and khmer_ratio(" ".join(x["text"] for x in out)) < 0.5:
        notes.append(
            f"Whisper '{used_model}' returned Khmer speech mostly without Khmer script "
            "(romanized or unrelated text). Edit the transcript before using it as captions. "
            "(Whisper base and small were tested on Khmer and neither produced Khmer script.)"
        )
    return {"language": detected, "segments": out, "notes": notes, "model": used_model}


def _km_model_ref(settings: Settings) -> str:
    """WHISPER_MODEL_KM as a loadable reference: a folder under data/models, a path, or a HF repo id."""
    name = settings.whisper_model_km
    if not name:
        return ""
    local = settings.models_dir / name
    return str(local) if local.is_dir() else name


_KM = "[ក-៿᧠-᧿]"


def khmer_unspace(text: str) -> str:
    """Khmer is written without spaces between words. Word-spaced model output becomes zero-width
    spaces (invisible, but still line-break points for captions)."""
    import re

    # U+FFFD appears when a character's bytes are split across two decoding windows; drop it.
    text = text.replace("�", "")
    return re.sub(rf"(?<={_KM}) +(?={_KM})", "​", text)


def khmer_ratio(text: str) -> float:
    """Share of letters that are in the Khmer Unicode block (U+1780-U+17FF, U+19E0-U+19FF)."""

    def is_km(c: str) -> bool:
        return 0x1780 <= ord(c) <= 0x17FF or 0x19E0 <= ord(c) <= 0x19FF

    letters = [c for c in text if c.isalpha() or is_km(c)]
    if not letters:
        return 0.0
    km = sum(1 for c in letters if is_km(c))
    return km / len(letters)
