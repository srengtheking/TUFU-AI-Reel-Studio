"""Bounded, local review of a single cue from the selected episode track."""
import math
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

from pydantic import Field

from ..config import Settings
from ..heavy import heavy
from ..media.ffmpeg import media_info, run
from ..providers import ProviderError
from ..voiceclean import client, expressive
from .anime import Extract


class OriginalCue(Extract):
    start: float = Field(ge=0, lt=7200)
    end: float = Field(gt=0, le=7200)
    audio_index: int = Field(default=0, ge=0, le=63)
    analyze: bool = False


def review(settings: Settings, src: Path, cue: OriginalCue, take: Path | None = None) -> tuple[bytes, dict[str, str]]:
    length = cue.end - cue.start
    if not cue.authorized or not 0 < length <= 30:
        raise ProviderError("Confirm permission and select up to 30 seconds")
    root = settings.data_dir / "voiceclean"
    root.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=root) as directory:
        original = Path(directory) / "original.wav"
        run(["-ss", cue.start, "-i", src, "-map", f"0:a:{cue.audio_index}", "-t", length,
             "-ac", 1, "-ar", 16000, "-c:a", "pcm_s16le", original], timeout=30)
        duration = media_info(original).duration
        if duration <= 0 or duration < length - 0.1:
            raise ProviderError("Check the source track and dialogue times")
        headers: dict[str, str] = {}
        audio = original.read_bytes()
        if not settings.voice_cleaner_enabled or duration < 1 or not (cue.analyze or take):
            return audio, headers
        status = client.status(settings)
        relative = client.rel(settings, original)
        try:
            if take and settings.voice_speaker_selection_enabled and (status.get("speaker_model") or {}).get("present"):
                other = original.with_name("preview.wav")
                shutil.copyfile(take, other)
                with heavy(settings, "Compare dialogue", timeout=10, uses="voiceclean"):
                    result = client.call(settings, "/similarity", {"a": relative, "b": client.rel(settings, other)})
                score = float(result["cosine"])
                if math.isfinite(score) and -1 <= score <= 1:
                    headers["X-Speaker-Cosine"] = f"{score:.3f}"
            elif cue.analyze and settings.voice_auto_emotion_detection and (status.get("emotion_model") or {}).get("present"):
                with heavy(settings, "Estimate dialogue emotion", timeout=10, uses="voiceclean"):
                    result = client.call(settings, "/emotion", {"path": relative, "model": settings.voice_emotion_model,
                                                               "segments": [{"start": 0, "end": duration}]})
                label = expressive.summarize_emotion(result, "")["emotion"]
                headers["X-Delivery"] = label if label in expressive.EMOTION_CONTROL else "unknown"
        except (ProviderError, ValueError, TypeError, KeyError):
            # A failed optional measurement must not prevent listening.
            return audio, {}
        return audio, headers
