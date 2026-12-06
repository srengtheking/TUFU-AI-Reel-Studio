"""Khmer word-aware caption breaking (ICU dictionary through ctypes) and its fallback."""

from __future__ import annotations

import pytest

from app.media import captions as cap
from app.media import khmer_words as kw

ICU = pytest.mark.skipif(not kw.available(), reason=f"ICU not available: {kw.info()}")

ANGKOR = "ប្រាសាទអង្គរវត្តគឺជាប្រាសាទដ៏ធំបំផុតនៅលើពិភពលោក"
WATER = "ការផឹកទឹកឲ្យបានគ្រប់គ្រាន់ជួយឲ្យរាងកាយរបស់យើងមានសុខភាពល្អនិងមានកម្លាំងពេញមួយថ្ងៃ"


@ICU
def test_words_roundtrip_and_known_segments():
    ws = kw.words(ANGKOR)
    assert "".join(ws) == ANGKOR
    assert ws[0] == "ប្រាសាទអង្គរវត្ត"
    assert "ពិភពលោក" in ws
    mixed = "សួស្តីបងប្អូន! ថ្ងៃនេះ 😀ឲ្យបាន"  # punctuation, spaces and a non-BMP emoji keep offsets right
    assert "".join(kw.words(mixed)) == mixed


@ICU
@pytest.mark.parametrize("text", [ANGKOR, WATER, ANGKOR + "។ " + WATER])
@pytest.mark.parametrize("width", [8, 12, 16, 22])
def test_wrap_breaks_only_between_words(text, width):
    lines = cap.wrap(text, width)
    assert "".join(lines).replace(" ", "") == text.replace(" ", "")
    for ln in lines:
        assert cap.display_len(ln) <= width or len(kw.words(ln.strip())) == 1  # only a single over-long word may overflow
    # every cut inside an unspaced run is a dictionary word boundary
    for a, b in zip(lines, lines[1:]):
        joined = a + b
        if a.endswith(" ") or not cap.is_khmer(a[-1:] + b[:1]):
            continue
        assert len(a) in kw.boundaries(joined), (a, b)
        assert b[0] not in "!?។៕,.", b


@ICU
def test_two_line_run_is_balanced_without_orphans():
    lines = cap.wrap(ANGKOR, 20)
    assert len(lines) == 2
    assert abs(cap.display_len(lines[0]) - cap.display_len(lines[1])) <= 8


@ICU
def test_karaoke_units_are_words():
    toks = cap.karaoke_tokens(ANGKOR)
    assert toks[0] == "ប្រាសាទអង្គរវត្ត"
    assert "".join(toks) == ANGKOR
    assert all(len(cap.clusters(t)) > 1 for t in toks)  # one-cluster words such as "ដ៏" are attached


def test_fallback_without_icu(monkeypatch):
    monkeypatch.setattr(kw, "boundaries", lambda text: None)
    monkeypatch.setattr(kw, "words", lambda text: None)
    lines = cap.wrap(WATER, 12)
    assert "".join(lines) == WATER
    assert all(cap.display_len(ln) <= 12 for ln in lines)
    toks = cap.karaoke_tokens(WATER)
    assert "".join(toks) == WATER  # old 3-cluster groups


def test_latin_text_unchanged():
    assert cap.wrap("Angkor Wat is the largest religious monument in the world", 20) == [
        "Angkor Wat is the", "largest religious", "monument in the", "world"]
