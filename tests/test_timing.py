"""Placing the takes of a film: complete, in order, near the picture."""
import random
import time

import pytest

from app.assistant.timing import GAP_S, LATE_S, LEAD_S, LIVELIER, MAX_TEMPO, RUN_S, SLOWEST, arrange, paced


def test_a_line_that_fits_is_left_alone():
    assert arrange([(1, 3, 2.0), (4, 6, 2.0)]) == [(1, 1), (4, 1)]
    assert arrange([]) == []


def test_silence_round_a_line_is_used_before_the_voice_is_rushed():
    # 0.8 s in the film, 1.6 s in Khmer, silence on both sides: "Pleasure working with you!"
    place = arrange([(118.2, 119.0, 1.6)])[0]
    assert place and 117.8 <= place.start <= 118.2 and place.tempo <= 1.05
    assert place.start + 1.6 / place.tempo - 119.0 <= 0.5  # and the voice does not go on long after the mouth has closed
    # The next line is close: this one starts earlier instead.
    early, after = arrange([(10, 11, 1.4), (11.1, 12, 0.8)])
    assert early.start < 10 and early.start + 1.4 / early.tempo + GAP_S <= after.start + 1e-6


def test_a_line_may_lend_time_to_its_neighbour():
    first, second = arrange([(5, 5.8, 1.3), (5.8, 8, 1.2)])
    assert first and second and second.start >= first.start + 1.3 / first.tempo + GAP_S - 1e-6


def test_what_cannot_fit_is_named_and_the_others_stay():
    places = arrange([(0, 1, 0.9), (1.0, 1.4, 3.5), (1.4, 3, 1.5)])
    assert places[1] is None and places[0] and places[2]
    assert arrange([(9, 9.5, 1.8)], until=10)[0] is None  # nothing is spoken after the end of the film


def test_one_sentence_in_three_subtitles_is_one_breath():
    lines = [(27.0, 28.6, 1.0), (28.6, 29.0, 1.5), (29.0, 31.0, 1.9)]
    assert arrange(lines)[1] is None or arrange(lines)[2] is None
    places = arrange(lines, speakers=["A", "A", "A"])
    assert all(places) and places[1].start < 28.2
    assert None in arrange(lines, speakers=["A", "B", "A"])


def test_people_who_speak_at_once_may_still_do_so():
    places = arrange([(0, 3, 3.0), (1, 2, 1.0)])
    assert all(places) and places[1].start == 1


def test_a_long_line_reaches_over_a_short_one_into_the_third():
    # The first voice runs on beyond its own end. The second is short and inside it, the third begins when the first has ended in the film.
    lines = [(0, 4, 4.6), (1, 1.5, 0.5), (4.0, 6.0, 1.8)]
    first, second, third = arrange(lines)
    assert abs(second.start - 1) <= LATE_S and third.start + 1e-6 >= first.start + 4.6 / first.tempo
    # And two people who really speak at once keep that, also with a third line between them.
    places = arrange([(0, 4, 4.0), (1, 1.5, 0.5), (3, 5, 2.0)])
    assert [p.start for p in places] == [0, 1, 3]


def test_a_long_film_is_placed_in_order_within_the_limits():
    rng, at, lines = random.Random(4), 0.0, []
    for _ in range(3000):
        length = rng.uniform(0.4, 3.5)
        lines.append((at, at + length, length * rng.uniform(0.5, 1.7) if rng.random() > 0.05 else None))
        at += length + rng.choice([0.0, 0.0, 0.4, 0.4, 1.2, 4.0])
    began = time.monotonic()
    places = arrange(lines, at + 5)
    assert time.monotonic() - began < 8
    assert sum(p is not None for p in places) > 2700
    last = -9.0
    for (start, end, seconds), place in zip(lines, places, strict=True):
        if not place:
            continue
        stop = place.start + (seconds or end - start) / place.tempo
        assert start - LEAD_S - 1e-3 <= place.start <= start + LATE_S + 1e-3 and SLOWEST <= place.tempo <= MAX_TEMPO
        assert place.start >= last + GAP_S - 2e-3 or last - start < 1e-3
        if seconds:
            assert stop <= end + max(RUN_S, 1.5 - (end - start)) + 1e-3
        last = stop


def _settled(cues, takes, spare=None):
    """Takes are given in seconds, the best one of each line first."""
    from pathlib import Path

    from app.assistant.anime import Line
    from app.assistant.dub_quality import Take, _settle

    lines = {i: Line(speaker=who, start=a, end=b, text="ក") for i, (a, b, who) in enumerate(cues, 1)}
    # What a wrong choice looks like: the best sounding take is the longest one.
    attempts = {i: [Take("ក", Path("x"), s, cosine=0.9 - k / 10) for k, s in enumerate(group)] for i, group in enumerate(takes, 1)}
    chosen = _settle(lines, attempts, 100.0, (lambda i: Take("ក", Path("x"), spare[i]) if i in spare else None) if spare is not None else None)
    return [(chosen[i].seconds, chosen[i].problem) for i in lines]


CROWDED = [(5381.0 - 5370, 13.0, "Z"), (13.0, 14.6, "Z"), (15.0, 15.4, "Q"), (15.4, 17.4, "J"), (17.4, 18.6, "U")]


def test_a_longer_take_never_pushes_a_neighbour_out():
    # Real case, episode 9: line 1 took 3.06 s after the check. Line 3 lost its place, although nothing was wrong with it.
    assert _settled(CROWDED, [[3.06], [1.97], [1.176], [1.368], [0.85]])[2] == (1.176, "long")
    assert _settled(CROWDED, [[3.06, 1.9], [1.97], [1.176], [1.368], [0.85]]) == [(1.9, ""), (1.97, ""), (1.176, ""), (1.368, ""), (0.85, "")]


def test_the_take_that_was_measured_before_is_used_when_the_new_one_does_not_fit():
    others = [[1.97], [1.176], [1.368], [0.85]]
    assert _settled(CROWDED, [[3.06], *others], {1: 1.9})[0] == (1.9, "")
    # Nobody asks for it while everything fits, and a longer one is no help.
    assert _settled(CROWDED, [[1.8], *others], {1: 1.0})[0] == (1.8, "")
    assert _settled(CROWDED, [[3.06], *others], {1: 3.5})[0] == (3.06, "")


def test_the_better_sounding_take_stays_when_it_fits():
    assert _settled([(0, 4, "A"), (5, 9, "B")], [[3.5, 2.0], [3.0]]) == [(3.5, ""), (3.0, "")]


def test_a_line_that_no_take_fits_is_reported_not_cut():
    assert _settled([(0, 1, "A"), (1, 1.4, "B"), (1.4, 3, "C")], [[0.9], [3.5, 3.4], [1.5]])[1][1] == "long"


def test_short_sentence_is_stretched_a_little_but_never_into_the_next_voice():
    alone, tight, last = arrange([(0, 2, 1.0), (3, 5, 1.95), (4.0, 6, 2.0)])
    assert alone.tempo == SLOWEST
    assert tight.start + 1.95 / tight.tempo <= 5.001
    assert last.tempo == 1.0


def test_a_slow_recording_is_played_a_little_faster_and_a_quick_one_is_left_alone():
    lines = [(0, 3, 2.9), (4, 7, 1.5)]
    slow, quick = arrange(lines, syllables=[12, 14])
    before = arrange(lines)
    assert slow.tempo == pytest.approx(before[0].tempo * LIVELIER, abs=0.002)  # 4.1 syllables a second
    assert quick == before[1] and [p.start for p in (slow, quick)] == [p.start for p in before]


def test_a_recording_a_person_supplied_is_not_played_faster():
    from types import SimpleNamespace

    line = SimpleNamespace(text="រង់ចាំខ្ញុំ", recording=None)
    assert paced(line) > 0
    line.recording = "a" * 32
    assert paced(line) == 0 and arrange([(1, 3, 1.0)], syllables=[paced(line)]) == arrange([(1, 3, 1.0)])
