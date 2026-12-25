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
BANDS = ((100, 300), (300, 2000), (2000, 4000), (4000, 7500))  # Hz; the second one is the reference
TONE_SHARE, TONE_MOST = 0.6, 4.0  # share of the original difference that is taken over, and its limit in dB
PHONE_DB, PHONE_MOST = -10.0, -15.0  # both ends of the voice missing at once: a telephone or a loudspeaker
CENTRE_DB, PAN_MOST = 1.5, 6.0  # a smaller difference between left and right is no place
CLEAR_DB, DUCK_MOST = 6.0, 3.0  # a voice this much over the music needs no help; and the most the music gives way
SPARE, LONGEST_REST = 0.6, 1.2  # seconds: when a pause may grow, and by how much at most


@dataclass(frozen=True)
class Place:
    gain: float = 0.0  # dB against the usual level of a line
    room: float = 0.0  # seconds; 0 = leave the voice dry
    tone: tuple[float, float, float] = (0.0, 0.0, 0.0)  # dB for the low, upper and highest part of the voice
    far: float = 0.0  # 0 = in front of the microphone, 1 = across the room
    pan: float = 0.0  # dB between left and right, plus = left

    @property
    def plain(self) -> bool:
        return not self.room and abs(self.gain) < 0.5 and max(map(abs, self.tone)) < 0.5 and self.far < 0.1 and not self.pan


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


def colour(x: np.ndarray) -> np.ndarray | None:
    """Low, upper and highest part of a voice in dB against its middle. None for a line too short or too quiet to say."""
    if len(x) < SR * 0.4 or float((x.astype(np.float64) ** 2).mean()) < 10**-4.2:
        return None
    power = np.abs(np.fft.rfft(x * np.hanning(len(x)))) ** 2
    f = np.fft.rfftfreq(len(x), 1 / SR)
    low, middle, upper, top = (10 * np.log10(power[(f >= a) & (f < b)].sum() + 1e-12) for a, b in BANDS)
    return np.array([low - middle, upper - middle, top - middle])


def tones(stem: np.ndarray, spans: Sequence[tuple[float, float]], groups: Sequence[tuple[int, int]], who: Sequence[object]) -> tuple[list[tuple[float, float, float]], list[float]]:
    """How a scene colours its voices, and how dull each line is, in dB.

    Every line is compared with the usual sound of the same person: a deep voice is not a dull room. What most lines of a scene share is the scene."""
    found = [colour(stem[int(a * SR) : int(b * SR)]) for a, b in spans]
    usual: dict[object, np.ndarray] = {}
    for person in set(who):
        mine = [c for c, w in zip(found, who, strict=True) if w == person and c is not None]
        if len(mine) >= 4:
            usual[person] = np.median(mine, axis=0)
    apart = [c - usual[w] if c is not None and w in usual else None for c, w in zip(found, who, strict=True)]
    tone: list[tuple[float, float, float]] = []
    for first, stop in groups:
        here = [x for x in apart[first:stop] if x is not None]
        # A telephone keeps the middle of the voice, and nobody says a single word through it: two lines of the same person at least.
        phone = [x is not None and x[0] < PHONE_DB and x[2] < PHONE_DB and x[1] > PHONE_DB / 2 for x in apart[first:stop]]
        calls = [w for w, x in zip(who[first:stop], phone, strict=True) if x]
        shared = np.clip(TONE_SHARE * np.median(here, axis=0), -TONE_MOST, TONE_MOST) if len(here) >= 3 else np.zeros(3)
        for i in range(first, stop):
            x = apart[i]
            mine = shared
            if x is not None and phone[i - first] and calls.count(who[i]) >= 2:
                mine = np.maximum([x[0], x[1], x[2]], PHONE_MOST)
            tone.append((round(float(mine[0]), 1), round(float(min(TONE_MOST, mine[1])), 1), round(float(mine[2]), 1)))
    return tone, [0.0 if x is None else float(x[2]) for x in apart]


def sides(film: np.ndarray, stem: np.ndarray, spans: Sequence[tuple[float, float]]) -> list[float]:
    """Where the film puts each voice, in dB between left and right. ``film``: two channels as 16-bit numbers, as long as the stem.

    The separated voice is looked for in both channels, so music on one side does not count. Dialogue is mostly in the centre."""
    out = []
    for a, b in spans:
        s = stem[int(a * SR) : int(b * SR)].astype(np.float64)
        part = np.asarray(film[int(a * SR) : int(b * SR)], dtype=np.float64) / 32768
        n = min(len(s), len(part))
        own = float(s[:n] @ s[:n])
        if n < SR // 5 or own / n < 10**-4.2:
            out.append(0.0)
            continue
        left, right = (max(1e-3, float(part[:n, k] @ s[:n]) / own) for k in (0, 1))
        apart = 20 * float(np.log10(left / right))
        out.append(round(max(-PAN_MOST, min(PAN_MOST, apart)), 1) if abs(apart) >= CENTRE_DB else 0.0)
    return out


def ducking(voice: np.ndarray, music: np.ndarray, spans: Sequence[tuple[float, float]]) -> list[float]:
    """dB the music gives way under each line: only where it would cover the words, and never more than ``DUCK_MOST``.

    Both are 16 kHz mono as they will be mixed. Lowering the music under every line was heard as holes in the film."""
    out = []
    for a, b in spans:
        v, m = _speech(levels(voice[int(a * SR) : int(b * SR)])), levels(music[int(a * SR) : int(b * SR)])
        if v is None or not len(m):
            out.append(0.0)
            continue
        over = v - 10 * float(np.log10((10 ** (m / 10)).mean()))
        out.append(round(min(DUCK_MOST, max(0.0, CLEAR_DB - over)), 1))
    return out


def places(stem: np.ndarray, spans: Sequence[tuple[float, float]], groups: Sequence[tuple[int, int]], who: Sequence[object] = (), film: np.ndarray | None = None) -> list[Place]:
    """One place for every line. ``groups``: lines of one scene (first, stop); a room belongs to the scene and not to a single line.
    A scene with too few endings to judge gets the usual room of the film. ``who``: the speaker of each line, for the tone and the distance."""
    tone, dull = tones(stem, spans, groups, who) if who else ([(0.0, 0.0, 0.0)] * len(spans), [0.0] * len(spans))
    pan = sides(film, stem, spans) if film is not None else [0.0] * len(spans)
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
            # Quieter AND duller than this person's usual line, in a room that answers: further away. A soft word close by is not dull.
            far = 0.0 if here is None or room < 0.1 or spans[i][1] - spans[i][0] < 0.8 else max(0.0, min(1.0, (usual - here - 3) / 9)) * max(0.0, min(1.0, -dull[i] / 6))
            out.append(Place(round(gain, 1), round(room, 1) if room >= 0.1 else 0.0, tone[i], round(far, 1), pan[i]))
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


def rests(take: np.ndarray, actor: np.ndarray, spare: float, commas: Sequence[float] = ()) -> list[tuple[float, float]]:
    """Like ``rest`` for every pause of the actor, longest first, in the same order in both languages.

    ``commas``: where the text has a comma, as a share of the line. A fast voice runs over them with a dip of a few hundredths;
    only right there such a dip counts as a pause, because elsewhere it is the closed mouth of a consonant."""
    if spare < SPARE:
        return []
    left, pairs = spare - 0.1, []
    mine = holes(take, 0.08)
    for at in (x * len(take) / 100 for x in commas):
        near = [(c, d) for c, d in holes(take, 0.04) if abs((c + d) / 2 - at) <= 0.15]
        if near and not any(abs((c + d) / 2 - at) <= 0.3 for c, d in mine):
            mine.append(min(near, key=lambda x: abs((x[0] + x[1]) / 2 - at)))
    for a, b in sorted(holes(actor, 0.3), key=lambda x: x[0] - x[1]):
        best = None
        for c, d in mine:
            if any((c - y) * (a - x) <= 0 for x, y, _, _ in pairs):  # used already, or it would cross another pause
                continue
            apart = abs((a + b) / 2 / (len(actor) / 100) - (c + d) / 2 / (len(take) / 100))
            longer = min(b - a - (d - c), left, LONGEST_REST)
            if apart < 0.3 and longer >= 0.15 and (best is None or longer - apart > best[0]):
                best = longer - apart, c, (c + d) / 2, longer
        if best:
            pairs.append((a, best[1], best[2], best[3]))
            left -= best[3]
    return sorted((round(at, 2), round(longer, 2)) for _, _, at, longer in pairs)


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
    low, upper, top = place.tone
    top -= 3 * place.far  # air and cloth take the highest sounds first
    if max(abs(low), abs(upper), abs(top)) >= 0.5:
        spectrum = np.fft.rfft(y, len(y) + sr // 20)
        f = np.maximum(20, np.fft.rfftfreq(len(y) + sr // 20, 1 / sr))
        # A telephone ends steeply; a room only leans.
        edge = 2.0 if min(low, top) < PHONE_DB else 1.0
        curve = np.interp(np.log2(f), np.log2([90, 220, 450, 1600, 2800, 5200, 9000]), [edge * low, low, 0, 0, upper, top, edge * top])
        y = np.fft.irfft(spectrum * 10 ** (curve / 20), len(y) + sr // 20)[: len(y)]
    if place.room:
        n = int(place.room * sr)
        t = np.arange(n) / sr
        noise = np.random.default_rng(7).standard_normal(n) * 10 ** (-3 * t / place.room)
        noise[: int(0.012 * sr)] = 0  # the first answer comes from a wall and not from the mouth
        warm = np.convolve(noise, np.hanning(max(3, sr // 6000)), "same")  # walls swallow the highest sounds first
        warm /= np.sqrt((warm**2).sum())
        size = len(y) + n
        wet = np.fft.irfft(np.fft.rfft(y, size) * np.fft.rfft(warm, size), size)
        y = np.r_[y, np.zeros(n)] + wet * 10 ** ((-20 + 6 * min(1.0, place.room) + 5 * place.far) / 20)
        y = y[: len(x) + int(min(0.35, place.room) * sr)]
        y[-int(0.03 * sr) :] *= np.linspace(1, 0, int(0.03 * sr))
    return (y * 10 ** (place.gain / 20)).astype(np.float32)


def stereo(x: np.ndarray, pan: float) -> np.ndarray:
    """Two channels of a voice that does not stand in the centre; equally loud wherever it stands."""
    left, right = 10 ** (pan / 40), 10 ** (-pan / 40)
    even = np.sqrt(2 / (left**2 + right**2))
    return np.stack([x * left * even, x * right * even], axis=1).astype(np.float32)


def repaired(own: Sequence[tuple[float, float]], found: dict, stem: np.ndarray, khmer: Sequence[tuple[float, float]], end: float) -> list[tuple[float, float]]:
    """The stretches with the film's own sound after the check of the finished track: without the places where an actor was still heard, and with
    the places where sound of the film was missing although no word is said there."""
    out = list(own)
    for at in found.get("quieter") or []:
        a, b = max(0.0, at - 0.15), min(end, at + 0.65)
        if levels(stem[int(a * SR) : int(b * SR)]).max(initial=-90) < NEVER and not any(x < b and y > a for x, y in khmer):
            out = join(out, [(a, b)])
    for at in found.get("leaks") or []:
        a, b = at - 0.15, at + 0.4
        out = [part for x, y in out for part in ((x, min(y, a)), (max(x, b), y)) if part[1] - part[0] >= 0.2]
    return out


def traces(own: Sequence[tuple[float, float]], found: dict) -> list[tuple[float, float]]:
    """Where an actor is still heard although the film does not play its own sound: the separation left a trace of the voice in the music."""
    return join([(max(0.0, at - 0.05), at + 0.3) for at in found.get("leaks") or [] if not any(a < at + 0.25 and b > at for a, b in own)])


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

    ``quieter``: sound of the film that is missing although nobody speaks. The last syllable of an actor is no sound that is missing. ``unspoken``: the original speech was taken out and no Khmer replaces it.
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
            inside = [(max(a + 0.06, t), min(b - 0.06, t + 0.5)) for a, b in own if b > t and a < t + 0.5]
            if inside and any(y - x >= 0.2 for x, y in inside):  # judged where the film keeps its own sound, not where a voice was taken out beside it
                x, y = (int((v - t) * SR) for v in max(inside, key=lambda p: p[1] - p[0]))
                if 10 * np.log10((d[x:y] ** 2).mean() + 1e-9) - 10 * np.log10((f[x:y] ** 2).mean() + 1e-9) >= -6:
                    continue
            (quieter if any(a <= t + 0.1 and b >= t + 0.4 for a, b in own) or float(s @ s) < half * 10**-4 else unspoken).append(round(t, 1))
    return {"quieter": quieter, "unspoken": unspoken, "leaks": leaks, "left_db": round(20 * float(np.log10(max(1e-3, np.median(left)))), 1) if left else None}
