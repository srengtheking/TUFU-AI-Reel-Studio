"""Hints from the sound of one finished take. They say what to listen to; none of them proves that a take is good or bad.

The limits were set outside almost all takes of the 25 characters of one real film (docs/KHMER_VOICE_CLONING_QUALITY.md)."""

from __future__ import annotations

from collections.abc import Sequence
from functools import lru_cache
from pathlib import Path

import numpy as np

from ..voiceclean import measure

CLIPPED = 0.0005  # share of samples stuck at the top of the wave
FLAT_ST = 2.2  # semitones the pitch moves in a line of 1.5 s or more; less sounds like a machine
MAN_LINE, WOMAN_LINE = 190, 175  # Hz; a line of a deep voice above, or of a high voice below, sounds like another person
AWAY_ST, AWAY_STRONG_ST = 5.5, 8.0  # a calm line, and one with a strong feeling, this far from the voice sounds like somebody else of the same sex
OFF_ST = 3.0  # and it must have left its own voice by so many semitones
TURN_AWAY_ST = 3.0  # the middle of three or more lines spoken together
OCTAVE_ST = 9.0  # lower than this is half the height, an error of the measurement
FAST = 10.0  # syllables a second, with the speed the film plays it


def pitch_track(x: np.ndarray) -> np.ndarray:
    """Pitch of the voiced parts, 20 ms apart (the YIN method).

    A plain autocorrelation took breath and consonants for a very high voice: short lines of a man measured 300 to 400 Hz that are spoken at 100 Hz."""
    sr, size, longest, shortest = measure.SR, 1024, measure.SR // 60, measure.SR // 450
    out = []
    loud = [measure.db(x[at : at + size]) for at in range(0, max(1, len(x) - size - longest), 320)]
    gate = max(-45.0, max(loud, default=-99.0) - 30)
    for n, level in enumerate(loud):
        frame = x[n * 320 : n * 320 + size + longest]
        if level < gate or len(frame) < size + longest:
            continue
        frame = frame - frame.mean()
        same = np.fft.irfft(np.fft.rfft(frame, 4096) * np.conj(np.fft.rfft(frame[:size], 4096)))[:longest]
        power = np.cumsum(np.r_[0.0, frame.astype(np.float64) ** 2])
        apart = power[size] + power[size : size + longest] - power[:longest] - 2 * same
        apart[0] = 0
        dip = apart * np.arange(longest) / np.maximum(np.cumsum(apart), 1e-9)
        low = np.flatnonzero(dip[shortest:] < 0.2)
        if len(low):
            lag = shortest + int(low[0])
            while lag + 1 < longest and dip[lag + 1] < dip[lag]:
                lag += 1
            out.append(sr / lag)
    return np.array(out)


def sound(x: np.ndarray) -> dict:
    """``x``: 16 kHz mono between -1 and 1."""
    peak = float(np.abs(x).max()) if len(x) else 0.0
    top = np.abs(x) >= 0.985 * peak
    held = float(np.mean(top[1:-1] & top[:-2] & top[2:])) if peak > 0.02 and len(x) > 3 else 0.0  # single peaks are normal, plateaus are not
    track = pitch_track(x)
    moves = None
    if len(track) >= 30:
        st = 12 * np.log2(track / np.median(track))
        st = st[np.abs(st) < 9]  # octave errors of the measurement
        moves = round(float(np.percentile(st, 90) - np.percentile(st, 10)), 2) if len(st) >= 25 else None
    return {"clipped": round(held, 5), "moves": moves, "hz": round(float(np.median(track)), 1) if len(track) >= 8 else None}


@lru_cache(maxsize=512)
def height(file: str, _changed: int) -> float | None:
    """Pitch of a recording in Hz."""
    return sound(measure.load(Path(file)))["hz"]


def strays(voice: float | None, line: float | None) -> float:
    """Semitones a deep voice went up, or a high voice went down, into the register of the other sex; otherwise 0. A deeper line of a man is no fault."""
    if not voice or not line:
        return 0.0
    far = 12 * float(np.log2(line / voice))
    if voice < WOMAN_LINE:
        return far if far > OFF_ST and line > MAN_LINE else 0.0
    return -far if -far > OFF_ST and line < WOMAN_LINE else 0.0


def drifts(facts: dict) -> bool:
    """The line left the usual height of its voice. The local voice program does this with about one line in seven of a deep voice."""
    voice, line = facts.get("voice_hz"), facts.get("hz")
    if not voice or not line:
        return False
    far = 12 * float(np.log2(line / voice))
    if voice < WOMAN_LINE:  # deeper is no fault of a deep voice, and the measurement is least certain there
        far = max(0.0, far)
    return abs(far) > (AWAY_STRONG_ST if facts.get("strong") else AWAY_ST)


def turn_away(voice: float | None, lines: Sequence[float | None]) -> float:
    """Semitones a whole turn stands beside its voice; otherwise 0. One line may rise with its feeling, all of them together are another person:
    a woman was 4.5 semitones too high for eight lines, as high as the friend she talked to, and every line alone was within the limit.
    A deeper line of a man is no fault, but three in a row were: 102 instead of 136 Hz, and the owner heard another man."""
    known = [x for x in lines if x]
    if not voice or len(known) < 3:
        return 0.0
    far = 12 * float(np.log2(np.median(known) / voice))
    if voice < WOMAN_LINE and far < -OCTAVE_ST:
        return 0.0  # half the height is a wrong measurement, not a deeper man
    return abs(far) if abs(far) > TURN_AWAY_ST else 0.0


def away(voice: float | None, line: float | None, strong: bool = False) -> float:
    """Semitones a line sounds like somebody else, of the other sex or of the same one; otherwise 0."""
    if drifts({"voice_hz": voice, "hz": line, "strong": strong}):
        return abs(12 * float(np.log2(line / voice)))
    return strays(voice, line)


def flags(facts: dict, seconds: float, syllables: int, tempo: float = 1.0) -> list[str]:
    found = []
    if facts.get("clipped", 0) > CLIPPED:
        found.append("distorted")
    if facts.get("moves") is not None and seconds >= 1.5 and facts["moves"] < FLAT_ST:
        found.append("flat")
    if strays(facts.get("voice_hz"), facts.get("hz")):
        found.append("register")
    elif drifts(facts):
        found.append("unsteady")
    if syllables >= 4 and seconds > 0 and syllables * max(1.0, tempo) / seconds > FAST:
        found.append("fast")
    return found
