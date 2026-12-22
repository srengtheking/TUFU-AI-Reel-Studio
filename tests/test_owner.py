"""No login: the studio only answers on this computer, and only to its own pages."""
import pytest
from fastapi.testclient import TestClient

from app.db import session
from app.main import create_app
from app.owner import owner_id


@pytest.fixture
def app(settings):
    with TestClient(create_app(), base_url="http://localhost:8090") as c:
        yield c.app


def visit(app, url="http://localhost:8090", **headers):
    return TestClient(app, base_url=url, headers=headers)


def test_it_opens_directly_on_this_computer(app):
    for url in ("http://localhost:8090", "http://127.0.0.1:8090", "http://[::1]:8090", "https://localhost:8090"):
        reply = visit(app, url).get("/api/jobs")
        assert reply.status_code == 200 and reply.headers["cache-control"] == "private, no-store"
    for old in ("auth/me", "auth/login", "auth/users", "auth/google", "admin/licenses"):
        assert visit(app).get("/api/" + old).status_code == 404


def test_other_computers_get_nothing(app, monkeypatch):
    for path in ("/", "/api/jobs", "/api/health", "/media/x/y.mp4", "/docs"):
        assert visit(app, "http://studio.lan:8090").get(path).status_code == 403
        assert visit(app, "https://192.168.1.5:8090").get(path).status_code == 403
    monkeypatch.setenv("STUDIO_BIND", "0.0.0.0")  # a forged "localhost" address must not help when the port is open
    assert visit(app).get("/api/jobs").status_code == 403


def test_other_websites_cannot_change_anything(app):
    body = {"name": "x"}
    assert visit(app).post("/api/schedules", json=body).status_code == 403
    assert visit(app, origin="https://evil.example").post("/api/schedules", json=body).status_code == 403
    assert visit(app, origin="http://localhost:8090", **{"sec-fetch-site": "cross-site"}).post("/api/schedules", json=body).status_code == 403
    assert visit(app, origin="http://localhost:8090").post("/api/schedules", json=body).status_code != 403


def test_the_existing_owner_is_kept_and_a_fresh_studio_gets_one(settings, app):
    first = owner_id(settings)
    assert owner_id(settings) == first
    add = "INSERT INTO studio_users(username,email,full_name,lang,role,enabled,password_hash,created) VALUES(?,?,?,'en',?,1,'x',0)"
    with session(settings) as db:
        db.execute(add, ("member", "m", "M", "creator"))
        assert db.execute("SELECT COUNT(*) FROM studio_users WHERE role='super_admin'").fetchone()[0] == 1
    assert owner_id(settings) == first
