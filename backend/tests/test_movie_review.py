"""Movie Studio A14 part 2: the owner's review of each finished piece, on the web and on Telegram (fake Telegram client;
real database, FFmpeg movie, QC and promo jobs). Nothing is sent to Telegram or published."""

from tests.test_movieqc import _movie, _qc
from tests.test_storyboard import fakes, writer  # noqa: F401 - pytest fixtures
from tests.test_telegram import ADMIN, _deliver, _handle, _set_channel, bot, press  # noqa: F401 - bot is a fixture

BASE = "/api/movie-projects/{pid}/storyboards/1/reviews"


def _state(client, pid) -> dict:  # noqa: ANN001
    r = client.get(BASE.format(pid=pid))
    assert r.status_code == 200, r.text
    return {x["piece"]: (x["review"] or {}) for x in r.json()["pieces"]}


def test_review_on_telegram_is_bound_to_the_file_and_withdrawn_by_a_new_cut(client, run_jobs, writer, monkeypatch, fakes, settings,  # noqa: F811
                                                                            bot):  # noqa: F811
    pid, movie = _movie(client, run_jobs, monkeypatch, settings)
    url = BASE.format(pid=pid)
    r = client.post(url, json={})
    assert r.status_code == 409 and "quality" in r.json()["detail"]  # QC first
    _qc(client, run_jobs, pid, repair=False)
    r = client.post(url, json={})
    assert r.status_code == 200 and r.json()["sent"] == 1 and r.json()["telegram"], r.text
    assert _state(client, pid)["movie"]["status"] == "waiting"

    assert _deliver(settings, bot) == 1
    assert [k for k, _ in bot.sent] == ["video", "message"]
    card = bot.texts()[-1]
    assert "Movie" in card and "does not publish" in card and "quality check: warn" in card
    data = bot.button("Approve")
    assert _handle(settings, bot, press(data)) == "action:movie_approve"
    st = _state(client, pid)["movie"]
    assert st["status"] == "approved" and st["decided_by"] == f"telegram:{ADMIN}"
    assert _handle(settings, bot, press(data)) == "stale"  # a replayed button does nothing
    from app.moviestudio import review

    assert review.is_approved(settings, pid, 1, "preview", "movie")
    # nothing left to send: every piece approved
    assert client.post(url, json={}).status_code == 409

    # a new cut withdraws the approval and says so on Telegram
    assert client.post(f"/api/movie-projects/{pid}/storyboards/1/assemble", json={"music": "none"}).status_code == 202
    run_jobs()
    st = _state(client, pid)["movie"]
    assert st["status"] == "withdrawn" and "made again" in st["reason"]
    assert not review.is_approved(settings, pid, 1, "preview", "movie")
    _deliver(settings, bot)
    assert any("withdrawn" in t for t in bot.texts())
    assert client.post(f"/api/movie-reviews/{st['id']}/decision", json={"approve": True}).status_code == 409


def test_pieces_on_the_web_channel_rules_and_changed_files(client, run_jobs, writer, monkeypatch, fakes, settings, bot):  # noqa: F811
    pid, movie = _movie(client, run_jobs, monkeypatch, settings)
    _qc(client, run_jobs, pid, repair=False)
    assert client.post(f"/api/movie-projects/{pid}/storyboards/1/promo", json={"trailer_seconds": 15, "reels": 1}).status_code == 202
    run_jobs()
    r = client.post(BASE.format(pid=pid), json={})
    assert r.status_code == 200, r.text
    st = _state(client, pid)
    assert set(st) == {"movie", "trailer", "reel1", "poster-9x16", "poster-1x1"} and all(x["status"] == "waiting" for x in st.values())
    _deliver(settings, bot)
    assert [k for k, _ in bot.sent].count("photo") == 2  # posters go as pictures with their own buttons

    dec = "/api/movie-reviews/{}/decision"
    assert client.post(dec.format(st["reel1"]["id"]), json={"approve": False, "reason": "weak hook"}).json()["status"] == "rejected"
    _set_channel(settings, "TELEGRAM_ONLY")
    r = client.post(dec.format(st["trailer"]["id"]), json={"approve": True})
    assert r.status_code == 409 and "Telegram" in r.json()["detail"]
    _set_channel(settings, "TELEGRAM_OR_WEB")
    assert client.post(dec.format(st["trailer"]["id"]), json={"approve": True}).json()["status"] == "approved"

    # the poster file changes after it was sent: its review is withdrawn and cannot be approved
    poster = settings.data_dir / "movies" / pid / st["poster-1x1"]["file"]
    poster.write_bytes(poster.read_bytes() + b"\0")
    r = client.post(dec.format(st["poster-1x1"]["id"]), json={"approve": True})
    assert r.status_code == 409 and "changed" in r.json()["detail"]
    assert _state(client, pid)["poster-1x1"]["status"] == "withdrawn"

    # making the promo again withdraws the trailer approval but keeps the movie's review
    assert client.post(f"/api/movie-projects/{pid}/storyboards/1/promo", json={"trailer_seconds": 15, "reels": 0}).status_code == 202
    run_jobs()
    st = _state(client, pid)
    assert st["trailer"]["status"] == "withdrawn" and st["movie"]["status"] == "waiting" and "reel1" not in st
