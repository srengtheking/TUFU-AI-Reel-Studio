"""Social publishing, OAuth, scheduler and topics. Every platform HTTP call is mocked: nothing is posted."""
from __future__ import annotations

import json
import shutil
import subprocess
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import httpx
import pytest


class R:
    def __init__(self, status=200, data=None, headers=None, text=""):
        self.status_code = status
        self._data = data
        self.headers = {"content-type": "application/json", **(headers or {})}
        self.text = text or json.dumps(data or {})

    def json(self):
        if self._data is None:
            raise ValueError("no json")
        return self._data


class Net:
    """Routes httpx.get/post/put to handlers by URL substring; records every call."""

    def __init__(self, monkeypatch):
        self.routes: list[tuple[str, str, object]] = []
        self.calls: list[tuple[str, str, dict]] = []
        for m in ("get", "post", "put"):
            monkeypatch.setattr(httpx, m, self._make(m.upper()))

    def on(self, method: str, frag: str, handler) -> None:  # noqa: ANN001
        self.routes.insert(0, (method, frag, handler))

    def _make(self, method):  # noqa: ANN001
        def call(url, **kw):  # noqa: ANN001
            self.calls.append((method, url, kw))
            for m, frag, h in self.routes:
                if m == method and frag in url:
                    return h(url, **kw) if callable(h) else h
            raise AssertionError(f"unexpected {method} {url}")

        return call

    def count(self, method: str, frag: str) -> int:
        return sum(1 for m, u, _ in self.calls if m == method and frag in u)


@pytest.fixture()
def net(monkeypatch):
    return Net(monkeypatch)


@pytest.fixture(scope="session")
def vertical(tmp_path_factory):
    d = tmp_path_factory.mktemp("pub")
    out = d / "reel.mp4"
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=720x1280:r=30:d=4",
                    "-f", "lavfi", "-i", "sine=f=440:d=4:sample_rate=48000", "-c:v", "libx264", "-preset", "ultrafast",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(out)], check=True, timeout=120)
    return out


@pytest.fixture()
def video_job(settings, vertical):
    from app.repository import JobRepo

    repo = JobRepo(settings)
    j = repo.create("story", {"mode": "text", "storyboard": {"title": "Angkor", "lang": "en", "scenes": [{"narration": "Angkor Wat."}]}},
                    title="Angkor sunrise")
    out = settings.jobs_dir / j["id"] / "out"
    out.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(vertical, out / "reel.mp4")
    repo.finish(j["id"], ["reel.mp4"], {"storyboard": {"title": "Angkor", "lang": "en", "scenes": [{"narration": "Angkor Wat."}]}})
    return j["id"]


def _account(settings, platform="youtube", remote="UC1", expires_in=3600.0, refresh="r-token-1", name="My channel", extra=None):
    from app.publish import accounts
    from app.publish.base import AccountInfo, Tokens

    return accounts.save(settings, platform, AccountInfo(remote, name, Tokens("acc-SECRET-1", refresh, time.time() + expires_in,
                                                                                None, "x"), "channel", "", extra or {}))


# ------------------------------------------------------------------ OAuth
def test_oauth_start_requires_configuration(client):
    r = client.post("/api/publish/oauth/youtube/start")
    assert r.status_code == 409 and "GOOGLE_CLIENT_ID" in r.json()["detail"]
    plats = {p["name"]: p for p in client.get("/api/publish/platforms").json()}
    assert set(plats) == {"youtube", "facebook", "tiktok"} and not any(p["configured"] for p in plats.values())


def test_meta_and_tiktok_require_https_redirect(settings):
    from app import vault
    from app.publish import platform

    for k, v in {"META_APP_ID": "1", "META_APP_SECRET": "s", "META_REDIRECT_URI": "http://localhost/cb"}.items():
        vault.set_value(settings, k, v, secret=k.endswith("SECRET"))
    ok, why = platform(settings, "facebook").configured()
    assert not ok and "HTTPS" in why


def test_youtube_oauth_flow_state_and_token_storage(settings, client, net):
    from app import vault
    from app.db import session

    vault.set_value(settings, "GOOGLE_CLIENT_ID", "cid.apps.googleusercontent.com", secret=False)
    vault.set_value(settings, "GOOGLE_CLIENT_SECRET", "gsecret", secret=True)
    start = client.post("/api/publish/oauth/youtube/start").json()
    q = dict(x.split("=", 1) for x in start["url"].split("?", 1)[1].split("&"))
    assert q["code_challenge_method"] == "S256" and q["access_type"] == "offline" and "youtube.upload" in start["url"]
    state = q["state"]
    net.on("POST", "oauth2.googleapis.com/token", R(200, {"access_token": "ya29.SECRET", "refresh_token": "1//REFRESH", "expires_in": 3599}))
    net.on("GET", "/youtube/v3/channels", R(200, {"items": [{"id": "UCabc", "snippet": {"title": "Khmer Stories"}}]}))
    # wrong state is rejected before any token request
    bad = client.get("/api/publish/oauth/youtube/callback", params={"code": "c", "state": "forged"})
    assert "state check failed" in bad.text and net.count("POST", "oauth2") == 0
    ok = client.get("/api/publish/oauth/youtube/callback", params={"code": "c", "state": state})
    assert "Connected 1" in ok.text
    token_req = next(kw for m, u, kw in net.calls if "oauth2" in u)
    assert token_req["data"]["code_verifier"] and token_req["data"]["client_secret"] == "gsecret"
    # single use
    again = client.get("/api/publish/oauth/youtube/callback", params={"code": "c", "state": state})
    assert "state check failed" in again.text
    accs = client.get("/api/publish/accounts")
    assert accs.json()[0]["name"] == "Khmer Stories" and "SECRET" not in accs.text and "REFRESH" not in accs.text
    with session(settings) as c:
        row = c.execute("SELECT token_enc, refresh_enc FROM social_accounts").fetchone()
    assert "ya29" not in row["token_enc"] and "REFRESH" not in row["refresh_enc"]


def test_manual_completion_parses_pasted_url(settings, client, net):
    from app import vault

    for k, v in {"TIKTOK_CLIENT_KEY": "ck", "TIKTOK_CLIENT_SECRET": "cs", "TIKTOK_REDIRECT_URI": "https://example.com/cb"}.items():
        vault.set_value(settings, k, v, secret=k.endswith("SECRET"))
    start = client.post("/api/publish/oauth/tiktok/start").json()
    assert start["manual_completion"] and "client_key=ck" in start["url"] and "video.publish" in start["url"].replace("%2C", ",")
    state = start["url"].split("state=")[1].split("&")[0]
    net.on("POST", "open.tiktokapis.com/v2/oauth/token/", R(200, {"access_token": "act.X", "refresh_token": "rft.X", "expires_in": 86400,
                                                                 "refresh_expires_in": 31536000, "open_id": "oid1", "scope": "video.publish"}))
    net.on("GET", "/v2/user/info/", R(200, {"data": {"user": {"display_name": "Sokha"}}}))
    r = client.post("/api/publish/oauth/tiktok/complete", json={"url": f"https://example.com/cb?code=abc&state={state}&scopes=x"})
    assert r.status_code == 200, r.text
    assert r.json()["accounts"][0]["name"] == "Sokha" and "act.X" not in r.text


# ------------------------------------------------------------------ tokens
def test_token_refresh_and_reconnect(settings, net):
    from app import vault
    from app.publish import PublishError, accounts

    vault.set_value(settings, "GOOGLE_CLIENT_ID", "cid", secret=False)
    vault.set_value(settings, "GOOGLE_CLIENT_SECRET", "gs", secret=True)
    acc = _account(settings, expires_in=30)  # about to expire
    net.on("POST", "oauth2.googleapis.com/token", R(200, {"access_token": "fresh-token", "expires_in": 3600}))
    assert accounts.token(settings, acc["id"]) == "fresh-token"
    acc2 = _account(settings, remote="UC2", expires_in=30)
    net.on("POST", "oauth2.googleapis.com/token", R(400, {"error": "invalid_grant", "error_description": "Token has been revoked"}))
    with pytest.raises(PublishError):
        accounts.token(settings, acc2["id"])
    assert accounts.get(settings, acc2["id"])["status"] == "reconnect"


# ------------------------------------------------------------------ publish jobs
def _yt_ok(net, vid="vid123"):
    net.on("POST", "/upload/youtube/v3/videos", R(200, {}, {"Location": "https://upload.example/session-1"}))
    net.on("PUT", "upload.example/session-1", R(200, {"id": vid}))
    net.on("GET", "/youtube/v3/videos", R(200, {"items": [{"status": {"uploadStatus": "processed", "privacyStatus": "private"}}]}))
    net.on("POST", "thumbnails/set", R(200, {}))


def test_publish_requires_approval_and_is_idempotent(settings, client, net, video_job):
    from app.publish import service

    acc = _account(settings)
    body = {"video_job_id": video_job, "title": "Angkor at dawn", "description": "Sunrise", "hashtags": "#Angkor",
            "targets": [{"account_id": acc["id"], "privacy": "private"}]}
    r = client.post("/api/publish/jobs", json=body).json()["results"][0]
    assert r["ok"] and r["job"]["status"] == "awaiting_approval"
    assert client.post("/api/publish/jobs", json=body).json()["results"][0]["duplicate"] is True
    assert service.tick(settings, "w1") == 0  # nothing runs without approval
    assert net.calls == []
    pid = r["job"]["id"]
    assert client.post(f"/api/publish/jobs/{pid}/approve").json()["status"] == "queued"
    _yt_ok(net)
    service.tick(settings, "w1")
    j = service.get(settings, pid)
    assert j["status"] == "processing" and j["remote_id"] == "vid123"
    up = next(kw for m, u, kw in net.calls if m == "POST" and "/upload/youtube" in u)
    assert up["json"]["status"]["privacyStatus"] == "private" and up["json"]["status"]["containsSyntheticMedia"] is True
    assert up["json"]["snippet"]["tags"] == ["Angkor"]
    service._update(settings, pid, next_attempt_at=0)
    service.tick(settings, "w1")
    j = service.get(settings, pid)
    assert j["status"] == "published" and j["remote_url"].endswith("vid123")
    assert service.tick(settings, "w1") == 0 and net.count("POST", "/upload/youtube/v3/videos") == 1  # never uploaded twice
    assert net.count("POST", "thumbnails/set") == 1
    listed = client.get("/api/publish/jobs").text
    assert "session-1" not in listed and "acc-SECRET" not in listed


def test_platform_failure_is_isolated_and_retried(settings, client, net, video_job):
    from app.publish import service

    yt = _account(settings)
    fb = _account(settings, "facebook", "PAGE1", expires_in=10**9, refresh="", name="My Page")
    body = {"video_job_id": video_job, "title": "T", "approve": True,
            "targets": [{"account_id": yt["id"], "privacy": "private"}, {"account_id": fb["id"], "privacy": "DRAFT"}]}
    res = client.post("/api/publish/jobs", json=body).json()["results"]
    assert all(r["ok"] for r in res) and res[0]["job"]["status"] == "queued"
    _yt_ok(net)
    net.on("POST", "/PAGE1/video_reels", R(503, {"error": {"message": "temporarily unavailable"}}))
    service.tick(settings, "w1")
    jobs = {j["platform"]: j for j in service.list_jobs(settings)}
    assert jobs["youtube"]["status"] == "processing"
    assert jobs["facebook"]["status"] == "retry" and jobs["facebook"]["next_attempt_at"] > time.time()
    # permanent error -> failed, retry endpoint re-queues
    net.on("POST", "/PAGE1/video_reels", R(400, {"error": {"message": "(#200) permission missing"}}))
    service._update(settings, jobs["facebook"]["id"], next_attempt_at=0)
    service.tick(settings, "w1")
    f = service.get(settings, jobs["facebook"]["id"])
    assert f["status"] == "failed" and "permission" in f["error"]
    assert client.post(f"/api/publish/jobs/{f['id']}/retry").json()["status"] == "queued"


def test_facebook_three_step_upload(settings, net, video_job):
    from app.publish import service

    fb = _account(settings, "facebook", "PAGE1", expires_in=10**9, refresh="", name="Page")
    job, _ = service.create(settings, video_job_id=video_job, account_id=fb["id"], title="T", description="D", hashtags="#x",
                            privacy="PUBLISHED", approve=True)
    net.on("POST", "/PAGE1/video_reels", lambda url, **kw: R(200, {"video_id": "v9", "upload_url": "https://rupload.facebook.com/video-upload/v27.0/v9"}
                                                            if kw["data"]["upload_phase"] == "start" else {"success": True}))
    net.on("POST", "rupload.facebook.com", R(200, {"success": True}))
    net.on("GET", "/v9", R(200, {"status": {"video_status": "ready", "publishing_phase": {"status": "complete"}}}))
    service.tick(settings, "w")
    up = next(kw for m, u, kw in net.calls if "rupload" in u)
    assert up["headers"]["Authorization"].startswith("OAuth ") and up["headers"]["offset"] == "0"
    fin = [kw["data"] for m, u, kw in net.calls if "video_reels" in u][-1]
    assert fin["upload_phase"] == "finish" and fin["video_state"] == "PUBLISHED" and fin["video_id"] == "v9"
    service._update(settings, job["id"], next_attempt_at=0)
    service.tick(settings, "w")
    assert service.get(settings, job["id"])["status"] == "published"


def test_facebook_rejects_non_vertical(settings, video_job, media_dir):
    from app.publish import PublishError, service

    shutil.copyfile(media_dir / "plain.mp4", settings.jobs_dir / video_job / "out" / "reel.mp4")  # 480x270
    fb = _account(settings, "facebook", "PAGE1", expires_in=10**9, refresh="")
    with pytest.raises(PublishError, match="9:16"):
        service.create(settings, video_job_id=video_job, account_id=fb["id"], title="T", privacy="DRAFT")


def test_youtube_resume_after_crash(settings, net, video_job):
    from app.publish import service

    acc = _account(settings)
    job, _ = service.create(settings, video_job_id=video_job, account_id=acc["id"], title="T", privacy="private", approve=True)
    size = (settings.jobs_dir / video_job / "out" / "reel.mp4").stat().st_size
    service._update(settings, job["id"], status="uploading", locked_by="dead", locked_at=time.time() - 3600,
                    state={"session_url": "https://upload.example/s-old"})

    def put(url, **kw):
        if kw["headers"]["Content-Range"] == f"bytes */{size}":
            return R(308, None, {"Range": "bytes=0-99"})
        assert kw["headers"]["Content-Range"].startswith("bytes 100-")
        return R(201, {"id": "resumed"})

    net.on("PUT", "upload.example/s-old", put)
    service.tick(settings, "w2")
    assert service.get(settings, job["id"])["remote_id"] == "resumed" and net.count("POST", "/upload/youtube") == 0


def test_tiktok_rules_and_inbox_mode(settings, net, video_job):
    from app.publish import PublishError, service
    from app.publish.tiktok import chunk_plan

    assert chunk_plan(3 * 1024 * 1024) == (3 * 1024 * 1024, 1)
    assert chunk_plan(100 * 1024 * 1024) == (10 * 1024 * 1024, 10)
    tt = _account(settings, "tiktok", "oid", name="Sokha")
    with pytest.raises(PublishError, match="creator info"):
        service.create(settings, video_job_id=video_job, account_id=tt["id"], title="T", privacy="SELF_ONLY")
    ci = {"privacy_level_options": ["SELF_ONLY"], "max_video_post_duration_sec": 600}
    with pytest.raises(PublishError, match="Music Usage"):
        service.create(settings, video_job_id=video_job, account_id=tt["id"], title="T", privacy="SELF_ONLY", options={"creator_info": ci})
    with pytest.raises(PublishError, match="privacy must be one of"):
        service.create(settings, video_job_id=video_job, account_id=tt["id"], title="T", privacy="PUBLIC_TO_EVERYONE",
                       options={"creator_info": ci, "music_consent": True})
    job, _ = service.create(settings, video_job_id=video_job, account_id=tt["id"], title="T", options={"tiktok_mode": "inbox"},
                            approve=True)
    net.on("POST", "/post/publish/inbox/video/init/", R(200, {"data": {"publish_id": "p1", "upload_url": "https://up.tiktok/1"},
                                                              "error": {"code": "ok"}}))
    net.on("PUT", "up.tiktok/1", R(201, {}))
    net.on("POST", "/post/publish/status/fetch/", R(200, {"data": {"status": "SEND_TO_USER_INBOX"}, "error": {"code": "ok"}}))
    service.tick(settings, "w")
    put = next(kw for m, u, kw in net.calls if m == "PUT")
    assert put["headers"]["Content-Range"].startswith("bytes 0-") and put["headers"]["Content-Type"] == "video/mp4"
    service._update(settings, job["id"], next_attempt_at=0)
    service.tick(settings, "w")
    assert service.get(settings, job["id"])["status"] == "sent_to_inbox"


def test_tiktok_direct_post_body(settings, net, video_job):
    from app.publish import service

    tt = _account(settings, "tiktok", "oid", name="Sokha")
    ci = {"privacy_level_options": ["SELF_ONLY", "MUTUAL_FOLLOW_FRIENDS"], "comment_disabled": False}
    job, _ = service.create(settings, video_job_id=video_job, account_id=tt["id"], title="Angkor", hashtags="#angkor",
                            privacy="SELF_ONLY", options={"creator_info": ci, "music_consent": True, "disable_comment": False},
                            approve=True)
    net.on("POST", "/post/publish/video/init/", R(200, {"data": {"publish_id": "p2", "upload_url": "https://up.tiktok/2"}, "error": {"code": "ok"}}))
    net.on("PUT", "up.tiktok/2", R(201, {}))
    service.tick(settings, "w")
    body = next(kw for m, u, kw in net.calls if "/video/init/" in u)["json"]
    assert body["post_info"]["privacy_level"] == "SELF_ONLY" and body["post_info"]["is_aigc"] is True
    assert body["post_info"]["disable_duet"] is True and body["post_info"]["disable_comment"] is False
    assert body["source_info"]["source"] == "FILE_UPLOAD" and body["source_info"]["total_chunk_count"] == 1


def test_cancel_before_upload(settings, client, video_job):
    acc = _account(settings)
    r = client.post("/api/publish/jobs", json={"video_job_id": video_job, "title": "T", "targets": [{"account_id": acc["id"], "privacy": "private"}]})
    pid = r.json()["results"][0]["job"]["id"]
    assert client.post(f"/api/publish/jobs/{pid}/cancel").json()["status"] == "cancelled"


# ------------------------------------------------------------------ topics + scheduler
def test_topics_offline_dedupe(settings):
    from app import topics

    a = topics.suggest(settings, "cambodian_history", "km", n=2, use_llm=False)
    assert a["source"] == "offline list" and len(a["topics"]) == 2
    topics.record(settings, a["topics"][0], category="cambodian_history", lang="km", source="test")
    b = topics.suggest(settings, "cambodian_history", "km", n=20, use_llm=False)
    assert a["topics"][0] not in b["topics"]
    meta = topics.metadata(settings, "How Angkor Wat was built", "Angkor Wat was built in the 12th century. More.", "en", use_llm=False)
    assert meta["title"] and "#reels" in meta["hashtags"] and meta["source"] == "template"


def test_scheduler_slots_dedupe_missed_and_limit(settings, monkeypatch):
    from app import scheduler

    z = ZoneInfo("Asia/Phnom_Penh")
    cfg = scheduler.ScheduleConfig(times=["07:00", "12:00", "19:00"], category="facts", lang="en", use_llm=False)
    sc = scheduler.save(settings, "Daily facts", cfg, enabled=True)
    day = datetime.now(z).date()
    at = datetime(day.year, day.month, day.day, 12, 0, tzinfo=z) - timedelta(minutes=30)  # 11:30
    s1 = scheduler.tick(settings, now=at.timestamp())
    # 07:00 is past its grace window? 11:30 - 07:00 = 4.5h > 2h -> missed; 12:00 within generation window -> started
    assert s1["started"] == 1 and s1["missed"] == 1
    assert scheduler.tick(settings, now=at.timestamp())["started"] == 0  # same slot never twice
    runs = scheduler.runs(settings)
    assert {r["status"] for r in runs} == {"missed", "generating"}
    gen = next(r for r in runs if r["status"] == "generating")
    assert gen["topic"] and gen["job_id"]
    monkeypatch.setenv("DAILY_VIDEO_LIMIT", "1")
    from app import config

    config.get_settings.cache_clear()
    s2 = config.get_settings()
    late = datetime(day.year, day.month, day.day, 18, 0, tzinfo=z)
    scheduler.tick(s2, now=late.timestamp())
    assert any(r["status"] == "skipped" for r in scheduler.runs(s2)) and sc["enabled"]


def test_scheduler_prepares_posts_awaiting_approval(settings, video_job, monkeypatch):
    from app import scheduler
    from app.db import session
    from app.publish import service

    from app.repository import JobRepo

    acc = _account(settings)
    JobRepo(settings).finish(video_job, ["reel.mp4"], {"storyboard": {"title": "Sky", "lang": "en", "source": "ollama", "scenes": [
        {"narration": "Sunlight is made of many colours. Air molecules scatter short blue waves far more than red ones, "
                      "so blue light reaches your eyes from every part of the sky. At sunset the light travels further and red wins."}]}})
    cfg = scheduler.ScheduleConfig(category="facts", lang="en", use_llm=False, targets=[{"account_id": acc["id"], "privacy": "private"}])
    sc = scheduler.save(settings, "S", cfg, enabled=True)
    with session(settings) as c:
        c.execute("INSERT INTO schedule_runs (id, schedule_id, slot_key, slot_at, topic, job_id, status, created_at, updated_at) "
                  "VALUES ('r1', ?, 'k', ?, 'Why the sky is blue', ?, 'generating', ?, ?)",
                  (sc["id"], time.time() + 3600, video_job, time.time(), time.time()))
    assert scheduler._advance(settings, time.time()) == 1
    jobs = service.list_jobs(settings)
    assert len(jobs) == 1 and jobs[0]["status"] == "awaiting_approval" and jobs[0]["title"] == "Why the sky is blue"
    assert scheduler.runs(settings)[0]["status"] == "ready"


def test_schedule_api_and_calendar(client):
    r = client.post("/api/schedules", json={"name": "Khmer history", "enabled": True, "config": {"times": ["19:00", "07:00"]}})
    assert r.status_code == 201 and r.json()["config"]["times"] == ["07:00", "19:00"]
    sid = r.json()["id"]
    assert client.post(f"/api/schedules/{sid}/pause").json()["enabled"] is False
    assert client.post(f"/api/schedules/{sid}/resume").json()["enabled"] is True
    bad = client.post("/api/schedules", json={"name": "x", "config": {"times": ["25:99"]}})
    assert bad.status_code == 422
    cal = client.get("/api/content-calendar?days=3").json()
    assert cal["timezone"] == "Asia/Phnom_Penh" and any(i["type"] == "planned" for i in cal["items"])
    lst = client.get("/api/schedules").json()
    assert lst["defaults"]["times"] == ["07:00", "12:00", "19:00"] and lst["defaults"]["per_day"] == 3


def test_schedule_rechecks_trial_after_approval(settings, client, net, video_job, monkeypatch):
    import secrets

    from fastapi.testclient import TestClient

    from app import entitlements
    from app.publish import service

    stamp = time.time()
    monkeypatch.setattr(entitlements, "now", lambda: stamp)
    member = TestClient(client.app, base_url="https://testserver", headers={"origin": "https://testserver", "x-tufu-session": "1"})
    password = secrets.token_urlsafe()
    data = dict(username="scheduler", full_name="Test Creator", email="scheduler@example.org", password=password, confirm=password, lang="en")
    for action in ("register", "login"):
        assert member.post("/api/auth/" + action, json=data).status_code == 200
    acc = _account(settings)
    body = {"video_job_id": video_job, "title": "Sunrise", "description": "Morning", "approve": True,
            "targets": [{"account_id": acc["id"], "privacy": "private"}]}
    job = member.post("/api/publish/jobs", json=body).json()["results"][0]["job"]
    assert job["status"] == "awaiting_approval"
    pid = job["id"]
    assert client.post(f"/api/publish/jobs/{pid}/approve").status_code == 200
    service._update(settings, pid, scheduled_at=stamp+3600)
    assert service.tick(settings, "w") == 0
    service._update(settings, pid, scheduled_at=stamp-1)
    stamp += 7 * 86400
    assert service.tick(settings, "w") == 1
    assert service.get(settings, pid)["error"] == "TRIAL_EXPIRED"
    assert not net.calls
