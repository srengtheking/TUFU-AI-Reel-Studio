"""Daily episode production: how many a day, Gemini's limit, restarts, and that no episode is made twice or left out."""
import json
import time
from datetime import datetime
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from test_episodes import KM, URL, film, plan, silent_bed  # noqa: F401 - fixtures

from app.assistant import production
from app.db import session
from app.repository import JobRepo

DAY = 86400


class Gemini:
    """Answers every line until ``left`` runs out; then the free daily limit is used up."""

    def __init__(self):
        self.left, self.asked, self.reviews, self.bad = 10**6, [], 0, set()

    def polish(self, s, inputs, story="", translate=False, **kw):
        from app.providers import gemini

        book = gemini.ledger.get()
        book.allow()
        if self.left <= 0:
            for m in {gemini.model(s), *gemini.BACKUP_MODELS}:
                book.shut(m, 3 * 3600)
            raise gemini.QuotaExceeded("The free daily limit of every Gemini model is used up. The first one opens again in about 3.0 hours. Finished work is kept.")
        self.left -= 1
        gemini.count("gemini-3.1-flash-lite", {})
        self.asked += [x["source"] for x in inputs]
        return [KM if x["source"] not in self.bad else "" for x in inputs], []

    def review(self, s, prompt, schema, **kw):
        assert s.text_judge
        self.reviews += 1
        return {"issues": []}


@pytest.fixture()
def cloud(monkeypatch):
    from app import khmer_quality
    from app.providers import gemini, llm

    fake = Gemini()
    monkeypatch.setattr(gemini, "api_key", lambda s: "test")
    monkeypatch.setattr(khmer_quality, "can_judge", lambda s: True)
    monkeypatch.setattr(khmer_quality, "polish_lines", fake.polish)
    monkeypatch.setattr(llm, "generate_json", fake.review)
    return fake


@pytest.fixture()
def studio(client, run_jobs, settings, film, cloud, fake_tts, silent_bed):  # noqa: F811
    """A film of four half-minute episodes with two scenes and three lines each. Nothing is translated."""
    hero, friend = ({"id": uuid4().hex, "name": n, "voice": v} for n, v in (("Dara", "Piseth"), ("Sokha", "Sreymom")))
    lines = [{"id": uuid4().hex, "character": (hero, friend)[i % 2]["id"], "start": e * 30 + at, "end": e * 30 + at + 3, "text": "", "source": f"Episode {e + 1} line {i} says something"}
             for e in range(4) for i, at in enumerate((3, 12, 21))]
    doc = {"title": "Drama", "asset_id": film, "characters": [hero, friend], "lines": lines, "scenes": [{"id": uuid4().hex, "start": x, "summary": ""} for x in range(0, 120, 15)]}
    pid = client.post("/api/assistant/dubbing-projects", json=doc).json()["id"]
    assert client.put(f"/api/assistant/dubbing-projects/{pid}/mode", json={"production": True, "approved": True}).status_code == 200
    out = plan(client, run_jobs, title="Drama", asset_id=film, project_id=pid, mode="fixed", minutes=0.5)
    assert len(out["parts"]) == 4

    class Studio:
        url, eid = f"{URL}/{out['id']}/schedule", out["id"]
        project = f"/api/assistant/dubbing-projects/{pid}"
        parts = out["parts"]

        def setup(self, **k):
            body = {"per_day": 2, "start": "00:00", "consent": True, "authorized": True, "online_voice": True, "quota_aware": False} | k
            r = client.put(self.url, json=body)
            assert r.status_code == 200, r.text
            return r.json()

        def act(self, action, code=200, **k):
            r = client.post(f"{self.url}/{action}", params=k)
            assert r.status_code == code, r.text
            return r.json()

        def work(self, now, rounds=25):
            """The worker's loop: look, work, look again, until nothing more happens."""
            idle = 0
            for _ in range(rounds):
                production.tick(settings, now)
                before = self.count()
                run_jobs()
                idle = idle + 1 if not before else 0
                if idle > 2:
                    return self.view(now)
            raise AssertionError(f"never quiet: {self.view(now)}")

        def count(self):
            with session(settings) as db:
                return db.execute("SELECT COUNT(*) FROM jobs WHERE status IN ('queued','running') AND (not_before IS NULL OR not_before<?)", (time.time(),)).fetchone()[0]

        def view(self, now=None):
            return production.dashboard(settings, self.eid, now)

        def renders(self):
            with session(settings) as db:
                return [json.loads(r[0])["part"] for r in db.execute("SELECT params FROM jobs WHERE kind='anime_dub' ORDER BY created_at")]

        def lines(self):
            return client.get(self.project).json()["movie"]["lines"]

    s = Studio()

    # The dashboard and the project are read as the studio's owner, like the page does.
    from app import owner

    with session(settings) as db:
        uid = db.execute("SELECT owner FROM episode_plans").fetchone()[0]
    token = owner.actor.set(uid)
    yield s
    owner.actor.reset(token)


def test_two_episodes_a_day_in_order_and_never_twice(studio, cloud, client, settings):
    first = studio.setup()
    assert first["status"] == "stopped" and first["settings"]["per_day"] == 2 and production.Setup().per_day == 3
    now = time.time()
    production.tick(settings, now)
    assert not studio.count()  # settings alone start nothing
    studio.act("start")
    studio.act("start", 409)
    day1 = studio.work(now)
    assert [x["stage"] for x in day1["episodes"]] == ["done", "done", "waiting", "waiting"], day1
    assert (day1["completed_today"], day1["target_today"], day1["pending"], day1["days_left"]) == (2, 2, 2, 2) and day1["next_at"] > now
    assert day1["episodes"][0]["checked"] and cloud.reviews and not any("Episode 3" in x for x in cloud.asked)
    assert day1["quota"]["used"] == len(cloud.asked) // 3 * 2  # two scenes with lines for each episode
    # One more today, by request.
    extra = studio.act("next")
    assert extra["target_today"] == 3
    assert studio.work(now)["completed"] == 3
    day2 = studio.work(now + DAY)
    assert day2["status"] == "finished" and day2["completed_today"] == 1 and day2["days_left"] == 0
    assert studio.renders() == [x["id"] for x in studio.parts]
    assert len(cloud.asked) == len(set(cloud.asked)) == 12
    # Continuity: every line has its text, and every episode begins where the one before ends.
    assert all(x["text"] == KM for x in studio.lines())
    parts = client.get(f"{URL}/{studio.eid}").json()["parts"]
    assert all(a["end"] == b["start"] for a, b in zip(parts, parts[1:])) and {x["state"] for x in parts} == {"done"}
    # Finished episodes stay review copies: nobody approved or published anything.
    assert not any(x["review"] for x in parts)
    with session(settings) as db:
        assert db.execute("SELECT COUNT(*) FROM jobs WHERE json_extract(params,'$.schedule') IS NOT NULL AND kind NOT IN ('dub_director','dub_voices')").fetchone()[0] == 0


def test_limit_pauses_only_the_texts_and_goes_on_by_itself(studio, cloud, settings):
    now = time.time()
    # The day began up to an hour ago, so three hours later it is still the same one, whatever the clock says now.
    here = datetime.fromtimestamp(now, ZoneInfo(settings.app_timezone))
    studio.setup(per_day=3, start=f"{max(0, here.hour - 1):02d}:00")
    studio.act("start")
    cloud.left = 3  # episode 1 and one of the two scenes of episode 2
    stopped = studio.work(now)
    assert not stopped["quota"]["open"] and stopped["quota"]["why"] == "google" and stopped["status"] == "running"
    assert [x["stage"] for x in stopped["episodes"]] == ["done", "text", "waiting", "waiting"]  # the translated one was finished meanwhile
    kept = [x["text"] for x in studio.lines()]
    assert sum(map(bool, kept)) == len(cloud.asked) and 3 < len(cloud.asked) < 6
    assert stopped["next_at"] == pytest.approx(now + 3 * 3600, abs=120)
    asked = len(cloud.asked)
    cloud.left = 10**6
    studio.work(now + 3600)
    assert len(cloud.asked) == asked  # not before the time Google named
    after = studio.work(now + 3 * 3600 + 120)
    assert after["completed"] == 3 and len(cloud.asked) == len(set(cloud.asked)) == 9 and not after["failed"]


def test_own_limit_and_manual_resume(studio, cloud, settings):
    studio.setup(per_day=4, max_requests=10, auto_resume=False)
    from app import gemini_quota

    with session(settings) as db:
        db.execute("INSERT INTO gemini_requests(day,model,requests) VALUES(?,'gemini-3.1-flash-lite',7)", (gemini_quota.day(),))
    studio.act("start")
    now = time.time()
    view = studio.work(now)
    assert view["quota"]["why"] == "own_limit" and view["quota"]["used"] == 10 and view["status"] == "paused" and view["paused_by"] == "quota"
    assert view["completed"] == 1 and len(cloud.asked) in (4, 5)
    later = gemini_quota.reset_at(now) + 120
    production.tick(settings, later)
    assert not studio.count()  # the owner wanted to continue by hand


def test_quota_aware_production_does_not_begin_what_it_cannot_finish(studio, settings):
    from app import gemini_quota

    studio.setup(per_day=4, max_requests=10, quota_aware=True)
    with session(settings) as db:
        db.execute("INSERT INTO gemini_requests(day,model,requests) VALUES(?,'gemini-3.1-flash-lite',9)", (gemini_quota.day(),))
    studio.act("start")
    view = studio.work(time.time())
    assert view["waiting"] == "quota" and {x["stage"] for x in view["episodes"]} == {"waiting"}


def test_restart_repeats_nothing(studio, cloud, settings, run_jobs, monkeypatch):
    studio.setup(per_day=1)
    studio.act("start")
    now = time.time()
    # The computer stops right after the job was created and before the schedule was saved.
    real = production.Step.launch

    def crash(self, *a):
        real(self, *a)
        raise RuntimeError("power cut")

    monkeypatch.setattr(production.Step, "launch", crash)
    production.tick(settings, now)
    monkeypatch.setattr(production.Step, "launch", real)
    with session(settings) as db:  # what the crash would have left: no saved state, a lease that runs out
        db.execute("UPDATE episode_schedules SET state='{}',lease=?", (time.time() + 100,))
    production.tick(settings, now)
    assert studio.count() == 1
    with session(settings) as db:
        db.execute("UPDATE episode_schedules SET lease=0")
    production.tick(settings, now)
    assert studio.count() == 1  # the same job was found again
    # A job that was running when the power went comes back once.
    repo = JobRepo(settings)
    job = repo.claim_next("dead-worker")
    with session(settings) as db:
        db.execute("UPDATE jobs SET heartbeat_at=1 WHERE id=?", (job["id"],))
    assert repo.recover_stale(60) == [job["id"]]
    view = studio.work(now)
    assert view["completed"] == 1 and studio.renders() == [studio.parts[0]["id"]] and len(cloud.asked) == len(set(cloud.asked)) == 3


def test_a_render_started_just_before_a_crash_is_taken_over(studio, settings, monkeypatch, client, run_jobs):
    studio.setup(per_day=1)
    studio.act("start")
    now = time.time()
    for _ in range(12):
        production.tick(settings, now)
        if studio.renders():
            break
        run_jobs()
    from app.assistant import episodes

    episodes._change(settings, studio.eid, lambda p: [setattr(x, "job", None) for x in p.parts])  # the plan never heard of it
    view = studio.work(now)
    assert view["completed"] == 1 and len(studio.renders()) == 1


def test_pause_resume_stop_and_retry(studio, cloud, settings, client):
    studio.setup(per_day=1)
    studio.act("pause", 409)
    studio.act("start")
    now = time.time()
    production.tick(settings, now)
    paused = studio.act("pause")
    assert paused["status"] == "paused" and not studio.count()
    production.tick(settings, now)
    studio.act("next", 409)
    assert studio.act("resume")["status"] == "running" and studio.count() == 1
    assert studio.act("stop")["status"] == "stopped" and not studio.count()
    cloud.bad = {"Episode 1 line 1 says something"}
    studio.act("start")
    at = now
    for _ in range(12):  # tried again after growing pauses, not for ever
        view = studio.work(at)
        if view["failed"]:
            break
        at += 3700
    assert view["failed"] == [1] and "1 lines" in view["episodes"][0]["error"]
    assert sum(bool(x["text"]) for x in studio.lines()[:3]) == 2
    studio.act("retry", 409, part=studio.parts[3]["id"])
    cloud.bad = set()
    studio.act("retry", part=studio.parts[0]["id"])
    assert studio.work(at)["episodes"][0]["stage"] == "done"


def test_finished_episodes_and_the_owners_words_are_left_alone(studio, cloud, client, settings, run_jobs):
    """Episodes made before the schedule existed are not touched, and a line the owner wrote is never replaced."""
    movie = client.get(studio.project).json()["movie"]
    for x in movie["lines"][:4]:
        x["text"] = "អរគុណច្រើន។"
    assert client.put(studio.project, json=movie).status_code == 200
    client.post(studio.project + "/voices", json={"authorized": True, "online_voice": True, "cues": [x["id"] for x in movie["lines"][:3]]})
    run_jobs()
    assert client.post(f"{URL}/{studio.eid}/make", json={"source": "project", "authorized": True, "online_voice": True, "parts": [studio.parts[0]["id"]]}).status_code == 201
    run_jobs()
    old = client.get(f"{URL}/{studio.eid}").json()["parts"][0]["job"]
    studio.setup(per_day=1)
    studio.act("start")
    view = studio.work(time.time())
    assert [x["stage"] for x in view["episodes"]] == ["done", "done", "waiting", "waiting"] and view["completed_today"] == 1
    assert client.get(f"{URL}/{studio.eid}").json()["parts"][0]["job"] == old
    assert [x["text"] for x in studio.lines()[:4]] == ["អរគុណច្រើន។"] * 4 and len(cloud.asked) == 2


@pytest.mark.real_permissions
def test_permission_and_settings_are_checked(studio, client, settings):
    studio.setup()  # the old answers inside the settings no longer count
    studio.act("start", 403)
    root = f"{studio.project}/permissions"
    assert client.put(f"{root}/media", json={"confirmed": True}).status_code == 200
    studio.act("start", 403)
    assert client.put(f"{root}/cloud", json={"confirmed": True}).status_code == 200
    studio.act("start")
    assert client.delete(f"{root}/cloud").status_code == 200
    production.tick(settings)
    view = studio.view()
    assert (view["status"], view["paused_by"]) == ("paused", "permission") and "Gemini" in view["error"]
    with session(settings) as db:
        assert db.execute("SELECT COUNT(*) FROM jobs WHERE kind='dub_director'").fetchone()[0] == 0
    studio.act("resume", 403)
    for bad in ({"per_day": 0}, {"start": "25:00"}, {"max_requests": 1}, {"publish": True}):
        assert client.put(studio.url, json=bad).status_code == 422
    assert client.get(f"{URL}/{uuid4().hex}/schedule").status_code == 404


def test_days_and_reset_follow_the_clock(settings):
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from app import gemini_quota

    pp = ZoneInfo("Asia/Phnom_Penh")
    at = datetime(2026, 12, 23, 14, 0, tzinfo=pp).timestamp()
    assert datetime.fromtimestamp(gemini_quota.reset_at(at), pp).strftime("%d %H:%M") == "23 15:00"
    assert production.start_time(settings, production.Setup(), at) == (15, 5)
    assert production.production_day(settings, production.Setup(), at) == "2026-12-22"  # still yesterday's work
    assert production.production_day(settings, production.Setup(), at + 2 * 3600) == "2026-12-23"
    summer = datetime(2026, 7, 1, 13, 0, tzinfo=pp).timestamp()
    assert datetime.fromtimestamp(gemini_quota.reset_at(summer), pp).strftime("%H:%M") == "14:00"
    book = gemini_quota.Ledger(settings, 2)
    book.add("a")
    book.allow()
    book.add("b")
    with pytest.raises(Exception, match="daily limit of 2"):
        book.allow()
    book.shut("a", 60)
    assert gemini_quota.used(settings) == {"a": 1, "b": 1} and list(gemini_quota.closed(settings)) == ["a"]


def test_a_held_render_names_the_lines(studio, settings, monkeypatch):
    """Two renders at most; then the owner reads which words to change."""
    from app import worker

    real = worker.handle

    def held(ctx):
        out, result = real(ctx)
        if ctx.job["kind"] == "anime_dub":
            result |= {"rendered": False, "quality": {"lines": [{"number": 2, "text": "មកជាមួយខ្ញុំ។", "class": "failed", "flags": ["long"]}]}}
        return out, result

    monkeypatch.setattr(worker, "handle", held)
    studio.setup(per_day=1, auto_next=False)
    studio.act("start")
    now = time.time()
    production.tick(settings, now)
    assert not studio.count()  # without automatic episodes nothing begins until it is asked for
    studio.act("next")
    studio.work(now)
    view = studio.work(now + 400)
    assert view["failed"] == [1] and "2 មកជាមួយខ្ញុំ។ (long)" in view["episodes"][0]["error"] and len(studio.renders()) == 2


def test_a_new_character_gets_a_designed_voice_once(studio, settings, monkeypatch, client):
    """Production casts a character without a voice by itself and never falls back to a stock voice."""
    from app.assistant import voice_cast

    calls = []

    def cast(ctx):
        calls.append(ctx.params["characters"])
        return [], {"characters": {}}  # nothing usable was found

    monkeypatch.setattr(voice_cast, "run_cast", cast)
    monkeypatch.setattr(production.voxcpm, "status", lambda s, **k: {"model_present": True})
    doc = client.get(studio.project).json()["movie"]
    doc["characters"][1]["voice"] = ""
    assert client.put(studio.project, json=doc).status_code == 200
    studio.setup(per_day=1)
    studio.act("start")
    view = studio.work(time.time())
    assert calls == [[doc["characters"][1]["id"]]] and view["failed"] == [1] and "Sokha" in view["episodes"][0]["error"]
    assert client.get(studio.project).json()["movie"]["characters"][1]["voice"] == "" and not studio.renders()


def test_finished_episodes_are_spoken_again_with_a_new_voice(studio, cloud, settings, client, monkeypatch):
    studio.setup(per_day=1)
    studio.act("start")
    now = time.time()
    first = studio.work(now)
    assert first["completed"] == 1 and not first["episodes"][0]["voices_changed"]
    studio.act("revoice", 409)
    asked, old = len(cloud.asked), client.get(f"{URL}/{studio.eid}").json()["parts"][0]
    doc = client.get(studio.project).json()["movie"]
    texts = [x["text"] for x in doc["lines"]]
    doc["characters"][0]["voice"] = "Sreymom"  # Edge stands in for a new designed voice
    assert client.put(studio.project, json=doc).status_code == 200
    assert studio.view(now)["episodes"][0]["voices_changed"]
    view = studio.act("revoice")
    assert view["episodes"][0]["redo"] and view["completed"] == 1 and view["completed_today"] == 1
    done = studio.work(now)
    part = client.get(f"{URL}/{studio.eid}").json()["parts"][0]
    assert part["state"] == "done" and part["job"] != old["job"] and not done["episodes"][0]["voices_changed"] and not done["episodes"][0]["redo"]
    assert len(cloud.asked) == asked and texts == [x["text"] for x in studio.lines()] and done["completed_today"] == 1
    assert client.get("/api/jobs/" + old["job"]).json()["status"] == "done"  # the earlier file is still there

    # A remake that cannot be finished gives the finished episode back.
    doc = client.get(studio.project).json()["movie"]
    doc["characters"][0]["voice"] = "Piseth"
    assert client.put(studio.project, json=doc).status_code == 200
    from app import worker

    real = worker.handle

    def held(ctx):
        out, result = real(ctx)
        return out, result | ({"rendered": False, "quality": {"lines": []}} if ctx.job["kind"] == "anime_dub" else {})

    monkeypatch.setattr(worker, "handle", held)
    studio.act("revoice")
    studio.work(now)
    studio.work(now + 400)
    back = client.get(f"{URL}/{studio.eid}").json()["parts"][0]
    assert back["job"] == part["job"] and studio.view(now)["episodes"][0]["stage"] == "done"
