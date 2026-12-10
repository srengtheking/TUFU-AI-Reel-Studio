"""Automatic analytics refresh and weekly report (official metrics only, unknown is never zero)."""

from __future__ import annotations

import json
import time
import uuid
from datetime import date, datetime, timedelta

import pytest

from app.assistant import report
from app.db import session
from app.publish import PublishError

WEEK = date(2026, 11, 23)  # a Monday


def _ts(settings, d: date, hour: int = 12) -> float:  # noqa: ANN001
    return datetime(d.year, d.month, d.day, hour, tzinfo=report.tz(settings)).timestamp()


def _post(settings, posted: float, platform="youtube", title="post"):  # noqa: ANN001
    pid = uuid.uuid4().hex
    with session(settings) as c:
        c.execute("INSERT INTO publish_jobs (id, video_job_id, video_file, platform, account_id, status, title, idempotency_key, "
                  "remote_id, remote_url, created_at, updated_at, published_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  (pid, "nojob", "reel.mp4", platform, "acc", "published", title, pid, "vid" + pid[:6],
                   "https://youtu.be/x", posted, posted, posted))
    return pid


def _snap(settings, pid: str, at: float, **m) -> None:  # noqa: ANN001
    with session(settings) as c:
        c.execute("INSERT INTO analytics (id, publish_job_id, fetched_at, metrics) VALUES (?,?,?,?)",
                  (uuid.uuid4().hex, pid, at, json.dumps(m | {"source": "test"})))


class FakePlatform:
    calls: list[str] = []
    fail = False

    def metrics(self, token: str, remote_id: str) -> dict:
        FakePlatform.calls.append(remote_id)
        if FakePlatform.fail:
            raise PublishError("YouTube said 403 for token=abc")
        return {"viewCount": 500, "likeCount": 20, "source": "fake"}


@pytest.fixture()
def fake_platform(monkeypatch):
    import app.publish as pub
    from app.publish import accounts

    FakePlatform.calls, FakePlatform.fail = [], False
    monkeypatch.setattr(pub, "platform", lambda s, name: FakePlatform())
    monkeypatch.setattr(accounts, "token", lambda s, aid: "tok")
    return FakePlatform


def test_weekly_gain_new_old_and_unmeasurable(settings):
    start = _ts(settings, WEEK, 0)
    new = _post(settings, _ts(settings, WEEK + timedelta(days=2)), title="New one")
    _snap(settings, new, _ts(settings, WEEK + timedelta(days=6), 20), viewCount=300, likeCount=10)
    old = _post(settings, start - 10 * 86400, title="Old measured")
    _snap(settings, old, start - 3600, viewCount=1000, likeCount=50)
    _snap(settings, old, _ts(settings, WEEK + timedelta(days=7), 8), viewCount=1400, likeCount=55)  # Monday-morning refresh (grace)
    blind = _post(settings, start - 10 * 86400, title="Old blind")
    _snap(settings, blind, _ts(settings, WEEK + timedelta(days=3)), viewCount=9999)
    _post(settings, _ts(settings, WEEK + timedelta(days=1)), title="Never fetched")

    d = report.build(settings, WEEK)
    assert d["new_posts"] == 2 and d["measured_posts"] == 2
    assert d["totals"]["views"] == 700 and d["totals"]["likes"] == 15
    assert d["totals"]["comments"] is None  # platform never returned it: missing, not zero
    assert [p["title"] for p in d["top_posts"]] == ["Old measured", "New one"]
    assert [p["title"] for p in d["unmeasurable"]] == ["Old blind"]
    assert [p["title"] for p in d["no_data"]] == ["Never fetched"]
    assert d["change_pct"]["views"] is None  # nothing measured the week before
    bases = {r["basis"] for r in d["recommendations"]}
    assert "info" in bases and all(r["en"] and r["km"] for r in d["recommendations"])


def test_week_over_week_change(settings):
    prev = WEEK - timedelta(days=7)
    p = _post(settings, _ts(settings, prev, 9))
    _snap(settings, p, _ts(settings, prev + timedelta(days=6)), viewCount=200)
    _snap(settings, p, _ts(settings, WEEK + timedelta(days=6)), viewCount=300)
    d = report.build(settings, WEEK)
    assert d["previous_totals"]["views"] == 200 and d["totals"]["views"] == 100
    assert d["change_pct"]["views"] == -50.0
    assert any("fell 50%" in r["en"] for r in d["recommendations"])


def test_refresh_due_interval_backoff_and_redaction(settings, fake_platform):
    now = time.time()
    a = _post(settings, now - 5 * 86400)
    b = _post(settings, now - 5 * 86400)
    _snap(settings, b, now - 3600, viewCount=1)  # fresh: not due
    _post(settings, now - 200 * 86400)  # too old to track
    r = report.refresh_due(settings, now=now)
    assert r["refreshed"] == 1 and r["due"] == 1 and len(fake_platform.calls) == 1
    with session(settings) as c:
        assert c.execute("SELECT COUNT(*) FROM analytics WHERE publish_job_id=?", (a,)).fetchone()[0] == 1
    assert report.refresh_due(settings, now=now)["due"] == 0  # just fetched

    fake_platform.fail = True
    later = now + 13 * 3600
    r = report.refresh_due(settings, now=later)
    assert r["failed"] == 2 and "403" in r["errors"][0]["message"]
    assert report.refresh_due(settings, now=later + 13 * 3600)["due"] == 0  # backoff doubles after a failure
    st = report.status(settings)
    assert st["tracked_posts"] == 2 and len(st["failing"]) == 2


def test_tick_builds_last_week_once_on_monday(settings, fake_platform, monkeypatch):
    monday_9 = _ts(settings, WEEK + timedelta(days=7), 9)
    monday_7 = _ts(settings, WEEK + timedelta(days=7), 7)
    report._last_tick["at"] = 0.0
    assert "report" not in (report.tick(settings, now=monday_7) or {})  # before WEEKLY_REPORT_HOUR
    report._last_tick["at"] = 0.0
    out = report.tick(settings, now=monday_9)
    assert out["report"] == WEEK.isoformat()
    assert report.get(settings, WEEK.isoformat())["auto"] is True
    assert report.tick(settings, now=monday_9 + 60) is None  # throttled
    report._last_tick["at"] = 0.0
    assert "report" not in report.tick(settings, now=monday_9 + 700)  # already stored: never rebuilt automatically


def test_api_generate_list_get_markdown(client, settings, fake_platform):
    p = _post(settings, time.time() - 3 * 86400, title="Angkor | reel")
    r = client.post("/api/reports/weekly", json={"refresh": True})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["refresh"]["refreshed"] == 1 and fake_platform.calls
    assert client.get("/api/reports/weekly").json()[0]["week_start"] == d["week_start"]
    assert client.get(f"/api/reports/weekly/{d['week_start']}").json()["week_start"] == d["week_start"]
    md = client.get(f"/api/reports/weekly/{d['week_start']}/markdown", params={"lang": "km"})
    assert md.status_code == 200 and "attachment" in md.headers["content-disposition"]
    assert "របាយការណ៍ប្រចាំសប្ដាហ៍" in md.text and "tok" not in md.text
    assert client.post("/api/reports/weekly", json={"week_start": "2026-11-24"}).status_code == 400  # not a Monday
    assert client.post("/api/reports/weekly", json={"week_start": "2999-01-05"}).status_code == 400  # future
    assert client.get("/api/reports/weekly/2020-01-06").status_code == 404
    assert client.get("/api/reports/weekly/../x").status_code in (400, 404)
    m = client.post(f"/api/publish/jobs/{p}/metrics").json()
    assert m["ok"] is True and m["metrics"]["viewCount"] == 500
    st = client.get("/api/analytics/status").json()
    assert st["auto_refresh"] is True and st["refresh_hours"] == 12 and st["reports"] == 1
    assert client.post("/api/analytics/refresh").json()["refreshed"] == 1
