"""Capacity learned from finished work, production modes and channel profiles."""

from __future__ import annotations

import json
import time


def _done(settings, kind: str, minutes: float, n: int = 3) -> None:
    from app.db import session
    from app.repository import JobRepo

    for _ in range(n):
        j = JobRepo(settings).create(kind, {}, title="x")
        now = time.time()
        with session(settings) as c:
            c.execute("UPDATE jobs SET status='done', started_at=?, finished_at=? WHERE id=?", (now - minutes * 60, now, j["id"]))


def _production(settings, seconds: float, minutes: list[float]) -> None:
    from app.db import session

    shots = [{"accepted": {"n": 1}, "attempts": [{"provider": "comfyui", "duration": seconds, "took_s": m * 60}]} for m in minutes]
    with session(settings) as c:
        c.execute("INSERT INTO real_productions (id, title, source, project_id, storyboard_version, mode, status, settings, shots, notes, created_at, updated_at) "
                  "VALUES (?, '', 'prompt', '', 0, 'REALISTIC_VIDEO', 'cut_ready', '{}', ?, '[]', 1, 1)", (f"p{seconds}", json.dumps(shots)))


def test_estimates_come_from_finished_work(client, settings):
    from app import capacity

    assert capacity.reel(settings) | {"review_minutes": 0} == {"kind": "reel", "pc_minutes": 3.0, "basis": "starting value", "samples": 0,
                                                               "review_minutes": 0, "disk_gb": 0.05}
    _done(settings, "auto", 6)
    assert capacity.reel(settings)["pc_minutes"] == 6 and capacity.reel(settings)["basis"] == "measured"
    _production(settings, 5.0, [20, 22, 24])
    long, short = capacity.shot_minutes(settings, 5), capacity.shot_minutes(settings, 2)
    assert long == {"minutes": 22, "basis": "measured", "samples": 3}
    assert short == {"minutes": 8.0, "basis": "starting value", "samples": 0}  # a 5-second shot says nothing about a 2-second one
    assert capacity.film(settings, 15)["tries_per_shot"] == 1.0 and capacity.film(settings, 15)["video_minutes"] == 66


def test_a_day_that_does_not_fit_says_why(client):
    r = client.get("/api/capacity", params={"reels": 1, "films": 0}).json()
    assert r["film"]["shots"] == 3 and not any("PC needs" in p for p in r["problems"])
    r = client.get("/api/capacity", params={"reels": 6, "films": 4, "film_seconds": 60, "hours": 4, "review_minutes": 10}).json()
    assert not r["fits"] and len(r["problems"]) >= 4 and r["films_possible"] == 0


def test_modes_name_the_real_method(client):
    m = {x["id"]: x for x in client.get("/api/production-modes").json()}
    assert list(m) == ["daily_reels", "cinematic_reels", "short_film", "series", "manual"]
    assert m["daily_reels"]["method"] == "stock_and_stills" and not m["daily_reels"]["generated_video"]
    assert not m["cinematic_reels"]["ready"] and m["cinematic_reels"]["method"] == "none"  # no video model in the tests: not claimed
    assert m["short_film"]["method"] == "moving_stills"


def test_channel_profiles_are_data_and_reach_the_prompts(client, settings):
    from app import channels

    d = client.get("/api/channels").json()
    assert d["profiles"] == [] and d["active"] == "" and "InfinitePlay" in [p["name"] for p in d["presets"]]
    assert channels.prompt(settings) == ""
    body = d["presets"][0] | {"name": "My channel", "posts": {"youtube": {"hashtags": "#Mine Film", "closing": "Subscribe."}, "vk": {}}}
    p = client.post("/api/channels", json=body).json()
    assert p["id"] and list(p["posts"]) == ["youtube"]
    assert client.put("/api/channels/active", json={"id": p["id"]}).json()["active"] == p["id"]
    assert "My channel" in channels.prompt(settings) and "InfinitePlay" not in channels.prompt(settings)
    assert channels.post_text(settings, "youtube", "Text", "#Film #a") == ("Text\n\nSubscribe.", "#Film #a #Mine")
    assert channels.post_text(settings, "tiktok", "Text", "#a") == ("Text", "#a")
    assert client.post("/api/channels", json=body | {"langs": ["th"]}).status_code == 422
    assert client.post("/api/channels", json=p | {"id": "nope"}).status_code == 404
    assert client.delete(f"/api/channels/{p['id']}").status_code == 200 and client.get("/api/channels").json()["active"] == ""


def test_one_plan_does_not_use_the_same_subject_twice(settings, monkeypatch):
    from app import topics
    from app.assistant import planner, research

    asked = []
    lists = {"km": ["អង្គរវត្ត"], "en": ["Angkor Wat again", "Tonle Sap lake"]}

    def suggest(s, cat, lang, **k):
        asked.append(k["planned"])
        return {"topics": list(lists[lang]), "source": "t"}

    monkeypatch.setattr(topics, "suggest", suggest)
    monkeypatch.setattr(research, "search", lambda s, q, lang, n=1: [{"title": "Tonle Sap" if "Tonle" in q else "Angkor Wat", "url": "https://en.wikipedia.org/"}])
    monkeypatch.setattr(research, "summary", lambda s, title, lang: {"title": title, "url": f"https://en.wikipedia.org/wiki/{title}", "extract": "x"})
    items = planner.create(settings, planner.PlanIn(per_day=2, days=1, categories=["cambodian_history"], langs=["km", "en"]))["items"]
    assert {i["topic"] for i in items} == {"អង្គរវត្ត", "Tonle Sap lake"} and asked == [[], ["អង្គរវត្ត"]]
