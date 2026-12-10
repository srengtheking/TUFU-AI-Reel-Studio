"""Movie Studio A14: trailer, posters and reels cut from a finished, quality-checked movie (real FFmpeg, fake text AI /
TTS / image service)."""

import json
import subprocess

import pytest

from app.moviestudio import promo
from tests.test_movieqc import _movie, _qc
from tests.test_storyboard import fakes, writer  # noqa: F401 - pytest fixtures


def _probe(path) -> dict:  # noqa: ANN001
    out = subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
                         capture_output=True, text=True, check=True).stdout
    return json.loads(out)


def test_scoring_prefers_conflict_and_dialogue_and_keeps_the_ending_out():
    scenes = {1: {"seq": 1, "visual": "A quiet village at dawn"},
              2: {"seq": 2, "visual": "The monster attacks the bridge", "dialogue": [{"character": "Dara", "line": "Run!"}]},
              3: {"seq": 3, "visual": "A storm and a fight on the roof"},
              4: {"seq": 4, "visual": "The final battle, fire everywhere"}}
    spans = [{"seq": q, "start": q * 10.0, "end": q * 10.0 + 9} for q in scenes]
    order = promo.ranked(scenes, spans, {2: [{}]})
    assert order[0] == 2 and 4 not in order and order[-1] == 1
    assert promo._has("a runaway cart", "run") and promo.score({"visual": "a runaway cart"}, 0) == 2  # word starts count
    assert not promo._has("the truncated plan", "run")  # but not words inside other words


def test_moments_use_whole_lines_and_prefer_dialogue():
    wins = [(0.4, 3.0, "Narrator"), (3.35, 5.0, "Dara"), (5.35, 15.0, "Sok")]
    a, b, whole = promo.pick_moment(wins, 16.0)
    assert whole and (a, b) == pytest.approx((3.05, 5.45))  # Dara's line, with a little air either side
    a, b, whole = promo.pick_moment([(0.4, 14.0, "Narrator")], 15.0)
    assert not whole and b - a <= promo.MOMENT_MAX  # nothing fits: cut by time, reported by the job
    a, b, whole = promo.reel_span(wins, 16.0)
    assert whole and a == 0 and b == pytest.approx(15.45)  # ends after the last line that fits in 30 s
    a, b, whole = promo.reel_span([(0.4, 40.0, "Narrator")], 45.0)
    assert not whole and b == promo.REEL_MAX


def test_promo_needs_a_checked_movie_then_cuts_trailer_posters_and_reels(client, run_jobs, writer, monkeypatch, fakes, settings):  # noqa: F811
    pid, movie = _movie(client, run_jobs, monkeypatch, settings)
    url = f"/api/movie-projects/{pid}/storyboards/1/promo"
    r = client.post(url, json={})
    assert r.status_code == 409 and "quality" in r.json()["detail"]
    assert client.post(url, json={"trailer_seconds": 10}).status_code == 422
    assert client.post(url, json={"trailer_seconds": 0, "reels": 0, "posters": False}).status_code == 422
    _qc(client, run_jobs, pid, repair=False)
    r = client.post(url, json={"trailer_seconds": 20, "reels": 3})
    assert r.status_code == 202, r.text
    run_jobs()
    sb = client.get(f"/api/movie-projects/{pid}/storyboards/1").json()
    job = client.get(f"/api/jobs/{sb['job_id']}").json()
    assert job["status"] == "done", job["error"]
    pr = sb["movie"]["preview"]["promo"]
    mdir = settings.data_dir / "movies" / pid
    w, h = movie["size"]

    t = pr["trailer"]
    info = _probe(mdir / t["file"])
    kinds = {s["codec_type"]: s for s in info["streams"]}
    assert kinds["video"]["codec_name"] == "h264" and kinds["video"]["pix_fmt"] == "yuv420p"
    assert (kinds["video"]["width"], kinds["video"]["height"]) == (w, h) and kinds["audio"]["codec_name"] == "aac"
    assert 4 < float(info["format"]["duration"]) <= 21 and t["moments"] and [m["seq"] for m in t["moments"]] == sorted(
        m["seq"] for m in t["moments"])
    assert t["lufs"] is not None and abs(t["lufs"] + 16) <= 2.5, t["lufs"]
    if t["subtitles"]:
        assert kinds["subtitle"]["codec_name"] == "mov_text" and (mdir / t["subtitles"]["en"]).is_file()

    assert [p["size"] for p in pr["posters"]] == [[1080, 1920], [1080, 1080]]
    for p in pr["posters"]:
        v = _probe(mdir / p["file"])["streams"][0]
        assert (v["width"], v["height"]) == tuple(p["size"]) and v["codec_name"] == "png"

    assert len(pr["reels"]) == 2  # two scenes: one reel each
    for reel in pr["reels"]:
        d = float(_probe(mdir / reel["file"])["format"]["duration"])
        assert promo.END_CARD_S < d <= promo.REEL_MAX + promo.END_CARD_S + 1
    assert pr["movie_at"] == movie["at"] and "cut from the movie" in pr["label"]
    assert set(job["result"]["files"]) == {t["file"], *(p["file"] for p in pr["posters"]), *(x["file"] for x in pr["reels"])}
    assert client.get(f"/api/movie-projects/{pid}/movie-files/{t['file']}").status_code == 200

    # a new cut of the movie drops the promotion record and files (they would no longer match)
    assert client.post(f"/api/movie-projects/{pid}/storyboards/1/assemble", json={"music": "none"}).status_code == 202
    run_jobs()
    sb = client.get(f"/api/movie-projects/{pid}/storyboards/1").json()
    assert "promo" not in sb["movie"]["preview"] and not (mdir / t["file"]).exists()
    assert not list(mdir.glob("*-reel*.mp4"))
