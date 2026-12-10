"""Content research (Wikimedia mocked) with stored sources/evidence, and the content planner."""

from __future__ import annotations

import time

import pytest

from app.assistant import research

ANGKOR = ("Angkor Wat is a Hindu-Buddhist temple complex in Cambodia. Built in the early 12th century by King Suryavarman II, "
          "it is the largest religious structure in the world, covering 162.6 hectares.")


class Resp:
    def __init__(self, status: int, data: dict):
        self.status_code, self._d = status, data

    def json(self) -> dict:
        return self._d


@pytest.fixture()
def wiki(monkeypatch):
    calls: list[str] = []

    def get(url, params=None, headers=None, timeout=None):  # noqa: ANN001
        calls.append(url + (" " + str(params) if params else ""))
        assert "TUFU-AI-Reel-Studio" in headers["User-Agent"]
        if "/pageviews/top/" in url:
            return Resp(200, {"items": [{"articles": [{"article": "Main_Page", "views": 9, "rank": 1},
                                                      {"article": "Angkor_Wat", "views": 52000, "rank": 2},
                                                      {"article": "Special:Search", "views": 8, "rank": 3},
                                                      {"article": "Khmer_Empire", "views": 21000, "rank": 4}]}]})
        if "/per-article/" in url:
            return Resp(200, {"items": [{"views": 100}] * 7 + [{"views": 200}] * 7})
        if url.endswith("/w/api.php"):
            q = params["srsearch"]
            if "zzz" in q:
                return Resp(200, {"query": {"search": []}})
            return Resp(200, {"query": {"search": [{"title": "Angkor Wat", "snippet": "<b>Angkor</b> Wat temple"},
                                                   {"title": "Khmer Empire", "snippet": "empire"}]}})
        if "/page/summary/" in url:
            return Resp(200, {"title": "Angkor Wat", "extract": ANGKOR, "content_urls": {"desktop": {"page": "https://en.wikipedia.org/wiki/Angkor_Wat"}}})
        return Resp(404, {})

    monkeypatch.setattr(research.httpx, "get", get)
    return calls


def test_discover_filters_non_articles_and_stores_sources(client, wiki):
    r = client.post("/api/research/discover", json={"lang": "en"}).json()
    titles = [a["title"] for a in r["data"]["wikipedia_top"]]
    assert titles == ["Angkor Wat", "Khmer Empire"]
    src = r["sources"][0]
    assert "Wikimedia pageviews" in src["name"] and "/pageviews/top/en.wikipedia/" in src["url"] and src["retrieved_at"] > 0
    assert "Angkor Wat (52,000)" in src["evidence"]
    km = client.post("/api/research/discover", json={"lang": "km"}).json()
    assert "wikipedia_top_en" in km["data"] and len(km["sources"]) == 2
    hist = client.get("/api/research/history", params={"kind": "discover"}).json()
    assert len(hist) == 2 and hist[0]["sources"]


def test_keyword_interest_and_related(client, wiki):
    r = client.post("/api/research/keyword", json={"query": "Angkor", "lang": "en"}).json()
    d = r["data"]
    assert d["articles"][0]["title"] == "Angkor Wat" and d["related"] == ["Angkor Wat", "Khmer Empire"]
    p = d["interest"][0]
    assert p["last7"] == 1400 and p["prev7"] == 700 and p["change_pct"] == 100.0
    assert any("morelike:" in c for c in wiki)
    assert len(r["sources"]) == 2


def test_verify_supported_numbers_and_not_found(client, wiki):
    r = client.post("/api/research/verify", json={"text": "Angkor Wat was built in the 12th century by King Suryavarman II. "
                                                          "Angkor Wat covers 500 hectares of land. zzz qqq unknown claim here."}).json()
    st = [c["status"] for c in r["data"]["claims"]]
    assert st[0] == "supported"
    assert st[1] == "check_numbers"  # 500 is not in the source
    assert st[2] == "not_found"
    assert r["data"]["claims"][0]["match"]["url"].startswith("https://en.wikipedia.org/")
    assert "not that the claim is proven" in r["data"]["note"]


def test_network_error_is_clear(client, monkeypatch):
    import httpx

    def boom(*a, **k):  # noqa: ANN002, ANN003
        raise httpx.ConnectError("offline")

    monkeypatch.setattr(research.httpx, "get", boom)
    r = client.post("/api/research/discover", json={"lang": "en"})
    assert r.status_code == 400 and "Cannot reach Wikimedia" in r.json()["detail"]


def test_competitor_uses_official_api_3_units(client, settings, monkeypatch):
    from app import config
    from app.assistant import trends

    monkeypatch.setenv("YOUTUBE_API_KEY", "AIzaTEST0123456789")
    config.get_settings.cache_clear()
    seen = []

    class R:
        def __init__(self, d):  # noqa: ANN001
            self.status_code, self._d, self.text = 200, d, ""

        def json(self):  # noqa: ANN201
            return self._d

    def get(url, params=None, headers=None, timeout=None):  # noqa: ANN001
        ep = url.rsplit("/", 1)[1]
        seen.append((ep, params))
        if ep == "channels":
            return R({"items": [{"id": "UCabcdefghijklmnopqrstuv", "snippet": {"title": "Rival"}, "statistics": {"subscriberCount": "1200", "videoCount": "40", "viewCount": "90000"},
                                 "contentDetails": {"relatedPlaylists": {"uploads": "UUabc"}}}]})
        if ep == "playlistItems":
            return R({"items": [{"contentDetails": {"videoId": "aaaaaaaaaaa"}}, {"contentDetails": {"videoId": "bbbbbbbbbbb"}}]})
        return R({"items": [{"id": "aaaaaaaaaaa", "snippet": {"title": "Angkor secrets", "publishedAt": "2026-12-01T00:00:00Z"}, "statistics": {"viewCount": "500"}, "contentDetails": {"duration": "PT40S"}},
                            {"id": "bbbbbbbbbbb", "snippet": {"title": "Angkor at night", "publishedAt": "2026-12-05T00:00:00Z"}, "statistics": {"viewCount": "900"}, "contentDetails": {"duration": "PT50S"}}]})

    monkeypatch.setattr(trends.httpx, "get", get)
    r = client.post("/api/research/competitor", json={"channel": "https://www.youtube.com/@rival"}).json()
    assert seen[0] == ("channels", {"part": "snippet,statistics,contentDetails", "forHandle": "@rival", "key": "AIzaTEST0123456789"})
    assert r["data"]["channel"]["subscribers"] == 1200 and len(r["data"]["recent"]) == 2 and r["data"]["uploads_per_week"] is not None
    assert client.get("/api/trends/status").json()["quota"]["used"] == 3
    assert client.post("/api/research/competitor", json={"channel": "not a channel"}).status_code == 400


def test_gaps_and_duplicates(client, settings, wiki):
    from app import topics

    client.post("/api/research/keyword", json={"query": "Angkor", "lang": "en"})
    topics.record(settings, "The history of Angkor Wat", category="cambodian_history", lang="en", source="test")
    g = client.get("/api/research/gaps", params={"lang": "en"}).json()
    kws = [x["keyword"] for x in g["gaps"]]
    assert "Khmer Empire" in kws and "Angkor Wat" not in kws  # already covered by your topic
    d = client.get("/api/research/duplicates", params={"topic": "The history of Angkor Wat!"}).json()
    assert d["is_duplicate"] is True


def test_audience_honest_without_data(client):
    a = client.get("/api/research/audience").json()
    assert a["posts_measured"] == 0 and "unknown" in a["note"]


def test_planner_create_prepare_edit_and_make_reel(client, settings, wiki, monkeypatch):
    from app.providers import script as sp

    r = client.post("/api/plans", json={"days": 2, "per_day": 3, "categories": ["cambodian_history", "science"], "langs": ["km", "en"],
                                        "platforms": ["youtube", "tiktok", "bogus"], "use_llm": False}).json()
    items = r["items"]
    assert len(items) == 6 and len({i["topic"] for i in items}) == 6
    assert [i["time"] for i in items[:3]] == ["07:00", "12:00", "19:00"] and len({i["day"] for i in items}) == 2
    assert {i["lang"] for i in items} == {"km", "en"} and items[0]["platforms"] == ["youtube", "tiktok"]
    assert items[0]["sources"][0]["url"].startswith("https://") and items[0]["hook"] and items[0]["audience"]
    it = items[0]

    calls = {}
    real = sp.generate

    def gen(s, req):  # noqa: ANN001
        calls["provider"] = req.provider
        return real(s, req.model_copy(update={"provider": "template"}))

    monkeypatch.setattr(sp, "generate", gen)
    p = client.post(f"/api/plan-items/{it['id']}/prepare", json={"use_llm": False}).json()
    assert calls["provider"] == "template" and p["status"] == "scripted" and p["script"] and p["storyboard"]["scenes"] and p["visuals"]

    e = client.patch(f"/api/plan-items/{it['id']}", json={"script": "My own edited script. Second sentence.", "time": "08:30"}).json()
    assert e["script"].startswith("My own") and e["time"] == "08:30"
    job = client.post(f"/api/plan-items/{it['id']}/reel").json()
    assert job["status"] == "rendering" and job["job_id"]
    j = client.get(f"/api/jobs/{job['job_id']}").json()
    assert j["params"]["script"].startswith("My own") and j["params"]["scheduled_for"].endswith("T08:30")
    assert client.post(f"/api/plan-items/{it['id']}/reel").status_code == 400  # no double render
    from app import topics

    assert it["topic"] in [h["topic"] for h in topics.history(settings)]
    assert client.get(f"/api/plans/{r['id']}").json()["items"][0]["job_status"] in ("queued", "running", "done")
    assert len(client.get("/api/plans").json()) == 1
    assert client.delete(f"/api/plans/{r['id']}").json()["deleted"] is True


def test_planner_marks_duplicates(client, settings, monkeypatch):
    from app import topics

    monkeypatch.setattr(research, "search", lambda *a, **k: [])
    r = client.post("/api/plans", json={"days": 1, "per_day": 1, "categories": ["custom"], "custom_topics": ["Why the Mekong floods every year"],
                                        "langs": ["en"], "use_llm": False, "research": False}).json()
    assert r["items"][0]["duplicate_of"] == ""
    topics.record(settings, "Why does the Mekong flood every year", category="custom", lang="en", source="test")
    it = r["items"][0]
    assert client.patch(f"/api/plan-items/{it['id']}", json={"topic": "Why the Mekong floods every year?"}).json()["duplicate_of"]
    assert time.time() > 0


def test_rate_limit_retries_then_marks_unavailable(client, wiki, monkeypatch):
    import httpx as _h  # noqa: F401

    monkeypatch.setattr(research.time, "sleep", lambda s: None)
    real = research.httpx.get
    hits = {"n": 0}

    def get(url, params=None, headers=None, timeout=None):  # noqa: ANN001
        if "/per-article/" in url and "Khmer_Empire" in url:
            hits["n"] += 1
            return Resp(429, {})
        return real(url, params=params, headers=headers, timeout=timeout)

    monkeypatch.setattr(research.httpx, "get", get)
    d = client.post("/api/research/keyword", json={"query": "Angkor", "lang": "en"}).json()["data"]
    assert hits["n"] == 3  # 1 try + 2 retries
    by = {p["title"]: p for p in d["interest"]}
    assert by["Angkor Wat"]["last7"] == 1400
    assert by["Khmer Empire"]["last7"] is None and "429" in by["Khmer Empire"]["error"]  # unavailable, not zero
    assert d["interest"][-1]["title"] == "Khmer Empire"


def test_verify_wrong_name_is_not_supported(client, wiki):
    c = client.post("/api/research/verify", json={"text": "The Angkor Wat temple complex is in Battambang, Cambodia."}).json()["data"]["claims"][0]
    assert c["status"] == "partial" and c["match"]["missing_names"] == ["Battambang"]


def test_verify_keeps_decimals_and_splits_khmer(client, wiki):
    c = client.post("/api/research/verify", json={"text": "Angkor Wat covers 162.6 hectares in Cambodia. ប្រាសាទអង្គរវត្តស្ថិតនៅកម្ពុជា។ប្រាសាទនេះធំណាស់សម្រាប់ពិភពលោក។"}).json()["data"]["claims"]
    assert [x["claim"] for x in c][0] == "Angkor Wat covers 162.6 hectares in Cambodia."
    assert len(c) == 3 and c[0]["status"] == "supported"


def test_offline_script_uses_source_facts_not_filler(client, wiki):
    r = client.post("/api/plans", json={"days": 1, "per_day": 1, "categories": ["custom"], "custom_topics": ["How Angkor Wat was built"],
                                        "langs": ["en"], "use_llm": False}).json()
    it = r["items"][0]
    assert it["sources"][0]["url"].startswith("https://en.wikipedia.org/")
    p = client.post(f"/api/plan-items/{it['id']}/prepare", json={"use_llm": False}).json()
    assert "Suryavarman II" in p["script"] and p["script"].rstrip().endswith("Source: Wikipedia.")
    assert "small daily steps" not in p["script"]
    assert all(v for v in p["visuals"]) and any("own words" in w for w in p["storyboard"]["warnings"])


def test_hooks_read_naturally():
    from app.assistant.planner import hook_for

    assert hook_for("Who was King Jayavarman VII", "en") == "Who was King Jayavarman VII?"
    assert hook_for("Angkor Wat at sunrise", "en").endswith("about Angkor Wat at sunrise.")
    assert hook_for("The Bayon temple", "en").endswith("about the Bayon temple.")
    assert hook_for("តើអង្គរវត្តសាងសង់យ៉ាងដូចម្ដេច", "km") == "តើអង្គរវត្តសាងសង់យ៉ាងដូចម្ដេច?"
