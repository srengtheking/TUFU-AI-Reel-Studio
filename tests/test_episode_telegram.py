# ruff: noqa: F811 - fixtures from other test files
"""An episode can be decided on Telegram: words only, for the version that was asked about, and never published by it."""
from test_episodes import URL, film, plan  # noqa: F401

from app.db import session
from tests.test_telegram import STRANGER, _deliver, _handle, bot, press  # noqa: F401


def test_episode_is_asked_and_decided_on_telegram(client, run_jobs, film, settings, bot):
    out = plan(client, run_jobs, title="My film", asset_id=film, mode="fixed", minutes=1)
    eid, (one, two) = out["id"], [x["id"] for x in out["parts"]][:2]
    ask = f"{URL}/{eid}/parts/{one}/telegram"
    assert client.post(ask).status_code == 409  # not made yet
    client.post(f"{URL}/{eid}/make", json={"source": "original", "authorized": True})
    run_jobs()
    assert client.post(ask).status_code == 202 and _deliver(settings, bot) == 1
    assert [k for k, _ in bot.sent] == ["message"]  # no video, no picture
    assert "EP01" in bot.texts()[0] and "does not publish" in bot.texts()[0]
    yes, no = bot.button("Approve"), bot.button("Reject")
    assert _handle(settings, bot, press(yes, user=STRANGER, chat=STRANGER)) == "unauthorized"
    assert _handle(settings, bot, press(yes)) == "action:episode_approve"
    assert client.get(f"{URL}/{eid}").json()["parts"][0]["review"] == "approved"
    _handle(settings, bot, press(no))  # the other button of a decided card changes nothing
    assert client.get(f"{URL}/{eid}").json()["parts"][0]["review"] == "approved"
    # A card about an earlier version decides nothing about the new one.
    client.post(f"{URL}/{eid}/parts/{two}/telegram")
    _deliver(settings, bot)
    old = bot.button("Approve")
    client.post(f"{URL}/{eid}/make", json={"source": "original", "authorized": True, "parts": [two]})
    run_jobs()
    _handle(settings, bot, press(old))
    assert client.get(f"{URL}/{eid}").json()["parts"][1]["review"] == ""
    with session(settings) as db:
        assert db.execute("SELECT COUNT(*) FROM publish_jobs").fetchone()[0] == 0


def test_without_a_paired_telegram_nothing_is_queued(client, run_jobs, film, settings):
    out = plan(client, run_jobs, title="My film", asset_id=film, mode="full")
    client.post(f"{URL}/{out['id']}/make", json={"source": "original", "authorized": True})
    run_jobs()
    r = client.post(f"{URL}/{out['id']}/parts/{out['parts'][0]['id']}/telegram")
    assert r.status_code == 409 and "Settings" in r.json()["detail"]
