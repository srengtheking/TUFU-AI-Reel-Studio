from uuid import uuid4

from app.db import session
from conftest import upload

URL = "/api/assistant/dubbing-projects"


def movie(client, media_dir, count=2001):
    video = upload(client, media_dir / "long.mp4")["id"]
    cast = [
        {
            "name": f"Person {i}",
            "id": uuid4().hex,
            "pronouns": "role",
            "voice": "Piseth",
        }
        for i in range(21)
    ]
    return {
        "title": "Project",
        "asset_id": video,
        "plot": "A quiet reunion",
        "glossary": {"name": "reading"},
        "characters": cast,
        "scenes": [{"id": uuid4().hex, "start": 0, "summary": "Intro"}],
        "lines": [
            {
                "id": uuid4().hex,
                "character": cast[i % len(cast)]["id"],
                "start": i * 2,
                "end": i * 2 + 1,
                "text": "ក",
                "source": "Hello",
            }
            for i in range(count)
        ],
    }


def test_project_revision_identity_and_owner(client, media_dir):
    doc = movie(client, media_dir)
    response = client.post(URL, json=doc)
    assert response.status_code == 200, response.text
    pid = response.json()["id"]
    path = URL + "/" + pid
    opened = client.get(path).json()["movie"]
    assert opened["plot"] == doc["plot"] and opened["glossary"] == doc["glossary"]
    assert len(opened["lines"]) == 2001 and len(opened["characters"]) == 21
    assert (
        opened["lines"][0]["character"]
        == opened["lines"][1995]["character"]
        == doc["characters"][0]["id"]
    )
    assert client.put(path, json=opened).json()["revision"] == 2
    assert client.put(path, json=opened).status_code == 409
    assert client.post(URL, json=doc).json()["id"] != pid
    assert len(client.get(URL).json()) == 2
    from fastapi.testclient import TestClient

    from tests.test_subscriptions import HEADERS, call, identity

    second = TestClient(client.app, base_url="https://testserver", headers=HEADERS)
    data = identity()
    assert call(second, "auth/register", **data).status_code == 200
    assert call(second, "auth/login", **data).status_code == 200
    assert second.get(path).status_code == 404
    assert second.put(path, json=opened).status_code == 404
    assert second.get(URL).json() == []
    assert second.post(URL, json=doc).status_code == 200
    assert len(client.get(URL).json()) == 2


def test_invalid_cast_and_consent(client, media_dir):
    doc = movie(client, media_dir, 1)
    doc["characters"][0]["voice"] = uuid4().hex
    assert client.post(URL, json=doc).status_code == 422
    doc["characters"][0]["voice"] = ""
    doc["characters"][0]["consent"] = True
    assert client.post(URL, json=doc).status_code == 422
    del doc["characters"][0]["consent"]
    doc["lines"][0]["character"] = uuid4().hex
    assert client.post(URL, json=doc).status_code == 422


def test_project_pause_resume_scene_retry(
    client, media_dir, settings, monkeypatch, run_jobs
):
    from app.context import JobContext
    from app.repository import JobRepo

    doc = movie(client, media_dir, 1)
    pid = client.post(URL, json=doc).json()["id"]
    base = URL + "/" + pid
    recording = upload(client, media_dir / "music.wav")["id"]
    request = {
        "title": "Test",
        "authorized": True,
        "asset_id": doc["asset_id"],
        "project_id": pid,
        "lines": [
            {
                "speaker": "A",
                "text": "ក",
                "recording": recording,
                "start": i,
                "end": i + 3,
            }
            for i in (0, 6)
        ],
    }
    jid = client.post("/api/assistant/anime", json=request).json()["id"]
    url = base + "/jobs/" + jid
    repo = JobRepo(settings)
    original = JobContext.ffmpeg
    calls = []

    def interrupt(ctx, args, **kw):
        if str(args[-1]).endswith(".f32le"):
            calls.append(str(args[-1]))
            if len(calls) == 2:
                assert client.post(url + "/pause").status_code == 200
                ctx._last_poll = 0
                ctx.check()
        return original(ctx, args, **kw)

    monkeypatch.setattr(JobContext, "ffmpeg", interrupt)
    run_jobs()
    assert repo.get(jid)["status"] == "queued" and repo.dubbing_paused(jid)
    assert client.get(base).json()["stages"]["scene"] == 1
    assert client.post(url + "/resume").status_code == 200
    run_jobs()
    result = repo.get(jid)
    assert result["status"] == "done", result["error"]
    assert len(calls) == 3 and result["result"]["requires_review"]
    assert client.get(base).json()["stages"]["scene"] == 2
    assert client.post(url + "/retry").status_code == 409


def test_memory_is_bounded_and_relevant(client, media_dir):
    from app.assistant.movie_dubbing import Movie, director

    movie_data = movie(client, media_dir, 2)
    movie_data.update(
        glossary={"Hello": "reading", "irrelevant": "secret"}, plot="Plot"
    )
    doc = Movie(**movie_data)
    lines = [{"who": "Person 0", "source": "Hello"}]
    history = director(doc, lines, 0, "older" * 2000 + "recent")
    assert len(history) <= 1800 and all(
        x in history for x in ("recent", "Plot", "reading", "Intro")
    )
    assert "secret" not in history and "role" in lines[0]["character_notes"]


def test_speaker_windows_overlap_and_return():
    from app.assistant.diarize import cluster
    from app.assistant.movie_speakers import annotate, by_pitch

    vectors = [[float(i == j) for j in range(21)] for i in range(21)]
    assert cluster(vectors + vectors[:1], [5.0] * 22)["labels"] == [*range(1, 22), 1]
    between = cluster([*vectors[:2], [1.0, 1.0] + [0.0] * 19], [5.0, 5.0, 1.0])
    assert between["confidence"][0] >= 0.75 and between["confidence"][2] < 0.75  # as close to one voice as to the other
    assert by_pitch([{}], [])["labels"] == [None]
    lines = [
        {"start": 0, "end": 3},
        {"start": 4, "end": 6},
        {"start": 5, "end": 7},
        {"start": 10, "end": 11},
    ]
    turns = [
        {"start": t, "end": t + 1, "label": label, "confidence": 0.95}
        for t, label in [(0, 1), (1, 2), (5, 3), (10, 1)]
    ]
    assert annotate(lines, turns)["labels"] == {"3": 1}
    assert (
        len(lines[0]["turns"]) == 2
        and lines[0]["review"]
        and lines[1]["overlap"]
        and lines[2]["review"]
    )


def test_saved_take_invalidation_and_glossary(
    client, media_dir, run_jobs, monkeypatch, fake_tts
):
    from app.providers import tts

    doc = movie(client, media_dir, 2)
    doc["glossary"] = {"name": "ខ្មែរ"}
    pid = client.post(URL, json=doc).json()["id"]
    calls = []

    def capture(*args):
        calls.append((args[1], args[3]))
        return fake_tts(*args)

    monkeypatch.setattr(tts, "synthesize", capture)
    rows = [
        {
            "speaker": "A",
            "text": "ក name",
            "voice": "Piseth",
            "start": i * 4,
            "end": i * 4 + 3,
            "character_id": doc["characters"][0]["id"],
            "cue_id": row["id"],
        }
        for i, row in enumerate(doc["lines"])
    ]
    body = {
        "project_id": pid,
        "title": "Dubbing",
        "asset_id": doc["asset_id"],
        "lines": rows,
        "authorized": True,
        "online_voice": True,
    }

    def submit():
        result = client.post("/api/assistant/anime", json=body)
        assert result.status_code == 201, result.text
        run_jobs()
        job = client.get("/api/jobs/" + result.json()["id"]).json()
        assert job["status"] == "done", job["error"]

    submit()
    assert len(calls) == 2 and all("ខ្មែរ" in text for text, _ in calls)
    submit()
    assert len(calls) == 2
    rows[0]["generation"] = 1
    submit()
    assert len(calls) == 3
    rows[0]["text"] = "កក"
    rows[1]["voice"] = "Sreymom"
    submit()
    assert len(calls) == 5 and calls[4][1] != calls[1][1]
    for row in rows:
        row["character_generation"] = 1
    submit()
    assert len(calls) == 7
    assert client.get(URL + "/" + pid).json()["stages"]["take"] == 7


def test_continuous_local_checkpoint(client, media_dir, run_jobs, monkeypatch):
    from app.assistant import anime_auto, movie_speakers

    doc = movie(client, media_dir, 1)
    pid = client.post(URL, json=doc).json()["id"]
    request = {
        "asset_id": doc["asset_id"],
        "authorized": True,
        "project_id": pid,
        "continuous": True,
    }
    monkeypatch.setattr(
        anime_auto,
        "_subtitles",
        lambda *args: [{"start": 0, "end": 4, "text": "Two people"}],
    )
    monkeypatch.setattr(movie_speakers.client, "status", lambda *args: {})
    monkeypatch.setattr(
        movie_speakers,
        "windows",
        lambda audio, lines: [
            {"index": i, "start": i * 2, "end": i * 2 + 2} for i in range(2)
        ],
    )
    calls = []

    def features(self, ctx, wav, audio, spans):
        calls.append(1)
        return [dict(x, pitch_hz=100 + 100 * x["index"]) for x in spans]

    monkeypatch.setattr(movie_speakers.Pitch, "features", features)
    for _ in range(2):
        result = client.post("/api/assistant/anime/auto", json=request)
        run_jobs()
        job = client.get("/api/jobs/" + result.json()["id"]).json()
        assert job["status"] == "done", job["error"]
        line = job["result"]["lines"][0]
        assert line["voice"] is None and line["review"] and line["speaker"] == "?1"
        assert [x["label"] for x in line["turns"]] == [1, 2]
    assert calls == [1]


def test_translator_overlap_and_recovery(
    client, media_dir, run_jobs, settings, fake_tts, monkeypatch
):
    from app.context import JobContext, WorkerShutdown
    from app.repository import JobRepo

    doc = movie(client, media_dir, 3)
    pid = client.post(URL, json=doc).json()["id"]
    rows = [
        {
            "cue_id": line["id"],
            "character_id": line["character"],
            "start": start,
            "end": start + 2,
            "text": "ក",
            "speaker": f"Voice {i}",
            "cast": "male" if i else "female",
        }
        for i, (line, start) in enumerate(zip(doc["lines"], [0, 0, 5], strict=True))
    ]
    job = client.post(
        "/api/assistant/translate/render",
        json={
            "project_id": pid,
            "asset_id": doc["asset_id"],
            "target_lang": "km",
            "audio": "replace",
            "burn": False,
            "segments": rows,
        },
    )
    assert job.status_code == 201, job.text
    jid = job.json()["id"]
    original = JobContext.ffmpeg
    mixed = []

    def interrupt(ctx, args, **kwargs):
        if str(args[-1]).endswith(".pcm"):
            mixed.append(str(args[-1]))
        if str(args[-1]).endswith(".mp4") and not getattr(ctx, "resumed", False):
            raise WorkerShutdown("test interruption")
        return original(ctx, args, **kwargs)

    monkeypatch.setattr(JobContext, "ffmpeg", interrupt)
    run_jobs(1)
    assert JobRepo(settings).get(jid)["status"] == "queued"
    assert len(mixed) == 1
    repo = JobRepo(settings)
    assert repo.claim_next("lost-worker")["id"] == jid
    with session(settings) as db:
        db.execute("UPDATE jobs SET heartbeat_at=0 WHERE id=?", (jid,))
    monkeypatch.setattr(JobContext, "resumed", True, raising=False)
    run_jobs()
    result = JobRepo(settings).get(jid)
    assert result["status"] == "done", result["error"]
    assert len(mixed) == 1
    assert len(result["result"]["fits"]) == 3
    assert client.get(URL + "/" + pid).json()["stages"]["export"] == 1


def test_continuous_windows_and_acoustics():
    import numpy as np

    from app.assistant.movie_speakers import acoustics, windows

    sr = 16000
    tone = 0.2 * np.sin(2 * np.pi * 180 * np.arange(sr * 3) / sr)
    samples = np.concatenate([np.zeros(sr), tone, np.zeros(sr), tone, np.zeros(sr)])
    turns = windows(samples, [{"start": 0, "end": 9}])
    assert len(turns) == 2 and 4.8 < turns[1]["start"] < 5.1  # the pause separates the two speakers
    assert [(x["start"], x["end"]) for x in windows(samples, [{"start": 1, "end": 4}])] == [(1, 4)]
    assert acoustics(tone[:sr])["voiced_fraction"] > 0.9


def test_director_batch_cache_and_review(
    client, media_dir, settings, monkeypatch, run_jobs
):
    from app.assistant import anime_auto

    doc = movie(client, media_dir, 1)
    doc["characters"][0]["name"] = "S1"
    pid = client.post(URL, json=doc).json()["id"]
    request = {
        "asset_id": doc["asset_id"],
        "authorized": True,
        "project_id": pid,
        "share_memory": True,
        "translate": True,
    }
    monkeypatch.setattr(
        anime_auto, "_subtitles", lambda *args: [{"start": 0, "end": 1, "text": "name"}]
    )
    monkeypatch.setattr(
        anime_auto.episode_voices,
        "run",
        lambda *a, **kw: ([], {"method": "simulated", "labels": {"0": 1}}),
    )
    monkeypatch.setattr(anime_auto.khmer_quality, "can_judge", lambda s: True)
    seen = []

    def polish(s, inputs, story, translate, **kw):
        assert translate and "reading" in story and "reunion" in story
        assert "role" in inputs[0]["character_notes"]
        seen.append(1)
        return ["ក"], []

    monkeypatch.setattr(anime_auto.khmer_quality, "polish_lines", polish)
    for _ in range(2):
        reply = client.post("/api/assistant/anime/auto", json=request)
        assert reply.status_code == 201
        run_jobs()
        job = client.get("/api/jobs/" + reply.json()["id"]).json()
        assert job["status"] == "done" and job["result"]["requires_review"]
        assert job["result"]["lines"][0]["text"] == "ក"
    assert len(seen) == 1


def test_recordings_require_permission_and_saved_scene_boundary(
    client, media_dir, settings, run_jobs, monkeypatch
):
    from app.providers import tts

    doc = movie(client, media_dir, 2)
    doc["scenes"].append({"id": uuid4().hex, "start": 4, "summary": "Return"})
    pid = client.post(URL, json=doc).json()["id"]
    recording = upload(client, media_dir / "music.wav")["id"]
    segments = [
        {"text": "ក", "recording": recording, "start": start, "end": start + 3}
        for start in (0, 4)
    ]
    body = {
        "asset_id": doc["asset_id"],
        "project_id": pid,
        "target_lang": "km",
        "audio": "replace",
        "burn": False,
        "segments": segments,
    }
    endpoint = "/api/assistant/translate/render"
    assert client.post(endpoint, json=body).status_code == 403
    monkeypatch.setattr(
        tts,
        "synthesize",
        lambda *args: (_ for _ in ()).throw(AssertionError("unexpected TTS")),
    )
    result = client.post(endpoint, json=body | {"authorized_recordings": True})
    assert result.status_code == 201, result.text
    run_jobs()
    job = client.get("/api/jobs/" + result.json()["id"]).json()
    assert job["status"] == "done", job["error"]
    assert client.get(URL + "/" + pid).json()["stages"]["scene"] == 2
