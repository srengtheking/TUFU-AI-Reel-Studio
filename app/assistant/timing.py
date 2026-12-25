"""Places the finished takes of a film. Every line is spoken once, in order, near the moment it is seen."""

from __future__ import annotations

from collections.abc import Sequence
from typing import NamedTuple

import numpy as np

from ..media import khmer_dict

LEAD_S = 0.4  # a voice may start this much before the original. Subtitles read from the picture are no more exact than that
LATE_S = 0.4
CHAIN_S = 0.9  # a sentence cut into several subtitles is one breath of one person: its later parts may move this far
CHAIN_GAP_S = 0.5
RUN_S = 0.9  # and may end this much after it
SHORTEST_S = (
    1.5  # a single word needs this much, although the original "Emo?" took 0.3 s
)
GAP_S = 0.06
STEP_S = 0.05
MAX_TEMPO = 1.15
SLOWEST = 0.92
LIVELY = 6.6  # syllables a second. A recording that came out slower than this is played a little faster: the owner chose it by ear
LIVELIER = 1.08
TEMPOS = (1.0, 1.05, 1.1, MAX_TEMPO)
SKIPPED = 1000.0

SHIFTS = np.arange(-round(CHAIN_S / STEP_S), round(CHAIN_S / STEP_S) + 1) * STEP_S
SHIFT = np.repeat(SHIFTS, len(TEMPOS))
TEMPO = np.tile(np.array(TEMPOS), len(SHIFTS))
# Early speech is noticed sooner than late speech. Both are better than a rushed voice.
# Nobody sees a tenth of a second. A voice that goes on after the mouth has closed is seen, from about half a second (LATE_END).
UNSEEN_S = 0.1
LATE_END_S, LATE_END = 0.5, 1.5
STATE_COST = (
    np.where(SHIFT < 0, 1.5, 1.0) * (np.maximum(0.0, np.abs(SHIFT) - UNSEEN_S) / 0.4) ** 2
    + 0.02 * np.abs(SHIFT)
    + 0.6 * ((TEMPO - 1) / (MAX_TEMPO - 1)) ** 2
)


class Place(NamedTuple):
    start: float
    tempo: float


def arrange(
    lines: Sequence[tuple[float, float, float | None]],
    until: float = float("inf"),
    speakers: Sequence[object] = (),
    syllables: Sequence[int] = (),
) -> list[Place | None]:
    """``lines``: start, end and spoken seconds of each line, sorted by start. No take yet: the line keeps its own time.
    ``speakers``: who says each line, when known. ``syllables``: of each line, when a slow recording may be played a little faster.

    The best placement of the whole film: as many lines as possible, then the least moving and speeding. ``None`` means that a line
    does not fit whatever its neighbours do, so its text must become shorter. Nothing is ever cut.
    """
    costs: list[np.ndarray] = []
    froms: list[np.ndarray] = []
    before_cost, before_end = np.zeros(1), np.full(1, -np.inf)
    states = len(SHIFT) + 1  # the last one: not placed
    latest = -np.inf  # the end of every line so far in the film: a long one may reach over a short one into the third
    for i, (start, end, seconds) in enumerate(lines):
        begin = start + SHIFT
        if seconds is None:
            stop = np.full(len(SHIFT), end)
            cost = np.where((abs(SHIFT) < 1e-9) & (TEMPO == 1), 0.0, np.inf)
            need = 1.0
        else:
            stop = begin + seconds / TEMPO
            over = np.maximum(0.0, stop - end)
            allowed = max(RUN_S, start + SHORTEST_S - end)
            cost = STATE_COST + (over / RUN_S) ** 2 + LATE_END * (over > LATE_END_S)
            chained = (
                bool(speakers)
                and i > 0
                and speakers[i] == speakers[i - 1]
                and 0 <= start - lines[i - 1][1] <= CHAIN_GAP_S
            )
            lead, late = (CHAIN_S, CHAIN_S) if chained else (LEAD_S, LATE_S)
            cost = np.where(
                (SHIFT < -lead - 1e-6)
                | (SHIFT > late + 1e-6)
                | (over > allowed + 1e-6)
                | (begin < -1e-6)
                | (stop > until + 1e-6),
                np.inf,
                cost,
            )
            need = seconds / (end - start)
        # Two people who speak at once in the film may do so in the dub, no longer than there.
        overlap = max(0.0, latest - start) if i else 0.0
        latest = max(latest, end)
        order = np.argsort(before_end, kind="stable")
        ends, sofar = before_end[order], before_cost[order]
        least = np.minimum.accumulate(sofar)
        which = np.maximum.accumulate(
            np.where(sofar == least, np.arange(len(sofar)), 0)
        )
        found = (
            np.searchsorted(ends, begin + (overlap or -GAP_S) + 1e-6, side="right") - 1
        )
        ok = found >= 0
        total = np.where(ok, least[np.maximum(found, 0)], np.inf) + cost
        came = order[which[np.maximum(found, 0)]]
        best = int(np.argmin(before_cost))
        before_cost = np.append(total, before_cost[best] + SKIPPED - min(need, 20.0))
        # Room behind the lines before still belongs to them, also when this short one ends earlier.
        before_end = np.append(np.maximum(stop, before_end[came]), before_end[best])
        froms.append(np.append(came, best))
        costs.append(before_cost)
    out: list[Place | None] = [None] * len(lines)
    state = int(np.argmin(before_cost)) if len(lines) else 0
    for i in range(len(lines) - 1, -1, -1):
        if state < states - 1:
            out[i] = Place(
                round(max(0.0, lines[i][0] + float(SHIFT[state])), 3),
                float(TEMPO[state]),
            )
        state = int(froms[i][state])
    _calm(lines, out)
    if syllables:
        _liven(lines, syllables, out)
    return out


def paced(line) -> int:
    """Syllables of a spoken line. 0 for a recording a person supplied: nobody asked to play that one faster."""
    return 0 if line.recording else khmer_dict.syllables(line.text)


def _liven(lines: Sequence[tuple[float, float, float | None]], syllables: Sequence[int], out: list[Place | None]) -> None:
    """The voice model speaks the same words up to a fifth slower or faster by chance. Only shortens, so every line keeps its place."""
    for i, (place, (_, _, seconds), size) in enumerate(zip(out, lines, syllables, strict=True)):
        if place and seconds and size:
            wanted = LIVELY * seconds / size
            out[i] = Place(place.start, round(max(place.tempo, min(wanted, place.tempo * LIVELIER, MAX_TEMPO)), 3))


def _calm(lines: Sequence[tuple[float, float, float | None]], out: list[Place | None]) -> None:
    """A sentence that ends before the lips do is spoken a little slower, never past the original end or into the next voice."""
    following = float("inf")
    for i in range(len(lines) - 1, -1, -1):
        place, (_, end, seconds) = out[i], lines[i]
        if not place:
            continue
        room = min(end, following - GAP_S) - place.start
        if seconds and place.tempo == 1.0 and room > seconds:
            out[i] = Place(place.start, round(max(SLOWEST, seconds / room), 3))
        following = min(following, place.start)
