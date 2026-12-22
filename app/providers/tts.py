"""Text-to-speech adapters.

* ``edge`` — Microsoft Edge online voices through the unofficial ``edge-tts`` package (internet required,
  not a guaranteed service). Provides sentence boundary timing used for caption sync.
* ``upload`` — user supplied narration audio (handled by the renderer).
* ``none`` — no narration.
No offline Khmer TTS is bundled: none has been verified for this project.
"""

from __future__ import annotations

import asyncio
import hashlib
import time
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path

from ..config import Settings
from . import ProviderError

TTS_ATTEMPTS = 3
stop_check: ContextVar[Callable[[], None] | None] = ContextVar("tts_stop_check", default=None)  # asked between two tries


class Refused(ProviderError):
    """The service answered that it does not want more requests (not a request that simply hangs)."""


SHORT_ATTEMPTS = 6  # for one sentence: a try costs little
TTS_BACKOFF = 2.0  # seconds, multiplied by the attempt number

VOICES: dict[str, list[dict[str, str]]] = {
    "en": [
        {"id": "en-US-AriaNeural", "label": "Aria (US, female)"},
        {"id": "en-US-GuyNeural", "label": "Guy (US, male)"},
        {"id": "en-US-JennyNeural", "label": "Jenny (US, female)"},
        {"id": "en-US-AndrewNeural", "label": "Andrew (US, male)"},
        {"id": "en-GB-SoniaNeural", "label": "Sonia (UK, female)"},
        {"id": "en-GB-RyanNeural", "label": "Ryan (UK, male)"},
        {"id": "en-AU-NatashaNeural", "label": "Natasha (AU, female)"},
    ],
    "km": [
        {"id": "km-KH-SreymomNeural", "label": "ស្រីមុំ Sreymom (female)"},
        {"id": "km-KH-PisethNeural", "label": "ពិសិដ្ឋ Piseth (male)"},
    ],
    # Used by the AI Video Translator (dubbing). Same unofficial online Edge TTS service.
    "vi": [{"id": "vi-VN-HoaiMyNeural", "label": "HoaiMy (female)"}, {"id": "vi-VN-NamMinhNeural", "label": "NamMinh (male)"}],
    "zh": [{"id": "zh-CN-XiaoxiaoNeural", "label": "Xiaoxiao (female)"}, {"id": "zh-CN-YunxiNeural", "label": "Yunxi (male)"}],
    "ja": [{"id": "ja-JP-NanamiNeural", "label": "Nanami (female)"}, {"id": "ja-JP-KeitaNeural", "label": "Keita (male)"}],
    "ko": [{"id": "ko-KR-SunHiNeural", "label": "SunHi (female)"}, {"id": "ko-KR-InJoonNeural", "label": "InJoon (male)"}],
    "fr": [{"id": "fr-FR-DeniseNeural", "label": "Denise (female)"}, {"id": "fr-FR-HenriNeural", "label": "Henri (male)"}],
    "es": [{"id": "es-ES-ElviraNeural", "label": "Elvira (female)"}, {"id": "es-ES-AlvaroNeural", "label": "Alvaro (male)"}],
    "id": [{"id": "id-ID-GadisNeural", "label": "Gadis (female)"}, {"id": "id-ID-ArdiNeural", "label": "Ardi (male)"}],
}


def default_voice(lang: str) -> str:
    return VOICES.get(lang, VOICES["en"])[0]["id"]


def valid_voice(voice: str, lang: str) -> str:
    ids = {v["id"] for v in VOICES.get(lang, [])}
    return voice if voice in ids else default_voice(lang)


@dataclass
class TTSResult:
    path: Path
    duration: float
    sentences: list[tuple[float, float, str]] = field(
        default_factory=list
    )  # (start, end, text) seconds
    # Word (English) / phrase (Khmer) boundaries aligned to the original text, when available
    words: list[tuple[float, float, str]] = field(default_factory=list)


async def _edge(
    text: str, voice: str, rate: int, path: Path, pitch: int = 0
) -> list[tuple[float, float, str]]:
    import edge_tts

    comm = edge_tts.Communicate(
        text, voice, rate=f"{rate:+d}%", pitch=f"{pitch:+d}Hz", boundary="WordBoundary"
    )
    sentences: list[tuple[float, float, str]] = []
    with path.open("wb") as f:
        async for chunk in comm.stream():
            if chunk["type"] == "audio":
                f.write(chunk["data"])
            elif chunk["type"] in ("SentenceBoundary", "WordBoundary"):
                start = chunk["offset"] / 1e7
                sentences.append(
                    (start, start + chunk["duration"] / 1e7, chunk["text"])
                )
    return sentences


def synthesize(
    settings: Settings, text: str, lang: str, voice: str, rate: int, path: Path, pitch: int = 0
) -> TTSResult:
    """Edge TTS. ``pitch`` in Hz (-40..+40) lets characters that share one of the two Khmer voices sound different."""
    if not settings.edge_tts_enabled:
        raise ProviderError(
            "Online Edge TTS is disabled (EDGE_TTS_ENABLED=false). Choose 'No voice' or upload narration audio."
        )
    voice = valid_voice(voice, lang)
    sentences: list[tuple[float, float, str]] = []
    # Measured on Khmer film lines: a good request answers within 8 s, others hang without an error until the library's own minute is over.
    patience = 15 + len(text) / 8
    attempts = max(TTS_ATTEMPTS, SHORT_ATTEMPTS) if len(text) <= 200 else TTS_ATTEMPTS

    async def speak() -> list[tuple[float, float, str]]:
        return await asyncio.wait_for(_edge(text, voice, rate, path, max(-40, min(40, int(pitch)))), patience)

    for attempt in range(1, attempts + 1):
        try:
            sentences = asyncio.run(speak())
            if path.exists() and path.stat().st_size >= 500:
                break
        except ImportError as e:
            raise ProviderError("edge-tts is not installed") from e
        except Exception as e:  # noqa: BLE001 - network/service errors vary
            path.unlink(missing_ok=True)
            if attempt == attempts:
                raise (Refused if getattr(e, "status", 0) in (403, 429) else ProviderError)(
                    f"Edge TTS failed after {attempts} attempts ({type(e).__name__}: {str(e)[:150]}). It needs "
                    "internet access and is an unofficial service. Retry, choose 'No voice', or upload your own narration audio."
                ) from e
        if check := stop_check.get():
            check()
        time.sleep(TTS_BACKOFF * attempt)  # transient drops are common on this unofficial service
    if not path.exists() or path.stat().st_size < 500:
        path.unlink(missing_ok=True)
        raise ProviderError(
            "Edge TTS returned no audio. Retry or upload narration audio."
        )
    from ..media.ffmpeg import media_info

    duration = media_info(path).duration
    from ..media.captions import align_words, split_sentences

    words = align_words(text, sentences) or []
    if words:  # derive sentence spans from the aligned words (keeps the existing sentence-based path)
        sents, cur = [], []
        for w in words:
            cur.append(w)
            if w[2].rstrip("\"')»”").endswith((".", "!", "?", "។", "៕")):
                sents.append((cur[0][0], cur[-1][1], " ".join(x[2] for x in cur)))
                cur = []
        if cur:
            sents.append((cur[0][0], cur[-1][1], " ".join(x[2] for x in cur)))
        sentences = sents
    elif sentences and len(split_sentences(text)) == 1:
        sentences = [(sentences[0][0], sentences[-1][1], text)]  # unaligned: one span for the whole text
    else:
        sentences = []  # proportional fallback
    return TTSResult(path, duration, sentences, words)


def preview(settings: Settings, text: str, lang: str, voice: str, rate: int, pitch: int = 0) -> Path:
    voice = valid_voice(voice, lang)
    key = hashlib.sha256(f"{voice}|{rate}|{pitch}|{text}".encode()).hexdigest()[:32]
    out = settings.cache_dir / f"tts-{key}.mp3"
    if not out.exists():
        tmp = out.with_suffix(".part")
        synthesize(settings, text, lang, voice, rate, tmp, pitch)
        tmp.replace(out)
    return out
