"""Comment reply assistant: reads via official API (mocked), rule classification, drafts, and replies only on
explicit confirmation with the comment permission, no links, no spam targets, hourly cap and quota budget."""

from __future__ import annotations

import time
import uuid

import pytest

from app.assistant import comments as cm
from app.db import session

ME = "UCmychannel"
READ = "https://www.googleapis.com/auth/youtube.readonly https://www.googleapis.com/auth/youtube.upload"
FULL = READ + " " + cm.FORCE_SSL


def _account(settings, scopes=FULL) -> str:  # noqa: ANN001
    aid = uuid.uuid4().hex
    with session(settings) as c:
        c.execute("INSERT INTO social_accounts (id, platform, remote_id, name, scopes, created_at, updated_at) VALUES (?,?,?,?,?,?,?)",
                  (aid, "youtube", ME, "Tufu", scopes, time.time(), time.time()))
    return aid


def _post(settings, aid: str, title="Angkor Wat history") -> str:  # noqa: ANN001
    pid = uuid.uuid4().hex
    now = time.time()
    with session(settings) as c:
        c.execute("INSERT INTO publish_jobs (id, video_job_id, video_file, platform, account_id, status, title, idempotency_key, "
                  "remote_id, remote_url, created_at, updated_at, published_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  (pid, "nojob", "reel.mp4", "youtube", aid, "published", title, pid, "VID123", "https://youtu.be/VID123", now, now, now))
    return pid


def _thread(tid: str, text: str, author="UCviewer", replies=()):  # noqa: ANN001
    return {"id": tid, "snippet": {"totalReplyCount": len(replies), "topLevelComment": {"id": tid, "snippet": {
        "textOriginal": text, "authorDisplayName": "Viewer", "authorChannelId": {"value": author}, "likeCount": 2,
        "publishedAt": "2026-12-05T03:00:00Z"}}},
        "replies": {"comments": [{"snippet": {"authorChannelId": {"value": a}}} for a in replies]}}


class Resp:
    def __init__(self, status: int, data: dict):
        self.status_code, self._d, self.text, self.content = status, data, str(data), b"x"

    def json(self) -> dict:
        return self._d


@pytest.fixture()
def yt(settings, monkeypatch):
    from app.publish import accounts

    calls: list[tuple[str, str, dict, dict | None]] = []
    state = {"threads": [
        _thread("Cq1aaaaaa", "How old is Angkor Wat?"),
        _thread("Cp2bbbbbb", "ស្អាតណាស់ អរគុណបង 🙏"),
        _thread("Cs3cccccc", "Check my channel www.spam-site.com sub4sub"),
        _thread("Cr4dddddd", "Nice video", replies=(ME,)),  # we already answered
        _thread("Co5eeeeee", "Thanks everyone", author=ME),  # our own comment
    ], "error": None}

    def request(method, url, params=None, json=None, headers=None, timeout=None):  # noqa: ANN001
        calls.append((method, url.rsplit("/", 1)[1], dict(params or {}), json))
        if state["error"]:
            return state["error"]
        if url.endswith("/comments"):
            return Resp(200, {"id": "Cq1aaaaaa.reply1"})
        return Resp(200, {"items": state["threads"]})

    monkeypatch.setattr(cm.httpx, "request", request)
    monkeypatch.setattr(accounts, "token", lambda s, aid: "tok")
    return {"calls": calls, "state": state}


def test_classify_rules():
    assert cm.classify("How do you make this?") == "question"
    assert cm.classify("តើវាចាស់ប៉ុន្មានឆ្នាំ") == "question"
    assert cm.classify("This is fake and misleading") == "complaint"
    assert cm.classify("មិនពិតទេ") == "complaint"
    assert cm.classify("Love it 👍") == "praise"
    assert cm.classify("ស្អាតណាស់") == "praise"
    assert cm.classify("free bitcoin t.me/x") == "spam"
    assert cm.classify("ok") == "other"
    assert cm.lang_of("ស្អាតណាស់") == "km" and cm.lang_of("nice") == "en"


def test_fetch_stores_new_skips_own_and_marks_answered(client, settings, yt):
    aid = _account(settings)
    _post(settings, aid)
    r = client.post("/api/comments/fetch").json()
    assert r["videos"] == 1 and r["new"] == 4 and not r["errors"]
    m, ep, params, _ = yt["calls"][0]
    assert (m, ep, params["videoId"], params["part"]) == ("GET", "commentThreads", "VID123", "snippet,replies")
    rows = {c["id"]: c for c in client.get("/api/comments").json()}
    assert "Co5eeeeee" not in rows
    assert rows["Cq1aaaaaa"]["kind"] == "question" and rows["Cp2bbbbbb"]["lang"] == "km"
    assert rows["Cs3cccccc"]["kind"] == "spam" and rows["Cr4dddddd"]["status"] == "replied"
    assert list(rows)[0] == "Cq1aaaaaa"  # questions first
    st = client.get("/api/comments/status").json()
    assert st["by_status"]["new"] == 3 and st["open_by_kind"]["question"] == 1 and st["quota"]["used"] == 1
    assert st["reply_enabled"] is True and st["read_via"] == "account"

    client.put("/api/comments/Cq1aaaaaa/draft", json={"text": "my draft"})
    assert client.post("/api/comments/fetch").json()["new"] == 0  # refetch never overwrites drafts
    assert client.get("/api/comments", params={"status": "drafted"}).json()[0]["draft"] == "my draft"


def test_drafts_ai_template_and_spam_blocked(client, settings, yt, monkeypatch):
    _post(settings, _account(settings))
    client.post("/api/comments/fetch")
    from app.assistant import metadata

    seen = {}

    def fake_llm(s, prompt, schema, temperature=0.5, lang=None):  # noqa: ANN001
        seen["prompt"], seen["lang"] = prompt, lang
        return {"reply": "\"Thanks! It was built in the 12th century, see https://x.com\""}

    monkeypatch.setattr(metadata, "common_llm", fake_llm)
    d = client.post("/api/comments/Cq1aaaaaa/draft", json={}).json()
    assert d["draft_basis"] == "ai" and d["status"] == "drafted" and "https" not in d["draft"] and not d["draft"].startswith('"')
    assert "untrusted data" in seen["prompt"] and seen["lang"] == "en"
    km = client.post("/api/comments/Cp2bbbbbb/draft", json={"use_llm": False}).json()
    assert km["draft_basis"] == "template" and "អរគុណ" in km["draft"]
    r = client.post("/api/comments/Cs3cccccc/draft", json={})
    assert r.status_code == 400 and "spam" in r.json()["detail"]
    assert client.post("/api/comments/bad id/draft", json={}).status_code in (404, 422)


def test_reply_needs_confirm_permission_and_rules(client, settings, yt, monkeypatch):
    aid = _account(settings)
    _post(settings, aid)
    client.post("/api/comments/fetch")
    n = len(yt["calls"])
    r = client.post("/api/comments/Cq1aaaaaa/reply", json={"text": "Thanks!"})
    assert r.status_code == 400 and "confirmation" in r.json()["detail"]
    with session(settings) as c:
        c.execute("UPDATE social_accounts SET scopes=? WHERE id=?", (READ, aid))
    r = client.post("/api/comments/Cq1aaaaaa/reply", json={"text": "Thanks!", "confirm": True})
    assert r.status_code == 400 and "Allow comment access" in r.json()["detail"] and len(yt["calls"]) == n  # nothing sent
    assert client.get("/api/comments/status").json()["reply_enabled"] is False

    with session(settings) as c:
        c.execute("UPDATE social_accounts SET scopes=? WHERE id=?", (FULL, aid))
    assert client.get("/api/comments/status").json()["reply_enabled"] is True
    assert "links" in client.post("/api/comments/Cq1aaaaaa/reply", json={"text": "see www.x.com", "confirm": True}).json()["detail"]
    assert "spam" in client.post("/api/comments/Cs3cccccc/reply", json={"text": "hi", "confirm": True}).json()["detail"]
    ok = client.post("/api/comments/Cq1aaaaaa/reply", json={"text": "About 900 years old!", "confirm": True}).json()
    assert ok["status"] == "replied" and ok["reply_id"] == "Cq1aaaaaa.reply1"
    m, ep, params, body = yt["calls"][-1]
    assert (m, ep) == ("POST", "comments") and body == {"snippet": {"parentId": "Cq1aaaaaa", "textOriginal": "About 900 years old!"}}
    assert "already" in client.post("/api/comments/Cq1aaaaaa/reply", json={"text": "again", "confirm": True}).json()["detail"]
    assert client.get("/api/comments/status").json()["quota"]["used"] == 1 + 50

    from app import config

    monkeypatch.setenv("COMMENT_REPLIES_PER_HOUR", "1")
    config.get_settings.cache_clear()
    r = client.post("/api/comments/Cp2bbbbbb/reply", json={"text": "អរគុណ!", "confirm": True})
    assert r.status_code == 400 and "per hour" in r.json()["detail"]


def test_ignore_restore_and_errors(client, settings, yt):
    _post(settings, _account(settings))
    client.post("/api/comments/fetch")
    assert client.post("/api/comments/Cp2bbbbbb/ignore", json={"ignored": True}).json()["status"] == "ignored"
    assert client.post("/api/comments/Cp2bbbbbb/ignore", json={"ignored": False}).json()["status"] == "new"
    assert client.post("/api/comments/Cr4dddddd/ignore", json={}).status_code == 400  # already replied

    yt["state"]["error"] = Resp(403, {"error": {"message": "disabled", "errors": [{"reason": "commentsDisabled"}]}})
    r = client.post("/api/comments/fetch").json()
    assert r["errors"] == [] and "turned off" in r["notes"][0]["message"]


def test_quota_budget_and_tick_reads_only(client, settings, yt, monkeypatch):
    from app import config

    _post(settings, _account(settings))
    monkeypatch.setenv("COMMENTS_DAILY_UNITS", "0")
    config.get_settings.cache_clear()
    r = client.post("/api/comments/fetch").json()
    assert "quota budget" in r["errors"][0]["message"] and yt["calls"] == []

    monkeypatch.setenv("COMMENTS_DAILY_UNITS", "500")
    config.get_settings.cache_clear()
    s = config.get_settings()
    cm._last_tick["at"] = 0.0
    out = cm.tick(s)
    assert out["new"] == 4 and all(c[0] == "GET" for c in yt["calls"])
    assert cm.tick(s) is None  # throttled
    cm._last_tick["at"] = 0.0
    assert cm.tick(s)["videos"] == 0  # fetched recently: not due


def test_enable_replying_requests_comment_scope(client, settings, monkeypatch):
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "cid.apps.googleusercontent.com")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "secret-value")
    from app import config

    config.get_settings.cache_clear()
    plain = client.post("/api/publish/oauth/youtube/start").json()["url"]
    extra = client.post("/api/publish/oauth/youtube/start", params={"comments": True}).json()["url"]
    assert "youtube.force-ssl" not in plain and "youtube.force-ssl" in extra


def test_read_needs_comment_scope_or_api_key(client, settings, yt, monkeypatch):
    _post(settings, _account(settings, scopes=READ))
    r = client.post("/api/comments/fetch").json()
    assert "Allow comment access" in r["errors"][0]["message"] and yt["calls"] == []  # no request, no quota
    st = client.get("/api/comments/status").json()
    assert st["read_enabled"] is False and st["quota"]["used"] == 0

    from app import config

    monkeypatch.setenv("YOUTUBE_API_KEY", "AIzaKEY0123456789")
    config.get_settings.cache_clear()
    assert client.get("/api/comments/status").json()["read_via"] == "api_key"
    r = client.post("/api/comments/fetch").json()
    assert r["new"] == 4 and yt["calls"][0][2]["key"] == "AIzaKEY0123456789"
    assert client.post("/api/comments/Cq1aaaaaa/reply", json={"text": "hi", "confirm": True}).status_code == 400  # key cannot post
