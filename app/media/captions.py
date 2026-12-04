"""Caption text handling: grapheme-safe wrapping (Khmer aware), SRT/VTT/ASS writers and parsers."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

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
        # token longer than width: split by clusters
        cl = clusters(tok)
        while display_len("".join(cl).rstrip(" " + ZWSP)) > width:
            lines.append("".join(cl[:width]))
            cl = cl[width:]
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
        groups += ["\n".join(lines[i : i + lines_per_cue]) for i in range(0, len(lines), lines_per_cue)]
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
) -> str:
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
    if animation == "karaoke":  # words fill from `color` to the highlight colour as they are spoken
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
    events = [
        f"Dialogue: 0,{_ass_ts(c.start)},{_ass_ts(c.end)},Caption,,0,0,0,,"
        f"{animate(c, animation, (w // 2, anchor_y), font_size)}"
        for c in cues
    ]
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


ANIMATIONS = ("none", "fade", "pop", "slide_up", "karaoke")
NL = "\n"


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
            if is_khmer(word) and len(cl) > 6:  # long unspaced Khmer run: groups of 3 clusters
                parts = ["".join(cl[i : i + 3]) for i in range(0, len(cl), 3)]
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
        return r"{\fad(%d,%d)}%s" % (min(150, dur_ms // 4), min(100, dur_ms // 5), text)  # noqa: UP031 (ASS braces)
    if animation == "pop":
        return r"{\fscx70\fscy70\t(0,110,\fscx108\fscy108)\t(110,190,\fscx100\fscy100)}" + text
    if animation == "slide_up":
        x, y = anchor
        dy = max(20, font_size // 2)
        return r"{\move(%d,%d,%d,%d,0,180)\fad(120,0)}%s" % (x, y + dy, x, y, text)  # noqa: UP031
    if animation == "karaoke":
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


def write_caption_files(
    cues: list[Cue], out_dir: Path, stem: str = "captions"
) -> list[Path]:
    srt = out_dir / f"{stem}.srt"
    vtt = out_dir / f"{stem}.vtt"
    srt.write_text(to_srt(cues), encoding="utf-8")
    vtt.write_text(to_vtt(cues), encoding="utf-8")
    return [srt, vtt]
