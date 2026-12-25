"""Caption text handling: grapheme-safe wrapping (Khmer aware), SRT/VTT/ASS writers and parsers."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from . import khmer_words

COENG = "្"  # Khmer sign coeng: joins the next consonant as a subscript
ZWSP = "​"
ZWJ = "‍"
ZWNJ = "‌"
KHMER_SENTENCE_END = "។៕"  # ។ ៕
SENTENCE_RE = re.compile(r"(?<=[.!?។៕])\s+|(?<=[។៕])|\n+")


@dataclass
class Cue:
    start: float
    end: float
    text: str
    # Optional per-word timing [(start, end, text)] (absolute seconds), used for exact karaoke highlighting
    words: list[tuple[float, float, str]] | None = None


def is_khmer(text: str) -> bool:
    return any("ក" <= ch <= "៿" or "᧠" <= ch <= "᧿" for ch in text)


def clusters(text: str) -> list[str]:
    """Split into user-perceived clusters; never separates combining marks, coeng+consonant or ZWJ sequences."""
    out: list[str] = []
    for ch in text:
        if out and (
            unicodedata.category(ch).startswith("M")
            or out[-1].endswith(COENG)
            or out[-1].endswith(ZWJ)
            or ch in (ZWJ, COENG)
        ):
            out[-1] += ch
        else:
            out.append(ch)
    return out


def _tokens(text: str) -> list[str]:
    """Break opportunities: spaces and ZWSP. Khmer runs without spaces become single tokens and may be split by cluster."""
    parts = re.split(r"(\s+|​)", text)
    tokens: list[str] = []
    for p in parts:
        if not p:
            continue
        if p.isspace() or p == ZWSP:
            if tokens:
                tokens[-1] += " " if p != ZWSP else ZWSP
        else:
            tokens.append(p)
    return tokens


def display_len(text: str) -> int:
    return len([c for c in clusters(text) if c not in (ZWSP,)])


# Khmer is written without spaces between words. Long runs are cut between ICU dictionary words
# (khmer_words.py); without ICU they are broken before these frequent conjunctions/prepositions when
# possible (a heuristic; a line can then still end inside a word). The words also give a small bonus.
KHMER_BREAK_BEFORE = (
    "ដើម្បី",
    "សម្រាប់",
    "ប៉ុន្តែ",
    "ដូចជា",
    "ជាមួយ",
    "ក្នុង",
    "ព្រោះ",
    "ហើយ",
    "និង",
    "ដែល",
    "របស់",
    "នូវ",
    "ដល់",
    "នៅ",
    "ក៏",
    "គឺ",
)


def _joins_at(cl: list[str], i: int) -> bool:
    rest = "".join(cl[i : i + 8])
    return any(rest.startswith(w) for w in KHMER_BREAK_BEFORE)


def word_breaks(cl: list[str]) -> set[int] | None:
    """Cluster indices where a line may break between two Khmer words (ICU dictionary), or None.

    Never before punctuation/spaces (no line starting with "!" or "។"), never inside a grapheme cluster.
    """
    text = "".join(cl)
    if not is_khmer(text):
        return None
    b = khmer_words.boundaries(text)
    if b is None:
        return None
    out: set[int] = set()
    pos = 0
    for i, c in enumerate(cl[:-1]):
        pos += len(c)
        nxt = cl[i + 1][0]
        if pos in b and not nxt.isspace() and not unicodedata.category(nxt).startswith("P") and nxt not in "៖ៗ៘៙៚":
            out.add(i + 1)
    return out


def khmer_soft_break(cl: list[str], width: int, allowed: set[int] | None = None) -> int:
    """Index (in clusters) at which to cut a long run.

    ``allowed``: word boundaries from :func:`word_breaks` (ICU). When given, the cut is made between two
    words whenever one fits; the cluster/joining-word heuristic below is only the fallback.

    If the run fits on two lines, the cut keeps both lines within ``width`` and avoids an orphan
    (e.g. a lone "ត!"): a boundary closest to the middle, otherwise the middle. Longer runs are
    cut at the last boundary within the line, otherwise exactly at ``width``.
    """
    n = len(cl)
    if n <= 2 * width:
        lo, hi = max(1, n - width), min(width, n - 1)
        mid = (n + 1) // 2
        if allowed:
            cands = [i for i in range(lo, hi + 1) if i in allowed]
            if cands:  # balanced lines; a joining word ("និង", "ដែល"...) at the cut is a small bonus
                return min(cands, key=lambda i: abs(i - mid) - (1.5 if _joins_at(cl, i) else 0))
            # no two-line split between words: rather three lines than a broken word (below)
        else:
            cands = [i for i in range(lo, hi + 1) if _joins_at(cl, i)]
            return min(cands, key=lambda i: abs(i - mid)) if cands else mid
    if allowed:
        for i in range(min(width, n - 1), max(1, int(width * 0.4)) - 1, -1):
            if i in allowed:
                return i
    for i in range(min(width, n - 1), max(1, int(width * 0.55)) - 1, -1):
        if _joins_at(cl, i):
            return i
    return width


def wrap(text: str, width: int) -> list[str]:
    """Wrap to lines of at most ``width`` clusters; splits long tokens only on cluster boundaries."""
    text = " ".join(text.split())
    if not text:
        return []
    lines: list[str] = []
    cur = ""
    for tok in _tokens(text):
        candidate = cur + tok
        if display_len(candidate.rstrip(" " + ZWSP)) <= width:
            cur = candidate
            continue
        if cur.strip():
            lines.append(cur.rstrip(" " + ZWSP))
            cur = ""
        # token longer than width: split by clusters, preferring a break before a common Khmer
        # joining word so lines do not end in the middle of a word
        cl = clusters(tok)
        while display_len("".join(cl).rstrip(" " + ZWSP)) > width:
            k = khmer_soft_break(cl, width, word_breaks(cl))
            lines.append("".join(cl[:k]))
            cl = cl[k:]
        cur = "".join(cl)
    if cur.strip(" " + ZWSP):
        lines.append(cur.rstrip(" " + ZWSP))
    return lines


def split_sentences(text: str) -> list[str]:
    return [s.strip() for s in SENTENCE_RE.split(text) if s and s.strip()]


def default_width(text: str, frame_width: int, font_size: int) -> int:
    """Approximate characters per line that fit inside safe margins."""
    usable = frame_width * 0.84
    per_char = font_size * (0.62 if is_khmer(text) else 0.52)
    return max(8, int(usable / per_char))


def chunk_cues(
    text: str, start: float, end: float, width: int, lines_per_cue: int = 2
) -> list[Cue]:
    """Break ``text`` into cues of up to ``lines_per_cue`` lines, timed proportionally to cluster count."""
    if end <= start:
        return []
    groups: list[str] = []
    for sentence in split_sentences(text) or [text]:  # a cue never spans a sentence end
        lines = wrap(sentence, width)
        groups += [
            "\n".join(lines[i : i + lines_per_cue])
            for i in range(0, len(lines), lines_per_cue)
        ]
    if not groups:
        return []
    weights = [max(1, display_len(g.replace("\n", ""))) for g in groups]
    total = sum(weights)
    cues: list[Cue] = []
    t = start
    for g, w in zip(groups, weights):
        d = (end - start) * w / total
        cues.append(Cue(round(t, 3), round(t + d, 3), g))
        t += d
    cues[-1].end = round(end, 3)
    return cues


SENTENCE_END = (".", "!", "?", "។", "៕", "…")


def align_words(
    text: str, words: list[tuple[float, float, str]]
) -> list[tuple[float, float, str]] | None:
    """Map TTS word boundaries back onto the original text so punctuation is kept.

    Each returned item covers the original text from its word up to the next word (e.g. "week." rather
    than "week"). Returns None when the words cannot be found in order (e.g. the service normalised
    numbers), so callers fall back to sentence/proportional timing.
    """
    if not words:
        return None
    starts: list[int] = []
    cursor = 0
    for _, _, w in words:
        w = w.strip()
        if not w:
            return None
        i = text.find(w, cursor)
        if i < 0 or (
            starts and text[cursor:i].strip(" ,;:​\n\"'()-–—") and i - cursor > 3
        ):
            return None
        starts.append(i)
        cursor = i + len(w)
    out = []
    for k, (a, b, _) in enumerate(words):
        seg_end = starts[k + 1] if k + 1 < len(starts) else len(text)
        seg = text[starts[k] : seg_end].strip()
        if (
            k == 0 and text[: starts[0]].strip()
        ):  # leading text the service skipped (e.g. a quote mark)
            seg = text[: starts[0]].strip() + seg
        out.append((a, b, " ".join(seg.split())))
    return out


def cues_from_words(
    words: list[tuple[float, float, str]],
    width: int,
    scene_end: float,
    lines_per_cue: int = 2,
    hold: float = 0.35,
) -> list[Cue]:
    """Group word-timed text into cues of at most ``lines_per_cue`` wrapped lines.

    Cues start exactly when their first word is spoken, never span a sentence end, and stay on screen
    until the next cue (short gaps are bridged; the last cue holds ``hold`` seconds).
    """
    groups: list[list[tuple[float, float, str]]] = [[]]
    for w in words:
        cur = groups[-1]
        if cur and len(wrap(" ".join(x[2] for x in cur + [w]), width)) > lines_per_cue:
            groups.append([])
        groups[-1].append(w)
        if w[2].rstrip("\"')»”").endswith(SENTENCE_END):
            groups.append([])
    groups = [g for g in groups if g]
    cues: list[Cue] = []
    for k, g in enumerate(groups):
        start, spoken_end = g[0][0], g[-1][1]
        nxt = groups[k + 1][0][0] if k + 1 < len(groups) else None
        if nxt is None:
            end = min(scene_end, spoken_end + hold)
        elif nxt - spoken_end > 1.2:  # long pause: don't keep the caption up through it
            end = spoken_end + hold
        else:
            end = nxt
        text = "\n".join(wrap(" ".join(x[2] for x in g), width))
        cues.append(
            Cue(round(start, 3), round(max(end, start + 0.2), 3), text, words=list(g))
        )
    return cues


def _ts(t: float, sep: str = ",") -> str:
    ms = max(0, round(t * 1000))
    return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02}{sep}{ms % 1000:03}"


def to_srt(cues: list[Cue]) -> str:
    return "\n".join(
        f"{i}\n{_ts(c.start)} --> {_ts(c.end)}\n{c.text}\n"
        for i, c in enumerate(cues, 1)
    )


def to_vtt(cues: list[Cue]) -> str:
    return "WEBVTT\n\n" + "\n".join(
        f"{_ts(c.start, '.')} --> {_ts(c.end, '.')}\n{c.text}\n" for c in cues
    )


_TIME = re.compile(r"(?:(\d+):)?(\d{1,2}):(\d{2})[,.](\d{1,3})")


def _parse_time(s: str) -> float:
    m = _TIME.search(s)
    if not m:
        raise ValueError(f"bad timestamp: {s!r}")
    h, mi, sec, ms = m.groups()
    return int(h or 0) * 3600 + int(mi) * 60 + int(sec) + int(ms.ljust(3, "0")) / 1000


def parse_subtitles(content: str) -> list[Cue]:
    """Parse SRT or WebVTT text into cues."""
    content = content.replace("\r\n", "\n").replace("﻿", "")
    cues: list[Cue] = []
    for block in re.split(r"\n\s*\n", content):
        lines = [ln for ln in block.strip().split("\n") if ln.strip()]
        idx = next((i for i, ln in enumerate(lines) if "-->" in ln), None)
        if idx is None:
            continue
        a, b = lines[idx].split("-->", 1)
        text = "\n".join(lines[idx + 1 :]).strip()
        text = re.sub(r"<[^>]+>", "", text)
        if text:
            cues.append(Cue(_parse_time(a), _parse_time(b.strip().split(" ")[0]), text))
    return cues


def _ass_color(hex_rgb: str, alpha: int = 0) -> str:
    r, g, b = hex_rgb[1:3], hex_rgb[3:5], hex_rgb[5:7]
    return f"&H{alpha:02X}{b}{g}{r}".upper()


def _ass_escape(text: str) -> str:
    return (
        text.replace("\\", "⧵").replace("{", "(").replace("}", ")").replace("\n", "\\N")
    )


def _ass_ts(t: float) -> str:
    cs = max(0, round(t * 100))
    return f"{cs // 360000}:{cs // 6000 % 60:02}:{cs // 100 % 60:02}.{cs % 100:02}"


def to_ass(
    cues: list[Cue],
    size: tuple[int, int],
    *,
    font: str,
    font_size: int,
    style: str = "bold",
    position: str = "bottom",
    color: str = "#FFFFFF",
    outline_color: str = "#000000",
    highlight_color: str = "#FFD400",
    watermark: str = "",
    watermark_pos: str = "top-right",
    overlays: list[Cue] | None = None,
    animation: str = "none",
    at: tuple[int, int] | None = None,
) -> str:
    """``at`` puts the middle of every caption without word animation on this point instead of ``position``."""
    w, h = size
    align = {"bottom": 2, "center": 5, "top": 8}[position]
    margin_v = int(
        h * (0.14 if position == "bottom" else 0.12 if position == "top" else 0)
    )
    margin_h = int(w * 0.08)
    bold = -1 if style in ("bold", "highlight", "boxed") else 0
    border_style = 3 if style == "boxed" else 1
    outline = max(2, font_size // 14) if style != "boxed" else max(6, font_size // 6)
    shadow = 0 if style == "boxed" else 1
    primary = highlight_color if style == "highlight" else color
    secondary = color
    if (
        animation == "karaoke"
    ):  # words fill from `color` to the highlight colour as they are spoken
        primary, secondary = highlight_color, color
    back = _ass_color(outline_color, 0x60)
    outline_c = (
        _ass_color(outline_color, 0x50)
        if style == "boxed"
        else _ass_color(outline_color)
    )
    wm_align = {"top-left": 7, "top-right": 9, "bottom-left": 1, "bottom-right": 3}[
        watermark_pos
    ]
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {w}
PlayResY: {h}
WrapStyle: 2
ScaledBorderAndShadow: yes
YCbCr Matrix: TV.709

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Caption,{font},{font_size},{_ass_color(primary)},{_ass_color(secondary)},{outline_c},{back},{bold},0,0,0,100,100,0,0,{border_style},{outline},{shadow},{align},{margin_h},{margin_h},{margin_v},1
Style: Overlay,{font},{int(font_size * 1.25)},{_ass_color(color)},{_ass_color(color)},{_ass_color(outline_color)},{back},-1,0,0,0,100,100,0,0,1,{outline + 1},1,8,{margin_h},{margin_h},{int(h * 0.16)},1
Style: Watermark,{font},{max(18, font_size // 2)},{_ass_color(color, 0x40)},{_ass_color(color)},{_ass_color(outline_color, 0x80)},{back},-1,0,0,0,100,100,0,0,1,2,0,{wm_align},{int(w * 0.04)},{int(w * 0.04)},{int(h * 0.03)},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    anchor_y = {"bottom": h - margin_v, "center": h // 2, "top": margin_v}[position]
    if animation == "word_pop" and style == "boxed":
        animation = "typewriter"  # a scaling word inside per-piece boxes looks jumpy (checked visually)
    place = "{\\an5\\pos(%d,%d)}" % at if at else ""  # noqa: UP031 (ASS braces)
    events: list[str] = []
    boxed = style == "boxed"
    for c in cues:
        if animation in WORD_ANIMATIONS:
            if boxed:
                # libass draws one box per styled run, so a highlighted word got its own overlapping box:
                # draw the whole line's box once (text invisible) and the animated text without boxes above it
                events.append(f"Dialogue: 0,{_ass_ts(c.start)},{_ass_ts(c.end)},Caption,,0,0,0,,"
                              f"{{\\1a&HFF&}}{_ass_escape(c.text)}")
            for a, b, text in word_events(c, animation, highlight_color, boxed=boxed):
                events.append(f"Dialogue: {1 if boxed else 0},{_ass_ts(a)},{_ass_ts(b)},Caption,,0,0,0,,{text}")
        else:
            events.append(
                f"Dialogue: 0,{_ass_ts(c.start)},{_ass_ts(c.end)},Caption,,0,0,0,,"
                f"{place}{animate(c, animation, (w // 2, anchor_y), font_size)}"
            )
    for o in overlays or []:
        events.append(
            f"Dialogue: 1,{_ass_ts(o.start)},{_ass_ts(o.end)},Overlay,,0,0,0,,{{\\fad(250,250)}}{_ass_escape(o.text)}"
        )
    if watermark:
        end = max([c.end for c in cues] + [o.end for o in overlays or []] + [3600.0])
        events.append(
            f"Dialogue: 2,{_ass_ts(0)},{_ass_ts(end)},Watermark,,0,0,0,,{_ass_escape(watermark)}"
        )
    return header + "\n".join(events) + "\n"


ANIMATIONS = ("none", "fade", "pop", "slide_up", "karaoke", "word_highlight", "typewriter", "word_pop")
# Animations rendered as one ASS event per spoken unit (word, or a small Khmer grapheme group)
WORD_ANIMATIONS = ("word_highlight", "typewriter", "word_pop")
NL = "\n"
HIDDEN = r"{\alpha&HFF&}"  # invisible but still laid out, so lines never reflow while words appear
NO_BOX = r"{\3a&HFF&\4a&HFF&}"  # boxed style: hide this event's own box (the line box is drawn underneath)
POP_IN = r"{\fscx60\fscy60\t(0,90,\fscx112\fscy112)\t(90,160,\fscx100\fscy100)}"


def unit_times(c: Cue) -> tuple[list[str], list[tuple[float, float]]]:
    """Tokens of a cue (``karaoke_tokens``, NL for line breaks) and (start, end) for each non-NL unit.

    Uses real word timings when there is one per unit (spaced text with provider word boundaries); otherwise
    spreads the cue over its units by displayed length. Units never split a grapheme cluster.
    """
    toks = karaoke_tokens(c.text)
    units = [t for t in toks if t != NL]
    if not units:
        return toks, []
    words = c.words or []
    if words and len(words) == len(units):
        starts = [min(max(c.start, float(wd[0])), c.end) for wd in words]
        starts[0] = c.start  # show the line from the cue start
        for i in range(1, len(starts)):
            starts[i] = max(starts[i], starts[i - 1])
    else:
        weights = [max(1, display_len(t.strip())) for t in units]
        span = (c.end - c.start) * 0.92
        total = sum(weights)
        starts = [c.start + span * sum(weights[:i]) / total for i in range(len(units))]
    ends = [*starts[1:], c.end]
    return toks, list(zip(starts, ends))


def word_events(
    c: Cue, animation: str, highlight_color: str = "#FFD400", *, boxed: bool = False
) -> list[tuple[float, float, str]]:
    """ASS events for word-level animations: one event per unit, each showing the whole cue layout.

    * ``word_highlight``: all words visible; the spoken one in the highlight colour, slightly larger.
    * ``typewriter``: words appear as they are spoken (later words are laid out but invisible).
    * ``word_pop``: like typewriter, and each new word pops in with a short scale bounce.

    ``boxed``: the caption box is drawn once per line by a separate background event, so these events
    hide their own boxes and the highlighted word is not scaled (it would outgrow the box).
    """
    toks, times = unit_times(c)
    pre = NO_BOX if boxed else ""
    if not times:
        return [(c.start, c.end, pre + _ass_escape(c.text))]
    hl = _ass_color(highlight_color)[4:]  # "&H00BBGGRR" -> "BBGGRR" for an inline colour tag
    grow = "" if boxed else r"\fscx110\fscy110"
    reset = r"{\r" + NO_BOX[1:] if boxed else r"{\r}"
    out: list[tuple[float, float, str]] = []
    for i, (a, b) in enumerate(times):
        if b - a < 0.01:
            continue
        parts: list[str] = [pre]
        k = -1
        hidden = False
        for t in toks:
            if t == NL:
                parts.append(r"\N")
                continue
            k += 1
            lead = " " if t.startswith(" ") else ""
            body = _ass_escape(t[len(lead):])
            if animation == "word_highlight":
                if k == i:
                    body = r"{\c&H" + hl + "&" + grow + "}" + body + reset
                parts.append(lead + body)
                continue
            if k > i and not hidden:
                parts.append(HIDDEN)
                hidden = True
            if k == i and animation == "word_pop":
                body = POP_IN + body + r"{\fscx100\fscy100}"
            parts.append(lead + body)
        out.append((a, b, "".join(parts)))
    return out


def khmer_units(run: str) -> list[str] | None:
    """Highlight units for an unspaced Khmer run: ICU words, with punctuation and one-cluster words
    attached to their neighbour so units are not too small to see. None without ICU."""
    ws = khmer_words.words(run)
    if not ws:
        return None
    units: list[str] = []
    for w in ws:
        tiny = all(unicodedata.category(ch).startswith("P") or ch in "៖ៗ" for ch in w) or len(clusters(w)) <= 1
        if units and tiny:
            units[-1] += w
        else:
            units.append(w)
    if len(units) > 1 and len(clusters(units[0])) <= 1:  # tiny first word: join the next one
        units[1] = units[0] + units[1]
        units.pop(0)
    return units


def karaoke_tokens(text: str) -> list[str]:
    """Split a cue into highlight units: words for spaced text; small grapheme groups for unspaced Khmer.

    Units never split a grapheme cluster, so Khmer subscripts and vowel signs stay shaped.
    """
    out: list[str] = []
    for li, line in enumerate(text.split(NL)):
        if li:
            out.append(NL)
        for word in line.split(" "):
            if not word:
                continue
            sep = " " if out and out[-1] != NL else ""
            cl = clusters(word)
            if (
                is_khmer(word) and len(cl) > 6
            ):  # long unspaced Khmer run: one unit per word (ICU), else groups of 3 clusters
                parts = khmer_units(word) or ["".join(cl[i : i + 3]) for i in range(0, len(cl), 3)]
                out.append(sep + parts[0])
                out.extend(parts[1:])
            else:
                out.append(sep + word)
    return out


def animate(c: Cue, animation: str, anchor: tuple[int, int], font_size: int) -> str:
    """ASS override tags for a caption entrance/highlight preset."""
    text = _ass_escape(c.text)
    dur_ms = max(1, int((c.end - c.start) * 1000))
    if animation == "fade":
        return r"{\fad(%d,%d)}%s" % (
            min(150, dur_ms // 4),
            min(100, dur_ms // 5),
            text,
        )  # noqa: UP031 (ASS braces)
    if animation == "pop":
        return (
            r"{\fscx70\fscy70\t(0,110,\fscx108\fscy108)\t(110,190,\fscx100\fscy100)}"
            + text
        )
    if animation == "slide_up":
        x, y = anchor
        dy = max(20, font_size // 2)
        return r"{\move(%d,%d,%d,%d,0,180)\fad(120,0)}%s" % (
            x,
            y + dy,
            x,
            y,
            text,
        )  # noqa: UP031
    if animation == "karaoke":
        if c.words:
            timed = karaoke_from_words(c)
            if timed is not None:
                return timed
        toks = karaoke_tokens(c.text)
        units = [t for t in toks if t != NL]
        if not units:
            return text
        weights = [max(1, display_len(t.strip())) for t in units]
        total_cs = max(len(units), int((c.end - c.start) * 100 * 0.92))
        parts: list[str] = []
        acc = k = 0
        for t in toks:
            if t == NL:
                parts.append(r"\N")
                continue
            k += 1
            cs = round(total_cs * sum(weights[:k]) / sum(weights)) - acc
            acc += cs
            parts.append(r"{\kf%d}%s" % (max(1, cs), _ass_escape(t)))  # noqa: UP031
        return "".join(parts)
    return text


def karaoke_from_words(c: Cue) -> str | None:
    """Karaoke tags from real word timings; line breaks of the wrapped cue text are preserved.

    Each word fills from its own start until the next word starts. Returns None if the words cannot be
    matched against the cue text (callers then use proportional timing).
    """
    words = c.words or []
    text = c.text
    pos = 0
    parts: list[str] = []
    lead = round((words[0][0] - c.start) * 100) if words else 0
    if lead > 0:
        parts.append(
            r"{\k%d}" % lead
        )  # noqa: UP031 - silent lead-in before the first word
    for k, (a, _b, w) in enumerate(words):
        nxt = words[k + 1][0] if k + 1 < len(words) else c.end
        piece: list[str] = []
        # copy separators (spaces / line breaks) before the word
        while pos < len(text) and text[pos] in " \n":
            piece.append(r"\N" if text[pos] == "\n" else " ")
            pos += 1
        for ch in w.replace(" ", ""):
            while pos < len(text) and text[pos] in " \n" and ch not in " \n":
                piece.append(r"\N" if text[pos] == "\n" else " ")
                pos += 1
            if pos >= len(text) or text[pos] != ch:
                return None
            piece.append(_ass_escape(ch))
            pos += 1
        cs = max(1, round((nxt - a) * 100))
        parts.append(r"{\kf%d}%s" % (cs, "".join(piece)))  # noqa: UP031
    return "".join(parts)


def write_caption_files(
    cues: list[Cue], out_dir: Path, stem: str = "captions"
) -> list[Path]:
    srt = out_dir / f"{stem}.srt"
    vtt = out_dir / f"{stem}.vtt"
    srt.write_text(to_srt(cues), encoding="utf-8")
    vtt.write_text(to_vtt(cues), encoding="utf-8")
    return [srt, vtt]


def realign_text(segments: list[tuple[float, float]], text: str) -> list[Cue]:
    """Spread a corrected script over existing speech segments (e.g. Whisper timing).

    Words/phrases (space-separated; unspaced Khmer runs stay whole) are assigned to segments in order,
    proportionally to each segment's duration, so the corrected text keeps the original speech timing.
    Grapheme clusters are never split. Segments that receive no text are dropped.
    """
    segs = [(a, b) for a, b in segments if b > a]
    toks = _tokens(" ".join(text.split()))
    if not segs or not toks:
        return []
    total_d = sum(b - a for a, b in segs)
    weights = [max(1, display_len(t.strip())) for t in toks]
    total_w = sum(weights)
    bounds, acc = [], 0.0
    for a, b in segs:
        acc += (b - a) / total_d
        bounds.append(acc)
    buckets: list[list[str]] = [[] for _ in segs]
    cum = 0.0
    j = 0
    for t, w in zip(toks, weights):
        mid = (cum + w / 2) / total_w
        cum += w
        while j < len(bounds) - 1 and mid > bounds[j]:
            j += 1
        buckets[j].append(t)
    return [
        Cue(a, b, "".join(bk).strip())
        for (a, b), bk in zip(segs, buckets)
        if "".join(bk).strip()
    ]
