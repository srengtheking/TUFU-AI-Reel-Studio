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
