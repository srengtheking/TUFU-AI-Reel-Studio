"""Development Mode: nothing is dubbed behind the third episode until the owner accepts the quality."""
from types import SimpleNamespace
from uuid import uuid4

import pytest
from test_episodes import KM, URL, film, plan, silent_bed  # noqa: F401 - fixtures
from test_production import cloud  # noqa: F401 - fixture

from app.assistant import devmode, production
from app.providers import ProviderError


@pytest.fixture()
def drama(client, run_jobs, film, cloud, fake_tts, silent_bed):  # noqa: F811
    hero = {"id": uuid4().hex, "name": "Dara", "voice": "Piseth"}
    lines = [{"id": uuid4().hex, "character": hero["id"], "start": e * 30 + 5, "end": e * 30 + 9, "text": "", "source": f"Episode {e + 1} says something"} for e in range(4)]
    pid = client.post("/api/assistant/dubbing-projects", json={"title": "Drama", "asset_id": film, "characters": [hero], "lines": lines}).json()["id"]
    out = plan(client, run_jobs, title="Drama", asset_id=film, project_id=pid, mode="fixed", minutes=0.5)
    return SimpleNamespace(url=f"/api/assistant/dubbing-projects/{pid}", pid=pid, eid=out["id"], parts=out["parts"], lines=lines)


def test_texts_voices_and_renders_stop_after_the_third_episode(client, run_jobs, settings, drama):
    assert client.get(drama.url + "/mode").json() == {"production": False, "until": pytest.approx(90, abs=1), "episodes": 3}
    r = client.post(drama.url + "/director", json={"task": "translate", "consent": True})
    run_jobs()
    texts = client.get(f"/api/jobs/{r.json()['id']}").json()["result"]["texts"]
    assert set(texts) == {x["id"] for x in drama.lines[:3]}
    r = client.post(drama.url + "/director", json={"task": "translate", "consent": True, "cues": [drama.lines[3]["id"]]})
    run_jobs()
    job = client.get(f"/api/jobs/{r.json()['id']}").json()
    assert job["status"] == "failed" and "Development Mode" in job["error"]
    r = client.post(f"{URL}/{drama.eid}/make", json={"source": "project", "parts": [drama.parts[3]["id"]], "authorized": True, "online_voice": True})
    assert r.status_code == 403 and "Development Mode" in r.text


def test_a_schedule_waits_at_the_border_and_production_needs_a_yes(client, run_jobs, settings, drama):
    url = f"{URL}/{drama.eid}/schedule"
    client.put(url, json={"per_day": 9, "start": "00:00", "consent": True, "authorized": True, "online_voice": True, "quota_aware": False})
    client.post(url + "/start")
    for _ in range(40):
        production.tick(settings)
        run_jobs()
    view = client.get(url).json()
    assert [x["stage"] for x in view["episodes"]] == ["done"] * 3 + ["waiting"] and view["waiting"] == "development"
    assert client.put(drama.url + "/mode", json={"production": True}).status_code == 403
    assert client.put(drama.url + "/mode", json={"production": True, "approved": True}).json()["until"] is None
    for _ in range(12):
        production.tick(settings)
        run_jobs()
    assert client.get(url).json()["episodes"][3]["stage"] == "done"


def test_saving_a_project_never_turns_production_on(client, drama):
    movie = client.get(drama.url).json()["movie"]
    assert client.put(drama.url, json=movie | {"production": True}).status_code == 200
    assert client.get(drama.url + "/mode").json()["production"] is False
    copy = client.post("/api/assistant/dubbing-projects", json=movie | {"production": True}).json()["id"]
    assert client.get(f"/api/assistant/dubbing-projects/{copy}/mode").json()["production"] is False
    out = client.put(drama.url + "/mode", json={"production": True, "approved": True}).json()
    movie = client.get(drama.url).json()["movie"]
    assert out["production"] and movie["production"] and out["revision"] == movie["revision"]
    assert client.put(drama.url, json=movie | {"title": "Drama 2"}).status_code == 200  # an approved film stays approved
    assert client.get(drama.url + "/mode").json()["production"] is True


def test_a_queued_render_is_stopped_as_well(client, settings, drama):
    ctx = SimpleNamespace(settings=settings, params={"project_id": drama.pid, "window": [90, 120], "asset_id": ""})
    from app import owner
    from app.db import session

    with session(settings) as db:
        token = owner.actor.set(db.execute("SELECT owner FROM dub_projects").fetchone()[0])
    try:
        with pytest.raises(ProviderError, match="Development Mode"):
            devmode.check_render(ctx)
        ctx.params["window"] = [60, 90]
        devmode.check_render(ctx)
    finally:
        owner.actor.reset(token)
