import secrets
import sqlite3
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from app import db, entitlements as ent
from app.auth import digest
from app.main import create_app
from app.worker import Worker

HEADERS = {"origin": "https://testserver", "x-tufu-session": "1"}


def utc(day):
    return datetime.fromisoformat(day + "T03:04:05+00:00").timestamp()


@pytest.fixture()
def clock(monkeypatch):
    t = [utc("2024-01-24")]
    monkeypatch.setattr(ent, "now", lambda: t[0])
    return t


def call(c, path, **body):
    return c.post("/api/" + path, headers=HEADERS, json=body)


def make_key(c, duration="DAILY", role="creator"):
    result = call(c, "admin/licenses/generate", duration=duration, role=role)
    assert result.status_code == 201
    return result.json()["keys"][0]


def state(member):
    return member.get("/api/auth/subscription").json()


def activate(c, key, **kwargs):
    return call(c, "auth/license/activate", key=key, **kwargs)


def identity():
    password = secrets.token_urlsafe()
    return dict(username="member", full_name="First Member", email="trial@example.org", password=password, confirm=password, lang="km")


@pytest.fixture
def member(client, clock):
    m = TestClient(client.app, base_url="https://testserver", headers=HEADERS)
    data = identity()
    assert call(m, "auth/register", **data, role="admin").status_code == 200
    m.temp_credentials = data
    clock[0] += 10
    user = call(m, "auth/login", **data).json()["user"]
    assert user["role"] == "creator" and user["lang"] == "km"
    return m


def test_trial_boundary_and_restart(clock, client, member, settings):
    st = state(member)
    assert st["trial_started"] == utc("2024-01-24")
    assert st["trial_expires"] == utc("2024-01-31") and st["production"]
    assert state(client)["status"] == "UNLIMITED_OWNER"
    assert member.get("/api/admin/licenses").status_code == 403
    clock[0] = st["trial_expires"] - 1
    assert state(member)["status"] == "TRIAL_ACTIVE"
    with db.session(settings) as c:
        ent.start_trial(c, 2)
    call(member, "auth/logout")
    clock[0] += 1
    with TestClient(create_app(), base_url="https://testserver", headers=HEADERS) as fresh:
        assert call(fresh, "auth/login", **member.temp_credentials).status_code == 200
        assert state(fresh)["status"] == "TRIAL_EXPIRED"
        for path in ("jobs", "assistant/translate", "publish/jobs", "video/generate", "assistant/chat", "tts/preview"):
            assert call(fresh, path).json()["code"] == "TRIAL_EXPIRED"
        assert fresh.get("/api/jobs").status_code == 200
        assert fresh.get("/api/anime/search").status_code == 403
        new = identity()
        assert call(fresh, "auth/change-password", **new, current=member.temp_credentials["password"]).status_code == 200
        assert call(fresh, "auth/login", **new).status_code == 200
        assert state(fresh)["trial_expires"] == st["trial_expires"]
    assert state(client)["production"]


@pytest.mark.parametrize(("plan", "expected"), [
    ("DAILY", "2024-02-01"), ("WEEKLY", "2024-02-07"), ("MONTHLY", "2024-02-29"), ("YEARLY", "2025-01-31")])
def test_early_activation(clock, client, member, plan, expected):
    key = make_key(client, plan)
    clock[0] += 86400
    preview = call(member, "auth/license/preview", key=key).json()
    assert preview["expires"] == utc(expected)
    assert activate(member, key, expected=1).status_code == 409
    assert activate(member, key, expected=preview["effective"]).status_code == 200
    assert activate(member, key).json()["detail"] == "LICENSE_ALREADY_USED"
    sub = state(member)
    assert sub["status"] == "TRIAL_ACTIVE" and sub["through"] == utc(expected)
    assert sub["history"][0]["redeemed"] == clock[0]
    assert sub["history"][0]["effective"] == utc("2024-01-31")
    clock[0] = utc("2024-01-31")
    assert state(member)["status"] == "LICENSE_ACTIVE"
    clock[0] = utc(expected)
    assert state(member)["status"] == "LICENSE_EXPIRED"
    assert activate(member, key).json()["detail"] == "LICENSE_EXPIRED"
    late = make_key(client, "MONTHLY")
    clock[0] = utc("2025-12-25")
    assert activate(member, late).json()["expires"] == utc("2026-01-25")


def test_renew_revoke_and_disable(clock, client, member):
    assert ent.end_of(utc("2024-02-29"), "YEARLY") == utc("2025-02-28")
    assert ent.end_of(utc("2023-01-31"), "MONTHLY") == utc("2023-02-28")
    keys = call(client, "admin/licenses/generate", duration="WEEKLY", count=3, note="Batch A").json()["keys"]
    clock[0] = utc("2024-02-29")
    assert activate(member, keys[0]).json()["expires"] == utc("2024-03-07")
    assert activate(member, keys[1]).json()["expires"] == utc("2024-03-14")
    assert call(client, "admin/licenses/revoke", id=1).status_code == 200
    assert state(member)["through"] == utc("2024-03-07") and state(member)["production"]
    assert call(client, "admin/licenses/revoke", id=2).status_code == 200
    assert state(member)["status"] == "LICENSE_REVOKED"
    assert member.get("/api/jobs").status_code == 200
    assert activate(member, keys[2]).status_code == 200
    listing = client.get("/api/admin/licenses").json()
    assert listing["counts"]["REVOKED"] == 2 and listing["counts"]["ACTIVE"] == 1
    assert keys[0] not in str(listing)
    assert call(client, "auth/users/2", enabled=False).status_code == 200
    assert client.get("/api/admin/subscriptions").json()[1]["status"] == "ACCOUNT_DISABLED" or any(
        u["status"] == "ACCOUNT_DISABLED" for u in client.get("/api/admin/subscriptions").json())
    assert member.get("/api/jobs").status_code == 401
    assert call(member, "auth/login", **member.temp_credentials).json()["detail"] == "ACCOUNT_DISABLED"


def test_notifications_and_contact(clock, member, client):
    end = state(member)["trial_expires"]
    for offset, event in [(259200, "THREE_DAYS"), (86400, "ONE_DAY"), (3600, "ONE_HOUR"), (0, "TRIAL_EXPIRED")]:
        clock[0] = end - offset
        notices = state(member)["notices"]
        assert [n["event"] for n in notices] == [event]
        assert state(member)["notices"] == notices
        call(member, "auth/subscription/read", through=notices[0]["id"])
        assert not state(member)["notices"]
    assert call(member, "auth/subscription/contact").status_code == 200
    assert client.get("/api/admin/subscriptions").json()[0]["requested"] == clock[0]
    assert call(client, "admin/subscriptions/resolve", id=2).status_code == 200


def test_viewer_and_switches(clock, member, client, monkeypatch):
    clock[0] = state(member)["trial_expires"]
    key = make_key(client, role="viewer")
    monkeypatch.setenv("STUDIO_LICENSE_ACTIVATION_ENABLED", "0")
    assert activate(member, key).status_code == 403
    monkeypatch.delenv("STUDIO_LICENSE_ACTIVATION_ENABLED")
    assert activate(member, key).status_code == 200
    assert state(member)["role"] == "creator" and state(member)["access_role"] == "viewer"
    assert call(member, "jobs").status_code == 403
    assert member.get("/api/jobs").status_code == 200


def test_worker_recheck(clock, member, settings, monkeypatch):
    data = {"mode": "text", "topic": "Trial", "seconds": 5, "lang": "en", "generate": "false", "narrate": "false"}
    result = member.post("/api/jobs", data=data)
    assert result.status_code == 202, result.text
    worker = Worker(settings)
    jid = result.json()["id"]
    assert worker.repo.get(jid)["studio_user_id"] == 2
    clock[0] = state(member)["trial_expires"]
    monkeypatch.setattr("app.worker.handle", lambda ctx: pytest.fail("expired work started"))
    assert worker.run_once()
    assert worker.repo.get(jid)["error"] == "TRIAL_EXPIRED"


def test_legacy_v30(settings, tmp_path, monkeypatch, clock):
    from dataclasses import replace
    original = db.MIGRATIONS
    old = replace(settings, data_dir=tmp_path)
    monkeypatch.setattr(db, "MIGRATIONS", original[:30])
    db.migrate(old)
    with db.session(old) as c:
        for uid, role in [(1,"super_admin"), (2,"creator")]:
            c.execute("INSERT INTO studio_users VALUES(?,?,?,?,?,?,1,?,NULL,NULL,NULL,?)",
                      (uid, str(uid), str(uid), str(uid), "en", role, "fixture", clock[0]))
        c.execute("INSERT INTO studio_licenses VALUES(1,?,?,?,1,?,2,?,NULL)", (digest("used"),"used","creator",clock[0],clock[0]))
        c.execute("INSERT INTO studio_licenses VALUES(2,?,?,?,1,?,NULL,NULL,NULL)", (digest("unused"),"unused","creator",clock[0]))
    monkeypatch.setattr(db, "MIGRATIONS", original)
    assert db.migrate(old) >= 31
    with sqlite3.connect(next(tmp_path.glob("before-subscriptions-v31-*.sqlite"))) as backup:
        assert backup.execute("pragma user_version").fetchone()[0] == 30
    with db.session(old) as c:
        assert ent.account(c, 2, utc("2099-01-01"))["legacy"]
        assert c.execute("SELECT duration FROM studio_licenses WHERE user_id IS NULL").fetchone()[0] == "LIFETIME"
        assert not c.execute("pragma foreign_key_check").fetchall()


def test_closed_registration_and_no_trial(client, clock, monkeypatch):
    m = TestClient(client.app, base_url="https://testserver", headers=HEADERS)
    data = identity()
    monkeypatch.delenv("STUDIO_PUBLIC_REGISTRATION", raising=False)
    monkeypatch.setenv("STUDIO_LICENSE_REGISTRATION", "0")
    assert call(m, "auth/register", **data).status_code == 403
    monkeypatch.setenv("STUDIO_PUBLIC_REGISTRATION", "1")
    monkeypatch.setenv("STUDIO_FREE_TRIAL_ENABLED", "0")
    assert call(m, "auth/register", **data).status_code == 200
    assert call(m, "auth/login", **data).status_code == 200
    monkeypatch.setenv("STUDIO_FREE_TRIAL_ENABLED", "1")
    assert not state(m)["active"]
    assert activate(m, make_key(client)).status_code == 200
    assert state(m)["production"]
