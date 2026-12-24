"""How much is wrong with a finished take, seen from every side at once: the person, the pitch, the words, the end of the line and the speed.

One number for each side, about 1 where a listener starts to notice it (the limits are measured on one real film, see V7_REPORT.md). They help to
choose between takes of the same words. They do not prove that a take is good: natural Khmer is for a person to judge."""

from __future__ import annotations

import math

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
        out["pitch"] = ((far if far > 0 else -0.7 * far) - 2) / 3.5  # a voice that jumps up is noticed before one that sinks
    if match is not None:
        # Speech recognition guesses at single words. It still tells a clear one from a mumbled one, but it counts for less.
        out["words"] = (0.9 - match) / 0.4 * (1.0 if syllables >= 6 else 0.5)
    out["end"] = (abs(off_end) - 0.3) / 0.4 * (1.0 if off_end > 0 else 0.8)
    out["speed"] = (tempo - 1.05) / 0.1
    return {k: round(min(2.0, max(0.0, v)), 2) for k, v in out.items()}


def total(x: dict[str, float]) -> float:
    return sum(x.values())


def doubtful(x: dict[str, float]) -> bool:
    return max(x.values(), default=0.0) >= NOTICED or total(x) >= TOGETHER


def better(new: dict[str, float], old: dict[str, float]) -> bool:
    """Clearly better altogether and not worse on any side. A take is never exchanged for one with another fault."""
    return total(new) <= total(old) - GAIN and all(v <= max(FINE, old.get(k, 0.0) + WORSE) for k, v in new.items())
