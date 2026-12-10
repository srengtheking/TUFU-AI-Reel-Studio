"""Monetization Center (requirements vs entered numbers, unknown != zero) and the revenue ledger."""

from __future__ import annotations


def _prog(center: dict, pid: str) -> dict:
    return next(p for p in center["programs"] if p["id"] == pid)


def test_center_unknown_until_entered_and_cites_sources(client):
    c = client.get("/api/money/center").json()
    ypp = _prog(c, "yt_ypp")
    assert ypp["status"] == "unknown" and ypp["checks"][0]["value"] is None and ypp["checks"][0]["progress"] is None
    assert ypp["source"]["url"].startswith("https://support.google.com/youtube/") and ypp["source"]["checked"]
    assert all(p["source"]["url"].startswith("https://") for p in c["programs"])
    assert "not zero" in c["note"] and "not acceptance" in c["note"]


def test_center_progress_any_rule_and_flags(client):
    r = client.put("/api/money/metrics", json={"values": {"yt_subscribers": 620, "yt_shorts_views_90d": 4_200_000, "yt_uploads_90d": 30},
                                              "flags": {"yt_country": True}, "as_of": "2026-12-06"}).json()
    ypp, low = _prog(r, "yt_ypp"), _prog(r, "yt_expanded")
    subs = ypp["checks"][0]
    assert subs["status"] == "not_met" and subs["progress"] == 62.0 and subs["as_of"] == "2026-12-06"
    alt = ypp["checks"][1]
    assert alt["status"] == "unknown" and alt["progress"] == 42.0  # 4.2M of 10M Shorts views; watch hours unknown, so not "not met"
    assert ypp["status"] == "not_yet"
    assert low["status"] == "numbers_met"  # 500 subs, 3 uploads, 3M Shorts views, country
    r = client.put("/api/money/metrics", json={"values": {"yt_subscribers": None}}).json()
    assert _prog(r, "yt_ypp")["checks"][0]["status"] == "unknown"  # cleared, not zero
    assert client.put("/api/money/metrics", json={"values": {"bogus": 1}}).status_code == 400
    assert client.put("/api/money/metrics", json={"values": {"tt_followers": -5}}).status_code == 400


def test_revenue_actual_reported_estimate_kept_apart(client):
    add = lambda **k: client.post("/api/money/entries", json={"currency": "USD", **k})  # noqa: E731
    assert add(day="2026-11-03", platform="youtube", amount=12.5, status="actual", lang="km", category="history").status_code == 201
    add(day="2026-11-20", platform="youtube", amount=7.25, status="reported", lang="km")
    add(day="2026-12-01", platform="facebook", amount=30, status="estimate", lang="en")
    add(day="2026-12-02", type="sponsorship", amount=100, status="actual", account="Brand X")
    add(day="2026-12-03", type="cost", amount=20, status="actual", note="microphone")
    add(day="2026-12-03", platform="tiktok", amount=5, status="actual", currency="KHR")
    s = client.get("/api/money/summary").json()
    usd = s["currencies"]["USD"]["totals"]
    assert usd["actual"] == {"income": 112.5, "costs": 20.0, "net": 92.5}
    assert usd["reported"]["income"] == 7.25 and usd["estimate"]["income"] == 30.0
    assert s["currencies"]["KHR"]["totals"]["actual"]["income"] == 5.0  # never converted
    months = [g["key"] for g in s["currencies"]["USD"]["by"]["month"]]
    assert months == ["2026-11", "2026-12"]
    f = client.get("/api/money/summary", params={"start": "2026-12-01", "platform": "facebook"}).json()
    assert f["entries"] == 1 and f["currencies"]["USD"]["totals"]["actual"]["income"] == 0
    assert client.get("/api/money/summary", params={"start": "12/01/2026"}).status_code == 422
    assert client.post("/api/money/entries", json={"day": "2026-12-01", "amount": -1}).status_code == 422
    assert client.post("/api/money/entries", json={"day": "2026-12-01", "amount": 1, "status": "guess"}).status_code == 422


def test_csv_export_is_formula_safe_and_delete(client):
    e = client.post("/api/money/entries", json={"day": "2026-12-01", "amount": 3, "note": "=HYPERLINK(\"x\")"}).json()
    csv = client.get("/api/money/export.csv").text
    assert csv.splitlines()[0].startswith("day,platform") and "'=HYPERLINK" in csv
    assert client.delete(f"/api/money/entries/{e['id']}").json()["deleted"] is True
    assert client.delete(f"/api/money/entries/{e['id']}").status_code == 404


def test_import_youtube_style_report(client):
    text = ("﻿Date,Estimated revenue (USD),Views\n"
            "Total,10.50,999\n"
            "2026-11-01,4.25,300\n"
            "2026/11/02,\"6.25\",400\n"
            "2026-11-03,,10\n")
    dry = client.post("/api/money/import", json={"text": text, "platform": "youtube"}).json()
    assert dry["imported"] == 2 and dry["skipped_rows"] == [2, 5] and dry["dry_run"] is True
    assert client.get("/api/money/entries").json() == []  # dry run writes nothing
    client.post("/api/money/import", json={"text": text, "platform": "youtube", "dry_run": False})
    rows = client.get("/api/money/entries").json()
    assert {r["day"] for r in rows} == {"2026-11-01", "2026-11-02"} and all(r["status"] == "reported" and r["source"] == "import" for r in rows)
    bad = client.post("/api/money/import", json={"text": "foo,bar\n1,2\n", "platform": "youtube"})
    assert bad.status_code == 400 and "date column" in bad.json()["detail"]
