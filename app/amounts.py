"""Amounts in a source line and in its Khmer. Khmer counts in ten thousands (ម៉ឺន), so "30K" easily becomes ten times too much.
Only amounts from 1,000 that can be read without doubt are compared; "tens of millions" or a dropped amount is no finding here."""

import re

ENGLISH = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split())}
ENGLISH |= {w: i * 10 for i, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)}
SCALES = {"k": 1000, "thousand": 1000, "grand": 1000, "million": 10**6, "billion": 10**9, "千": 1000, "万": 10**4, "萬": 10**4, "亿": 10**8, "億": 10**8}
KHMER = {
    "មួយ": 1, "ពីរ": 2, "បី": 3, "បួន": 4, "ប្រាំ": 5, "ប្រាំមួយ": 6, "ប្រាំពីរ": 7, "ប្រាំបី": 8, "ប្រាំបួន": 9, "ដប់": 10, "ម្ភៃ": 20,
    "សាមសិប": 30, "សែសិប": 40, "ហាសិប": 50, "ហុកសិប": 60, "ចិតសិប": 70, "ប៉ែតសិប": 80, "កៅសិប": 90,
}  # fmt: skip
UNITS = {"ពាន់": 1000, "ម៉ឺន": 10**4, "សែន": 10**5, "លាន": 10**6, "កោដិ": 10**7}
NUMBER = r"\d+(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?"
_KHMER = re.compile("|".join([NUMBER, "រយ(?!ៈ)", *sorted([*KHMER, *UNITS], key=len, reverse=True)]))
_ENGLISH = re.compile(rf"{NUMBER}|[a-z]+|[千万萬亿億]|[^\s\w]", re.I)


def _value(parts: list) -> int | None:
    """parts: plain numbers and ("x", factor). Two plain numbers in a row are only read as tens and ones (twenty five); "two three thousand" is not."""
    total = current = 0.0
    last = None  # the size of the previous plain number inside this group
    for p in parts:
        if isinstance(p, tuple):
            factor = p[1]
            if factor == 100:
                if not 0 < current < 10:
                    return None
                current, last = current * 100, 100
            else:
                if not current:
                    if not total or total % 1:
                        return None
                    total *= factor  # three hundred thousand million
                    continue
                total, current, last = total + current * factor, 0.0, None
        else:
            if last is not None and not (last == 100 and p < 100 or last in range(10, 100, 10) and p < 10):
                return None
            current, last = current + p, p
    return round(total + current)


def _read(tokens: list) -> set[int]:
    """Runs of number tokens; None ends a run and a run starts with a plain number."""
    found, run = set(), []
    for t in [*tokens, None]:
        if t is not None and (run or not isinstance(t, tuple)):
            run.append(t)
        elif t is None and run:
            value = _value(run)
            if value is not None and value >= 1000:
                found.add(value)
            run = []
    return found


def source_amounts(text: str) -> set[int]:
    tokens: list = []
    for m in _ENGLISH.finditer(text):
        w = m[0].casefold()
        if w[0].isdigit():
            tokens.append(float(w.replace(",", "")))
        elif w in ENGLISH:
            tokens.append(ENGLISH[w])
        elif w == "hundred":
            tokens.append(("x", 100))
        elif w in SCALES:
            tokens.append(("x", SCALES[w]))
        elif not (w == "-" or w == "and" and tokens and isinstance(tokens[-1], tuple)):
            tokens.append(None)
    return _read(tokens)


def khmer_amounts(text: str) -> set[int]:
    text = re.sub("[\u200b\u200c\u200d]", "", text).translate({0x17E0 + i: str(i) for i in range(10)})
    tokens: list = []
    end = 0
    for m in _KHMER.finditer(text):
        if text[end : m.start()].strip():
            tokens.append(None)
        end, w = m.end(), m[0]
        tokens.append(float(w.replace(",", "")) if w[0].isdigit() else KHMER[w] if w in KHMER else ("x", 100 if w == "រយ" else UNITS[w]))
    return _read(tokens)


def spoken(n: int) -> str:
    """380000 -> ៣៨ ម៉ឺន, the way a sum is said."""
    for name, unit in (("លាន", 10**6), ("ម៉ឺន", 10**4), ("ពាន់", 1000)):
        if n >= unit and n % unit == 0:
            return f"{n // unit} {name}".translate({48 + i: 0x17E0 + i for i in range(10)})
    return f"{n:,}"


def fault(source: str, khmer: str) -> dict | None:
    """The Khmer names a sum that is not in the source. Ranges are compared by their upper end."""
    a, b = source_amounts(source), khmer_amounts(khmer)
    if not a or not b or max(b) in a:
        return None
    return {
        "quote": khmer[:120],
        "kind": "meaning",
        "severity": "error",
        "why": f"The source says {max(a):,} but the Khmer says {max(b):,}. ម៉ឺន is 10,000. Write {spoken(max(a))}",
        "better": "",
        "by": "rules",
    }
