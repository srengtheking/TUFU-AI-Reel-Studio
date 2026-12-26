"""Project permissions: asked once for a film, saved, checked by the backend, taken back, and never given by the studio itself."""
import json
import time
from uuid import uuid4

import pytest
from conftest import upload

from app import db as database
from app.assistant import permissions
from app.db import session
from app.repository import JobRepo
from app.worker import Worker

pytestmark = pytest.mark.real_permissions
URL = "/api/assistant/dubbing-projects"
KM = "សួស្តីបងប្អូន"


@pytest.fixture()
def film(client, media_dir):
    actor = {"id": uuid4().hex, "name": "Dara", "voice": "Piseth"}
    doc = {"title": "Film", "asset_id": upload(client, media_dir / "long.mp4")["id"], "characters": [actor], "scenes": [],
           "lines": [{"id": uuid4().hex, "character": actor["id"], "start": 1, "end": 3, "text": KM, "source": "Hello"}]}
    r = client.post(URL, json=doc)
    assert r.status_code == 200, r.text
    return doc | {"id": r.json()["id"]}


def grant(client, pid, *kinds):
    for kind in kinds:
        r = client.put(f"{URL}/{pid}/permissions/{kind}", json={"confirmed": True})
        assert r.status_code == 200, r.text


def state(client, pid):
    return {k: v["state"] for k, v in client.get(f"{URL}/{pid}/permissions").json()["items"].items()}


def held(settings, jid):
    with session(settings) as c:
        r = c.execute("SELECT status,not_before FROM jobs WHERE id=?", (jid,)).fetchone()
    return r["status"] == "queued" and r["not_before"] == JobRepo.HOLD_UNTIL


def test_a_project_starts_without_permission_and_one_answer_is_enough(client, film, settings):
    pid = film["id"]
    assert state(client, pid) == dict.fromkeys(permissions.KINDS, "missing")
    speak = {"authorized": True}  # the box on the page alone is not enough
    assert client.post(f"{URL}/{pid}/voices", json=speak).status_code == 403
    assert client.put(f"{URL}/{pid}/permissions/media", json={"confirmed": False}).status_code == 403
    grant(client, pid, "media")
    for _ in range(2):
        assert client.post(f"{URL}/{pid}/voices", json=speak).status_code == 201
    assert client.post(f"{URL}/{pid}/speech-times", json={"authorized": True, "top": 80, "bottom": 88}).status_code == 201
    permissions_after_restart = Worker(settings)  # everything comes from the database
    assert permissions.granted(permissions_after_restart.s, pid, "media")
    database.migrate(settings)
    assert state(client, pid) == {"media": "granted", "cloud": "missing", "speech": "missing"}


def test_every_step_of_a_film_asks_the_backend(client, film, settings):
    pid, asset = film["id"], film["asset_id"]
    line = {"speaker": "Dara", "start": 1, "end": 3, "text": KM, "voice": "Piseth"}
    where = {"asset_id": asset, "authorized": True}
    calls = {
        "detect": ("/api/assistant/anime/auto", where | {"project_id": pid}),
        "speakers": ("/api/assistant/anime/voices", where | {"permission_project": pid, "turns": [{"start": 1, "end": 3}]}),
        "tracks": ("/api/assistant/anime/tracks", where | {"permission_project": pid}),
        "listen": ("/api/assistant/anime/original", where | {"permission_project": pid, "start": 1, "end": 3}),
        "preview": ("/api/assistant/anime/preview", {"authorized": True, "online_voice": True, "project_id": pid, "line": line}),
        "text in the picture": (f"/api/assistant/picture-text/{asset}", {"authorized": True, "project_id": pid}),
        "dialogue": ("/api/assistant/anime/dialogue", {"consent": True, "project_id": pid, "lines": [{"source": "Hello", "seconds": 2}]}),
        "transcribe": ("/api/analyze", {"video_asset_id": asset, "permission_project": pid}),
        "translator": ("/api/assistant/translate/render", {"project_id": pid, "asset_id": asset, "target_lang": "km", "segments": [{"start": 1, "end": 3, "text": KM}]}),
        "translator draft": ("/api/assistant/translate/draft", {"permission_project": pid, "target_lang": "km", "cues": [{"start": 1, "end": 3, "text": "Hello"}]}),
        "render": ("/api/assistant/anime", where | {"project_id": pid, "title": "Film", "online_voice": True, "lines": [line]}),
        "voices": (f"{URL}/{pid}/voices", {"authorized": True}),
        "again": (f"{URL}/{pid}/review/{film['lines'][0]['id']}/again", {"authorized": True}),
    }
    for name, (url, body) in calls.items():
        r = client.post(url, json=body)
        assert r.status_code == 403 and "permission" in r.text.lower(), (name, r.status_code, r.text)
    with session(settings) as c:
        assert c.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 0
    assert client.get(f"{URL}/{pid}").json()["movie"]["revision"] == 1  # a refused "again" changed nothing


def test_the_three_permissions_are_separate(client, film):
    pid = film["id"]
    grant(client, pid, "media")
    assert client.post("/api/assistant/anime/auto", json={"asset_id": film["asset_id"], "authorized": True, "project_id": pid}).status_code == 201
    refused = client.post("/api/assistant/anime/auto", json={"asset_id": film["asset_id"], "authorized": True, "project_id": pid, "translate": True})
    assert refused.status_code == 403 and "Gemini" in refused.text
    refused = client.post(f"{URL}/{pid}/voices", json={"authorized": True, "online_voice": True})
    assert refused.status_code == 403 and "online voices" in refused.text
    grant(client, pid, "cloud", "speech")
    assert client.post("/api/assistant/anime/auto", json={"asset_id": film["asset_id"], "authorized": True, "project_id": pid, "translate": True}).status_code == 201
    assert client.post(f"{URL}/{pid}/voices", json={"authorized": True, "online_voice": True}).status_code == 201
    # the permission never replaces the answer in a request, and never allows copying a voice
    assert client.post(f"{URL}/{pid}/voices", json={"authorized": False}).status_code == 403
    clone = {"asset_id": film["asset_id"], "permission_project": pid, "authorized": True, "character": "Dara", "turns": [{"start": 1, "end": 3, "speaker": "Dara"}]}
    assert client.post("/api/assistant/anime/voices", json=clone).status_code == 422


def test_taking_it_back_holds_the_work_and_keeps_the_history(client, film, settings):
    pid = film["id"]
    grant(client, pid, "media")
    job = client.post(f"{URL}/{pid}/voices", json={"authorized": True}).json()["id"]
    short = client.post("/api/assistant/anime/tracks", json={"asset_id": film["asset_id"], "authorized": True, "permission_project": pid}).json()["id"]
    out = client.delete(f"{URL}/{pid}/permissions/media").json()
    assert out["held"] == 2 and out["items"]["media"]["state"] == "revoked"
    assert held(settings, job) and JobRepo(settings).get(short)["status"] == "cancelled"
    assert client.post(f"{URL}/{pid}/jobs/{job}/resume").status_code == 200
    assert Worker(settings).run_once()  # the worker looks again and waits
    assert held(settings, job)
    grant(client, pid, "media")
    assert len(client.get(f"{URL}/{pid}/permissions").json()["history"]) == 2
    assert client.get(f"{URL}/{pid}").json()["movie"]["lines"]


def test_another_original_movie_needs_a_new_answer(client, film, settings):
    pid = film["id"]
    grant(client, pid, "media")
    with session(settings) as c:
        name = c.execute("SELECT filename FROM assets WHERE id=?", (film["asset_id"],)).fetchone()[0]
    path = settings.assets_dir / film["asset_id"] / name
    before = path.read_bytes()
    path.write_bytes(before + b"another film")
    assert state(client, pid)["media"] == "changed"
    refused = client.post(f"{URL}/{pid}/voices", json={"authorized": True})
    assert refused.status_code == 403 and "changed" in refused.text
    path.write_bytes(before)
    assert state(client, pid)["media"] == "granted"
    path.write_bytes(before + b"another film")
    grant(client, pid, "media")
    assert state(client, pid)["media"] == "granted"
    # a copy of the project is a new project
    copy = client.post(URL, json={k: v for k, v in film.items() if k != "id"}).json()["id"]
    assert state(client, copy)["media"] == "missing"


def test_a_job_queued_before_permissions_existed_waits(client, film, settings):
    now = time.time()
    with session(settings) as c:
        c.execute("INSERT INTO jobs (id,kind,title,status,progress,message,params,max_attempts,created_at,updated_at,studio_user_id) VALUES (?,?,'Old','queued',0,'',?,2,?,?,1)",
                  ("a" * 32, "dub_voices", json.dumps({"project_id": film["id"], "asset_id": film["asset_id"], "authorized": True}), now, now))
    assert Worker(settings).run_once()
    assert held(settings, "a" * 32)


def test_the_list_shows_only_the_owners_projects(client, film, settings):
    grant(client, film["id"], "cloud")
    rows = client.get(f"{URL}/all/permissions").json()
    assert [(r["title"], r["items"]["cloud"]["state"], r["items"]["media"]["state"]) for r in rows] == [("Film", "granted", "missing")]
    with session(settings) as c:
        other = c.execute("INSERT INTO studio_users(username,email,full_name,lang,role,enabled,password_hash,created) VALUES('b','b','B','en','creator',1,'',0)").lastrowid
        c.execute("UPDATE dub_projects SET owner=? WHERE id=?", (other, film["id"]))
    assert client.get(f"{URL}/all/permissions").json() == []
    assert client.get(f"{URL}/{film['id']}/permissions").status_code == 404
    assert client.put(f"{URL}/{film['id']}/permissions/media", json={"confirmed": True}).status_code == 404
    assert client.delete(f"{URL}/{film['id']}/permissions/cloud").status_code == 404


def test_the_migration_gives_no_permission(settings, monkeypatch):
    whole = database.MIGRATIONS
    with monkeypatch.context() as m:
        m.setattr(database, "MIGRATIONS", whole[:-1])
        database.migrate(settings)
        with session(settings) as c:
            user = c.execute("INSERT INTO studio_users(username,email,full_name,lang,role,enabled,password_hash,created) VALUES('o','o','O','en','creator',1,'',0)").lastrowid
            c.execute("INSERT INTO dub_projects VALUES(?,?,'Old film',1,0,?)", ("b" * 32, user, json.dumps({"asset_id": "c" * 32})))
    database.migrate(settings)
    with session(settings) as c:
        assert c.execute("SELECT COUNT(*) FROM dub_permissions").fetchone()[0] == 0
        assert c.execute("SELECT title FROM dub_projects").fetchone()[0] == "Old film"
    assert {v["state"] for v in permissions.states(settings, "b" * 32).values()} == {"missing"}


def test_what_a_job_needs():
    needs = permissions.needs
    assert needs("reels", {}) == () and needs("episode_plan", {}) == ()
    assert needs("episode_cut", {}) == ("media",)
    assert needs("episode_text", {}) == ("media", "cloud")
    line = {"text": KM, "voice": "Piseth"}
    assert needs("anime_dub", {"online_voice": True, "lines": [line]}) == ("media", "speech")
    assert needs("anime_dub", {"online_voice": True, "lines": [line | {"preset": "a" * 32}]}) == ("media",)
    render = {"audio": "dub", "target_lang": "km", "measure_only": True, "segments": [{"text": KM, "cast": "a" * 32}]}
    assert needs("translate", render) == ("media",)
    assert needs("translate", render | {"measure_only": False}) == ("media", "cloud")
    assert needs("translate", {"audio": "background", "segments": []}) == ("media",)
