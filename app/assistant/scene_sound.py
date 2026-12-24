"""How the original voices sit in the picture, and the same place for the Khmer ones.

Everything is measured in the separated dialogue of the film: how loud a line is compared with the others, and how long the room answers. These are estimates. A line without clear evidence keeps the plain sound."""

from __future__ import annotations

import wave
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np

SR = 16000
STEP = SR // 100
DEEP = 18.0  # dB under the words around it: breath, cloth and the room, not speech
NEVER = -30.0  # dBFS; louder sound of the dialogue track is always treated as speech
LOUDER, SOFTER, FOLLOW = 4.0, -6.0, 0.6  # limits in dB, and the share of the original difference that is taken over
HEARD, ROOM = (0.24, 0.27, 0.32, 0.37), (0.0, 0.2, 0.4, 0.8)  # what the meter says about known rooms (seconds); longer ones look the same to it
TAIL_DB = 12.0
SPARE, LONGEST_REST = 0.6, 1.2  # seconds: when a pause may grow, and by how much at most


@dataclass(frozen=True)
class Place:
    gain: float = 0.0  # dB against the usual level of a line
    room: float = 0.0  # seconds; 0 = leave the voice dry

    @property
    def plain(self) -> bool:
        return not self.room and abs(self.gain) < 0.5


def read(path: Path) -> np.ndarray:
    with wave.open(str(path), "rb") as w:
        assert w.getframerate() == SR and w.getnchannels() == 1
        return np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype(np.float32) / 32768


def levels(x: np.ndarray) -> np.ndarray:
    """dB of every 10 ms."""
    frames = x[: len(x) // STEP * STEP].reshape(-1, STEP)
    return 10 * np.log10((frames.astype(np.float64) ** 2).mean(axis=1) + 1e-9)


def _speech(level: np.ndarray) -> float | None:
    """Level of the words in a stretch of the dialogue track; none when nothing is said there."""
    if len(level) < 20 or level.max() < -45:
        return None
    heard = level[level > level.max() - 20]
    return float(10 * np.log10((10 ** (heard / 10)).mean()))


def pauses(level: np.ndarray, spans: Sequence[tuple[float, float]], shortest: float = 0.25) -> list[tuple[float, float]]:
    """Where the actors make no words, also inside and right beside a line.

    The separation hands breath and the quiet of the room to the dialogue track. Without them the dub fell into digital silence there."""
    usual = [x for a, b in spans if (x := _speech(level[int(a * 100) : int(b * 100)])) is not None]
    if not usual:
        return []
    limit = np.full(len(level), min(float(np.median(usual)) - DEEP, NEVER))
    for a, b in spans:  # a whispered line is compared with itself
        here = _speech(level[int(a * 100) : int(b * 100)])
        if here is not None:
            at = slice(max(0, int(a * 100) - 50), int(b * 100) + 50)
            limit[at] = np.minimum(limit[at], here - DEEP)
    wide = np.convolve(level > limit, np.ones(17), "same") > 0  # 80 ms beside every sound that may be a word
    edges = np.flatnonzero(np.diff(np.r_[1, wide, 1]))
    return [(a / 100, b / 100) for a, b in zip(edges[::2], edges[1::2], strict=False) if b - a >= shortest * 100]


def join(*lists: Sequence[tuple[float, float]]) -> list[tuple[float, float]]:
    out: list[tuple[float, float]] = []
    for a, b in sorted(x for group in lists for x in group):
        if out and a <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def decay(level: np.ndarray) -> float | None:
    """Reverberation in seconds from how sounds die away. None without enough endings to judge."""
    smooth = np.convolve(level, np.ones(3) / 3, "valid")
    slopes, at = [], 0
    while at < len(smooth) - 1:
        end = at
        while end + 1 < len(smooth) and smooth[end + 1] < smooth[end]:
            end += 1
        if end - at >= 5 and smooth[at] - smooth[end] >= TAIL_DB and smooth[at] > -45:
            slopes.append((smooth[at] - smooth[end]) / ((end - at) / 100))
        at = end + 1
    return 60 / float(np.median(slopes)) if len(slopes) >= 6 else None


def places(stem: np.ndarray, spans: Sequence[tuple[float, float]], groups: Sequence[tuple[int, int]]) -> list[Place]:
    """One place for every line. ``groups``: lines of one scene (first, stop); a room belongs to the scene and not to a single line.
    A scene with too few endings to judge gets the usual room of the film."""
    level = levels(stem)
    said = [_speech(level[int(a * 100) : int(b * 100)]) for a, b in spans]
    usual = float(np.median([x for x in said if x is not None])) if any(x is not None for x in said) else 0.0
    out: list[Place] = []
    answers = [decay(np.concatenate([np.r_[level[int(a * 100) : int((b + 0.4) * 100)], -90.0] for a, b in spans[first:stop]])) for first, stop in groups]
    known = [x for x in answers if x]
    for (first, stop), answer in zip(groups, answers, strict=True):
        answer = answer or (float(np.median(known)) if known else 0.0)
        room = float(np.interp(answer, HEARD, ROOM))
        for i in range(first, stop):
            here = said[i]
            gain = 0.0 if here is None else max(SOFTER, min(LOUDER, FOLLOW * (here - usual)))
            out.append(Place(round(gain, 1), round(room, 1) if room >= 0.1 else 0.0))
    return out


def holes(level: np.ndarray, shortest: float) -> list[tuple[float, float]]:
    """Pauses inside a sentence, in seconds of it. Its beginning and its end are not pauses."""
    if len(level) < 40:
        return []
    quiet = level < np.percentile(level, 95) - 22
    edges = np.flatnonzero(np.diff(np.r_[0, quiet, 0]))
    return [(float(a) / 100, float(b) / 100) for a, b in zip(edges[::2], edges[1::2], strict=True) if b - a >= shortest * 100 and a > 15 and b < len(level) - 15]


def rest(take: np.ndarray, actor: np.ndarray, spare: float) -> tuple[float, float] | None:
    """Where the Khmer sentence can wait as the actor does: the moment in the take, and how much longer its own pause becomes.

    ``take`` and ``actor``: levels of the sentence in both languages. ``spare``: seconds between the end of the Khmer and the end of the lips.
    Only a pause the take already has is made longer; a word is never cut open."""
    if spare < SPARE:
        return None
    best = None
    for a, b in holes(actor, 0.3):
        for c, d in holes(take, 0.08):
            apart = abs((a + b) / 2 / (len(actor) / 100) - (c + d) / 2 / (len(take) / 100))
            longer = min(b - a - (d - c), spare - 0.1, LONGEST_REST)
            if apart < 0.3 and longer >= 0.15 and (best is None or longer - apart > best[0]):
                best = longer - apart, (c + d) / 2, longer
    return (round(best[1], 2), round(best[2], 2)) if best else None


def wait(x: np.ndarray, at: float, longer: float, sr: int) -> np.ndarray:
    """The take with silence added in its pause, faded for 5 ms on both sides."""
    cut, fade = int(at * sr), int(0.005 * sr)
    before, after = x[:cut].copy(), x[cut:].copy()
    before[-fade:] *= np.linspace(1, 0, fade)
    after[:fade] *= np.linspace(0, 1, fade)
    return np.concatenate([before, np.zeros(int(longer * sr), x.dtype), after])


def put(x: np.ndarray, place: Place, sr: int) -> np.ndarray:
    """The take in its place. The words stay in front: the room is always quieter than the voice."""
    y = x.astype(np.float64)
    if place.room:
        n = int(place.room * sr)
        t = np.arange(n) / sr
        noise = np.random.default_rng(7).standard_normal(n) * 10 ** (-3 * t / place.room)
        noise[: int(0.012 * sr)] = 0  # the first answer comes from a wall and not from the mouth
        warm = np.convolve(noise, np.hanning(max(3, sr // 6000)), "same")  # walls swallow the highest sounds first
        warm /= np.sqrt((warm**2).sum())
        size = len(y) + n
        wet = np.fft.irfft(np.fft.rfft(y, size) * np.fft.rfft(warm, size), size)
        y = np.r_[y, np.zeros(n)] + wet * 10 ** ((-20 + 6 * min(1.0, place.room)) / 20)
        y = y[: len(x) + int(min(0.35, place.room) * sr)]
        y[-int(0.03 * sr) :] *= np.linspace(1, 0, int(0.03 * sr))
    return (y * 10 ** (place.gain / 20)).astype(np.float32)


def follows(d: np.ndarray, s: np.ndarray) -> tuple[float, float]:
    """How exactly and how loudly ``s`` is inside ``d``, a few milliseconds early or late."""
    size = 2 * len(s)
    cross = np.fft.irfft(np.fft.rfft(d, size) * np.conj(np.fft.rfft(s, size)), size)
    best = float(np.abs(np.r_[cross[:81], cross[-80:]]).max())
    own = float(s @ s)
    return best / (np.sqrt(own * float(d @ d)) + 1e-9), best / (own + 1e-9)


def check(dub: np.ndarray, film: np.ndarray, stem: np.ndarray, khmer: Sequence[tuple[float, float]], own: Sequence[tuple[float, float]],
          songs: Sequence[tuple[float, float]] = ()) -> dict:
    """The finished track against the film.

    ``quieter``: sound of the film that is missing although nobody speaks. ``unspoken``: the original speech was taken out and no Khmer replaces it.
    ``leaks``: words of the actors that are still in the track. Every pause is searched too: a pause at the wrong place is exactly how they get in.
    ``left_db``: how much of the original dialogue is left in the usual case. ``songs``: stretches without lines, where the film keeps its own sound."""
    n, half = min(len(dub), len(film), len(stem)), SR // 2
    quieter, unspoken, left, leaks = [], [], [], []
    for at in range(0, n - SR // 4 + 1, SR // 4):
        t = at / SR
        d, s = (x[at : at + SR // 4].astype(np.float64) for x in (dub, stem))
        if float(s @ s) > len(s) * 10 ** (NEVER / 10) and not any(a < t + 0.25 and b > t for a, b in songs):
            alike, share = follows(d, s)
            left.append(share)
            if alike > 0.5 and share > 0.25:
                leaks.append(round(t, 2))
    for at in range(0, n - half + 1, half):
        t = at / SR
        d, f, s = (x[at : at + half].astype(np.float64) for x in (dub, film, stem))
        loud = 10 * np.log10((f**2).mean() + 1e-9)
        if loud < -50 or any(a < t + 0.6 and b > t - 0.1 for a, b in khmer):
            continue
        if 10 * np.log10((d**2).mean() + 1e-9) - loud < -6:
            (quieter if any(a <= t + 0.1 and b >= t + 0.4 for a, b in own) or float(s @ s) < half * 10**-4 else unspoken).append(round(t, 1))
    return {"quieter": quieter, "unspoken": unspoken, "leaks": leaks, "left_db": round(20 * float(np.log10(max(1e-3, np.median(left)))), 1) if left else None}
