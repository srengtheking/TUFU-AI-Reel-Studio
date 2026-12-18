import secrets
import time

import pytest
from fastapi.testclient import TestClient

from app.auth import digest
from app.db import session
from app.main import create_app


@pytest.fixture
def browser(settings):
    with TestClient(create_app(), base_url="https://testserver", headers={"origin": "https://testserver", "x-tufu-session": "1"}) as c:
        yield c


def post(c, path, **body):
    return c.post("/api/auth/" + path, json=body)


def signup(browser, data, role="creator"):
    other = TestClient(browser.app, base_url="https://testserver", headers={"origin": "https://testserver", "x-tufu-session": "1"})
    return post(other, "register", **data, role=role)


def person(name):
    secret = secrets.token_urlsafe()
    return dict(username=name, password=secret, confirm=secret, email=name+"@example.org", full_name=name)


@pytest.fixture
def owner(settings, browser):
    proof = secrets.token_urlsafe()
    with session(settings) as db:
        db.execute("INSERT INTO studio_setup VALUES(?,?)", (digest(proof), time.time()+100))
    data = person("owner")
    assert post(browser, "setup", **data, proof="invalid").status_code == 403
    assert post(browser, "setup", **data, proof=proof).status_code == 200
    assert post(browser, "setup", **data, proof=proof).status_code == 409
    return data


def test_anonymous(browser):
    for path in ["/api/jobs", "/media/test", "/docs", "/api/auth/users"]:
        assert browser.get(path).status_code == 401
    assert browser.get("/api/auth/setup-status").json()["setup"]
    assert post(browser, "register", **person("visitor")).status_code == 403
    assert browser.get("/api/auth/google").status_code == 404
    assert browser.post("/api/auth/login", headers={"Origin": "https://evil.example"}, json={}).status_code == 403


def test_login(settings, browser, owner):
    old = browser.cookies["__Host-tufu"]
    assert post(browser, "logout").status_code == 200
    assert browser.get("/docs", headers={"cookie": "__Host-tufu="+old}).status_code == 401
    for name in ["unknown", "owner"]:
        assert post(browser, "login", username=name, password="wrong").status_code == 401
    response = post(browser, "login", username=owner["email"].upper(), password=owner["password"], remember=True)
    assert response.status_code == 200
    assert all(k in response.headers["set-cookie"] for k in ("HttpOnly", "Secure", "Max-Age=2592000"))
    assert len(browser.get("/api/auth/history").json()) >= 3
    with session(settings) as db:
        db.execute("UPDATE studio_sessions SET expires=0")
    assert browser.get("/api/jobs").status_code == 401
    assert post(browser, "login", **owner).status_code == 200
    assert post(browser, "change-password", current=owner["password"], **person("new")).status_code == 200
    assert browser.get("/api/jobs").status_code == 401


def test_users(browser, owner):
    creator = person("creator")
    assert signup(browser, creator).status_code == 200
    with TestClient(browser.app, base_url="https://testserver", headers={"origin": "https://testserver", "x-tufu-session": "1"}) as other:
        assert post(other, "login", **creator).status_code == 200
        assert other.get("/api/jobs").status_code == 200
        assert other.get("/api/settings").status_code == 403
        assert post(other, "users/1", enabled=False).status_code == 403
        assert post(browser, "users/2", enabled=False).status_code == 200
        assert other.get("/api/jobs").status_code == 401
        assert post(other, "login", **creator).status_code == 403
        code = post(browser, "users/2", enabled=True, role="viewer", reset=True).json()["code"]
        data = person("creator")
        assert post(other, "reset-password", proof=code, **data).status_code == 200
        assert post(other, "reset-password", proof=code, **data).status_code == 403
        assert post(other, "login", **data).status_code == 200
        assert other.post("/api/jobs").status_code == 403
        assert other.get("/api/jobs").status_code == 200
        assert post(browser, "users/2", role="admin").status_code == 403
        assert post(other, "login", **data).status_code == 200
        assert post(other, "users/1", reset=True).status_code == 403
        assert post(other, "register", role="super_admin", **person("test")).status_code == 403


def test_throttle(browser):
    for _ in range(8):
        assert post(browser, "login", username="nobody").status_code == 401
    assert post(browser, "login", username="nobody").status_code == 429


def test_creator_cannot_bypass_publishing_review(browser, owner, monkeypatch):
    from app.api_publish import service
    attrs = {}

    def record(settings, **kwargs):
        attrs.update(kwargs)
        return {}, True

    monkeypatch.setattr(service, "create", record)
    monkeypatch.setattr(service, "public", lambda job: job)
    creator = person("artist")
    assert signup(browser, creator).status_code == 200
    post(browser, "logout")
    assert post(browser, "login", **creator).status_code == 200
    data = {"video_job_id": "a"*32, "targets": [{"account_id": "c"*32}], "approve": True}
    assert browser.post("/api/publish/jobs", json=data).status_code == 201
    assert attrs["require_approval"] is True
    assert browser.post("/api/publish/jobs/123/approve").status_code == 403
    assert browser.post("/api/assistant/rights/confirm").status_code == 403


def test_restart_and_expired_reset(browser, owner, settings):
    with TestClient(create_app(), base_url="https://testserver", cookies=browser.cookies) as restarted:
        assert restarted.get("/api/auth/me").json()["user"]["username"] == owner["username"]
    assert signup(browser, person("reader"), "viewer").status_code == 200
    code = post(browser, "users/2", reset=True).json()["code"]
    with session(settings) as c:
        c.execute("UPDATE studio_users SET reset_until=0")
    assert post(browser, "reset-password", proof=code, **person("reader")).status_code == 403


def test_legacy_setup(settings, browser):
    import base64
    from app.auth import TLS
    TLS.mkdir()
    proof = secrets.token_urlsafe()
    header = "Basic " + base64.b64encode(("studio:" + proof).encode()).decode()
    (TLS / "studio.auth").write_text(digest(header))
    assert browser.get("/api/auth/me").json()["legacy"]
    assert post(browser, "setup", **person("admin"), proof=proof).status_code == 200
    assert not browser.get("/api/auth/me").json()["legacy"]


def test_licensed_signup(browser, owner, settings, monkeypatch):
    other = TestClient(browser.app, base_url="https://testserver", headers={"origin": "https://testserver", "x-tufu-session": "1"})
    guest = person("applicant")
    assert post(browser, "licenses", role="admin").status_code == 400
    assert post(other, "licenses").status_code == 401
    assert post(other, "license/activate", key="invalid").status_code == 401
    key = post(browser, "licenses").json()["key"]
    with session(settings) as c:
        assert c.execute("SELECT digest FROM studio_licenses").fetchone()[0] == digest(key)
    assert key not in browser.get("/api/auth/licenses").text
    monkeypatch.setenv("STUDIO_PUBLIC_REGISTRATION", "0")
    assert post(other, "register", **guest).status_code == 403
    monkeypatch.delenv("STUDIO_PUBLIC_REGISTRATION")
    assert post(other, "register", **owner).status_code == 409
    assert post(other, "register", **guest, role="super_admin").status_code == 200
    assert post(other, "login", **guest).json()["user"]["role"] == "creator"
    assert post(other, "licenses").status_code == 403
    assert other.get("/api/auth/licenses").status_code == 403
    assert post(other, "licenses/1/revoke").status_code == 403
    assert post(browser, "licenses/1/revoke").status_code == 200
    assert post(other, "license/activate", key=key).json()["detail"] == "LICENSE_REVOKED"
    assert other.get("/api/jobs").status_code == 200


def test_one_redemption_when_two_users_activate(browser, owner):
    from concurrent.futures import ThreadPoolExecutor
    key = post(browser, "licenses").json()["key"]

    def redeem(name):
        client = TestClient(browser.app, base_url="https://testserver", headers={"origin": "https://testserver", "x-tufu-session": "1"})
        user = person(name)
        assert post(client, "register", **user).status_code == 200
        assert post(client, "login", **user).status_code == 200
        return post(client, "license/activate", key=key).status_code

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(redeem, ["first", "second"])) == [200, 409]


def test_google_verified_link(browser, owner, monkeypatch):
    from urllib.parse import parse_qs, urlparse
    import httpx

    monkeypatch.setenv("STUDIO_GOOGLE_ID", "local-test.apps.googleusercontent.com")
    monkeypatch.setenv("STUDIO_GOOGLE_SECRET", secrets.token_urlsafe())
    monkeypatch.setenv("STUDIO_GOOGLE_CALLBACK", "https://testserver/api/auth/google/callback")

    async def provider(self, url, **kwargs):
        body = {"access_token": "fixture"} if "token" in url else {"sub": "123", "email": owner["email"], "email_verified": True}
        return httpx.Response(200, json=body, request=httpx.Request("GET", url))

    monkeypatch.setattr(httpx.AsyncClient, "post", provider)
    monkeypatch.setattr(httpx.AsyncClient, "get", provider)
    for _ in range(2):
        start = browser.get("/api/auth/google", follow_redirects=False)
        state = parse_qs(urlparse(start.headers["location"]).query)["state"][0]
        url = "/api/auth/google/callback?code=fixture&state=" + state
        assert browser.get(url, follow_redirects=False).headers["location"] == "/#/dashboard"
        assert browser.get(url, follow_redirects=False).headers["location"].endswith("error=google")
        assert browser.get("/api/auth/me").json()["user"]["username"] == owner["username"]
        post(browser, "logout")
