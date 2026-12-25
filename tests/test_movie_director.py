"""Movie direction with simulated providers. These tests prove bookkeeping, never Khmer quality or voice likeness."""

import json
from uuid import uuid4

import pytest

from app.db import session
from conftest import upload
from tests.test_movie_dubbing import URL, movie

KM = "យើងទៅផ្ទះ"


@pytest.fixture()
def cloud(monkeypatch):
    """Pretend Gemini is configured. A test must replace every call it expects."""
    from app import khmer_quality
    from app.providers import llm

    monkeypatch.setattr(khmer_quality, "can_judge", lambda s: True)
    monkeypatch.setattr(llm, "generate_json", lambda *a, **k: pytest.fail("unexpected request"))


def save(client, doc, pid=None):
    reply = client.put(f"{URL}/{pid}", json=doc) if pid else client.post(URL, json=doc)
    assert reply.status_code == 200, reply.text
    return reply.json()["id"]


def reopen(client, pid):
    return client.get(f"{URL}/{pid}").json()["movie"]


def start(client, run_jobs, pid, action, **body):
    reply = client.post(f"{URL}/{pid}/{action}", json=body)
    assert reply.status_code == 201, reply.text
    run_jobs()
    return client.get("/api/jobs/" + reply.json()["id"]).json()


def test_long_film_is_translated_without_resending_it(client, media_dir, run_jobs, monkeypatch, cloud):
    from app import khmer_quality

    doc = movie(client, media_dir, 2100)
    doc["scenes"] = [{"id": uuid4().hex, "start": i * 420, "summary": f"Part {i}"} for i in range(10)]
    for i, line in enumerate(doc["lines"]):
        line.update(text="", source=f"Sentence number {i} of the film")
    pid = save(client, doc)
    assert client.put(f"{URL}/{pid}/mode", json={"production": True, "approved": True}).status_code == 200  # the whole film, not only the test episodes
    sent = []

    def polish(s, inputs, story="", translate=False, **kw):
        assert len(inputs) <= 12 and len(story) <= 1800
        sent.append(json.dumps(inputs) + story)
        return [KM] * len(inputs), []

    monkeypatch.setattr(khmer_quality, "polish_lines", polish)
    job = start(client, run_jobs, pid, "director", task="translate", consent=True)
    assert job["status"] == "done", job["error"]
    assert len(job["result"]["texts"]) == 2100 and not job["result"]["failed"]
    for i in (0, 1050, 2099):
        assert sum(f"Sentence number {i} of" in x for x in sent) == 1
    assert max(map(len, sent)) < 6000
    first = len(sent)
    # The answers were not saved in the document, so a second run finds them in the project's memory.
    again = start(client, run_jobs, pid, "director", task="translate", consent=True)
    assert again["result"]["reused"] == 2100 and len(sent) == first


def test_failed_scene_is_retried_alone(client, media_dir, run_jobs, monkeypatch, cloud):
    from app import khmer_quality
    from app.providers import ProviderError

    doc = movie(client, media_dir, 3)
    doc["scenes"] = [{"id": uuid4().hex, "start": i * 2, "summary": ""} for i in range(3)]
    for i, line in enumerate(doc["lines"]):
        line.update(text="", source=f"Go {i}")
    pid = save(client, doc)
    asked, broken = [], [True]

    def polish(s, inputs, story="", translate=False, **kw):
        asked.append(inputs[0]["source"])
        if inputs[0]["source"] == "Go 1" and broken[0]:
            raise ProviderError("temporary")
        return [KM], []

    monkeypatch.setattr(khmer_quality, "polish_lines", polish)
    result = start(client, run_jobs, pid, "director", task="translate", consent=True)["result"]
    assert set(result["texts"]) == {doc["lines"][0]["id"], doc["lines"][2]["id"]}
    assert result["failed"][0]["scene"] == doc["scenes"][1]["id"]
    broken[0] = False
    asked.clear()
    result = start(client, run_jobs, pid, "director", task="translate", consent=True, scenes=[doc["scenes"][1]["id"]])["result"]
    assert asked == ["Go 1"] and list(result["texts"]) == [doc["lines"][1]["id"]]


def test_short_answers_are_never_reused_unasked(client, media_dir, run_jobs, monkeypatch, cloud):
    from app import khmer_quality

    doc = movie(client, media_dir, 2)
    doc["lines"][1]["character"] = doc["lines"][0]["character"]
    doc["lines"][0].update(source="Right.", text=KM)
    doc["lines"][1].update(source="right", text="")
    pid = save(client, doc)
    seen = []
    monkeypatch.setattr(khmer_quality, "polish_lines", lambda s, x, *a, **k: (seen.extend(x), (["បាទ"], []))[1])
    result = start(client, run_jobs, pid, "director", task="translate", consent=True)["result"]
    assert result["reused"] == 0 and list(result["texts"].values()) == ["បាទ"]
    assert seen[0]["earlier_translation"] == KM


def test_story_notes_persist_and_continue_after_a_stop(client, media_dir, run_jobs, monkeypatch, cloud, settings):
    from app.providers import ProviderError, llm

    doc = movie(client, media_dir, 18)
    doc["plot"] = "My own plot"
    doc["scenes"] = [{"id": uuid4().hex, "start": i * 6, "summary": ""} for i in range(6)]
    for i, line in enumerate(doc["lines"]):
        line["source"] = f"{i} " + "word " * 290
    pid = save(client, doc)
    prompts, limit = [], [2]

    def generate(s, prompt, schema, **kw):
        if len(prompts) == limit[0]:
            raise ProviderError("offline")
        prompts.append(prompt)
        n = len(prompts)
        return {"plot": f"plot {n}", "genre": "drama", "tone": "", "characters": [{"name": "Person 0", "relationships": f"older {n}"}, {"name": "Nobody"}],
                "scenes": [{"n": i, "summary": f"scene {i}"} for i in range(1, 7) if f"[SCENE {i}]" in prompt] + [{"n": 99, "summary": "x"}]}

    monkeypatch.setattr(llm, "generate_json", generate)
    job = start(client, run_jobs, pid, "director", task="story", consent=True)
    if job["status"] == "done":
        pytest.fail("the simulated stop did not happen")
    kept = len(prompts)
    limit[0] = 99
    assert client.post(f"{URL}/{pid}/jobs/{job['id']}/retry").status_code == 200
    run_jobs()
    job = client.get("/api/jobs/" + job["id"]).json()
    result = job["result"]
    assert job["status"] == "done" and len(prompts) == result["parts"] > kept
    assert "plot 2" in prompts[2] and "\n" + doc["lines"][0]["source"][:40] not in prompts[2]
    assert len(result["scenes"]) == 6 and result["scenes"][doc["scenes"][5]["id"]] == "scene 6"
    assert result["plot"].startswith("plot 1 plot 2") and result["plot"].endswith(f"plot {len(prompts)}")  # the whole film, not its last part
    assert list(result["characters"]) == [doc["characters"][0]["id"]]
    assert reopen(client, pid)["plot"] == "My own plot"  # a proposal, never an edit


def test_direction_needs_consent_and_gemini(client, media_dir):
    pid = save(client, movie(client, media_dir, 1))
    assert client.post(f"{URL}/{pid}/director", json={"task": "story", "consent": False}).status_code == 403
    assert client.post(f"{URL}/{pid}/director", json={"task": "story", "consent": True}).status_code == 503


def test_scene_voices_continue_and_only_missing_work_is_repeated(client, media_dir, run_jobs, monkeypatch, fake_tts):
    from app.providers import ProviderError, tts

    doc = movie(client, media_dir, 4)
    doc["scenes"].append({"id": uuid4().hex, "start": 4, "summary": ""})
    for i, line in enumerate(doc["lines"]):
        line.update(text=KM + "កខគឃ"[i], start=i * 2, end=i * 2 + 1.9)
    pid = save(client, doc)
    spoken, broken = [], [True]

    def speak(settings, text, lang, voice, rate, path):
        if text.endswith("ខ") and broken[0]:
            raise ProviderError("voice offline")
        spoken.append((text[-1], voice))
        return fake_tts(settings, text, lang, voice, rate, path)

    monkeypatch.setattr(tts, "synthesize", speak)
    assert client.post(f"{URL}/{pid}/voices", json={"authorized": False}).status_code == 403
    job = start(client, run_jobs, pid, "voices", authorized=True, online_voice=True)
    assert job["status"] == "done", job["error"]
    assert job["result"]["ready"] == 3 and job["result"]["problems"][0]["cue"] == doc["lines"][1]["id"]
    board = client.get(f"{URL}/{pid}/scenes").json()["scenes"]
    assert [x["state"] for x in board] == ["failed", "ready"] and board[0]["problems"][0]["detail"] == "voice offline"

    broken[0] = False
    spoken.clear()
    start(client, run_jobs, pid, "voices", authorized=True, online_voice=True, failed_only=True)
    assert [x[0] for x in spoken] == ["ខ"]
    assert {x["state"] for x in client.get(f"{URL}/{pid}/scenes").json()["scenes"]} == {"ready"}

    # Changing one voice makes only that character's take outdated.
    doc = reopen(client, pid)
    doc["characters"][0]["voice"] = "Sreymom"
    save(client, doc, pid)
    assert client.get(f"{URL}/{pid}/scenes").json()["scenes"][0]["counts"] == {"outdated": 1, "ready": 1}
    spoken.clear()
    start(client, run_jobs, pid, "voices", authorized=True, online_voice=True)
    assert [x[0] for x in spoken] == ["ក"] and "Sreymom" in spoken[0][1]

    # Both editors render from the same takes.
    spoken.clear()
    cast = {c["id"]: c for c in doc["characters"]}
    rows = [{"cue_id": x["id"], "character_id": x["character"], "speaker": cast[x["character"]]["name"], "text": x["text"], "source": x["source"],
             "start": x["start"], "end": x["end"], "voice": cast[x["character"]]["voice"]} for x in doc["lines"]]
    reply = client.post("/api/assistant/anime", json={"project_id": pid, "title": "Film", "asset_id": doc["asset_id"], "authorized": True,
                                                       "online_voice": True, "quality": True, "lines": rows})
    run_jobs()
    job = client.get("/api/jobs/" + reply.json()["id"]).json()
    assert job["status"] == "done", job["error"]
    segments = [{k: v for k, v in x.items() if k != "voice"} | {"cast": "female" if x["voice"] == "Sreymom" else "male"} for x in rows]
    reply = client.post("/api/assistant/translate/render", json={"project_id": pid, "asset_id": doc["asset_id"], "target_lang": "km", "audio": "replace",
                                                                 "burn": False, "segments": segments})
    run_jobs()
    job = client.get("/api/jobs/" + reply.json()["id"]).json()
    assert job["status"] == "done", job["error"]
    assert spoken == []
    reports = client.get(f"{URL}/{pid}/reports").json()
    assert len(reports) == 1 and len(reports[0]["report"]["lines"]) == 4


def test_one_character_keeps_one_voice_and_regenerates_alone(client, media_dir, run_jobs, monkeypatch, fake_tts):
    from app.providers import tts

    doc = movie(client, media_dir, 4)
    for i, line in enumerate(doc["lines"]):
        line.update(character=doc["characters"][i % 2]["id"], text=KM + "កខគឃ"[i], start=i * 3, end=i * 3 + 2)
    doc["characters"][1]["voice"] = "Sreymom"
    pid = save(client, doc)
    spoken = []
    monkeypatch.setattr(tts, "synthesize", lambda s, text, lang, voice, rate, path: (spoken.append((text[-1], voice)), fake_tts(s, text, lang, voice, rate, path))[1])
    start(client, run_jobs, pid, "voices", authorized=True, online_voice=True)
    voices = dict(spoken)
    assert voices["ក"] == voices["គ"] != voices["ខ"] == voices["ឃ"]
    doc = reopen(client, pid)
    doc["characters"][1]["generation"] = 1
    save(client, doc, pid)
    spoken.clear()
    start(client, run_jobs, pid, "voices", authorized=True, online_voice=True, character=doc["characters"][1]["id"])
    assert sorted(x[0] for x in spoken) == ["ខ", "ឃ"]


def test_voice_job_survives_a_lost_worker(client, media_dir, run_jobs, monkeypatch, fake_tts, settings):
    from app.context import WorkerShutdown
    from app.providers import tts
    from app.repository import JobRepo

    doc = movie(client, media_dir, 3)
    for i, line in enumerate(doc["lines"]):
        line.update(text=KM + "កខគ"[i], start=i * 3, end=i * 3 + 2)
    pid = save(client, doc)
    spoken = []

    def speak(s, text, lang, voice, rate, path):
        if len(spoken) == 2 and not getattr(tts, "restarted", False):
            raise WorkerShutdown("restart")
        spoken.append(text[-1])
        return fake_tts(s, text, lang, voice, rate, path)

    monkeypatch.setattr(tts, "synthesize", speak)
    jid = client.post(f"{URL}/{pid}/voices", json={"authorized": True, "online_voice": True}).json()["id"]
    run_jobs(1)
    repo = JobRepo(settings)
    assert repo.get(jid)["status"] == "queued"
    assert repo.claim_next("killed-container")["id"] == jid  # claimed, then the process disappears without a word
    with session(settings) as db:
        db.execute("UPDATE jobs SET heartbeat_at=0 WHERE id=?", (jid,))
    monkeypatch.setattr(tts, "restarted", True, raising=False)
    run_jobs()
    assert repo.get(jid)["status"] == "done" and sorted(spoken) == ["ក", "ខ", "គ"]


def test_a_new_analysis_keeps_known_characters(client, media_dir, run_jobs, monkeypatch, settings):
    """The cast is recognised in another analysis, also after a merge, and a stranger stays a stranger."""
    from app.assistant import anime_auto, movie_speakers

    doc = movie(client, media_dir, 1)
    pid = save(client, doc)
    order = [[0, 1, 2, 3]]
    monkeypatch.setattr(anime_auto, "_subtitles", lambda *a: [{"start": i * 2, "end": i * 2 + 2, "text": f"Line {i}"} for i in range(4)])
    monkeypatch.setattr(movie_speakers.client, "status", lambda *a: {"speaker_model": {"present": True, "threshold": 0.45}})
    monkeypatch.setattr(movie_speakers, "_emotions", lambda *a: {})
    monkeypatch.setattr(movie_speakers, "windows", lambda audio, lines: [{"index": i, "start": i * 2, "end": i * 2 + 2} for i in range(4)])
    monkeypatch.setattr(movie_speakers.Ecapa, "features",
                        lambda self, ctx, wav, audio, spans: [dict(x, embedding=[float(j == order[0][i]) for j in range(6)]) for i, x in enumerate(spans)])

    def detect():
        reply = client.post("/api/assistant/anime/auto", json={"asset_id": doc["asset_id"], "authorized": True, "project_id": pid, "continuous": True})
        run_jobs()
        job = client.get("/api/jobs/" + reply.json()["id"]).json()
        assert job["status"] == "done", job["error"]
        return job["result"]

    first = detect()["lines"]
    assert [x["speaker"] for x in first] == ["S1", "S2", "S3", "S4"] and all(x["voice"] is None for x in first)
    aid = first[0]["analysis_id"]
    hero = {"name": "Hero", "id": uuid4().hex, "voice": "Piseth", "links": [{"analysis_id": aid, "group": 1}, {"analysis_id": aid, "group": 3}]}
    friend = {"name": "Friend", "id": uuid4().hex, "voice": "Sreymom", "analysis_id": aid, "group": 2}
    saved = reopen(client, pid)
    saved["characters"] += [hero, friend]
    save(client, saved, pid)

    order[0] = [5, 2, 1, 0]
    with session(settings) as db:
        db.execute("DELETE FROM dub_checkpoints WHERE stage='turn'")  # another recording of the same voices
    lines = detect()["lines"]
    assert [x["speaker"] for x in lines][1:] == ["Hero", "Friend", "Hero"] and lines[0]["speaker"].startswith("S")
    assert [x["voice"] for x in lines] == [None, "Piseth", "Sreymom", "Piseth"]
    assert lines[1]["character_id"] == lines[3]["character_id"] == hero["id"]

    stolen = reopen(client, pid)
    stolen["characters"][-1]["links"] = [{"analysis_id": aid, "group": 1}]
    assert client.put(f"{URL}/{pid}", json=stolen).status_code == 422


def test_registry_profiles_and_interjections():
    from app.assistant.diarize import cluster
    from app.assistant.movie_speakers import bridge

    known = [([1.0, 0.0, 0.0], "a"), ([0.0, 1.0, 0.0], "a")]
    found = cluster([[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]], [5.0] * 3, known)
    assert found["labels"] == [1, 1, 2] and found["owners"] == ["a", None]  # both voices belong to one merged character
    turns = [{"start": 0, "end": 2, "label": 1, "confidence": 0.9}, {"start": 2.1, "end": 2.5, "label": None, "confidence": 0.0},
             {"start": 2.6, "end": 4, "label": 1, "confidence": 0.9}, {"start": 4.1, "end": 4.4, "label": None, "confidence": 0.0},
             {"start": 4.5, "end": 6, "label": 2, "confidence": 0.9}]
    bridge(turns)
    assert turns[1]["label"] == 1 and turns[1]["confidence"] == 0.5 and turns[3]["label"] is None


def test_delivery_uses_only_real_controls():
    from app.assistant.voice_director import Delivery, control, estimate

    angry = Delivery(emotion="angry", intensity=0.9, styles=["shouting"], pace=15)
    clone = control(angry, "voxcpm", "tired")
    assert clone.emotion == "tired, very angry, forceful, shouting, projected voice, speaking quickly" and clone.ignored == ()
    edge = control(angry, "edge", "tired", 20)
    assert edge.rate == 30 and set(edge.ignored) == {"emotion", "intensity", "styles"}
    assert control(angry, "recording").ignored == ("emotion", "intensity", "styles", "pace")
    assert control(None, "edge", "x", 5).rate == 5

    def line(name, source, level, emotion=""):
        return {"id": name, "character": "c", "source": source, "turns": [{"start": 0, "end": 1, "level_db": level, "emotion": emotion, "pace": 4.0, "style": ""}]}

    found = estimate([line("a", "[sobbing] Go", -30), line("b", "Go", -30), line("c", "Go", -30), line("d", "Go", -15, "angry"), line("e", "(laughs)", -30)])
    assert found["a"]["delivery"]["styles"] == ["crying"] and found["e"]["delivery"]["styles"] == ["laughing"]
    assert found["d"]["delivery"]["emotion"] == "angry" and found["d"]["delivery"]["styles"] == ["shouting"] and found["d"]["delivery"]["intensity"] > 0.9
    assert "b" not in found  # nothing measured and nothing written: no suggestion


def test_delivery_changes_only_that_take_and_is_saved(client, media_dir, run_jobs, monkeypatch, fake_tts):
    from app.providers import tts

    doc = movie(client, media_dir, 2)
    for i, line in enumerate(doc["lines"]):
        line.update(text=KM + "កខ"[i], start=i * 3, end=i * 3 + 2)
    pid = save(client, doc)
    rates = []
    monkeypatch.setattr(tts, "synthesize", lambda s, text, lang, voice, rate, path: (rates.append(rate), fake_tts(s, text, lang, voice, rate, path))[1])
    start(client, run_jobs, pid, "voices", authorized=True, online_voice=True)
    doc = reopen(client, pid)
    doc["lines"][0]["delivery"] = {"emotion": "sad", "intensity": 0.4, "styles": ["crying"], "pace": -10}
    save(client, doc, pid)
    assert reopen(client, pid)["lines"][0]["delivery"]["styles"] == ["crying"]
    start(client, run_jobs, pid, "voices", authorized=True, online_voice=True)
    assert rates == [0, 0, -10]
    doc["lines"][0]["delivery"]["emotion"] = "in love"
    doc["revision"] = 2
    assert client.put(f"{URL}/{pid}", json=doc).status_code == 422


def test_cloned_voice_is_refused_when_consent_disappears(client, media_dir, run_jobs, monkeypatch, settings):
    """Consent is read again for every take, not remembered from the day the project was saved."""
    from app import voices
    from app.providers import voxcpm

    reference = upload(client, media_dir / "voice.mp3")["id"]
    preset = client.post("/api/voices/presets", json={"name": "Actor", "engine": "voxcpm", "ref_asset_id": reference,
                                                       "consent": True, "consent_statement": "Recorded permission from the actor for this film"})
    assert preset.status_code in (200, 201), preset.text
    doc = movie(client, media_dir, 1)
    doc["lines"][0]["text"] = KM
    doc["characters"][0]["voice"] = preset.json()["id"]
    pid = save(client, doc)
    with session(settings) as db:
        db.execute("UPDATE voice_presets SET consent=''")
    monkeypatch.setattr(voxcpm, "status", lambda s, **k: {"model_present": True})
    monkeypatch.setattr(voices, "narrate", lambda *a, **k: pytest.fail("a voice was cloned without consent"))
    job = start(client, run_jobs, pid, "voices", authorized=True)
    assert job["result"]["ready"] == 0 and "consent" in job["result"]["problems"][0]["detail"]
    assert client.put(f"{URL}/{pid}", json=reopen(client, pid)).status_code == 422


def test_project_details_are_private(client, media_dir, settings):
    from app.db import session

    pid = save(client, movie(client, media_dir, 1))
    for path in ("scenes", "delivery", "reports"):
        assert client.get(f"{URL}/{pid}/{path}").status_code == 200
    with session(settings) as db:  # an account of an earlier version
        other = db.execute("INSERT INTO studio_users(username,email,full_name,lang,role,enabled,password_hash,created) VALUES('b','b','B','en','creator',1,'',0)").lastrowid
        db.execute("UPDATE dub_projects SET owner=? WHERE id=?", (other, pid))
    for path in ("scenes", "delivery", "reports"):
        assert client.get(f"{URL}/{pid}/{path}").status_code == 404
    assert client.post(f"{URL}/{pid}/voices", json={"authorized": True}).status_code == 404
    assert client.post(f"{URL}/{pid}/director", json={"task": "story", "consent": True}).status_code == 404


def test_translator_sends_nearby_lines_only(settings, monkeypatch):
    from app import khmer_quality
    from app.assistant.translate import khmer_subtitles
    from app.providers import gemini

    prompts = []

    def answer(s, model, prompt, system):
        prompts.append(prompt)
        return "\n".join([KM] * 20)

    monkeypatch.setattr(gemini, "subtitle_text", answer)
    monkeypatch.setattr(khmer_quality, "improve", lambda s, text, **k: {"text": text, "status": "ok"})
    rows = [{"start": i, "end": i + 1, "text": f"Sentence-{i}."} for i in range(200)]
    assert len(khmer_subtitles(settings, rows, None)[0]) == 200
    assert len(prompts) == 10 and max(p.count("Sentence-") for p in prompts) <= 38
    assert '"Sentence-100."' in prompts[5] and "Sentence-0." not in prompts[5] and KM in prompts[5]


def test_only_the_refused_line_is_written_again_and_names_are_kept(client, media_dir, run_jobs, monkeypatch, cloud):
    from app import khmer_quality

    doc = movie(client, media_dir, 3)
    doc["scenes"] = [{"id": uuid4().hex, "start": 0, "summary": ""}]
    doc["glossary"] = {"Emo": "អ៊ីម៉ូ"}
    for i, line in enumerate(doc["lines"]):
        line.update(text="", source=f"Go {i}, Proog")
    pid = save(client, doc)
    asked = []

    def polish(s, inputs, story="", translate=False, names=(), spellings=None):
        asked.append(inputs)
        if len(asked) == 1:
            assert names == ("អ៊ីម៉ូ",)
            spellings.update(Proog="ព្រូក", Emo="another")
            return [KM, "", KM], [{"line": 1, "why": "Wrong meaning", "quote": "x", "draft": "ទៅ", "severity": "error"}]
        assert "ព្រូក" in names
        return ["បាទ"], []

    monkeypatch.setattr(khmer_quality, "polish_lines", polish)
    result = start(client, run_jobs, pid, "director", task="translate", consent=True)["result"]
    assert [result["texts"][x["id"]] for x in doc["lines"]] == [KM, "បាទ", KM] and result["corrected"] == 1
    assert len(asked) == 2 and [x["draft"] for x in asked[1]] == ["ទៅ"] and asked[1][0]["problem"].startswith("Wrong meaning")
    assert result["glossary"] == {"Proog": "ព្រូក"}  # the owner's spelling of Emo is not replaced


def test_film_review_proposes_and_never_edits(client, media_dir, run_jobs, monkeypatch, cloud):
    from app.providers import llm

    doc = movie(client, media_dir, 3)
    doc["scenes"] = [{"id": uuid4().hex, "start": 0, "summary": ""}]
    for i, line in enumerate(doc["lines"]):
        line.update(text=KM, source=f"Let us go {i}")
    pid = save(client, doc)
    calls = []

    def judge(s, prompt, schema, **kw):
        assert s.text_judge  # another model than the translator
        calls.append(prompt)
        row = {"severity": "error", "why": "Not home"}
        return {"issues": [row | {"id": 0, "kind": "wrong_meaning", "better": "តោះទៅ"}, row | {"id": 1, "kind": "tone", "better": "ปราสาท"},
                           row | {"id": 2, "kind": "tone", "better": KM}, row | {"id": 9, "kind": "tone", "better": "ក"}, "noise"]}

    monkeypatch.setattr(llm, "generate_json", judge)
    result = start(client, run_jobs, pid, "director", task="review", consent=True)["result"]
    first, second, _ = (x["id"] for x in doc["lines"])
    assert set(result["issues"]) == {first, second} and result["checked"] == 3
    assert result["issues"][first]["better"] == "តោះទៅ" and result["issues"][second]["better"] == ""  # Thai letters are never offered
    assert [x["text"] for x in reopen(client, pid)["lines"]] == [KM] * 3
    start(client, run_jobs, pid, "director", task="review", consent=True)
    assert len(calls) == 1  # the finished part is not paid for twice


def test_report_names_speech_without_a_line(client, media_dir, settings):
    from types import SimpleNamespace

    from app.assistant.dub_quality import missing_dialogue

    pid = save(client, movie(client, media_dir, 1))
    ctx = SimpleNamespace(settings=settings, params={"project_id": pid})
    lines = [SimpleNamespace(start=0, end=2, source="Hello")]
    assert missing_dialogue(ctx, lines) == []
    record = {"cues": [{"start": 0, "end": 1.9, "text": "Hello"}, {"start": 5, "end": 6, "text": "Wait"}], "unheard": [[8, 9]]}
    with session(settings) as db:
        db.execute("INSERT INTO dub_checkpoints VALUES(?,?,?,?,?)", (pid, "transcript", "x", json.dumps(record), 1.0))
    assert missing_dialogue(ctx, lines) == [{"start": 5, "end": 6, "text": "Wait"}, {"start": 8, "end": 9, "text": ""}]
    lines.append(SimpleNamespace(start=5.95, end=6.4, source="Wait"))  # its time was corrected
    assert missing_dialogue(ctx, lines) == [{"start": 8, "end": 9, "text": ""}]
    # A line that covers only the start of a longer speech does not hide the rest. A tenth of a second of overlap once did.
    lines += [SimpleNamespace(start=7.5, end=8.15, source="Now"), SimpleNamespace(start=8.6, end=9, source="Go")]
    assert missing_dialogue(ctx, lines) == []  # the hole is shorter than the times are exact
    with session(settings) as db:
        db.execute("UPDATE dub_checkpoints SET payload=?", (json.dumps({"cues": [{"start": 10, "end": 16, "text": "Go. Then we both leave."}], "unheard": []}),))
    lines += [SimpleNamespace(start=9.9, end=11, source="Go."), SimpleNamespace(start=13, end=14, source="leave")]
    assert missing_dialogue(ctx, lines) == [{"start": a, "end": b, "text": "Go. Then we both leave.", "partly": True} for a, b in ((11, 13), (14, 16))]


def test_review_shortens_only_lines_whose_take_is_too_long(client, media_dir, run_jobs, monkeypatch, cloud, fake_tts):
    from app import khmer_quality
    from app.providers import llm

    doc = movie(client, media_dir, 2)
    doc["scenes"] = [{"id": uuid4().hex, "start": 0, "summary": ""}]
    for i, line in enumerate(doc["lines"]):
        line.update(text=KM * (8 if i else 1), source=f"Go home {i}")
    for actor in doc["characters"]:
        actor["voice"] = "Piseth"
    pid = save(client, doc)
    voices = start(client, run_jobs, pid, "voices", authorized=True, online_voice=True)["result"]
    late = [x["cue"] for x in voices["problems"] if x["problem"] == "long"]
    assert late == [doc["lines"][1]["id"]]
    monkeypatch.setattr(llm, "generate_json", lambda *a, **k: {"issues": []})
    seen = []
    monkeypatch.setattr(khmer_quality, "polish_lines", lambda s, rows, *a, **k: (seen.extend(rows), ([KM], []))[1])
    result = start(client, run_jobs, pid, "director", task="review", consent=True)["result"]
    assert list(result["issues"]) == late and result["issues"][late[0]]["kind"] == "long" and result["issues"][late[0]]["better"] == KM
    assert len(seen) == 1 and seen[0]["measured_seconds"] > seen[0]["seconds"]


def test_an_old_line_with_a_replaced_name_is_not_reused():
    from app.assistant.movie_director import _spelled

    names = {"Qin Xu": "ឈីន ស៊ូ"}
    assert _spelled("Qin Xu, we broke up.", "ឈីន ស៊ូ យើងបែកគ្នាហើយ។", names) and _spelled("We broke up.", "យើងបែកគ្នាហើយ។", names)
    assert not _spelled("Qin Xu, we broke up.", "Qin Xu យើងបែកគ្នាហើយ។", {}) and not _spelled("Qin Xu, we broke up.", "ឈីន ស៊ុយ យើងបែកគ្នាហើយ។", names)


def _online_film(client, media_dir, count):
    doc = movie(client, media_dir, count)
    for i, line in enumerate(doc["lines"]):
        line.update(text=KM + "កខគឃងចឆជ"[i], start=i * 2, end=i * 2 + 1.9)
    return doc, save(client, doc)


def test_online_lines_are_spoken_three_at_a_time(client, media_dir, run_jobs, monkeypatch, fake_tts):
    import threading
    import time

    from app.providers import tts

    doc, pid = _online_film(client, media_dir, 8)
    lock, now, most, asked = threading.Lock(), [0], [0], []

    def speak(settings, text, *rest):
        with lock:
            now[0] += 1
            most[0] = max(most[0], now[0])
            asked.append(text[-1])
        time.sleep(0.3)
        with lock:
            now[0] -= 1
        return fake_tts(settings, text, *rest)

    monkeypatch.setattr(tts, "synthesize", speak)
    job = start(client, run_jobs, pid, "voices", authorized=True, online_voice=True)
    assert job["status"] == "done", job["error"]
    assert job["result"]["ready"] == 8 and most[0] == 3 and sorted(asked) == sorted("កខគឃងចឆជ")


def test_a_refusing_service_is_asked_one_line_at_a_time_and_then_left_alone(client, media_dir, run_jobs, monkeypatch):
    import threading
    import time

    from app.providers import tts

    _, pid = _online_film(client, media_dir, 8)
    lock, now, seen = threading.Lock(), [0], []

    def speak(*_):
        with lock:
            now[0] += 1
            seen.append(now[0])
        time.sleep(0.2)
        with lock:
            now[0] -= 1
        raise tts.Refused("too many requests")

    monkeypatch.setattr(tts, "synthesize", speak)
    job = start(client, run_jobs, pid, "voices", authorized=True, online_voice=True)
    assert job["status"] == "failed" and "Five lines in a row" in job["error"]
    assert max(seen) == 3 and seen[-1] == 1 and len(seen) < 8


def test_a_paused_film_stops_its_online_lines(client, media_dir, run_jobs, monkeypatch, fake_tts):
    from app.context import JobContext, WorkerShutdown
    from app.providers import tts

    _, pid = _online_film(client, media_dir, 8)
    asked, stop = [], [False]
    original = JobContext.check

    def check(ctx):
        if stop[0]:
            raise WorkerShutdown("test")
        original(ctx)

    def speak(settings, text, *rest):
        asked.append(text)
        stop[0] = True
        tts.stop_check.get()()  # what the real provider asks between two tries

    monkeypatch.setattr(JobContext, "check", check)
    monkeypatch.setattr(tts, "synthesize", speak)
    reply = client.post(f"{URL}/{pid}/voices", json={"authorized": True, "online_voice": True})
    run_jobs(1)
    assert client.get("/api/jobs/" + reply.json()["id"]).json()["status"] == "queued" and len(asked) <= 3

    stop[0] = False
    monkeypatch.setattr(tts, "synthesize", fake_tts)
    run_jobs()
    assert client.get("/api/jobs/" + reply.json()["id"]).json()["result"]["ready"] == 8


def test_fit_speaks_shorter_versions_and_proposes_one_that_fits(client, media_dir, run_jobs, monkeypatch, cloud, fake_tts):
    from app.providers import llm

    doc = movie(client, media_dir, 3)
    for i, line in enumerate(doc["lines"]):
        line.update(text=KM * (8 if i else 1), source=f"Go home {i}")
    for actor in doc["characters"]:
        actor["voice"] = "Piseth"
    pid = save(client, doc)
    late = [x["cue"] for x in start(client, run_jobs, pid, "voices", authorized=True, online_voice=True)["result"]["problems"]]
    assert late == [x["id"] for x in doc["lines"][1:]]
    asked = []

    def model(s, prompt, schema, **k):
        asked.append(prompt)
        if "same_meaning" in json.dumps(schema):
            if len(asked) > 2:  # second round, line 2 alone
                return {"options": [{"id": 0, "option": 0, "same_meaning": False, "natural": 9}]}
            # Line 1: the longer version was judged better, and does not fit. Line 2: no version keeps the meaning.
            return {"options": [{"id": 0, "option": 0, "same_meaning": True, "natural": 9}, {"id": 0, "option": 1, "same_meaning": True, "natural": 7},
                                {"id": 1, "option": 0, "same_meaning": False, "natural": 9}]}
        return {"lines": [{"id": 0, "options": [KM * 6, KM, "Go"]}, {"id": 1, "options": [KM]}]}

    monkeypatch.setattr(llm, "generate_json", model)
    assert client.post(f"/api/assistant/dubbing-projects/{pid}/director", json={"task": "fit", "consent": True}).status_code == 403
    result = start(client, run_jobs, pid, "director", task="fit", consent=True, authorized=True, online_voice=True)["result"]
    assert result["issues"][late[0]]["better"] == KM and result["issues"][late[0]]["kind"] == "long"
    assert result["held"] == [late[1]] and result["checked"] == 2  # reported, not dropped
    assert "syllables_at_most" in asked[0] and len(asked) == 4
    # A proposal changes nothing by itself.
    board = client.get(f"/api/assistant/dubbing-projects/{pid}/scenes").json()["scenes"]
    assert sum(x["counts"].get("failed", 0) for x in board) == 2


def test_a_line_that_stops_before_the_actor_gets_a_fuller_wording(client, media_dir, run_jobs, monkeypatch, cloud, fake_tts):
    from app.providers import llm

    doc = movie(client, media_dir, 2)
    for i, line in enumerate(doc["lines"]):
        line.update(text=KM * (3 if i else 1), source=f"Go home {i}", start=4.0 * i, end=4.0 * i + (2.9 if i else 1.0))
    for actor in doc["characters"]:
        actor["voice"] = "Piseth"
    pid = save(client, doc)
    start(client, run_jobs, pid, "voices", authorized=True, online_voice=True)
    asked = []

    def model(s, prompt, schema, **k):
        asked.append(prompt)
        if "same_meaning" in json.dumps(schema):
            return {"options": [{"id": 0, "option": n, "same_meaning": True, "natural": 9, "lost": ""} for n in range(3)]}
        return {"lines": [{"id": 0, "options": [KM * 8, KM * 3 + "ពិតជាខ្លាំង", KM * 4]}]}  # the first two are padding

    monkeypatch.setattr(llm, "generate_json", model)
    body = dict(task="fit", consent=True, authorized=True, online_voice=True)
    assert start(client, run_jobs, pid, "director", **body)["result"]["checked"] == 0  # every line fits
    result = start(client, run_jobs, pid, "director", **body, ends=True)["result"]
    late = doc["lines"][1]["id"]
    assert result["checked"] == 1 and '"wanted": "longer"' in asked[0] and "syllables_at_least" in asked[0]
    assert result["issues"][late]["kind"] == "ends" and result["issues"][late]["better"] == KM * 4


def test_a_neighbour_gives_way_when_a_line_has_no_place(client, media_dir, run_jobs, monkeypatch, cloud, fake_tts):
    from app.providers import llm

    doc = movie(client, media_dir, 3)
    for i, line in enumerate(doc["lines"]):
        line.update(text=KM * (3, 1, 4)[i], source=f"Go home {i}", start=(0, 1.2, 1.6)[i], end=(1.2, 1.4, 3.8)[i])
    for actor in doc["characters"]:
        actor["voice"] = "Piseth"
    pid = save(client, doc)
    late = [x["cue"] for x in start(client, run_jobs, pid, "voices", authorized=True, online_voice=True)["result"]["problems"]]
    ids = [x["id"] for x in doc["lines"]]
    assert late == [ids[1]]  # two seconds of voice before it, three behind it

    def model(s, prompt, schema, **k):
        rows = json.loads(prompt[prompt.rindex("["):prompt.rindex("]") + 1]) if "same_meaning" not in json.dumps(schema) else []
        if not rows:
            return {"options": [{"id": n, "option": 0, "same_meaning": True, "natural": 9, "lost": ""} for n in range(3)]}
        return {"lines": [{"id": x["id"], "options": [] if x["khmer"] == KM else [KM]} for x in rows]}

    monkeypatch.setattr(llm, "generate_json", model)
    result = start(client, run_jobs, pid, "director", task="fit", consent=True, authorized=True, online_voice=True)["result"]
    assert ids[1] not in result["issues"] and result["issues"] and not result["held"]


def test_a_complete_short_line_comes_before_one_that_loses_a_fact(settings, monkeypatch):
    from app.assistant import movie_director
    from app.providers import llm

    def model(s, prompt, schema, **k):
        if "same_meaning" in json.dumps(schema):
            return {"options": [{"id": 0, "option": 0, "same_meaning": True, "natural": 10, "lost": "to the office"},
                                {"id": 0, "option": 1, "same_meaning": True, "natural": 7, "lost": "None."},
                                {"id": 0, "option": 2, "same_meaning": True, "natural": 9, "lost": ""}]}
        return {"lines": [{"id": 0, "options": [KM * 3, KM * 4, KM * 2]}]}

    monkeypatch.setattr(llm, "generate_json", model)
    movie = movie_director.Movie.model_construct(characters=[], lines=[], scenes=[])
    rows = [{"id": 0, "who": "Dara", "source": "Head back to the office first", "khmer": KM * 5}]
    good = movie_director._short_options(settings, settings, movie, rows, "", (), llm)["options"]["0"]
    assert [(x["natural"], x["lost"]) for x in good] == [(7, ""), (10, "to the office"), (9, "about a third of the line or more")]


def test_speakers_are_proposed_only_when_two_models_agree(client, media_dir, run_jobs, cloud, monkeypatch):
    from app.providers import llm

    doc = movie(client, media_dir, 6)
    a, b = doc["characters"][:2]
    doc["characters"] = [a, b]
    for i, line in enumerate(doc["lines"]):
        line.update(character=a["id"], review=i in (1, 2, 3), source=f"Words {i}")
    pid = save(client, doc)
    prompts = []

    def read(s, prompt, schema, **kw):
        prompts.append(prompt)
        judge = s.text_judge
        # 1: both say the other person. 2: they disagree. 3: both keep the voice's choice. 0 was not asked and is ignored.
        return {"lines": [{"id": 0, "who": b["name"]}, {"id": 1, "who": b["name"]}, {"id": 2, "who": a["name"] if judge else b["name"]}, {"id": 3, "who": a["name"].upper()}]}

    monkeypatch.setattr(llm, "generate_json", read)
    job = start(client, run_jobs, pid, "director", task="speakers", consent=True)
    result = job["result"]
    ids = [x["id"] for x in doc["lines"]]
    assert result["speakers"] == {ids[1]: {"from": a["id"], "to": b["id"]}} and result["undecided"] == [ids[2]] and result["confirmed"] == [ids[3]]
    assert len(prompts) == 2 and prompts[0].count('"who": "?"') == 3
    assert [x["character"] for x in reopen(client, pid)["lines"]] == [a["id"]] * 6  # a proposal changes nothing


def test_the_voice_settles_a_speaker_only_together_with_the_dialogue(client, media_dir, run_jobs, cloud, monkeypatch, settings):
    from app.providers import llm

    doc = movie(client, media_dir, 8)
    a, b = doc["characters"][:2]
    doc["characters"] = [a, b]
    # 0 to 3 are certain. 4: both models and the voice say b. 5: one model and a clear voice. 6: one model, unclear voice. 7: the voice alone.
    sound = [[1, 0], [1, 0], [0, 1], [0, 1], [0.1, 1], [0, 1], [0.99, 1], [0, 1]]
    for i, line in enumerate(doc["lines"]):
        line.update(character=(a if i < 2 or i > 3 else b)["id"], review=i > 3, source=f"Words {i}")
    pid = save(client, doc)
    with session(settings) as db:
        for stage, key, body in (
            ("turn", "k", {"features": [{"start": x["start"], "end": x["end"], "embedding": v} for x, v in zip(doc["lines"], sound)]}),
            ("voices", "latest", {"method": "ecapa", "pieces": [[0, "k"]]}),
        ):
            db.execute("INSERT INTO dub_checkpoints VALUES(?,?,?,?,0)", (pid, stage, key, json.dumps(body)))
    said = {False: {4: b, 5: b, 6: b}, True: {4: b, 5: a, 6: a, 7: a}}
    monkeypatch.setattr(llm, "generate_json", lambda s, *x, **k: {"lines": [{"id": i, "who": w["name"]} for i, w in said[s.text_judge].items()]})
    result = start(client, run_jobs, pid, "director", task="speakers", consent=True)["result"]
    ids = [x["id"] for x in doc["lines"]]
    assert result["sure"] == ids[4:6] and set(result["speakers"]) == set(ids[4:6]) and result["undecided"] == ids[6:]


def test_a_text_no_second_model_has_seen_stays_pending(client, media_dir, run_jobs, cloud, monkeypatch):
    from app.providers import llm

    doc = movie(client, media_dir, 3)
    for line, text in zip(doc["lines"], ("រង់ចាំខ្ញុំ", "តោះទៅ", "បាទ")):
        line.update(text=text, unchecked=text, source="Words")
    doc["lines"][2]["unchecked"] = "older text"  # the owner has written another one since
    pid = save(client, doc)
    ids = [x["id"] for x in doc["lines"]]
    seen = client.get(f"{URL}/{pid}/review").json()
    assert seen["unchecked"] == 2 and seen["pending"] >= 2
    monkeypatch.setattr(llm, "generate_json", lambda *x, **k: {"issues": [{"id": 1, "kind": "tone", "severity": "minor", "why": "flat", "better": ""}]})
    result = start(client, run_jobs, pid, "director", task="review", consent=True)["result"]
    assert result["clean"] == {ids[0]: "រង់ចាំខ្ញុំ"} and list(result["issues"]) == [ids[1]]


def test_a_lonely_line_in_a_foreign_conversation_is_asked_about_and_pitch_can_refuse():
    from app.assistant import movie_director as md
    from app.assistant.movie_dubbing import Cue

    a, b, dad = (uuid4().hex for _ in range(3))

    def cue(at, who, hz=None):
        turns = [{"start": at, "end": at + 1, "label": 1, "confidence": 0.9, "pitch_hz": hz, "level_db": -20}] if hz else []
        return Cue.model_validate({"id": uuid4().hex, "character": who, "start": at, "end": at + 1.5, "source": "x", "turns": turns, "review": False})

    talk = [cue(i * 3, (a, b)[i % 2], (120, 250)[i % 2]) for i in range(8)]
    odd = cue(25, dad, 118)
    later = [cue(300 + i * 3, dad, 160) for i in range(3)]
    assert md.lonely([*talk, odd, *later]) == {odd.id}
    line, usual = md._pitches(type("M", (), {"lines": [*talk, odd, *later]})())
    assert md._other_voice(odd, b, line, usual) and not md._other_voice(odd, a, line, usual)


def test_an_accepted_take_serves_the_same_short_words_and_a_character_has_its_own_readings(client, media_dir, settings):
    from types import SimpleNamespace

    from app.assistant import anime
    from app.assistant.movie_director import as_line, take_input
    from app.assistant.movie_dubbing import Movie, checkpoint

    doc = movie(client, media_dir, 4)
    a, b = doc["characters"][:2]
    for i, line in enumerate(doc["lines"]):
        line.update(text=KM if i < 3 else KM * 4, character=(b if i == 2 else a)["id"])
    for actor in doc["characters"]:
        actor["voice"] = "Piseth"
    pid = save(client, doc)
    with session(settings) as db:
        uid = db.execute("SELECT owner FROM dub_projects WHERE id=?", (pid,)).fetchone()[0]
    ctx = SimpleNamespace(settings=settings, params={"project_id": pid}, job={"studio_user_id": uid}, id="x", deadline=0.0)
    saved = Movie.model_validate(reopen(client, pid))
    actors = {c.id: c for c in saved.characters}
    first, same, other, long = (as_line(c, actors[c.character]) for c in sorted(saved.lines, key=lambda c: c.start))
    takes = settings.data_dir / "dubbing" / pid / "takes"
    takes.mkdir(parents=True)
    (takes / "good.wav").write_bytes(b"x")
    for line in (first, long):
        checkpoint(ctx, "sample", anime.sample_key(line, line.text), {"file": "good.wav", "cue": line.cue_id, "generation": 0})
    assert anime.approved(ctx, first, KM) == anime.approved(ctx, same, KM) == takes / "good.wav"
    assert anime.approved(ctx, other, KM) is None  # another person never gets this voice
    assert anime.approved(ctx, first.model_copy(update={"generation": 1}), KM) is None  # "speak again" asks for a new take
    assert anime.approved(ctx, long, long.text) and anime.approved(ctx, long.model_copy(update={"cue_id": first.cue_id}), long.text) is None  # long lines: only itself
    own = actors[a["id"]].model_copy(update={"says": {"ផ្ទះ": "ផ្ទេះ", "មិនមាន": "x"}})
    line = as_line(next(c for c in saved.lines if c.id == first.cue_id), own)
    assert line.says == {"ផ្ទះ": "ផ្ទេះ"} and take_input(line, {}) != take_input(first, {})
    assert anime.pronunciation(KM, line.says) == "យើងទៅផ្ទេះ" and anime.approved(ctx, line, KM) is None
