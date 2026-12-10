"""Optional LAN access password (STUDIO_ACCESS_TOKEN)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

TOKEN = "correct-horse-battery-staple"


@pytest.fixture()
def gated(settings, monkeypatch):
    from app import config
    from app.main import create_app

    monkeypatch.setenv("STUDIO_ACCESS_TOKEN", TOKEN)
    config.get_settings.cache_clear()
    with TestClient(create_app()) as c:
        yield c
    config.get_settings.cache_clear()


def test_no_token_means_no_gate(client):
    assert client.get("/api/jobs").status_code == 200
    r = client.get("/access", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/"


def test_gate_blocks_api_and_pages_but_not_health(gated):
    assert gated.get("/api/health").status_code == 200
    r = gated.get("/api/jobs")
    assert r.status_code == 401
    r = gated.get("/", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/access"
    r = gated.post("/api/assets")
    assert r.status_code == 401


def test_bearer_token(gated):
    assert gated.get("/api/jobs", headers={"Authorization": f"Bearer {TOKEN}"}).status_code == 200
    assert gated.get("/api/jobs", headers={"Authorization": "Bearer wrong-token-123"}).status_code == 401


def test_login_sets_cookie_without_the_token(gated):
    page = gated.get("/access")
    assert page.status_code == 200 and "password" in page.text
    bad = gated.post("/access", data={"token": "nope-nope-nope"}, follow_redirects=False)
    assert bad.status_code == 401
    ok = gated.post("/access", data={"token": TOKEN}, follow_redirects=False)
    assert ok.status_code == 303
    cookie = ok.cookies.get("tufu_access")
    assert cookie and TOKEN not in cookie
    assert "httponly" in ok.headers["set-cookie"].lower()
    assert gated.get("/api/jobs").status_code == 200  # TestClient keeps the cookie


def test_short_token_is_rejected_at_startup(monkeypatch, tmp_path):
    from app import config

    monkeypatch.setenv("DATA_DIR", str(tmp_path / "d"))
    monkeypatch.setenv("STUDIO_ACCESS_TOKEN", "short")
    config.get_settings.cache_clear()
    with pytest.raises(ValueError, match="at least 12"):
        config.get_settings()
    monkeypatch.delenv("STUDIO_ACCESS_TOKEN")
    config.get_settings.cache_clear()


def test_settings_repr_hides_token(settings, monkeypatch):
    from app import config

    monkeypatch.setenv("STUDIO_ACCESS_TOKEN", TOKEN)
    config.get_settings.cache_clear()
    try:
        assert TOKEN not in repr(config.get_settings())
    finally:
        config.get_settings.cache_clear()
