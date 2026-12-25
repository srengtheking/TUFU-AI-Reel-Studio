"""Khmer words that are in no dictionary. Word list: ICU ``khmerdict`` (Unicode licence, notice kept inside the file), 81,000 words.

A word outside the list is a hint, not an error: names and foreign words written in Khmer are missing too. Measured on 145 human-written
sentences (Google FLEURS): half have no unknown part, 9 of 10 have less than 6 %, the worst has 15 %."""

from __future__ import annotations

import gzip
import re
from functools import lru_cache
from pathlib import Path

_CLUSTER = re.compile(r"[ក-ឳ](?:្[ក-ឳ]|[ា-៓៝])*")
_RUN = re.compile(r"[ក-៓៝​-‍]+")
_ZW = re.compile("[​-‍]")
MAX_CLUSTERS = 15


@lru_cache(maxsize=1)
def _words() -> frozenset[str]:
    raw = gzip.decompress(Path(__file__).with_name("khmerdict.txt.gz").read_bytes()).decode("utf-8")
    return frozenset(w for line in raw.splitlines() if (w := line.split("#")[0].split("\t")[0].strip("﻿ \r")))


def _split(run: str) -> list[tuple[str, bool]]:
    """[(text, known)]: the segmentation with the fewest unknown syllables."""
    words = _words()
    cl = _CLUSTER.findall(run)
    if "".join(cl) != run:  # letters in an impossible order
        return [(run, False)]
    best: list[tuple[int, int, int, bool]] = [(0, 0, -1, True)]
    for i in range(1, len(cl) + 1):
        b = (best[i - 1][0] + 1, best[i - 1][1] + 1, i - 1, False)
        s = ""
        for j in range(i - 1, max(-1, i - 1 - MAX_CLUSTERS), -1):
            s = cl[j] + s
            if (len(s) > 1 or s in "ឬឮ") and s in words:
                c = (best[j][0], best[j][1] + 1, j, True)
                if c[:2] < b[:2]:
                    b = c
        best.append(b)
    out, i = [], len(cl)
    while i:
        _, _, j, known = best[i]
        out.append(("".join(cl[j:i]), known))
        i = j
    return out[::-1]


def unknown(text: str, names: tuple[str, ...] = ()) -> tuple[float, list[str]]:
    """(share of syllables outside the dictionary, those pieces with the syllable before them for context). ``names`` are fine."""
    total = bad = 0
    found: list[str] = []
    for n in sorted(names, key=len, reverse=True):
        if n:
            text = text.replace(n, " ")
    for run in _RUN.findall(text):
        seg = _split(_ZW.sub("", run))
        total += sum(len(_CLUSTER.findall(w)) or 1 for w, _ in seg)
        cur = ""
        for k, (w, known) in enumerate([*seg, ("", True)]):
            if not known:
                bad += len(_CLUSTER.findall(w)) or 1
                cur = cur or (seg[k - 1][0] if k and len(w) <= 3 else "")
                cur += w
            elif cur:
                found.append(cur)
                cur = ""
    return round(bad / total, 3) if total else 0.0, list(dict.fromkeys(found))


def last_word(text: str) -> str:
    """What the sign ៗ behind this text repeats: the last word of the dictionary, or everything since the last gap (a name)."""
    text = re.split(r"[\s\u200b]", text)[-1]
    runs = _RUN.findall(text)
    word, known = _split(runs[-1])[-1] if runs else ("", False)
    return word if known else text


def syllables(text: str) -> int:
    """Written syllable clusters. Speech has a few less, so this is an upper estimate."""
    return sum(len(_CLUSTER.findall(run)) for run in _RUN.findall(_ZW.sub("", text)))
