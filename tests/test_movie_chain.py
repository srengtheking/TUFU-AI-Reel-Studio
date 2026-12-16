"""The movie workflow chain (Master Agent → Director → video → finished movie → QC → trailer/posters/reels → owner review
→ publishing request). Real database, FFmpeg, QC and promo jobs; video is the fake provider from test_realvideo. Nothing
is sent to a platform: publishing stops at the separate publishing approval."""

from tests.test_moviedirector import _direct, _setup
from tests.test_realvideo import fake_video  # noqa: F401 - fixture
from tests.test_storyboard import fakes, writer  # noqa: F401 - fixtures
from tests.test_telegram import _set_channel, bot  # noqa: F401 - bot is a fixture


def _drive(settings, run_jobs, prod_id: str, rounds: int = 12) -> list[str]:  # noqa: ANN001
    from app.realvideo import chain

    steps = []
    for _ in range(rounds):
        steps.append(chain.advance(settings, prod_id))
        run_jobs()
        if steps[-1] in ("approved", "stopped") or (steps[-1] == "wait" and steps[-2:-1] == ["review"]):
            break
    return steps


def test_workflow_runs_every_step_to_review_and_publishing_waits_for_its_own_approval(client, run_jobs, writer, fakes, monkeypatch,  # noqa: F811
                                                                                     settings, fake_video, bot):  # noqa: F811
    from app import master
    from app.realvideo import chain, production

    p = _setup(client, run_jobs, monkeypatch, settings)
    out = _direct(client, p)  # assisted: the workflow stays off until the owner switches it on
    pid = out["id"]
    assert out["workflow"]["on"] is False and chain.advance(settings, pid) == "off"
    fake_video["script"]["sequence"] = ["generative"]
    r = client.post(f"/api/director/productions/{pid}/workflow", json={"on": True})
    assert r.status_code == 200 and r.json()["workflow"]["on"], r.text
    steps = _drive(settings, run_jobs, pid)
    assert steps[:5] == ["wait", "movie", "qc", "promo", "review"], steps  # generation was started by the switch itself
    pr = production.get(settings, pid)
    assert pr["status"] == "cut_ready" and set(pr["settings"]["chain"]["jobs"]) == {"generate", "movie", "qc", "promo"}
    view = client.get(f"/api/director/productions/{pid}").json()
    assert view["workflow"]["next"] == "wait" and "Telegram" in view["workflow"]["why"]
    steps_by = {x["step"]: x["status"] for x in view["pipeline"]}
    assert steps_by["edit"] == "done" and steps_by["trailer"] == "done" and steps_by["approval"] == "waiting"
    assert steps_by["publish"] == "todo" and steps_by["master_agent"] == "on"
    logged = {d["action"] for d in master.decisions(settings) if d["agent"] == "movie_director"}
    assert {"chain_on", "movie", "qc", "promo", "review"} <= logged

    # the owner approves the movie and the trailer on the web channel; nothing is published by that
    _set_channel(settings, "TELEGRAM_OR_WEB")
    revs = {x["piece"]: x["review"] for x in client.get(f"/api/movie-projects/{p['id']}/storyboards/1/reviews",
                                                        params={"source": "real"}).json()["pieces"]}
    assert {"movie", "trailer"} <= set(revs)
    for piece in revs:
        assert client.post(f"/api/movie-reviews/{revs[piece]['id']}/decision", json={"approve": True}).status_code == 200
    assert chain.advance(settings, pid) == "approved"

    # publishing a piece: only after approval, and the post waits for the publishing approval
    from tests.test_comments import _account

    acc = _account(settings)
    r = client.post(f"/api/movie-reviews/{revs['poster-9x16']['id']}/publish", json={"account_ids": [acc], "title": "x"})
    assert r.status_code == 409 and "poster" in r.json()["detail"].lower()
    r = client.post(f"/api/movie-reviews/{revs['trailer']['id']}/publish", json={"account_ids": [acc], "title": "Trailer"})
    assert r.status_code == 201, r.text
    res = r.json()["results"][0]
    assert res["ok"], res
    assert res["job"]["status"] not in ("published", "uploading", "approved"), res["job"]["status"]
    from app.approvals import content_hash
    from app.moviestudio import review

    exp = settings.jobs_dir / r.json()["video_job_id"] / "out" / "trailer.mp4"
    assert content_hash(exp) == review.get(settings, revs["trailer"]["id"])["content_hash"]
    again = client.post(f"/api/movie-reviews/{revs['trailer']['id']}/publish", json={"account_ids": [acc], "title": "Trailer"}).json()
    assert again["reused"] and again["results"][0]["duplicate"]  # never queued twice
    pipe = {x["step"]: x for x in client.get(f"/api/director/productions/{pid}").json()["pipeline"]}
    assert pipe["publish"]["status"] == "waiting"


def test_a_failed_step_stops_the_workflow_with_the_reason(client, run_jobs, writer, fakes, monkeypatch, settings, fake_video):  # noqa: F811
    from app.moviestudio import assembly
    from app.realvideo import chain

    p = _setup(client, run_jobs, monkeypatch, settings)
    pid = _direct(client, p)["id"]
    fake_video["script"]["sequence"] = ["generative"]

    def broken(ctx):  # noqa: ANN001, ANN202
        raise RuntimeError("disk full")

    monkeypatch.setattr(assembly, "run", broken)
    chain.configure(settings, pid, on=True)
    steps = _drive(settings, run_jobs, pid)
    assert steps[-1] == "stopped" and "movie" in steps, steps
    st = client.get(f"/api/director/productions/{pid}").json()["workflow"]
    assert st["stopped"] and "movie" in st["stopped_step"] and chain.advance(settings, pid) == "off"
    # switching it on again clears the stop (the owner has seen the reason) and continues
    monkeypatch.undo()
    assert client.post(f"/api/director/productions/{pid}/workflow", json={"on": True}).json()["workflow"]["stopped"] == ""


def test_resuming_a_paused_workflow_is_not_stopped_by_the_pause_itself(client, run_jobs, writer, fakes, monkeypatch, settings,  # noqa: F811
                                                                       fake_video):  # noqa: F811
    from app.realvideo import chain
    from app.repository import JobRepo

    p = _setup(client, run_jobs, monkeypatch, settings)
    pid = _direct(client, p)["id"]
    fake_video["script"]["sequence"] = ["generative"]
    chain.configure(settings, pid, on=True)
    assert chain.advance(settings, pid) == "generate"
    jid = client.get(f"/api/director/productions/{pid}").json()["workflow"]["jobs"]["generate"]
    chain.configure(settings, pid, on=False)
    assert JobRepo(settings).request_cancel(jid)["status"] == "cancelled"
    chain.configure(settings, pid, on=True)  # the owner paused it, so the cancelled job is no news
    steps = _drive(settings, run_jobs, pid)
    assert steps[0] == "generate" and "stopped" not in steps and "review" in steps, steps


def test_a_project_without_storyboard_is_prepared_then_directed(client, run_jobs, writer, fakes, monkeypatch, settings):  # noqa: F811
    """Director on a bare project idea: screenplay → character sheets → storyboard → directed shot plan; assisted mode
    stops there for the owner's review (nothing generated)."""
    from app.providers import script
    from app.realvideo import chain, production
    from tests.test_characters import KM, _project

    monkeypatch.setattr(script, "translate_lines", lambda s, lines, t: [f"{KM} {i}។" for i, _ in enumerate(lines)])
    p = _project(client, lang="km")
    r = client.post("/api/director/productions", json={"project_id": p["id"], "mode": "assisted", "genre": "drama", "gen_quality": "balanced"})
    assert r.status_code == 201, r.text
    out = r.json()
    pid = out["id"]
    assert out["status"] == "preparing" and out["settings"]["director"]["pending"] and out["workflow"]["on"]
    assert out["review"] is None and {x["step"]: x["status"] for x in out["pipeline"]}["screenplay"] in ("todo", "in progress")
    steps = []
    for _ in range(8):
        run_jobs()
        steps.append(chain.advance(settings, pid))
        if steps[-1] in ("plan", "stopped", "off"):
            break
    assert steps[-1] == "plan" and "refs" in steps and "storyboard" in steps, steps
    pr = production.get(settings, pid)
    assert pr["status"] == "planned" and pr["storyboard_version"] == 1 and pr["shots"]
    vis = pr["settings"]["director"]
    assert not vis.get("pending") and vis["genre"] == "drama" and pr["shots"][0]["direction"]["camera"]["control"] == "prompt only"
    assert pr["settings"]["chain"]["on"] is False  # assisted: the plan waits for the owner
    assert chain.advance(settings, pid) == "off"
    view = client.get(f"/api/director/productions/{pid}").json()
    assert view["review"] is not None and view["workflow"]["next"] == "generate"
    from app import master

    assert any(n["title"].endswith("the directed plan is ready") for n in master.notifications(settings))
