"""One person speaks the neighbouring lines of a scene in one go, and the recording is cut into the lines again.

Spoken line by line, a voice starts anew every time. In a blind test of one scene the owner preferred the same voice model speaking everything
a person says in one go, although speech recognition understood that version least. Off unless DUB_WHOLE_TURNS is set."""

from __future__ import annotations

import math
import re
from collections.abc import Sequence
from typing import TYPE_CHECKING

import numpy as np

from ..media import khmer_dict
from .timing import LEAD_S, MAX_TEMPO, RUN_S, SHORTEST_S
from .voice_director import control

if TYPE_CHECKING:
    from .anime import Line

LOUD = {"shouting", "whispering", "crying"}  # another voice, not another mood
APART_S = 20.0  # what a person says after a longer silence is a new moment
MOST_SYLLABLES = 90  # about 25 seconds: longer requests tire the voice model
PAUSE_S = 0.05  # shorter gaps belong to a word
GOOD_PAUSE_S = 0.6
EARLY_RATE = 5.8  # syllables a second; a line with fewer for its time is over before the lips. Found 30 of 34 such lines in two episodes
SHORT_LINE = 4  # so few syllables gain nothing from a slower voice and are harder to understand
EDGE_S = 0.03, 0.06  # kept before and behind the words of a line that is cut out
SPARE_S = 0.5  # what a long line mostly finds beside itself
GIVEN = ("turn", "part", "turn_emotion", "turn_room", "slow")  # everything give_turns writes: without "slow" the render spoke those lines again
END = "។?!៖…"


def give_turns(lines: Sequence[Line]) -> None:
    """Fills ``turn`` (the texts that are spoken together) and ``part`` (which of them this line is).

    A line that would end before the lips do is spoken with a calmer sample, together with other such lines.
    One tone for the turn: the acting most of its words ask for. A shout, a whisper and the owner's own description stay by themselves."""
    open_groups: dict[tuple, list[Line]] = {}
    done: list[list[Line]] = []
    ordered = sorted(lines, key=lambda x: x.start)
    # The longest recording ``timing.arrange`` can place: from a little before the original to a little after it at the highest speed, and not far into the next line.
    room = {id(a): min(MAX_TEMPO * (LEAD_S + max(a.end - a.start + RUN_S, SHORTEST_S)), MAX_TEMPO * (max(a.end, b) - a.start) + SPARE_S)
            for a, b in zip(ordered, [*(x.start for x in ordered[1:]), math.inf], strict=True)}
    for line in ordered:
        line.turn, line.part, line.turn_emotion, line.turn_room = (), 0, "", ()
        size = khmer_dict.syllables(line.text)
        line.slow = bool(line.preset and not line.recording) and SHORT_LINE < size < EARLY_RATE * (line.end - line.start)
        # A line somebody asked to hear again is spoken by itself; the others keep their recording.
        if line.recording or not line.preset or not line.cue_id or line.generation:
            continue
        acting = control(line.delivery, "voxcpm", line.emotion, line.rate).emotion
        apart = tuple(sorted(LOUD & set(line.delivery.styles))) if line.delivery else ()
        key = (line.character_id, line.preset, line.character_generation, line.emotion, apart, line.slow)
        group = open_groups.get(key)
        if group and line.start - group[-1].end <= APART_S and size + sum(khmer_dict.syllables(x.text) for x in group) <= MOST_SYLLABLES:
            group.append(line)
        else:
            open_groups[key] = [line]
            done.append(open_groups[key])
        line.turn_emotion = acting
    for group in done:
        if len(group) > 1:
            texts = tuple(x.text for x in group)
            words: dict[str, int] = {}
            for line in group:
                words[line.turn_emotion] = words.get(line.turn_emotion, 0) + khmer_dict.syllables(line.text)
            tone = max(words, key=lambda x: words[x])
            for n, line in enumerate(group):
                line.turn, line.part, line.turn_emotion, line.turn_room = texts, n, tone, tuple(room[id(x)] for x in group)


def too_long(cuts: Sequence[Sequence[float]], room: Sequence[float]) -> list[int]:
    """The lines whose recording is longer than the longest one that finds a place in the film."""
    return [i for i, ((a, b), free) in enumerate(zip(cuts, room, strict=False)) if b - a + sum(EDGE_S) > free]


def joined(texts: Sequence[str]) -> str:
    """One text with a pause the model can hear behind every line."""
    return " ".join(t if (t := x.strip()) and t[-1] in END else t + "។" for x in texts)


def commas(text: str) -> list[float]:
    """Where a comma or a full stop stands, as a share of the syllables. A space does not count: it also stands inside names (កញ្ញា ជៀង)."""
    parts = [khmer_dict.syllables(x) for x in re.split(r"[,។?!៖]+", text.strip()) if x]
    whole = sum(parts)
    return [sum(parts[:i]) / whole for i in range(1, len(parts))] if whole else []


def sounds(level: np.ndarray) -> list[tuple[int, int]]:
    """Stretches of speech in hundredths of a second."""
    if not len(level):
        return []
    heard = level > max(-40.0, float(level.max()) - 38)
    edges = np.flatnonzero(np.diff(np.r_[0, heard.astype(int), 0]))
    out: list[list[int]] = []
    for a, b in zip(edges[::2], edges[1::2], strict=True):
        if out and a - out[-1][1] < PAUSE_S * 100:
            out[-1][1] = int(b)
        else:
            out.append([int(a), int(b)])
    return [(a, b) for a, b in out if b - a > 7]


def cut(level: np.ndarray, texts: Sequence[str]) -> list[tuple[float, float]] | None:
    """Where each text lies in the recording, in seconds. Cuts only in pauses: long ones first, near the length the text should have.

    None when the pauses do not fit the texts; the lines are then spoken one by one."""
    found = sounds(level)
    n, k = len(found), len(texts)
    if n < k or not k:
        return None
    size = np.array([khmer_dict.syllables(t) + 0.8 for t in texts], dtype=float)
    want = size / size.sum() * sum(b - a for a, b in found) / 100
    cost = np.full((k + 1, n + 1), np.inf)
    came = np.zeros((k + 1, n + 1), dtype=int)
    cost[0, 0] = 0
    for i in range(1, k + 1):
        for j in range(i, n + 1):
            gap = (found[j][0] - found[j - 1][1]) / 100 if j < n else GOOD_PAUSE_S
            for h in range(i - 1, j):
                long = (found[j - 1][1] - found[h][0]) / 100
                c = cost[i - 1, h] + ((long - want[i - 1]) / (0.35 + 0.35 * want[i - 1])) ** 2 - 2.2 * min(gap, GOOD_PAUSE_S)
                if c < cost[i, j]:
                    cost[i, j], came[i, j] = c, h
    out: list[tuple[float, float]] = []
    j = n
    for i in range(k, 0, -1):
        h = int(came[i, j])
        out.append((found[h][0] / 100, found[j - 1][1] / 100))
        j = h
    out.reverse()
    if any(not 0.4 * w - 0.15 <= b - a <= 2.2 * w + 0.4 for (a, b), w in zip(out, want, strict=True)):
        return None  # a line without its words, or with those of its neighbour
    return out
