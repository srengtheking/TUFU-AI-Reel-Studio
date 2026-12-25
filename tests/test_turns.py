import shutil
import subprocess
from types import SimpleNamespace

import numpy as np
import pytest

from app import voices
from app.assistant import anime, scene_sound, turns
from app.media.ffmpeg import media_info
from app.providers import tts

SR = 16000
A, B, P = "a" * 32, "b" * 32, "c" * 32
WORDS = ["ពេលខ្ញុំសម្រេចចិត្តហើយ", "ខ្ញុំមិនដែលប្តូរចិត្តទេ។", "ចេះតែប្តូរចុះឡើង"]


def line(n, start, text=WORDS[0], who=A, **more):
    return anime.Line(cue_id=f"{n:032x}", character_id=who, speaker="x", start=start, end=start + 1, text=text, preset=P, **more)


def sound(*parts):
    """(speech?, seconds) ..."""
    t = lambda s: np.arange(int(s * SR)) / SR  # noqa: E731
    return np.concatenate([0.3 * np.sin(2 * np.pi * 150 * t(s)) if on else np.zeros(int(s * SR)) for on, s in parts]).astype(np.float32)


def test_a_person_keeps_the_turn_while_others_answer():
    rows = [line(1, 0, WORDS[0]), line(2, 3, WORDS[1], who=B), line(3, 5, WORDS[2]), line(4, 60, WORDS[0])]
    turns.give_turns(rows)
    assert rows[0].turn == rows[2].turn == (WORDS[0], WORDS[2]) and (rows[0].part, rows[2].part) == (0, 1)
    assert not rows[1].turn and not rows[3].turn  # alone, and after a long silence


def test_other_acting_a_new_take_and_too_much_text_are_not_joined():
    rows = [line(1, 0), line(2, 2, emotion="angry"), line(3, 4, generation=1), line(4, 6)]
    turns.give_turns(rows)
    assert rows[0].turn and rows[3].part == 1 and not rows[1].turn and not rows[2].turn
    mood = lambda e, **k: anime.Delivery(emotion=e, **k)  # noqa: E731
    rows = [line(1, 0, WORDS[0] * 2, delivery=mood("sad")), line(2, 2, delivery=mood("angry")), line(3, 4, delivery=mood("angry", styles=["shouting"]))]
    turns.give_turns(rows)
    assert len(rows[0].turn) == 2 and rows[1].turn_emotion == rows[0].turn_emotion and "sad" in rows[0].turn_emotion and not rows[2].turn
    many = [line(n, 2 * n) for n in range(40)]
    turns.give_turns(many)
    assert max(sum(turns.khmer_dict.syllables(t) for t in x.turn) for x in many) <= turns.MOST_SYLLABLES
    assert len({(x.turn, x.start - 2 * x.part) for x in many}) > 1


def test_the_recording_is_cut_only_in_pauses_and_not_guessed():
    cuts = turns.cut(scene_sound.levels(sound((0, 0.2), (1, 1.5), (0, 0.4), (1, 0.7), (0, 0.1), (1, 0.8), (0, 0.4), (1, 1.2), (0, 0.2))), WORDS)
    assert np.allclose(cuts, [(0.2, 1.7), (2.1, 3.7), (4.1, 5.3)], atol=0.05)  # the short gap stays inside the second line
    assert turns.cut(scene_sound.levels(sound((1, 4))), WORDS) is None
    assert turns.cut(scene_sound.levels(sound((1, 0.15), (0, 0.4), (1, 0.15), (0, 0.4), (1, 6))), WORDS) is None  # words of a line are missing


def test_several_pauses_follow_the_actor_in_order():
    take = sound((1, 0.8), (0, 0.15), (1, 0.8), (0, 0.15), (1, 0.8))
    actor = scene_sound.levels(sound((1, 1), (0, 0.9), (1, 1), (0, 0.6), (1, 1)))
    found = scene_sound.rests(scene_sound.levels(take), actor, 2.0)
    assert [x[0] for x in found] == pytest.approx([0.88, 1.83], abs=0.04) and [x[1] for x in found] == pytest.approx([0.75, 0.45], abs=0.06)
    assert sum(x[1] for x in scene_sound.rests(scene_sound.levels(take), actor, 0.9)) <= 0.8  # never past the lips
    assert scene_sound.rests(scene_sound.levels(take), actor, 0.3) == []


def test_a_short_dip_is_a_pause_only_at_a_comma():
    take = scene_sound.levels(sound((1, 0.5), (0, 0.06), (1, 0.6), (0, 0.06), (1, 0.6)))
    actor = scene_sound.levels(sound((1, 0.6), (0, 0.8), (1, 1.6)))
    assert scene_sound.rests(take, actor, 1.2) == []
    (at, longer), = scene_sound.rests(take, actor, 1.2, [0.3])
    assert at == pytest.approx(0.53, abs=0.03) and longer > 0.6
    assert scene_sound.rests(take, actor, 1.2, [0.45]) == []  # no dip at the comma: no word is cut open
    assert turns.commas("ម្យ៉ាងទៀត, ខ្ញុំមាន") and turns.commas("កញ្ញា ជៀង") == []


@pytest.mark.parametrize("clear,strays", [(True, 0), (False, 0), (True, 1)])
def test_lines_come_from_one_recording_or_are_spoken_alone(settings, tmp_path, monkeypatch, clear, strays):
    asked = []
    off = [5.0] * 2 * strays + [0.0] * 9  # both lines of the first recording are too high
    monkeypatch.setattr("app.assistant.take_check.away", lambda *a: off.pop(0))

    def narrate(s, spec, text, lang, path, check=None, whole=False):
        asked.append(text)
        parts = ((1, 1.4), (0, 0.5), (1, 1.3)) if whole and clear else ((1, 1.5),)
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(SR), "-ac", "1", "-i", "-", str(path)], input=sound(*parts).tobytes(), check=True)
        return tts.TTSResult(path, 1)

    saved = {}
    monkeypatch.setattr(voices, "narrate", narrate)
    monkeypatch.setattr(anime, "anchored", lambda s, spec, check=None: spec)
    monkeypatch.setattr(anime, "approved", lambda *a: None)
    monkeypatch.setattr(anime, "spoken", lambda ctx, text: text)
    monkeypatch.setattr(anime, "_off", lambda *a: 0.0)
    monkeypatch.setattr(anime, "usual_way", lambda *a: "alone")
    monkeypatch.setattr(anime, "checkpoint", lambda ctx, stage, key, value=None: saved.update({(stage, key): value}) if value else saved.get((stage, key)))
    work = tmp_path / "work"
    work.mkdir()

    def ffmpeg(args):
        subprocess.run(["ffmpeg", "-v", "error", "-y", *map(str, args)], check=True)

    ctx = SimpleNamespace(settings=settings, params={"project_id": "d" * 32}, work=work, dir=tmp_path, check=lambda: None, ffmpeg=ffmpeg)
    rows = [line(1, 0, WORDS[0]), line(2, 2, WORDS[1])]
    turns.give_turns(rows)
    spec = voices.VoiceSpec("voxcpm", seed=1)
    takes = [anime.checkpoint_take(ctx, spec, x.text, work / f"quality-{n}-0.mp3", x) for n, x in enumerate(rows)]
    assert takes[0] != takes[1]
    if clear:
        assert asked == [turns.joined(WORDS[:2])] * (1 + strays)  # one request for both lines, another one when the voice jumped
        assert [media_info(t).duration for t in takes] == pytest.approx([1.5, 1.4], abs=0.12)
    else:
        assert asked == [turns.joined(WORDS[:2])] * 3 + WORDS[:2]  # tried three times, then line by line; no line is lost
    before = len(asked)
    assert anime.checkpoint_take(ctx, spec, rows[0].text, work / "quality-0-0.mp3", rows[0]) == takes[0] and len(asked) == before
    if clear and not strays:  # a recording from before the check is measured again, and only a bad one is made again
        at = next(k for k in saved if k[0] == "turntake")
        for high, more in ((0.0, 0), (6.0, 1)):
            old = {k: v for k, v in saved[at].items() if k not in ("tries", "measured")}
            saved.clear()
            saved[at], off[:] = old, [high] * 2 + [0.0] * 9
            shutil.rmtree(work)
            work.mkdir()
            for n, x in enumerate(rows):  # the lines cut out before must not hide it, and both come from the same recording
                anime.checkpoint_take(ctx, spec, x.text, work / f"quality-{n}-0.mp3", x)
            assert len(asked) == before + more and "tries" in saved[at]
        before = len(asked)
        return
    anime.checkpoint_take(ctx, spec, rows[0].text, work / "quality-0-1.mp3", rows[0])
    assert asked[before:] == WORDS[:1]  # another attempt speaks the line by itself


def test_a_whole_turn_beside_its_voice_is_a_fault_though_each_line_is_within_the_limit():
    from app.assistant.take_check import away, turn_away

    high = [320.0, 296.0, 320.0, 323.0]
    assert not any(away(246, x, True) for x in high) and turn_away(246, high) > 4
    assert turn_away(246, [250, 262, 320, 240]) == 0 and turn_away(246, [320, 320, None]) == 0  # one lively line; too few to judge
    assert turn_away(136, [102, 101, 104]) > 4 and turn_away(154, [190, 192, 195]) > 3  # the owner heard another man at 102 Hz
    assert turn_away(154, [135, 132, 138]) == 0 and turn_away(154, [77, 78, 76]) == 0  # a little deeper; half the height is a wrong measurement


def test_the_voices_job_hands_on_everything_that_belongs_to_the_turn():
    inside = {k for k, f in anime.Line.model_fields.items() if f.exclude}
    assert inside - set(turns.GIVEN) == {"room"}  # the silence behind the line is worked out by each job itself


def test_a_line_without_a_place_makes_the_turn_be_spoken_again():
    from app.assistant.timing import arrange

    rows = [line(1, 0, WORDS[0]), line(2, 2, WORDS[1]), line(3, 3.2, WORDS[2], who=B)]
    turns.give_turns(rows)
    first, second = rows[0].turn_room
    assert rows[1].turn_room == rows[0].turn_room and rows[2].turn_room == ()
    assert second == pytest.approx(1.15 * 1.2 + 0.5)  # the other person ends the time
    assert arrange([(5, 6, first - 0.01)])[0] and not arrange([(5, 6, first + 0.06)])[0]  # nothing beside it: exactly what the timing can place
    assert turns.too_long([(0, 2.3), (3, 4.7)], rows[0].turn_room) == [] and turns.too_long([(0, 2.3), (3, 5)], rows[0].turn_room) == [1]


def test_an_old_recording_with_a_line_that_is_too_long_is_replaced_once(settings, tmp_path, monkeypatch):
    lengths = [3.0, 3.0, 1.0]  # seconds of the second line in each new recording
    asked = []

    def narrate(s, spec, text, lang, path, check=None, whole=False):
        asked.append(spec.seed)
        parts = (1, 1.4), (0, 0.5), (1, lengths[len(asked) - 1])
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(SR), "-ac", "1", "-i", "-", str(path)], input=sound(*parts).tobytes(), check=True)
        return tts.TTSResult(path, 1)

    saved = {}
    monkeypatch.setattr("app.assistant.take_check.away", lambda *a: 0.0)
    monkeypatch.setattr(voices, "narrate", narrate)
    monkeypatch.setattr(anime, "spoken", lambda ctx, text: text)
    monkeypatch.setattr(anime, "checkpoint", lambda ctx, stage, key, value=None: saved.update({(stage, key): value}) if value else saved.get((stage, key)))
    ctx = SimpleNamespace(settings=settings, params={"project_id": "d" * 32}, work=tmp_path, check=lambda: None,
                          ffmpeg=lambda args: subprocess.run(["ffmpeg", "-v", "error", "-y", *map(str, args)], check=True))
    monkeypatch.setattr(turns, "cut", lambda level, texts: [(0.0, 1.4), (1.9, len(level) / 100)])
    rows = [line(1, 0, WORDS[0]), line(2, 2, WORDS[1])]
    turns.give_turns(rows)
    spec = voices.VoiceSpec("voxcpm", seed=1)
    with monkeypatch.context() as before:
        before.setattr(turns, "too_long", lambda cuts, room: [])
        anime._spoken_in_turn(ctx, spec, rows[1], tmp_path)
    at = next(iter(saved))
    saved[at] = {k: v for k, v in saved[at].items() if k != "measured"}  # as it was kept before lengths counted
    rows[0].turn_room = rows[1].turn_room = (2.5, 1.9)
    old = tmp_path / "old.wav"
    old.touch()
    assert len(asked) == 1 and anime._turn_changed(ctx, spec, rows[1], tmp_path, old)
    piece = anime._spoken_in_turn(ctx, spec, rows[1], tmp_path)
    assert len(asked) == len(set(asked)) == 3 and media_info(piece).duration < 1.2 and saved[at]["measured"]
    anime._spoken_in_turn(ctx, spec, rows[0], tmp_path)
    assert len(asked) == 3  # not asked for every line again


def test_a_line_of_a_turn_is_spoken_again_only_for_a_real_fault():
    from app.assistant.dub_quality import Take, keeps_turn

    take = lambda match, hz: Take("x", match=match, facts={"hz": hz, "voice_hz": 160.0})  # noqa: E731
    high = lambda hz: Take("x", match=0.9, facts={"hz": hz, "voice_hz": 246.0})  # noqa: E731
    assert keeps_turn(high(280.0)) and not keeps_turn(high(350.0))  # a woman six semitones too high is another woman
    assert keeps_turn(take(0.6, 175.0)) and not keeps_turn(take(0.3, 160.0)) and not keeps_turn(take(1.0, 250.0))


def test_a_line_that_would_end_early_gets_a_calmer_sample_and_its_own_turn(settings):
    rows = [line(n, 3 * n, WORDS[n % 2]) for n in range(4)]
    for x in rows[2:]:
        x.end = x.start + 2.9  # the actor needs far longer for it
    short = line(9, 14, "យល់ទេ?")
    short.end = short.start + 2
    turns.give_turns([*rows, short])
    assert [x.slow for x in [*rows, short]] == [False, False, True, True, False]
    assert rows[2].turn == rows[3].turn == (WORDS[0], WORDS[1]) and rows[0].turn == (WORDS[0], WORDS[1], "យល់ទេ?")


def test_the_calmer_sample_is_longer_and_only_made_of_a_designed_voice(settings, tmp_path):
    folder = settings.data_dir / "dubbing" / "designed"
    folder.mkdir(parents=True)
    for path in (folder / "a.wav", tmp_path / "person.wav"):
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(SR), "-ac", "1", "-i", "-", str(path)], input=sound((1, 2.0)).tobytes(), check=True)
    calm = anime.slower(settings, voices.VoiceSpec("voxcpm", ref_path=folder / "a.wav")).ref_path
    assert calm != folder / "a.wav" and media_info(calm).duration == pytest.approx(2.0 / anime.SLOW_SAMPLE, abs=0.08)
    person = voices.VoiceSpec("voxcpm", ref_path=tmp_path / "person.wav")
    assert anime.slower(settings, person) == person  # no further copy of a recording of a real person


def test_guessed_moods_do_not_split_a_person_and_a_chosen_one_does():
    from app.assistant.anime_auto import steady
    from app.assistant.movie_director import tone
    from app.assistant.movie_dubbing import Cue

    moods = ["happy", "neutral", "angry"]
    guessed = [{"emotion": m} for m in moods]
    before = [line(n, 3 * n, WORDS[n], emotion=m) for n, m in enumerate(moods)]
    turns.give_turns(before)
    assert not any(x.turn for x in before)
    steady(guessed)
    rows = [line(n, 3 * n, WORDS[n], emotion=x["emotion"]) for n, x in enumerate(guessed)]
    turns.give_turns(rows)
    assert all(len(x.turn) == 3 for x in rows)
    rows[1].emotion = "crying"  # the owner's own choice
    turns.give_turns(rows)
    assert len(rows[0].turn) == 2 and not rows[1].turn
    turn = {"start": 0, "end": 1, "confidence": 1, "level_db": -20, "emotion": "angry"}
    cue = Cue(id=A, character=B, start=0, end=1, emotion="neutral", turns=[turn])
    assert tone(cue) == "angry" and tone(cue.model_copy(update={"emotion": "sad"})) == "sad"  # the words still get the hint
