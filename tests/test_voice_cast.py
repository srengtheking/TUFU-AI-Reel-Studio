"""Character voices with simulated speech. These tests prove the rules (no stock voice by accident, locks, one voice for one character), not how a voice sounds."""

import numpy as np
import pytest

from app.assistant import take_check, voice_cast
from app.assistant.anime import Line
from app.assistant.movie_dubbing import Movie
from app.db import session
from tests.test_movie_director import KM, URL, reopen, save, start
from tests.test_movie_dubbing import movie


def turn(hz, pace=3.0, level=-20.0, emotion=""):
    return {"label": 1, "confidence": 0.9, "start": 0, "end": 1, "pitch_hz": hz, "pace": pace, "pause": 0.2, "level_db": level, "emotion": emotion}


@pytest.fixture()
def booth(monkeypatch, media_dir):
    """VoxCPM2 "speaks"; every design gets a pitch and a direction in the likeness space from a table the test can change."""
    from app import voices
    from app.providers import tts, voxcpm

    class Booth:
        made, clear, vectors = [], {}, {}
        ready = True

    Booth.made, Booth.clear, Booth.vectors = [], {}, {}

    def narrate(s, spec, text, lang, path, check=None):
        assert spec.engine == "voxcpm", "a stock voice spoke"
        Booth.made.append(spec)
        path.write_bytes((media_dir / "music.wav").read_bytes())
        return tts.TTSResult(path, 3)

    def listen(ctx, files):
        out = []
        for i in range(len(files)):
            vector = [0.0] * 60
            vector[i % 60] = 1.0
            out.append({"pitch_hz": 200.0, "vector": Booth.vectors.get(i, vector)})
        return out

    monkeypatch.setattr(voices, "narrate", narrate)
    monkeypatch.setattr(voxcpm, "status", lambda s, **k: {"model_present": Booth.ready})
    monkeypatch.setattr(voice_cast, "listen_to", listen)
    monkeypatch.setattr(voice_cast, "clearness", lambda ctx, wav, text: Booth.clear.get(len(Booth.made), 0.9))
    return Booth


def film(client, media_dir, lines=4, **actor):
    doc = movie(client, media_dir, lines)
    for x in doc["lines"]:
        x.update(text=KM, turns=[turn(210)])
    doc["characters"][0].update(actor)
    return doc


def test_traits_and_description_use_only_what_is_known(client, media_dir):
    doc = film(client, media_dir, identity="A woman, about 26", personality="arrogant and persistent")
    parsed = Movie.model_validate({k: v for k, v in doc.items() if k != "revision"})
    x = voice_cast.traits(parsed, parsed.characters[0])
    assert (x["person"], x["age"], x["temper"]) == ("woman", 26, ["arrogant", "persistent"]) and x["pitch_hz"] == 210
    text = voice_cast.describe(x)
    assert text.startswith("A woman of 26, clear medium voice") and "arrogant and persistent" in text
    assert voice_cast.describe(x, 1) != text
    # Nothing is known about the person: the description names the register of the voice, no age, no sex.
    parsed.characters[0].identity = "Speaker 2"
    unknown = voice_cast.traits(parsed, parsed.characters[0])
    assert (unknown["person"], unknown["age"]) == ("", None) and "person with a feminine voice" in voice_cast.describe(unknown)


def test_a_man_never_gets_a_voice_that_is_heard_as_a_woman():
    father = {"person": "man", "age": 55, "pitch_hz": 159}
    assert voice_cast.wrong_register(father, 225) and not voice_cast.wrong_register(father, 140)
    assert voice_cast.wrong_register({"person": "woman", "age": 52, "pitch_hz": 265}, 150)
    assert voice_cast.wrong_register({"person": "", "age": None, "pitch_hz": 119}, 190)
    assert not voice_cast.wrong_register({"person": "", "age": None, "pitch_hz": 175}, 190)  # nobody knows: not judged
    assert not voice_cast.wrong_register({"person": "man", "age": 9, "pitch_hz": 260}, 250)  # a boy
    # Shouting raises the measured pitch. An older man is still not described as light and high.
    loud = father | {"temper": [], "pace": None, "level": None, "pitch_spread": 8.0}
    assert voice_cast.describe(loud).startswith("A man of 55, clear medium male voice")
    near = {"vector": [1.0, 0.0], "clear": 0.9, "shift": 4.0, "wrong": True}
    assert voice_cast.choose([near], []) is None


def test_a_line_far_from_its_voice_is_marked():
    from app.assistant import take_check

    assert take_check.flags({"hz": 245, "voice_hz": 140}, 2, 8) == ["register"]
    assert take_check.flags({"hz": 180, "voice_hz": 140}, 2, 8) == []
    assert take_check.flags({"hz": 95, "voice_hz": 150}, 2, 8) == []  # deeper, but still a man
    assert take_check.flags({"hz": 150, "voice_hz": 250}, 2, 8) == ["register"]


def test_the_most_distinct_clear_voice_is_chosen():
    def row(vector, clear=0.9, far=0.0):
        return {"vector": vector, "clear": clear, "shift": far}

    taken = [("Dara", [1.0, 0.0, 0.0])]
    rows = [row([1.0, 0.1, 0.0]), row([0.0, 1.0, 0.0]), row([0.0, 0.0, 1.0], clear=0.3), row([0.0, 0.0, 1.0], far=11)]
    assert voice_cast.choose(rows, taken) == 1 and rows[0]["nearest_name"] == "Dara"
    assert voice_cast.choose(rows[2:], taken) is None  # unclear, or in another register: nobody is cast by force


def test_a_line_has_no_voice_until_somebody_chooses_one(settings):
    assert Line(speaker="A", start=0, end=1, source="", text=KM).voice is None


def test_versions_are_proposed_chosen_locked_and_remembered(client, media_dir, run_jobs, booth, settings):
    doc = film(client, media_dir, identity="A woman, about 26")
    doc["characters"][0]["voice"] = "Sreymom"
    pid = save(client, doc)
    actor = doc["characters"][0]["id"]
    before = client.get(f"{URL}/{pid}/cast").json()
    assert before["totals"]["stock_lines"] == 4 and before["characters"][0]["model"] == "km-KH-SreymomNeural"
    assert client.post(f"{URL}/{pid}/cast", json={"authorized": False}).status_code == 403
    assert client.put(f"{URL}/{pid}/cast/{actor}", json={"locked": True}).status_code == 409  # a stock voice is not an own voice

    job = start(client, run_jobs, pid, "cast", authorized=True)
    assert job["status"] == "done", job["error"]
    entry = job["result"]["characters"][actor]
    assert len(entry["versions"]) == 3 and len({v["design"] for v in entry["versions"]}) == 3 and entry["preset"] is None
    assert reopen(client, pid)["characters"][0]["voice"] == "Sreymom"  # only proposed
    assert client.get(f"/media/{job['id']}/{entry['versions'][0]['file']}").status_code == 200

    now = client.put(f"{URL}/{pid}/cast/{actor}", json={"job": job["id"], "version": 1, "locked": True}).json()
    row = now["characters"][0]
    assert (row["kind"], row["locked"], row["design"]) == ("designed", True, entry["versions"][1]["design"]) and now["totals"]["stock_lines"] == 3
    assert [h["why"] for h in row["history"]] == ["saved", "chosen"]
    assert client.get(f"{URL}/{pid}/cast/{actor}/voice.wav").status_code == 200

    # Locked: neither the manager, nor another casting, nor an old page of the project replaces it.
    assert client.put(f"{URL}/{pid}/cast/{actor}", json={"voice": "Piseth"}).status_code == 409
    assert client.post(f"{URL}/{pid}/cast", json={"authorized": True, "characters": [actor]}).status_code == 409
    changed = reopen(client, pid)
    changed["characters"][0]["voice"] = "Piseth"
    assert client.put(f"{URL}/{pid}", json=changed).status_code == 409
    assert client.put(f"{URL}/{pid}/cast/{actor}", json={"locked": False, "voice": "Piseth"}).json()["characters"][0]["kind"] == "stock"  # by hand it stays possible

    report = client.get(f"{URL}/{pid}/cast/lines").json()
    assert report["kinds"] == {"stock": 4} and {x["provider"] for x in report["lines"]} == {"Edge TTS (online)"} and report["lines"][0]["in_copy"] is None


def test_automatic_casting_needs_the_local_voice_and_never_uses_a_stock_voice(client, media_dir, run_jobs, booth):
    doc = film(client, media_dir)
    doc["characters"][0]["voice"] = ""
    pid = save(client, doc)
    booth.ready = False
    job = start(client, run_jobs, pid, "cast", authorized=True, apply=True)
    assert job["status"] == "failed" and "Stock voices are never used" in job["error"] and reopen(client, pid)["characters"][0]["voice"] == ""
    booth.ready = True
    job = start(client, run_jobs, pid, "cast", authorized=True, apply=True)
    voice = reopen(client, pid)["characters"][0]["voice"]
    assert job["status"] == "done" and len(voice) == 32 and client.post(f"{URL}/{pid}/cast", json={"authorized": True}).status_code == 409
    made = len(booth.made)
    again = start(client, run_jobs, pid, "cast", authorized=True, characters=[doc["characters"][0]["id"]])
    assert len(booth.made) == made + 3 and {v["seed"] for v in again["result"]["characters"][doc["characters"][0]["id"]]["versions"]}.isdisjoint(
        {v["seed"] for v in job["result"]["characters"][doc["characters"][0]["id"]]["versions"]})


def test_voices_of_another_owner_are_private(client, media_dir, settings):
    pid = save(client, film(client, media_dir))
    with session(settings) as db:
        other = db.execute("INSERT INTO studio_users(username,email,full_name,lang,role,enabled,password_hash,created) VALUES('b','b','B','en','creator',1,'',0)").lastrowid
        db.execute("UPDATE dub_projects SET owner=? WHERE id=?", (other, pid))
    for path in ("cast", "cast/lines"):
        assert client.get(f"{URL}/{pid}/{path}").status_code == 404
    assert client.post(f"{URL}/{pid}/cast", json={"authorized": True}).status_code == 404


def test_sound_hints():
    t = np.arange(3 * 16000) / 16000

    def voice(hz):  # many harmonics like a voice; a bare sine stays at its top for long
        phase = 2 * np.pi * np.cumsum(hz * np.ones(len(t))) / 16000
        x = sum(np.cos(k * phase) / k for k in range(1, 12))
        return 0.5 * x / np.abs(x).max()

    flat, lively = voice(150), voice(150 * 2 ** (np.sin(2 * np.pi * t) * 4 / 12))
    assert "flat" in take_check.flags(take_check.sound(flat), 3, 12)
    assert take_check.flags(take_check.sound(lively), 3, 12) == []
    assert "distorted" in take_check.flags(take_check.sound(np.clip(lively * 4, -0.5, 0.5)), 3, 12)
    assert "fast" in take_check.flags({}, 1.0, 9, 1.2) and take_check.flags({}, 1.0, 3, 1.2) == []
    assert take_check.sound(np.zeros(16000)) == {"clipped": 0.0, "moves": None, "hz": None}
