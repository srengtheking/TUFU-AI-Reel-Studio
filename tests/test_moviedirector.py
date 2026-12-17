"""AI Movie Director: vision, shot direction, edits/improvements with revision history, single-shot regeneration,
pause/hold behaviour and the dashboard data. Video generation is the fake provider from test_realvideo (real FFmpeg
clips, real motion check); nothing is downloaded or published."""

from tests.test_realvideo import fake_video  # noqa: F401 - fixture
from tests.test_telegram import bot  # noqa: F401 - fixture
from tests.test_storyboard import fakes, writer  # noqa: F401 - fixtures


def _setup(client, run_jobs, monkeypatch, settings) -> dict:  # noqa: ANN001
    from app.moviestudio import storyboard
    from tests.test_storyboard import _storyboard

    p, sb = _storyboard(client, run_jobs, monkeypatch)
    storyboard.save(settings, p["id"], 1, frames=sb["frames"][:2])
    return p


def _direct(client, p, **kw) -> dict:  # noqa: ANN001
    r = client.post("/api/director/productions", json={"project_id": p["id"], "version": 1, "mode": "assisted"} | kw)
    assert r.status_code == 201, r.text
    return r.json()


def test_genre_detection_delivery_and_angles():
    from app.realvideo import moviedirector as md

    assert md.detect_genre({"genre": "fantasy", "idea": "a Khmer legend of a temple guardian"}, {}) == "khmer_folklore"
    assert md.detect_genre({"genre": "", "idea": "a haunted house"}, {}) == "horror"
    assert md.detect_genre({"genre": "", "idea": "two friends"}, {}) == "realistic"
    assert md.detect_genre({"genre": "fantasy", "idea": "an original story, not historical"}, {}) == "fantasy"  # negation and own genre
    assert md.emotion_of("She trembles in fear") == "fear" and md.DELIVERY["sadness"]["rate"] < 0
    shot = {"type": "medium", "index": 1, "subjects": [{"character": "A", "position": "center", "action": "running", "motion": "runs"}]}
    assert md._angle(shot, "neutral", md.GENRES["drama"]) == "low angle"
    assert md._angle(shot | {"subjects": []}, "fear", md.GENRES["drama"]) == "high angle"
    assert len(md.GENRES) == 15 and set(md.MODES) == {"auto", "assisted", "manual"}


def test_director_writes_vision_and_full_direction_into_every_shot(client, run_jobs, writer, fakes, monkeypatch, settings):  # noqa: F811
    p = _setup(client, run_jobs, monkeypatch, settings)
    out = _direct(client, p, genre="adventure")
    assert "job" not in out  # assisted: waits for the owner
    vis = out["settings"]["director"]
    assert vis["genre"] == "adventure" and vis["emotional_arc"] and "prompt" in vis["camera_control"]
    sh = out["shots"][0]
    d = sh["direction"]
    for k in ("distance", "angle", "movement", "lens", "depth_of_field", "focus", "composition"):
        assert d["camera"][k], k
    assert d["camera"]["control"] == "prompt only"
    assert d["lighting"]["key"] and d["sound"]["music"] and "AI Sound Director" in d["sound"]["status"]
    perf_shots = [s for s in out["shots"] if s["direction"]["performances"]]
    assert perf_shots, "characters get performances"
    pf = perf_shots[0]["direction"]["performances"][0]
    assert all(pf[k] for k in ("start_position", "end_position", "body_movement", "facial_expression", "emotional_state"))
    talk = [s for s in out["shots"] if s["direction"]["dialogue_direction"]]
    if talk:
        x = talk[0]["direction"]["dialogue_direction"][0]
        assert {"delivery", "rate", "pitch", "pause_s"} <= set(x) and talk[0]["direction"]["lip_sync"] == "not available"
    assert sh["negative"] and "slideshow" in sh["negative"] and "lens" in sh["prompt"]
    assert sh["revisions"][0]["change"] == "directed"
    assert [x["step"] for x in out["pipeline"]][:4] == ["master_agent", "story", "screenplay", "vision"]
    assert out["progress"]["eta_basis"].startswith("unknown") and out["review"]["not_assessed"]
    assert client.get("/api/director/productions").json()[0]["id"] == out["id"]
    assert out["settings"]["gen_quality"] == ""  # no profile chosen: the model's official settings


def test_edit_improve_and_regenerate_only_the_chosen_shot(client, run_jobs, writer, fakes, monkeypatch, settings, fake_video):  # noqa: F811
    p = _setup(client, run_jobs, monkeypatch, settings)
    out = _direct(client, p)
    pid = out["id"]
    fake_video["script"]["sequence"] = ["generative"]
    assert client.post(f"/api/director/productions/{pid}/start", json={}).status_code == 202
    run_jobs()
    pr = client.get(f"/api/director/productions/{pid}").json()
    assert all(s["status"] == "accepted" for s in pr["shots"]), [s["status"] for s in pr["shots"]]
    assert pr["progress"]["eta_basis"].startswith("measured") and pr["progress"]["done"] == len(pr["shots"])
    first, second = pr["shots"][0], pr["shots"][1]
    calls = len(fake_video["calls"])

    r = client.put(f"/api/director/productions/{pid}/shots/{first['id']}", json={"changes": {"camera.angle": "low angle", "emotion": "joy"}})
    assert r.status_code == 200, r.text
    s0 = r.json()["shots"][0]
    assert s0["status"] == "planned" and s0["direction"]["camera"]["angle"] == "low angle" and "low angle" in s0["prompt"]
    assert s0["revisions"][-1]["fields"] == ["camera.angle", "emotion"] and s0["attempts"]  # old attempts kept
    assert r.json()["shots"][1]["status"] == "accepted"  # nothing else is touched
    assert client.put(f"/api/director/productions/{pid}/shots/{first['id']}", json={"changes": {"prompt": "x"}}).status_code == 422

    r = client.post(f"/api/director/productions/{pid}/improve", json={"aspect": "acting", "shot": second["id"]})
    assert r.status_code == 200 and r.json()["changed"] == 1
    assert "expressive body language" in "".join(p["body_movement"] for p in r.json()["shots"][1]["direction"]["performances"]) or \
        not r.json()["shots"][1]["direction"]["performances"]
    assert client.post(f"/api/director/productions/{pid}/improve", json={"aspect": "magic"}).status_code == 422

    client.post(f"/api/director/productions/{pid}/start", json={})
    run_jobs()
    pr = client.get(f"/api/director/productions/{pid}").json()
    assert len(fake_video["calls"]) == calls + 2  # only the two changed shots were generated again
    assert all(s["status"] == "accepted" for s in pr["shots"])

    r = client.post(f"/api/director/productions/{pid}/regenerate", json={"scene": 1})
    assert r.status_code == 200 and r.json()["changed"] == sum(s["scene"] == 1 for s in pr["shots"])
    assert client.post(f"/api/director/productions/{pid}/regenerate", json={}).status_code == 422
    r = client.post(f"/api/director/productions/{pid}/style", json={"genre": "horror"})
    assert r.status_code == 200 and r.json()["settings"]["director"]["genre"] == "horror"
    assert client.post(f"/api/director/productions/{pid}/review").json()["objective"]["continuity_plan"] is not None


def test_no_provider_pauses_with_the_blocker_and_no_slideshow(client, run_jobs, writer, fakes, monkeypatch, settings):  # noqa: F811
    p = _setup(client, run_jobs, monkeypatch, settings)
    out = _direct(client, p, mode="auto")
    assert out["job"]["status"] == "queued"
    run_jobs()
    pr = client.get(f"/api/director/productions/{out['id']}").json()
    assert pr["status"] == "held" and "slideshow" in pr["result"]["hold"]["reason"]
    assert not any(s["attempts"] for s in pr["shots"])


def test_telegram_director_commands_confirm_before_changing(client, run_jobs, writer, fakes, monkeypatch, settings, bot):  # noqa: F811
    from tests.test_telegram import _handle, msg, press

    p = _setup(client, run_jobs, monkeypatch, settings)
    assert _handle(settings, bot, msg("/director")) == "command:director" and "No directed movie" in bot.texts()[-1]
    _handle(settings, bot, msg("/directmovie"))
    assert "Plan only" in str(bot.sent[-1][1]["keyboard"])
    assert _handle(settings, bot, press(bot.button("Plan only"))) == "action:dir_new"
    from app.realvideo import production

    pr = production.list_all(settings)[0]
    assert pr["project_id"] == p["id"] and pr["settings"]["director"]["mode"] == "assisted" and not pr["job_id"]
    _handle(settings, bot, msg("/director order a pizza"))
    assert "Not a director action" in bot.texts()[-1]
    _handle(settings, bot, msg("/director improve the lighting of scene 1"))
    assert "improve the lighting of scene 1" in bot.texts()[-1] and "never approve publishing" in bot.texts()[-1]
    before = production.get(settings, pr["id"])["shots"][0]["direction"]["lighting"]["description"]
    assert _handle(settings, bot, press(bot.button("Yes"))) == "action:dir_do"
    after = production.get(settings, pr["id"])["shots"][0]
    assert after["direction"]["lighting"]["description"] != before and after["revisions"][-1]["by"].startswith("telegram:")
    for cmd in ("/scenes", "/shots 1", "/reviewscene 1", "/movieprogress"):
        assert _handle(settings, bot, msg(cmd)) == "command:" + cmd[1:].split()[0]
    assert "Scene 1" in "\n".join(bot.texts()[-4:]) and "AI Movie Director" in bot.texts()[-1]


def test_keep_look_choice_reaches_the_production(client, run_jobs, writer, fakes, monkeypatch, settings):  # noqa: F811
    p = _setup(client, run_jobs, monkeypatch, settings)
    assert _direct(client, p, genre="adventure")["settings"]["keep_look"] is False
    assert _direct(client, p, genre="adventure", keep_look=True)["settings"]["keep_look"] is True
