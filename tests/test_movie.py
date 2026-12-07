"""Movie mode: script (offline + mocked AI), character consistency, AI clips with quota pause/fallback, real render."""
from __future__ import annotations

import json

import pytest

from tests.test_videogen import fakevid  # noqa: F401 - fixture reuse


def _movie(client, run_jobs, **extra):
    body = {"premise": "A fisherman's daughter on the Tonle Sap searches for a lost lantern", "seconds": 20, "scenes": 3,
            "visuals": {"source": "template"}, "music": "none", "ai_video": "off",
            # these tests cover stills and the labelled fallback: HYBRID_VIDEO (the strict default is tested in test_realvideo)
            "production_mode": "HYBRID_VIDEO",
            "options": {"quality": "preview", "voice": {"provider": "none"}}, **extra}
    r = client.post("/api/movies", json=body)
    assert r.status_code == 202, r.text
    run_jobs()
    return client.get(f"/api/jobs/{r.json()['id']}").json()


def test_scene_prompt_repeats_character_sheet_verbatim():
    from app.movie import scene_prompt
    from app.schemas import MovieCharacter

    cast = [MovieCharacter(name="Dara", look="girl of 12, short black hair, red krama scarf"),
            MovieCharacter(name="Grandpa", look="old man, white beard, blue shirt")]
    p1 = scene_prompt("Dara rows a boat at dawn", ["Dara"], cast, "cinematic film look", "slow dolly in")
    p2 = scene_prompt("Dara and Grandpa mend a net", ["dara", "Grandpa"], cast, "cinematic film look")
    look = "Dara: girl of 12, short black hair, red krama scarf"
    assert look in p1 and look in p2 and "Grandpa: old man" in p2 and "Grandpa" not in p1
    assert "slow dolly in" in p1


def test_offline_movie_renders_with_cinematic_stills(settings, client, run_jobs):
    j = _movie(client, run_jobs, characters=[{"name": "Srey", "look": "girl in a yellow dress"}])
    assert j["status"] == "done", j
    mv = j["result"]["movie"]
    assert mv["script_source"] == "template" and mv["characters"][0]["name"] == "Srey"
    sb = j["result"]["storyboard"]
    assert len(sb["scenes"]) == 3 and all("girl in a yellow dress" in s["visual_prompt"] for s in sb["scenes"][1:])
    assert [s["motion"] for s in sb["scenes"]] == ["dolly", "parallax", "ken_burns"]
    eff = j["result"]["options"]["effects"]
    assert eff["grade"] == "cinematic" and eff["letterbox"] and eff["flicker"]
    assert "movie-report.json" in j["files"] and j["outputs"][0].endswith(".mp4")
    v = j["result"]["verify"]
    assert v["width"] and v["vcodec"] == "h264"


def test_khmer_offline_movie_narration(settings, client, run_jobs):
    j = _movie(client, run_jobs, lang="km")
    assert j["status"] == "done", j
    assert all("ក" <= ch <= "៿" for ch in j["result"]["storyboard"]["scenes"][0]["narration"][:5])


def test_ai_script_merges_user_characters(settings, client, run_jobs, monkeypatch):
    from app.providers import llm

    monkeypatch.setattr(llm, "available", lambda s: True)
    monkeypatch.setattr(llm, "generate_json", lambda *a, **k: {
        "title": "The Lantern", "_llm": "gemini:test",
        "characters": [{"name": "Srey", "look": "AI look that must not replace the user's"}, {"name": "Uncle", "look": "tall man, green cap"}],
        "scenes": [{"narration": "Night falls on the lake.", "visual": "floating village at night", "characters": []},
                   {"narration": "Srey looks for the lantern.", "visual": "girl searching a boat", "characters": ["Srey"]},
                   {"narration": "Uncle helps her.", "visual": "man lifts a lantern", "characters": ["Uncle", "Srey"]}]})
    j = _movie(client, run_jobs, characters=[{"name": "Srey", "look": "girl in a yellow dress"}])
    assert j["status"] == "done", j
    sc = j["result"]["storyboard"]["scenes"]
    assert "girl in a yellow dress" in sc[1]["visual_prompt"] and "AI look" not in json.dumps(sc)
    assert "Uncle: tall man, green cap" in sc[2]["visual_prompt"]
    assert j["result"]["movie"]["script_source"] == "gemini:test"


def test_movie_ai_clips_use_one_seed(settings, client, run_jobs, fakevid):  # noqa: F811
    j = _movie(client, run_jobs, ai_video="prefer", ai_video_provider="fake", seed=1234)
    assert j["status"] == "done", j
    assert [s.seed for s in fakevid["submits"]] == [1234, 1234, 1234]
    assert all(r["ok"] for r in j["result"]["movie"]["ai_video"])
    assert all(s["visual_source"] == "aivideo:fake" for s in j["result"]["storyboard"]["scenes"])


@pytest.mark.parametrize("mode", ["pause", "fallback"])
def test_movie_quota_exhausted_pause_or_fallback(settings, client, run_jobs, fakevid, mode):  # noqa: F811
    import time

    from app.videogen import quota
    from app.videogen.base import QuotaSpec

    fakevid["quota"] = QuotaSpec("daily_rolling", 10, "Fake GPU")
    quota.mark_exhausted(settings, "fake", time.time() + 3600, "used up", fakevid["quota"])
    j = _movie(client, run_jobs, ai_video="prefer", ai_video_provider="fake", on_quota_exhausted=mode)
    if mode == "pause":
        assert j["status"] == "queued" and j["message"].startswith("Paused"), j
    else:
        assert j["status"] == "done", j
        assert any("AI video unavailable" in n for n in j["result"]["movie"]["notes"])
    assert fakevid["submits"] == []


def test_movie_rejects_non_image_reference(client):
    r = client.post("/api/movies", json={"premise": "abcdef", "characters": [{"name": "A", "ref_asset_id": "0" * 32}]})
    assert r.status_code in (400, 404)
