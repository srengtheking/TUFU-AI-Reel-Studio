"""Group the voices of a whole film at once. Measured on real film dialogue: docs/DUBBING_ACCEPTANCE.md.

Comparing each short piece with the voices heard so far (the first version) gave 126 voices for two actors.
A group is a proposal. It is never proof of identity, gender or permission.
"""

from __future__ import annotations

import numpy as np

MERGE = 0.44  # least average similarity of two groups to be one voice. 0.36 took two young women for one; 0.40 to 0.50 kept both test films apart
CORE_S = 1.2  # shorter samples say little about a voice: they join a group, they never shape one
MAIN_S = 4.0  # a group with less speech is a doubtful voice of its own
JOIN = 0.35  # a doubtful group this close to a main voice is that voice
SEED = 0.55  # a group this close to a saved character is that character
CLEAR = 0.10  # smaller lead over the second voice = a person decides
WEAK = 0.25  # less similarity to the chosen voice = a person decides
MAX_CORE = 2000


def unit(x: np.ndarray) -> np.ndarray:
    return x / (np.linalg.norm(x, axis=-1, keepdims=True) + 1e-9)


def link(vectors: np.ndarray, least: float) -> list[list[int]]:
    """Average linkage. The mean similarity of two groups is the product of their sums, so no pair list is needed."""
    sums = vectors.astype(np.float64).copy()
    count = np.ones(len(sums))
    members = [[i] for i in range(len(sums))]
    sim = sums @ sums.T
    np.fill_diagonal(sim, -np.inf)
    while len(sums) > 1:
        a, b = divmod(int(np.argmax(sim)), len(sums))
        if sim[a, b] < least:
            break
        sums[a] += sums[b]
        count[a] += count[b]
        members[a] += members[b]
        members[b] = []
        count[b] = np.inf  # gone
        row = (sums @ sums[a]) / (count * count[a])
        row[np.isinf(count)] = -np.inf
        row[a] = -np.inf
        sim[a] = sim[:, a] = row
        sim[b] = sim[:, b] = -np.inf
    return [sorted(m) for m in members if m]


def cluster(
    vectors: list[list[float] | None],
    seconds: list[float],
    known: list[tuple[list[float], str]] = (),
) -> dict:
    """Labels start at 1 in order of appearance. ``known`` are voices of characters the owner has cast."""
    n = len(vectors)
    usable = [
        i
        for i, v in enumerate(vectors)
        if v is not None and len(v) and np.isfinite(v).all() and np.linalg.norm(v) > 0
    ]
    empty = {"labels": [None] * n, "confidence": [0.0] * n, "centers": [], "owners": []}
    if not usable:
        return empty
    size = max(len(vectors[i]) for i in usable)
    usable = [i for i in usable if len(vectors[i]) == size]
    x = unit(np.array([vectors[i] for i in usable], dtype=np.float64))
    length = np.array([seconds[i] for i in usable])
    core = np.flatnonzero(length >= CORE_S)
    if len(core) < 2:
        core = np.arange(len(usable))
    if len(core) > MAX_CORE:
        core = np.sort(core[np.argsort(-length[core], kind="stable")[:MAX_CORE]])
    groups = [core[m] for m in link(x[core], MERGE)]
    speech = [float(length[g].sum()) for g in groups]
    centers = [unit((x[g] * length[g, None]).sum(axis=0)) for g in groups]

    seeds = [
        (unit(np.asarray(v, dtype=np.float64)), owner)
        for v, owner in known
        if len(v) == size
    ]
    owners: list[str | None] = []
    for c in centers:
        near = sorted(((float(v @ c), owner) for v, owner in seeds), reverse=True)
        rival = (
            next((s for s, owner in near if owner != near[0][1]), -1.0)
            if near
            else -1.0
        )
        owners.append(
            near[0][1]
            if near and near[0][0] >= SEED and near[0][0] - rival >= 0.06
            else None
        )

    main = [k for k in range(len(groups)) if speech[k] >= MAIN_S or owners[k]] or [
        int(np.argmax(speech))
    ]
    home = {}
    for k in range(len(groups)):
        best = max(main, key=lambda m: float(centers[m] @ centers[k]))
        home[k] = k if k in main or float(centers[best] @ centers[k]) < JOIN else best
    # Several groups of one saved character are one voice.
    first: dict[str, int] = {}
    for k in sorted(set(home.values())):
        if owners[k]:
            first.setdefault(owners[k], k)
    voice = {k: first.get(owners[home[k]] or "", home[k]) for k in home}

    keep = sorted(set(home.values()))
    score = x @ np.array([centers[k] for k in keep]).T
    chosen: list[int | None] = [None] * n
    confidence = [0.0] * n
    for row, i in enumerate(usable):
        order = np.argsort(-score[row])
        pick = voice[keep[order[0]]]
        top = float(score[row][order[0]])
        second = next(
            (float(score[row][o]) for o in order[1:] if voice[keep[o]] != pick), -1.0
        )
        chosen[i] = pick
        lead = top - second if second > -1 else top
        # 0.75 is the line between "proposed" and "needs a person" in the editors.
        sure = (
            min(1.0, lead / CLEAR, top / WEAK) if pick in main or owners[pick] else 0.5
        )
        confidence[i] = round(
            0.75 * sure + 0.25 * max(0.0, min(1.0, top)) * (sure >= 1), 3
        )
        if len({voice[k] for k in keep}) == 1:
            confidence[i] = min(confidence[i], 0.6)  # with one voice nothing was compared
        if length[row] < 0.5:
            confidence[i] = min(confidence[i], 0.6)
    order_seen: list[int] = []
    for c in chosen:
        if c is not None and c not in order_seen:
            order_seen.append(c)
    return {
        "labels": [None if c is None else order_seen.index(c) + 1 for c in chosen],
        "confidence": confidence,
        "centers": [centers[k].tolist() for k in order_seen],
        "owners": [owners[k] for k in order_seen],
    }
