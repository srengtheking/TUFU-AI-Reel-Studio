"""Character recognition with made-up tracks and voices. Real accuracy is measured on labelled film lines (docs/DUBBING_ACCEPTANCE.md), not here."""

# ruff: noqa: F811
import numpy as np
import pytest

from app.assistant import faces, movie_speakers, who_speaks
from app.providers import gemini, llm
from tests.test_movie_director import URL, cloud, reopen, save, start  # noqa: F401
from tests.test_movie_dubbing import movie


def axis(n, size=128):
    v = np.zeros(size, dtype=np.float32)
    v[n] = 1
    return v


def track(start, seconds, who, moving):
    n = round(seconds * faces.FPS)
    return faces.Track(start, [(100, 100, 90, 110)], [moving] * n, axis(who), 0.9, shown=(start, (100, 100, 90, 110)))


@pytest.fixture
def film(client, media_dir, monkeypatch, settings):
    """Eight lines, two people. A speaks 0-3 and B 4-7; line 3 shows B silent while A speaks, line 7 shows nobody. All lines are saved as A."""
    doc = movie(client, media_dir, 8)
    a, b = (c["id"] for c in doc["characters"][:2])
    for i, line in enumerate(doc["lines"]):
        line.update(start=i * 0.7, end=i * 0.7 + 0.6, character=a if i < 4 or i == 7 else b, source=f"Line {i}")
    tracks = [track(i * 0.7, 0.6, 1 if i in (3, 4, 5, 6) else 0, np.float32(0.0 if i == 3 else 2.0)) for i in range(7)]
    monkeypatch.setattr(faces, "models", lambda s: ())
    scans = []
    monkeypatch.setattr(faces, "scan", lambda s, src, x, y, h, step=None, workers=2: scans.append(x) or tracks)
    voice = {line["id"]: (axis(0 if i < 4 else 1), 0.6) for i, line in enumerate(doc["lines"])}
    monkeypatch.setattr(movie_speakers, "line_vectors", lambda ctx, m: voice)
    return doc, a, b, scans


def run(client, run_jobs, pid, **more):
    return start(client, run_jobs, pid, "recognition", authorized=True, **more)


def test_silent_face_is_not_the_speaker_and_hidden_speaker_is_found_by_voice(client, run_jobs, film):
    doc, a, b, scans = film
    pid = save(client, doc)
    job = run(client, run_jobs, pid)
    assert job["status"] == "done", job
    assert len(scans) == 1
    seen = client.get(f"{URL}/{pid}/recognition").json()
    lines = [seen["lines"][x["id"]] for x in doc["lines"]]
    assert [x["measured"] for x in lines] == [a] * 4 + [b] * 4
    assert lines[3]["still"] == [b] and lines[3]["moving"] == [] and lines[0]["moving"] == [a]
    assert lines[7]["moving"] == lines[7]["still"] == []
    assert "vector" not in seen["people"][0] and {x["character"] for x in seen["people"]} == {a, b}
    # Without the conversation nothing is certain, and nothing was changed in the project.
    assert job["result"]["sure"] == [] and len(job["result"]["undecided"]) == 8
    assert reopen(client, pid)["lines"][7]["character"] == a
    assert client.get(f"{URL}/{pid}/recognition/{seen['people'][0]['id']}/0.jpg").status_code == 200
    assert client.get(f"{URL}/{pid}/recognition/{'0' * 32}/0.jpg").status_code == 404
    run(client, run_jobs, pid)
    assert len(scans) == 1  # the film is not looked at twice
    assert [x["id"] for x in client.get(f"{URL}/{pid}/recognition").json()["people"]] == [x["id"] for x in seen["people"]]


def test_conversation_and_measurement_make_a_sure_proposal_without_pictures(client, run_jobs, film, monkeypatch, cloud):
    doc, a, b, _ = film
    names = {c["id"]: c["name"] for c in doc["characters"]}
    sent = []

    def answer(s, prompt, schema, **k):
        sent.append(prompt)
        return {"lines": [{"id": i, "who": names[a] if i in (0, 1, 2, 6) else names[b] if i != 5 else "unknown"} for i in range(8)]}

    monkeypatch.setattr(llm, "generate_json", answer)
    pid = save(client, doc)
    done = run(client, run_jobs, pid, cloud=True)["result"]
    ids = [x["id"] for x in doc["lines"]]
    assert done["speakers"] == {ids[3]: {"from": a, "to": b}, ids[6]: {"from": b, "to": a}, ids[7]: {"from": a, "to": b}}
    assert done["sure"] == [ids[7]]  # for the two others the measurement names another person
    assert done["confirmed"] == [ids[0], ids[1], ids[2], ids[4]] and done["undecided"] == [ids[5]]
    assert len(sent) == 1 and "mouth_moves" in sent[0] and "jpg" not in sent[0] and "vector" not in sent[0]


def test_named_face_and_confirmed_line_win_in_the_next_analysis(client, run_jobs, film):
    doc, a, b, _ = film
    pid = save(client, doc)
    run(client, run_jobs, pid)
    root = f"{URL}/{pid}/recognition"
    c = doc["characters"][2]["id"]
    people = client.get(root).json()["people"]
    wrong = next(x for x in people if x["character"] == b)
    assert client.put(f"{root}/people/{wrong['id']}", json={"character": "f" * 32}).status_code == 404
    assert client.put(f"{root}/people/{wrong['id']}", json={"character": c}).status_code == 200
    line = doc["lines"][0]["id"]
    assert client.put(f"{root}/lines/{line}", json={"character": c}).json()["changed"]
    saved = {x["id"]: x for x in reopen(client, pid)["lines"]}
    assert saved[line]["character"] == c and not saved[line]["review"]
    done = run(client, run_jobs, pid)["result"]
    seen = client.get(root).json()
    assert next(x for x in seen["people"] if x["id"] == wrong["id"])["character"] == c
    assert seen["lines"][line]["measured"] == c and seen["lines"][line]["confirmed"]
    assert line not in done["undecided"] and line not in done["speakers"]


def test_settled_lines_of_another_part_teach_the_voices(client, run_jobs, film, monkeypatch, cloud):
    """The second part alone would keep its wrong names; the first part, once settled, shows whose voices these are."""
    doc, a, b, _ = film
    for line in doc["lines"][4:]:
        line["character"] = a
    names = {c["id"]: c["name"] for c in doc["characters"]}
    truth = [a] * 4 + [b] * 4
    doc["lines"][4]["character"] = b
    monkeypatch.setattr(llm, "generate_json", lambda s, prompt, schema, **k: {"lines": [{"id": i, "who": names[truth[i]]} for i in range(5)]})
    pid = save(client, doc)
    assert len(run(client, run_jobs, pid, cloud=True, end=3.4)["result"]["confirmed"]) == 5
    monkeypatch.setattr(faces, "scan", lambda *a, **k: [])
    assert run(client, run_jobs, pid, start=3.4)["status"] == "done"
    seen = client.get(f"{URL}/{pid}/recognition").json()["lines"]
    assert [seen[x["id"]]["measured"] for x in doc["lines"]] == truth


def test_quota_keeps_the_measurement(client, run_jobs, film, monkeypatch, cloud):
    doc, *_ = film

    def empty(*a, **k):
        raise gemini.QuotaExceeded("The free limit is used up")

    monkeypatch.setattr(llm, "generate_json", empty)
    pid = save(client, doc)
    job = run(client, run_jobs, pid, cloud=True)
    assert job["status"] == "done" and len(job["result"]["failed"][0]["cues"]) == 8 and job["result"]["speakers"] == {}


def test_permission_and_models_are_needed(client, film, monkeypatch):
    doc, *_ = film
    pid = save(client, doc)
    assert client.post(f"{URL}/{pid}/recognition", json={"authorized": False}).status_code == 403

    def missing(s):
        raise faces.ProviderError("not installed")

    monkeypatch.setattr(faces, "models", missing)
    assert client.post(f"{URL}/{pid}/recognition", json={"authorized": True}).status_code == 409


def test_most_useful_lines_are_asked_first():
    lines = [who_speaks.Spoken(str(i), i, i + 1.0, axis(0 if i < 5 else i), "a") for i in range(8)]
    result = {x.id: ("a", 0.02 if x.id != "7" else 1.0) for x in lines}
    asked = who_speaks.ask(lines, result, 3)
    assert int(asked[0]) < 5 and sum(int(x) < 5 for x in asked) == 1  # one of the five alike lines is enough


def test_faster_take_ends_earlier():
    from app.assistant.dub_review import overrun

    row = {"selected": 2, "attempts": [{"seconds": 9.0, "speed": 1.0}, {"seconds": 2.3, "speed": 1.15}]}
    assert overrun(row, 1.5) == 0.5 and overrun({"attempts": []}, 1) is None


def test_conversation_decides_a_close_call_and_never_against_a_clear_voice():
    a, b = axis(0), axis(1)
    known = [who_speaks.Spoken(f"{w}{i}", i, i + 0.9, v, w, True) for i in range(6) for w, v in (("A", a), ("B", b))]
    between = (0.70 * a + 0.69 * b) / np.linalg.norm(0.70 * a + 0.69 * b)

    def who(vector, said):
        return who_speaks.decide([*known, who_speaks.Spoken("x", 20, 20.6, vector, "A")], {}, frozenset(), said)[0]["x"][0]

    assert who(between, {}) == "A" and who(between, {"x": "B"}) == "B"
    assert who(a, {"x": "B"}) == "A" and who(a, {"x": "nobody known"}) == "A"


def spoken(cue, vector, who="A", **more):
    return who_speaks.Spoken(cue, 20, 21.5, vector, who, **more)


def test_one_candidate_is_not_a_certain_speaker():
    lines = [who_speaks.Spoken(str(i), i, i + 0.9, axis(0), "A") for i in range(4)]
    result, _ = who_speaks.decide(lines, {})
    assert {x[0] for x in result.values()} == {"A"} and max(x[1] for x in result.values()) < who_speaks.SURE
    lines[0].faces = {0: 2.0}  # only a mouth that moves says more
    result, _ = who_speaks.decide(lines, {0: "A"})
    assert result["0"][1] >= who_speaks.SURE > result["1"][1]


def test_an_unknown_voice_or_none_at_all_stays_open():
    known = [who_speaks.Spoken(f"{w}{i}", i, i + 0.9, v, w, True) for i in range(6) for w, v in (("A", axis(0)), ("B", axis(1)))]

    def lead(line, said="A"):
        return who_speaks.decide([*known, line], {0: "A"}, frozenset(), {"x": said})[0]["x"]

    assert lead(spoken("x", axis(0)))[1] >= who_speaks.SURE
    assert lead(spoken("x", axis(5)))[1] < who_speaks.SURE  # like nobody: a stranger, whatever the old name and the conversation say
    assert lead(spoken("x", None))[1] < who_speaks.SURE  # no sample: the old name and the conversation alone prove nothing
    assert lead(spoken("x", None, faces={0: 2.0}))[1] >= who_speaks.SURE  # but the person is seen speaking


def test_overlaps_are_found_across_other_lines_and_in_any_order():
    lines = [dict(start=a, end=b) for a, b in ((8, 9), (3, 4), (0, 5), (1, 2))]
    turns = [{"start": x["start"], "end": x["end"], "label": 1, "confidence": 0.9} for x in sorted(lines, key=lambda x: x["start"])]
    movie_speakers.annotate(lines, turns)
    assert [x["overlap"] for x in lines] == [False, True, True, True] and [x["review"] for x in lines] == [False, True, True, True]


def test_lines_are_heard_again_with_their_present_times(client, settings, media_dir, monkeypatch, tmp_path):
    from types import SimpleNamespace

    from app.assistant import anime
    from app.assistant.movie_dubbing import Movie
    from app.db import session

    doc = movie(client, media_dir, 5)
    for i, line in enumerate(doc["lines"]):
        line.update(start=i * 1.0, end=i + (0.1 if i == 4 else 0.7))
    pid = save(client, doc)
    with session(settings) as db:
        uid = db.execute("SELECT owner FROM dub_projects WHERE id=?", (pid,)).fetchone()[0]
    ctx = SimpleNamespace(settings=settings, params={"project_id": pid, "asset_id": doc["asset_id"]}, job={"studio_user_id": uid}, id="x", deadline=0.0, work=tmp_path, check=lambda: None)
    monkeypatch.setattr(movie_speakers.client, "status", lambda s: {"speaker_model": {"present": True}})
    monkeypatch.setattr(anime, "separate", lambda ctx, src, d, i, voice, share, window: movie_speakers.pipeline.write_wav(np.zeros(16000 * 6, np.float32), 16000, voice))
    asked = []

    def features(self, ctx, wav, sound, spans):
        asked.append([(x["start"], x["end"]) for x in spans])
        return [{"index": x["index"], "embedding": None if x["index"] == 3 else [3.0, 4.0]} for x in spans]

    monkeypatch.setattr(movie_speakers.Ecapa, "features", features)
    film = media_dir / "long.mp4"
    saved = Movie.model_validate(reopen(client, pid))
    ids = [x["id"] for x in doc["lines"]]
    out = movie_speakers.exact_vectors(ctx, saved, film, (0, 5))
    assert asked[0][1] == (0.9, 1.8)  # a tenth of a second more on both sides
    assert set(out) == set(ids[:3]) | ({ids[4]} & set(out)) and np.allclose(out[ids[0]][0], [0.6, 0.8])
    movie_speakers.exact_vectors(ctx, saved, film, (0, 5))
    assert len(asked) == 1  # kept for the next analysis
    saved.lines[1].end += 0.2
    movie_speakers.exact_vectors(ctx, saved, film, (0, 5))
    assert len(asked) == 2 and len(asked[1]) == 1  # only the line that moved


def test_a_name_without_good_support_goes_to_the_review_list():
    from types import SimpleNamespace

    from app.assistant.recognition import verdicts

    sure = who_speaks.SURE
    cues = [SimpleNamespace(id=x, character="a") for x in ("fits", "thin", "other", "kept")]
    seen = {"fits": {"measured": "a", "lead": sure + 0.1}, "thin": {"measured": "a", "lead": sure / 2}, "other": {"measured": "b", "lead": sure + 0.1},
            "kept": {"measured": "b", "lead": sure, "confirmed": True}}
    done = verdicts(cues, seen, {})
    assert done["undecided"] == ["fits", "thin", "other"]
    assert done["open"] == ["thin", "other"]  # what a person confirmed is never asked again
    seen["thin"]["lead"] = seen["fits"]["lead"]
    assert verdicts(cues[1:2], seen, {"thin": "a"})["open"] == []
