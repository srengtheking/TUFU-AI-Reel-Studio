"""Voice grouping and dialogue cues. Made-up vectors check the rules, not the quality on real voices (docs/DUBBING_ACCEPTANCE.md)."""

import json

import numpy as np

from app.assistant.anime_auto import join_short
from app.assistant.diarize import cluster
from app.providers.transcribe import utterances


def film(people: int, each: int, noise: float, size: int = 192, seed: int = 1):
    rng = np.random.default_rng(seed)
    voices = rng.normal(size=(people, size))
    voices /= np.linalg.norm(voices, axis=1, keepdims=True)
    who = np.tile(np.arange(people), each)
    samples = voices[who] + noise * rng.normal(size=(len(who), size)) / np.sqrt(size)
    return who, samples.tolist(), voices


def test_many_voices_stay_apart_and_return_across_scenes():
    who, samples, _ = film(12, 30, 0.9)
    found = cluster(samples, [2.0] * len(samples))
    assert len(set(found["labels"])) == 12
    assert len(set(zip(who.tolist(), found["labels"]))) == 12
    assert json.dumps(found)  # goes into the database


def test_saved_characters_are_recognised_and_strangers_are_not():
    who, samples, voices = film(3, 10, 0.6)
    found = cluster(samples, [2.0] * len(samples), [(voices[0].tolist(), "hero"), (voices[1].tolist(), "friend")])
    named = {found["owners"][label - 1] for label, w in zip(found["labels"], who) if w == 2}
    assert found["owners"].count("hero") == found["owners"].count("friend") == 1 and named == {None}


def test_short_or_doubtful_samples_are_left_to_a_person():
    who, samples, voices = film(2, 10, 0.4)
    mixed = (voices[0] + voices[1]).tolist()
    found = cluster([*samples, mixed, samples[0], None], [2.0] * len(samples) + [2.0, 0.4, 2.0])
    assert all(c >= 0.75 for c in found["confidence"][: len(samples)])
    assert all(c < 0.75 for c in found["confidence"][len(samples) :]) and found["labels"][-1] is None
    assert cluster([None, []], [1.0, 1.0])["labels"] == [None, None]


def test_a_single_voice_was_compared_with_nobody():
    _, samples, _ = film(1, 12, 0.4)
    found = cluster(samples, [2.0] * len(samples))
    assert set(found["labels"]) == {1} and max(found["confidence"]) < 0.75  # below the line at which nobody looks any more


def test_utterances_end_at_sentences_and_pauses():
    found = utterances([(0, 0.4, " Get"), (0.4, 0.8, " up."), (1.6, 2.0, " Emo"), (3.4, 3.9, " Run!")])
    assert [x["text"] for x in found] == ["Get up.", "Emo", "Run!"]
    assert found[0]["start"] == 0 and found[-1]["end"] == 3.9


def test_join_short_needs_the_same_known_speaker():
    def line(start, end, group):
        return {"start": start, "end": end, "source": "Emo?", "group": group, "turns": [], "confidence": 0.9, "review": False, "emotion": ""}

    assert [x["source"] for x in join_short([line(0, 0.5, 1), line(0.7, 1.1, 1)])] == ["Emo? Emo?"]
    assert len(join_short([line(0, 0.5, 1), line(0.7, 1.1, 2)])) == 2
    assert len(join_short([line(0, 0.5, None), line(0.7, 1.1, None)])) == 2
    assert len(join_short([line(0, 0.5, 1), line(3, 3.4, 1)])) == 2


def test_line_times_from_whisper_can_be_saved_with_the_result():
    from app.assistant.movie_speakers import annotate

    t = np.float64
    lines = utterances([(t(0.0), t(1.0), "A."), (t(1.1), t(2.0), "B.")])
    annotate(lines, [])
    assert [x["overlap"] for x in lines] == [False, False] and json.dumps(lines)


def test_two_speakers_in_one_heard_line_are_split_only_when_both_voices_are_clear():
    from app.assistant.anime_auto import cut_clauses, join_clauses

    words = [(0.0, 1.2, "谁甩的谁啊，"), (1.2, 2.4, "我甩的他。"), (5.0, 5.3, "好，"), (5.3, 7.0, "走吧。")]
    heard = utterances(words)
    lines = cut_clauses([{"start": x["start"], "end": x["end"], "source": x["text"], "text": "", "emotion": "", "parts": x["parts"]} for x in heard])
    assert [(x["start"], x["end"], x["source"]) for x in lines] == [(0.0, 1.2, "谁甩的谁啊，"), (1.2, 2.4, "我甩的他。"), (5.0, 7.0, "好，走吧。")]

    def voiced(first, second, sure):
        rows = [dict(x, group=g, speaker=f"S{g}", confidence=c, review=c < 0.75, overlap=False, turns=[], voice=None) for x, g, c in zip(lines, (first, second, 1), (0.9, sure, 0.9))]
        return [(x["speaker"], x["source"], x["review"]) for x in join_clauses(rows)]

    assert voiced(1, 2, 0.9) == [("S1", "谁甩的谁啊，", False), ("S2", "我甩的他。", False), ("S1", "好，走吧。", False)]
    assert voiced(1, 2, 0.4)[0] == ("S1", "谁甩的谁啊，我甩的他。", True)  # unclear: one line again, for a person
    assert voiced(1, 1, 0.9)[0] == ("S1", "谁甩的谁啊，我甩的他。", False)
    assert [x["source"] for x in join_clauses([dict(x) for x in lines])] == ["谁甩的谁啊，我甩的他。", "好，走吧。"]  # speaker analysis missing


def test_text_the_recognizer_made_up_is_not_dialogue():
    from app.providers.transcribe import HINTS, real_lines

    def rows(*texts, step=1.0, length=0.9):
        return [{"start": i * step, "end": i * step + length, "text": t} for i, t in enumerate(texts)]

    made_up = rows("用简体中文和标点符号和标点符号。", "请不吝点赞 订阅 转发 打赏支持明镜与点点栏目", "字幕by索兰娅", "你好吗?", "他是普通人。")
    assert [x["text"] for x in real_lines(made_up, HINTS["zh"])] == ["你好吗?", "他是普通人。"]
    assert len(real_lines(rows(*["诶?"] * 10, step=0.1, length=0.1))) == 1
    assert len(real_lines(rows("Emo!", "Emo!", "No."))) == 3  # really said twice
