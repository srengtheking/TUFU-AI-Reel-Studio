"""How much is wrong with a finished take, seen from every side at once: the person, the pitch, the words, the end of the line and the speed.

One number for each side, about 1 where a listener starts to notice it (the limits are measured on one real film, see V7_REPORT.md). They help to
choose between takes of the same words. They do not prove that a take is good: natural Khmer is for a person to judge."""

from __future__ import annotations

import math

from . import take_check

NOTICED = 0.75  # one side this bad, or
TOGETHER = 1.1  # all of them together: worth speaking again
GAIN = 0.3  # a new take must be this much better altogether
WORSE = 0.25  # and on no side worse than this, unless that side is still
FINE = 0.4  # as good as nobody notices


def doubts(*, cosine: float | None, hz: float | None, voice_hz: float | None, match: float | None, off_end: float, tempo: float, syllables: int, rough: int) -> dict[str, float]:
    """``match``: share of the words speech recognition understood. ``off_end``: seconds the line ends after (or, below 0, before) the actor."""
    out = {"sound": float(rough)}
    if cosine is not None:
        out["voice"] = (0.62 - cosine) / 0.15
    if hz and voice_hz:
        far = 12 * math.log2(hz / voice_hz)
        # 4 semitones away is another person to a listener. Only a deep voice may sink a little further: there it sounds tired, not strange.
        out["pitch"] = ((-0.75 * far if far < 0 and voice_hz < take_check.WOMAN_LINE else abs(far)) - 2) / 2.6
    if match is not None:
        # Speech recognition guesses at single words. It still tells a clear one from a mumbled one, but it counts for less.
        out["words"] = (0.9 - match) / 0.4 * (1.0 if syllables >= 6 else 0.5)
    out["end"] = (abs(off_end) - 0.3) / 0.4 * (1.0 if off_end > 0 else 0.8)
    out["speed"] = (tempo - 1.05) / 0.1
    return {k: round(min(2.0, max(0.0, v)), 2) for k, v in out.items()}


def in_voice(hz: float | None, voice_hz: float | None) -> bool:
    """Near enough to the usual height of the voice, or not measurable: speaking it again would prove nothing."""
    return not hz or not voice_hz or doubts(cosine=None, hz=hz, voice_hz=voice_hz, match=None, off_end=0, tempo=1, syllables=9, rough=0)["pitch"] < NOTICED


def total(x: dict[str, float]) -> float:
    return sum(x.values())


def doubtful(x: dict[str, float]) -> bool:
    return max(x.values(), default=0.0) >= NOTICED or total(x) >= TOGETHER


def better(new: dict[str, float], old: dict[str, float]) -> bool:
    """Clearly better altogether and not worse on any side. A take is not exchanged for one with another fault, except when only half of
    everything is left, also of the worst fault: a voice like somebody else must not stay because the right one is a little lower."""
    if total(new) > total(old) - GAIN or new.get("sound", 0.0) > old.get("sound", 0.0):
        return False
    return all(v <= max(FINE, old.get(k, 0.0) + WORSE) for k, v in new.items()) or total(new) <= total(old) / 2 and max(new.values()) <= max(old.values()) / 2
