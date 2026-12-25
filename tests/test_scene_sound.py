"""Khmer voices in the place of the original ones, the sound of the room in pauses, and the acting director's limits."""
import numpy as np
import pytest

from app.assistant import acting, scene_sound as ss, take_check

SR = ss.SR


def voice(hz, seconds, level=0.2):
    """A buzz with syllables, like speech to a level meter."""
    t = np.arange(int(seconds * SR)) / SR
    x = sum(np.sin(2 * np.pi * hz * k * t) / k for k in range(1, 12))
    return (level * x / np.abs(x).max() * (0.55 + 0.45 * np.sin(2 * np.pi * 4 * t))).astype(np.float32)


def test_breath_and_room_are_kept_between_the_words_but_no_words():
    rng = np.random.default_rng(1)
    stem = (0.0005 * rng.standard_normal(12 * SR)).astype(np.float32)
    stem[2 * SR : 4 * SR] += voice(150, 2)
    stem[5 * SR : int(5.4 * SR)] += (0.006 * rng.standard_normal(int(0.4 * SR))).astype(np.float32)  # a breath
    stem[7 * SR : 8 * SR] += voice(220, 1)
    # The second subtitle stays much longer than the words.
    kept = ss.pauses(ss.levels(stem), [(2, 4), (7, 11)])
    assert any(a < 5 and b > 5.4 for a, b in kept)
    assert any(a < 8.3 and b > 11 for a, b in kept)
    assert not any(a < 3.9 and b > 2.1 or a < 7.9 and b > 7.1 for a, b in kept)
    assert ss.pauses(ss.levels(stem), []) == []


def test_loud_sound_of_the_dialogue_track_is_never_taken_for_a_pause():
    stem = np.zeros(10 * SR, dtype=np.float32)
    stem[SR : 3 * SR] = voice(200, 2, 0.9)
    stem[5 * SR : 6 * SR] = voice(200, 1, 0.08)  # somebody speaks quietly, and no line covers it
    assert not any(a < 5.9 and b > 5.1 for a, b in ss.pauses(ss.levels(stem), [(1, 3)]))


def test_loudness_follows_the_original_within_limits():
    stem = np.concatenate([voice(150, 2, 0.2), voice(150, 2, 0.2), voice(150, 2, 0.8), voice(150, 2, 0.02), np.zeros(2 * SR, np.float32)])
    spans = [(0, 2), (2, 4), (4, 6), (6, 8), (8, 10)]
    out = ss.places(stem, spans, [(0, 5)])
    assert out[0].gain == pytest.approx(0, abs=0.3) and out[2].gain == ss.LOUDER and out[3].gain == ss.SOFTER
    assert out[4].gain == 0  # nothing was heard: the usual level


def test_a_room_changes_the_voice_and_plain_does_not():
    x = voice(150, 1)
    assert ss.Place().plain and np.allclose(ss.put(x, ss.Place(), SR), x, atol=1e-6)
    wet = ss.put(x, ss.Place(room=0.4), SR)
    assert len(wet) > len(x) and 0 < np.abs(wet[len(x) + 200 : len(x) + 2000]).max() < 0.5 * np.abs(x).max()


def test_pitch_is_not_fooled_by_breath():
    rng = np.random.default_rng(2)
    x = np.concatenate([voice(105, 0.5), (0.05 * np.diff(rng.standard_normal(int(0.6 * SR) + 1))).astype(np.float32)])
    assert take_check.sound(x)["hz"] == pytest.approx(105, abs=3)


@pytest.mark.parametrize("voice_hz,line,wrong", [(109, 160, False), (109, 230, True), (150, 95, False), (174, 233, True), (262, 150, True), (262, 205, False), (180, 170, False), (None, 200, False)])
def test_register(voice_hz, line, wrong):
    assert bool(take_check.strays(voice_hz, line)) is wrong


def test_acting_needs_support_from_the_original():
    ask = {"id": 0, "emotion": "angry", "intensity": 0.9, "styles": ["shouting", "sarcastic", "crying"], "pace": 50}
    quiet = acting.allowed(ask, {"louder_db": -6, "pace": 1.0}, "Go away")
    assert quiet and quiet.styles == ["sarcastic"] and quiet.intensity == 0.6 and quiet.pace == 0
    loud = acting.allowed(ask, {"louder_db": 7, "pace": 1.6}, "Go away")
    assert loud and "shouting" in loud.styles and loud.pace > 10
    assert "whispering" in acting.allowed({"emotion": "calm", "intensity": 0.3, "styles": ["whispering"]}, {}, "[whispers] Come here").styles
    assert acting.allowed({"emotion": "furious", "intensity": 1}, {}, "") is None and acting.allowed({}, {}, "") is None


def test_finished_sound_names_lost_room_and_unspoken_words():
    rng = np.random.default_rng(3)
    room = (0.01 * rng.standard_normal(10 * SR)).astype(np.float32)
    stem = np.zeros(10 * SR, np.float32)
    stem[2 * SR : 4 * SR] = voice(150, 2)
    stem[6 * SR : 7 * SR] = voice(150, 1)
    film = room + stem
    dub = room.copy()
    dub[2 * SR : 4 * SR] += voice(110, 2)
    dub[8 * SR : 9 * SR] = 0  # a hole
    out = ss.check(dub, film, stem, [(2, 4)], [(0, 1.9), (4.1, 5.9), (7.1, 10)])
    assert out["quieter"] == [8.0, 8.5] and out["unspoken"] == [6.0, 6.5] and out["left_db"] < -20
    assert not out["leaks"]
    whole = ss.check(film, film, stem, [], [])
    assert whole["left_db"] == pytest.approx(0, abs=1) and whole["leaks"][0] == 2.0
    # Words that came in through a wrongly placed pause are found although the pause was put there on purpose.
    late = dub.copy()
    late[3 * SR : int(3.5 * SR)] = film[3 * SR : int(3.5 * SR)]
    assert ss.check(late, film, stem, [(2, 3)], [(3, 3.5)])["leaks"] == [3.0, 3.25]
    assert not ss.check(late, film, stem, [(2, 3)], [(3, 3.5)], [(2, 4)])["leaks"]


def test_a_line_far_from_its_own_voice_is_unsteady_and_a_strong_feeling_may_go_further():
    from app.assistant import take_check
    from app.assistant.anime import Line
    from app.assistant.dub_quality import Take, _strange, strong

    calm = {"voice_hz": 109.2, "hz": 165.8}  # a real take of a calm line: seven semitones too high, and below every limit there was
    assert take_check.flags(calm, 2, 8) == ["unsteady"] and _strange(Take("x", facts=calm))
    assert not take_check.flags(calm | {"strong": True}, 2, 8)
    assert take_check.flags({"voice_hz": 109.2, "hz": 182, "strong": True}, 2, 8) == ["unsteady"]
    assert not take_check.flags({"voice_hz": 109.2, "hz": 140}, 2, 8) and not take_check.flags({"voice_hz": None, "hz": 140}, 2, 8)
    better = Take("x", facts={"voice_hz": 109.2, "hz": 115}, cosine=0.5)
    assert max(Take("x", facts=calm, cosine=0.7), better, key=Take.rank) is better
    line = {"start": 0, "end": 2, "text": "បាទ", "voice": "Piseth", "speaker": "A"}
    assert strong(Line(**line, delivery={"emotion": "angry", "intensity": 0.7})) and not strong(Line(**line, delivery={"emotion": "angry", "intensity": 0.4})) and not strong(Line(**line))


def test_a_full_line_is_never_told_to_be_slow():
    from types import SimpleNamespace

    from app.assistant import acting

    slow = {"emotion": "calm", "intensity": 0.3, "pace": -20}
    text = "ថ្ងៃនេះមានពិធីជប់លៀងប្រចាំឆ្នាំរបស់ពួកគេ។"
    assert acting.tight(SimpleNamespace(text=text, start=0, end=2)) and not acting.tight(SimpleNamespace(text=text, start=0, end=6))
    assert acting.allowed(slow, {}, "", True).pace == 0 and acting.allowed(slow, {}, "", False).pace == -20
    assert acting.allowed({**slow, "pace": 15}, {}, "", True).pace == 15


def test_a_short_khmer_sentence_waits_where_the_actor_waits():
    def spoken(*parts):
        return np.concatenate([voice(150, s) if on else np.zeros(int(s * SR), np.float32) for on, s in parts])

    take = spoken((1, 1.0), (0, 0.2), (1, 1.0))
    actor = ss.levels(spoken((1, 2.0), (0, 0.9), (1, 2.0)))
    at, longer = ss.rest(ss.levels(take), actor, 2.7)
    assert at == pytest.approx(1.1, abs=0.03) and longer == pytest.approx(0.7, abs=0.05)  # as long as the actor waits, not all the spare time
    assert ss.rest(ss.levels(take), actor, 0.7)[1] == pytest.approx(0.6, abs=0.05)  # never past the lips
    assert not ss.rest(ss.levels(take), actor, 0.4)
    assert not ss.rest(ss.levels(voice(150, 2.2)), actor, 2.7)  # no pause of its own: no word is cut open
    assert not ss.rest(ss.levels(take), ss.levels(voice(150, 4.9)), 2.7)
    longer_take = ss.wait(take, at, longer, SR)
    assert len(longer_take) == len(take) + int(longer * SR) and np.abs(np.diff(longer_take)).max() <= np.abs(np.diff(take)).max() * 1.01


def test_side_of_the_film_is_followed_only_when_it_is_really_there():
    stem = np.concatenate([voice(150, 2, 0.4), voice(150, 2, 0.4)])
    music = 0.1 * np.sin(2 * np.pi * 700 * np.arange(len(stem)) / SR)
    film = np.stack([stem * np.r_[np.full(2 * SR, 1.0), np.full(2 * SR, 1.0)] + 3 * music, stem * np.r_[np.full(2 * SR, 1.0), np.full(2 * SR, 0.5)]], axis=1)
    out = ss.sides((np.clip(film, -1, 1) * 32767).astype(np.int16), stem, [(0, 2), (2, 4)])
    assert out[0] == 0 and 4.5 < out[1] <= ss.PAN_MOST  # music on the left does not move the first voice
    both = ss.stereo(stem, out[1])
    left, right = (both[:, k] @ both[:, k] for k in (0, 1))
    assert 10 * np.log10(left / right) == pytest.approx(out[1], abs=0.1) and left + right == pytest.approx(2 * stem @ stem, rel=1e-3)


def noise(seconds, low, high, seed=1):
    y = np.fft.rfft(np.random.default_rng(seed).standard_normal(int(seconds * SR)))
    f = np.fft.rfftfreq(int(seconds * SR), 1 / SR)
    y[(f < low) | (f > high)] *= 0.01
    y = np.fft.irfft(y)
    return (0.2 * y / np.abs(y).max()).astype(np.float32)


def test_tone_belongs_to_the_scene_and_a_telephone_is_kept():
    wide, phone = [noise(1, 80, 7800, i) for i in range(8)], noise(1, 400, 3300, 9)
    stem = np.concatenate([*wide, phone, phone])
    spans = [(i, i + 1) for i in range(10)]
    tone, dull = ss.tones(stem, spans, [(0, 10)], ["A"] * 10)
    assert max(map(abs, tone[0])) < 1 and tone[8][0] == tone[8][2] == ss.PHONE_MOST and dull[8] < -10
    assert ss.tones(stem, spans, [(0, 10)], list(range(10)))[0][8] == (0, 0, 0)  # nobody is heard often enough to compare
    assert min(ss.tones(stem, spans[:9], [(0, 9)], ["A"] * 9)[0][8]) >= -ss.TONE_MOST  # one odd line is not a telephone
    out = ss.put(wide[0], ss.Place(tone=tone[8]), SR)
    assert ss.colour(out)[0] < ss.colour(wide[0])[0] - 10 and len(out) == len(wide[0])


def test_music_gives_way_only_where_it_covers_the_words():
    words, quiet, loud = voice(150, 2, 0.3), noise(2, 80, 7800) * 0.05, noise(2, 80, 7800) * 3
    out = ss.ducking(np.r_[words, words], np.r_[quiet, loud], [(0, 2), (2, 4)])
    assert out[0] == 0 and 0 < out[1] <= ss.DUCK_MOST


def test_mix_repairs_a_hole_and_removes_a_heard_word():
    stem = np.zeros(20 * SR, np.float32)
    stem[12 * SR : 13 * SR] = voice(200, 1, 0.5)
    own = [(2.0, 4.0), (10.0, 14.0)]
    out = ss.repaired(own, {"quieter": [6.0], "leaks": [12.25, 12.5]}, stem, [(8.0, 9.0)], 20.0)
    assert any(a <= 6 and b >= 6.5 for a, b in out) and not any(a < 12.8 and b > 12.2 for a, b in out) and (2.0, 4.0) in out
    # Under a Khmer line, or where an actor speaks, the film's own sound never comes back.
    assert ss.repaired(own, {"quieter": [8.2, 12.2]}, stem, [(8.0, 9.0)], 20.0) == own


def test_the_end_of_an_actors_word_is_no_missing_background():
    room = noise(6, 80, 7800) * 0.4
    word = np.zeros(6 * SR, np.float32)
    word[2 * SR : int(3.1 * SR)] = voice(200, 1.1, 0.5)
    film = room + word
    dub = film.copy()
    dub[2 * SR : int(3.1 * SR)] = 0.02 * room[2 * SR : int(3.1 * SR)]  # taken out until 3.1 s, the film's own sound follows
    own = [(3.12, 6.0)]
    assert ss.check(dub, film, word, [(1.0, 2.0)], own)["quieter"] == []
    dub[int(4.5 * SR) : int(5.2 * SR)] = 0  # a real hole beside it is still found
    assert ss.check(dub, film, word, [(1.0, 2.0)], own)["quieter"] == [4.5]


def test_a_trace_of_an_actor_in_the_music_is_hushed_only_where_it_is():
    own = [(2.0, 4.0)]
    assert ss.traces(own, {"leaks": [3.0, 10.0, 10.25]}) == [(pytest.approx(9.95), pytest.approx(10.55))]
    assert ss.traces(own, {}) == []


def test_the_bed_is_quieter_at_a_trace_and_nowhere_else(tmp_path):
    import subprocess
    from types import SimpleNamespace

    from app.assistant import anime

    for name in ("bed", "film"):
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=440:r=48000:d=4", "-ac", "2", str(tmp_path / f"{name}.wav")], check=True)
    ctx = SimpleNamespace(work=tmp_path, ffmpeg=lambda a: subprocess.run(["ffmpeg", "-v", "error", "-y", *map(str, a)], check=True))
    out = anime.keep_film_sound(ctx, tmp_path / "bed.wav", tmp_path / "film.wav", 0, [(3.0, 4.0)], [(1.0, 1.5)])
    ctx.ffmpeg(["-i", out, "-ac", 1, "-ar", SR, "-c:a", "pcm_s16le", tmp_path / "out.wav"])
    x = ss.read(tmp_path / "out.wav")
    level = lambda a, b: 20 * np.log10(np.sqrt((x[int(a * SR) : int(b * SR)] ** 2).mean()))  # noqa: E731
    assert level(1.1, 1.4) - level(0.2, 0.8) == pytest.approx(-12, abs=0.6)
    assert level(1.7, 2.8) == pytest.approx(level(0.2, 0.8), abs=0.2) and level(3.2, 3.8) == pytest.approx(level(0.2, 0.8), abs=0.2)
