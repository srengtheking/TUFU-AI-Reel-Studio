"""Clean original speech per character: what counts as clean, and that nothing is turned into a voice."""

from uuid import uuid4

import numpy as np

from app.assistant import references as R
from app.assistant.movie_dubbing import Character, Cue, Movie
from tests.test_movie_director import movie, save

SR = R.SR


def talk(seconds, hz=150):
    t = np.arange(int(seconds * SR)) / SR
    return (0.1 * sum(np.sin(2 * np.pi * hz * k * t) / k for k in range(1, 8))).astype(np.float32)


def cue(who, start, end, **more):
    return Cue(id=uuid4().hex, character=who, start=start, end=end, source="x", review=False, **more)


def test_only_certain_lines_without_another_speaker_are_looked_at():
    a, b = uuid4().hex, uuid4().hex
    good = cue(a, 0, 4)
    lines = [good, cue(a, 10, 11), cue(a, 20, 24), cue(b, 23, 26), cue(a, 30, 34).model_copy(update={"review": True})]
    film = Movie(title="x", asset_id=uuid4().hex, characters=[Character(id=a, name="A"), Character(id=b, name="B")], lines=lines, scenes=[])
    assert R.candidates(film, a) == [good]


def test_noise_silence_and_a_foreign_voice_are_named():
    voice, quiet = talk(4), np.zeros(4 * SR, np.float32) + 1e-4
    clean = R.judge(voice, quiet, 0.8, False)
    assert not clean["problems"] and clean["clean_db"] > 30 and clean["spoken"] == 4
    assert R.judge(voice, voice, 0.8, False)["problems"] == ["noise"]
    assert "unlike" in R.judge(voice, quiet, 0.2, False)["problems"]
    assert "other_voice" in R.judge(voice, quiet, 0.8, True)["problems"]
    assert "quiet" in R.judge(voice / 100, quiet / 1000, 0.8, False)["problems"]
    assert "clipped" in R.judge(np.clip(voice * 30, -1, 1), quiet, 0.8, False)["problems"]
    gaps = voice.copy()
    gaps[SR:] = 0
    assert "pauses" in R.judge(gaps, quiet, 0.8, False)["problems"]


def test_ranked_for_listening_and_never_made_a_voice(client, media_dir, monkeypatch, settings):
    from app.repository import VoicePresetRepo

    doc = movie(client, media_dir, 4)
    for x in doc["lines"]:
        x["review"] = False
    pid = save(client, doc)
    url = f"/api/assistant/dubbing-projects/{pid}/cast"
    who = doc["lines"][0]["character"]
    assert client.get(f"{url}/{who}/references").json()["measured"] == 0  # nothing separated yet
    assert client.get(f"{url}/clean/{doc['lines'][0]['id']}.mp3").status_code == 404
    monkeypatch.setattr(R, "SHORTEST", 0.1)
    monkeypatch.setattr(R, "chunks", lambda s, pid, movie, start, seconds: {"voice": talk(seconds), "rest": np.zeros(int(seconds * SR), np.float32)})
    before = VoicePresetRepo(settings).list()
    out = client.get(f"{url}/{who}/references").json()
    assert out["measured"] == out["lines"] > 0 and out["references"][0]["score"] >= out["references"][-1]["score"]
    sound = client.get(f"{url}/clean/{doc['lines'][0]['id']}.mp3")
    assert sound.status_code == 200 and sound.headers["content-type"] == "audio/mpeg"
    assert VoicePresetRepo(settings).list() == before
    assert client.get(f"{url}/{uuid4().hex}/references").status_code == 404
