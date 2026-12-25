"""Who says a line? Faces, moving mouths and voices together, for the whole film.

1. Faces are grouped into people; a group belongs to the character whose lines it most often speaks (or the owner names it, which always wins).
2. Lines in which exactly one known mouth moves give each character a clean voice sample.
3. Every line is compared with these voices; a moving mouth speaks for a person, a visible still mouth against. Nobody visible: the voice decides.

The confidence is the lead over the second candidate, not a probability. Where nothing was measured or nobody could be compared, there is no lead. Lines below ``SURE`` stay marked for a person."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

import numpy as np

from .faces import Track

SAME_FACE = 0.38  # SFace likeness of groups (its authors use 0.363 for two pictures)
ACTIVE, STILL = 0.4, 0.2  # mouth movement of faces.Track
SURE = 0.12
FACE_FOR, FACE_AGAINST, KEEP, VAGUE, AWAY = 0.15, 0.08, 0.08, 0.12, 0.12
SAID = 0.10  # what the conversation says. More weight made it worse: a reader of the text alone is right in 86 % of the lines, the voice in 88 %
STRANGER = 0.2  # a voice that is less like its best candidate may be somebody nobody has described
MARGIN = 0.2  # seconds round a line in which a mouth counts; speech times are a little shorter than the movement
ROUNDS = 4


@dataclass
class Spoken:
    id: str
    start: float
    end: float
    vector: np.ndarray | None
    who: str  # as saved now
    fixed: bool = False  # confirmed by a person
    faces: dict[int, float] = field(default_factory=dict)  # group -> mouth movement


def groups(tracks: Sequence[Track]) -> list[list[int]]:
    """Average-linkage grouping of the face vectors, longest group first."""
    members = [[i] for i in range(len(tracks))]
    if not members:
        return []
    sums = np.array([t.vector for t in tracks], dtype=np.float32)
    size = np.ones(len(tracks))
    likes = sums @ sums.T
    np.fill_diagonal(likes, -np.inf)
    alive = np.ones(len(tracks), dtype=bool)
    while alive.sum() > 1:
        i, j = divmod(int(np.argmax(likes)), len(tracks))
        if likes[i, j] < SAME_FACE:
            break
        sums[i] += sums[j]
        size[i] += size[j]
        members[i] += members[j]
        alive[j] = False
        likes[j, :] = likes[:, j] = -np.inf
        row = (sums @ sums[i]) / (size * size[i])
        row[~alive] = -np.inf
        row[i] = -np.inf
        likes[i, :] = likes[:, i] = row
    return sorted((m for m, ok in zip(members, alive, strict=True) if ok), key=lambda m: -sum(tracks[i].end - tracks[i].start for i in m))


def look(lines: list[Spoken], tracks: Sequence[Track], people: list[list[int]]) -> None:
    """Mouth movement of every group during every line."""
    group = {i: g for g, m in enumerate(people) for i in m}
    order = sorted(range(len(tracks)), key=lambda i: tracks[i].start)
    starts = np.array([tracks[i].start for i in order])
    for line in lines:
        line.faces = {}
        a, b = line.start - MARGIN, line.end + MARGIN
        for at in range(int(np.searchsorted(starts, a - 90)), int(np.searchsorted(starts, b))):
            i = order[at]
            if tracks[i].end > a and (move := tracks[i].moving(a, b)) is not None:
                line.faces[group[i]] = max(move, line.faces.get(group[i], 0.0))


def alone(line: Spoken) -> int | None:
    """The only person whose mouth clearly moves."""
    ranked = sorted(line.faces.items(), key=lambda x: -x[1])
    if not ranked or ranked[0][1] < ACTIVE or len(ranked) > 1 and ranked[1][1] > max(STILL, ranked[0][1] / 3):
        return None
    return ranked[0][0]


def name_faces(lines: list[Spoken], named: dict[int, str]) -> dict[int, str]:
    """Face group -> character. Every character gets at most one group by votes; a group the owner named keeps its name."""
    votes: dict[tuple[int, str], float] = {}
    total: dict[str, float] = {}
    for line in lines:
        g = alone(line)
        if g is None:
            continue
        weight = min(3.0, line.end - line.start) * (3 if line.fixed else 1)
        votes[g, line.who] = votes.get((g, line.who), 0) + weight
        total[line.who] = total.get(line.who, 0) + weight
    out = dict(named)
    taken = set(named.values())
    # A big character has votes in every group through mistakes, so a vote counts by its share of the character as well.
    for (g, who), n in sorted(votes.items(), key=lambda x: -(x[1] * (x[1] / total[x[0][1]]) ** 0.5)):
        if g not in out and who not in taken and n >= 1.0:
            out[g] = who
            taken.add(who)
    return out


def _seen(lines: list[Spoken], faces: dict[int, str]) -> dict[str, Callable[[Spoken], float]]:
    """For every character with a face: seconds to the nearest line in which this face is in the picture. A voice on the phone stays possible."""
    times: dict[str, list[float]] = {}
    for x in lines:
        for g in x.faces:
            if g in faces:
                times.setdefault(faces[g], []).append(x.start)
    return {who: lambda x, t=np.array(at): float(np.abs(t - x.start).min()) for who, at in times.items()}  # type: ignore[misc]


def ask(lines: list[Spoken], result: dict[str, tuple[str, float]], count: int = 10) -> list[str]:
    """The lines whose confirmation teaches the most: uncertain themselves, and many other uncertain lines sound like them."""
    open_ = [x for x in lines if not x.fixed and x.vector is not None and x.end - x.start >= 0.6]
    if not open_:
        return []
    bank = np.array([_unit(x.vector) for x in open_])
    doubt = np.array([max(0.05, 1 - result[x.id][1] / (2 * SURE)) for x in open_])
    near = np.clip(bank @ bank.T - 0.45, 0, None)
    out = []
    for _ in range(min(count, len(open_))):
        i = int(np.argmax(near @ doubt * doubt))
        out.append(open_[i].id)
        doubt = doubt * (1 - np.clip(near[i] / 0.35, 0, 1))
        doubt[i] = 0
    return out


def _unit(v: np.ndarray) -> np.ndarray:
    return v / (np.linalg.norm(v) or 1.0)  # type: ignore[no-any-return]


def decide(lines: list[Spoken], named: dict[int, str], vague: frozenset[str] = frozenset(), said: dict[str, str] | None = None) -> tuple[dict[str, tuple[str, float]], dict[int, str]]:
    """line -> (character, confidence), and who the face groups are. ``vague``: characters that are only a voice number, nobody the owner described.
    ``said``: line -> who speaks according to the conversation. It is one voice among several and cannot decide alone."""
    said = said or {}
    faces = name_faces(lines, named)
    now = {x.id: x.who for x in lines}
    sure = {x.id: x.fixed or faces.get(alone(x)) is not None if alone(x) is not None else x.fixed for x in lines}
    for x in lines:
        if not x.fixed and sure[x.id]:
            now[x.id] = faces[alone(x)]  # type: ignore[index]
    seen = _seen(lines, faces)
    result: dict[str, tuple[str, float]] = {}
    for turn in range(ROUNDS):
        voices: dict[str, np.ndarray] = {}
        for who in dict.fromkeys(now.values()):
            mine = [x for x in lines if now[x.id] == who and x.vector is not None]
            best = [x for x in mine if sure[x.id]]
            use = best if len(best) >= 3 else mine
            if use:
                voices[who] = _unit(np.sum([_unit(x.vector) * min(3.0, x.end - x.start) for x in use], axis=0))
        names = list(voices)
        if not names:
            break
        bank = np.array([voices[n] for n in names])
        for x in lines:
            if x.fixed:
                result[x.id] = (x.who, 1.0)
                continue
            score = bank @ _unit(x.vector) if x.vector is not None else np.zeros(len(names))
            score = score * min(1.0, 0.5 + (x.end - x.start) / 3)  # a short word says little about a voice
            for g, move in x.faces.items():
                who = faces.get(g)
                if who in voices:
                    at = names.index(who)
                    score[at] += FACE_FOR * min(1.0, move / ACTIVE) if move > STILL else -FACE_AGAINST
            if said.get(x.id) in voices:
                score[names.index(said[x.id])] += SAID
            if x.who in voices:
                score[names.index(x.who)] += KEEP
            score -= [min(AWAY, 0.002 * max(0.0, seen[n](x) - 10)) if n in seen else 0.0 for n in names]
            score -= [VAGUE if n in vague else 0.0 for n in names]
            order = np.argsort(-score)
            best = names[int(order[0])]
            lead = float(score[order[0]] - score[order[1]]) if len(order) > 1 else 0.0
            mouth = max((m for g, m in x.faces.items() if faces.get(g) == best), default=0.0)
            if mouth <= STILL:  # nobody sees this person speak: the voice alone has to carry it
                heard = float(bank[order[0]] @ _unit(x.vector)) if x.vector is not None else None
                if heard is None or heard < STRANGER:
                    lead = min(lead, SURE / 2)
            elif len(order) == 1:
                lead = FACE_FOR * min(1.0, mouth / ACTIVE)
            result[x.id] = (best, round(lead, 3))
        now = {k: v[0] for k, v in result.items()}
        sure = {k: v[1] >= SURE * (1.5 if turn < 2 else 1) for k, v in result.items()}
    return result, faces
