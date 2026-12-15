# ruff: noqa: F811 - pytest fixtures imported from test_publish
"""Telegram bot + publishing approvals. Telegram is replaced by a fake client (or httpx.MockTransport); the database,
approval logic, publishing gate and FFmpeg video are real. Nothing is sent to Telegram or any platform."""

from __future__ import annotations

import dataclasses
import json
import logging
import time

import httpx
import pytest

from tests.test_publish import _account, vertical, video_job  # noqa: F401 - fixtures

TOKEN = "123456789:AAH" + "x" * 32
ADMIN, CHAT, STRANGER = "1001", "1001", "2002"


class FakeClient:
    def __init__(self) -> None:
        self.sent: list[tuple[str, dict]] = []
        self.answers: list[tuple[str, str]] = []
        self.next_id = 100
        self.fail: Exception | None = None

    def _rec(self, kind: str, **kw) -> dict:  # noqa: ANN003
        if self.fail:
            raise self.fail
        self.next_id += 1
        self.sent.append((kind, kw))
        return {"message_id": self.next_id}

    def send_message(self, chat_id, text, keyboard=None, reply_to=None):  # noqa: ANN001
        return self._rec("message", chat_id=chat_id, text=text, keyboard=keyboard)

    def send_video(self, chat_id, path, caption="", thumb=None, info=None):  # noqa: ANN001
        return self._rec("video", chat_id=chat_id, path=str(path), caption=caption)

    def send_photo(self, chat_id, path, caption="", keyboard=None):  # noqa: ANN001
        return self._rec("photo", chat_id=chat_id, path=str(path), keyboard=keyboard)

    def answer_callback(self, cid, text="", alert=False):  # noqa: ANN001
        self.answers.append((cid, text))

    def edit_keyboard(self, chat_id, message_id, keyboard):  # noqa: ANN001
        self.sent.append(("edit", {"keyboard": keyboard}))

    def texts(self) -> list[str]:
        return [kw["text"] for k, kw in self.sent if k == "message"]

    def button(self, label_part: str) -> str:
        for k, kw in reversed(self.sent):
            for row in (kw.get("keyboard") or []) if k in ("message", "photo", "edit") else []:
                for b in row:
                    if label_part in b["text"]:
                        return b["callback_data"]
        raise AssertionError(f"no button {label_part!r}")


_uid = [1000]


def msg(text: str, user: str = ADMIN, chat: str = CHAT, reply_to: int | None = None) -> dict:
    _uid[0] += 1
    m = {"message_id": _uid[0], "from": {"id": int(user), "first_name": "Owner"}, "chat": {"id": int(chat), "type": "private"}, "text": text}
    if reply_to:
        m["reply_to_message"] = {"message_id": reply_to}
    return {"update_id": _uid[0], "message": m}


def press(data: str, user: str = ADMIN, chat: str = CHAT) -> dict:
    _uid[0] += 1
    return {"update_id": _uid[0], "callback_query": {"id": f"q{_uid[0]}", "from": {"id": int(user)}, "data": data,
                                                       "message": {"message_id": 5, "chat": {"id": int(chat)}}}}


@pytest.fixture()
def bot(settings):
    """Bot enabled with a saved token and one paired owner."""
    from app import vault
    from app.telegram import config as tgconfig

    vault.set_value(settings, "TELEGRAM_BOT_TOKEN", TOKEN, secret=True)
    cfg = tgconfig.load(settings)
    cfg.enabled = True
    tgconfig.save(settings, cfg)
    tgconfig.add_user(settings, ADMIN, CHAT, "Owner")
    return FakeClient()


def _post(settings, video_job, acc, **kw):  # noqa: ANN001
    from app.publish import service

    j, _ = service.create(settings, video_job_id=video_job, account_id=acc["id"], title=kw.get("title", "Angkor sunrise"),
                          description="Sunrise over Angkor Wat.", hashtags="#angkor", privacy="DRAFT" if acc["platform"] == "facebook" else "private")
    return j


def _deliver(settings, client):  # noqa: ANN001
    from app.db import session
    from app.telegram import outbox

    with session(settings) as c:
        c.execute("UPDATE tg_outbox SET next_at=0 WHERE status='pending'")
    return outbox.send_due(settings, client)


def _handle(settings, client, upd):  # noqa: ANN001
    from app.telegram import handlers

    r = handlers.handle_update(settings, client, upd)
    from app.telegram.handlers import _slow

    with _slow:  # wait for background work started by the update
        pass
    time.sleep(0.05)
    with _slow:
        pass
    return r


# ------------------------------------------------------------------ token, pairing, authorization
def test_token_is_masked_and_never_returned(client, settings):
    r = client.put("/api/telegram/token", json={"token": "not a token at all 123"})
    assert r.status_code == 400
    r = client.put("/api/telegram/token", json={"token": TOKEN})
    assert r.status_code == 200
    body = json.dumps(client.get("/api/telegram").json())
    assert TOKEN not in body and TOKEN[-32:] not in body and r.json()["token"]["masked"].startswith("123456789:")
    from app import vault
    from app.telegram import client as _client  # noqa: F401 - installs the httpx log filter

    assert TOKEN not in vault.redact(settings, f"POST https://api.telegram.org/bot{TOKEN}/getUpdates failed")
    rec = logging.LogRecord("httpx", logging.INFO, "", 0, "HTTP Request: %s", (f"https://api.telegram.org/bot{TOKEN}/getMe",), None)
    for f in logging.getLogger("httpx").filters:
        f.filter(rec)
    assert TOKEN not in rec.getMessage()
    assert client.delete("/api/telegram/token").json()["token"]["configured"] is False


def test_client_errors_do_not_leak_token():
    from app.telegram.client import Client, TelegramError

    def handler(req: httpx.Request) -> httpx.Response:
        assert TOKEN in str(req.url)
        return httpx.Response(401, json={"ok": False, "description": f"Unauthorized bot{TOKEN}"})
    c = Client(TOKEN, transport=httpx.MockTransport(handler))
    with pytest.raises(TelegramError) as e:
        c.get_me()
    assert e.value.unauthorized and TOKEN not in str(e.value)

    def boom(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"cannot reach {req.url}")
    c2 = Client(TOKEN, transport=httpx.MockTransport(boom))
    with pytest.raises(TelegramError) as e2:
        c2.get_updates(None, timeout=1)
    assert e2.value.transient and TOKEN not in str(e2.value)


def test_pairing_and_unauthorized_users(client, settings):
    from app import vault
    from app.telegram import config as tgconfig

    vault.set_value(settings, "TELEGRAM_BOT_TOKEN", TOKEN, secret=True)
    fake = FakeClient()
    assert _handle(settings, fake, msg("/pending", user=STRANGER, chat=STRANGER)) == "unauthorized"
    assert _handle(settings, fake, msg("/pending", user=STRANGER, chat=STRANGER)) == "unauthorized"
    assert len(fake.texts()) == 1  # told once, not spammed
    assert _handle(settings, fake, msg("/start WRONGCODE", user=STRANGER, chat=STRANGER)) == "bad_code"
    code = client.post("/api/telegram/pairing").json()["code"]
    assert _handle(settings, fake, msg(f"/start {code}")) == "paired"
    assert tgconfig.authorized(settings, ADMIN, CHAT) and not tgconfig.authorized(settings, ADMIN, "999")
    assert _handle(settings, fake, msg(f"/start {code}", user=STRANGER, chat=STRANGER)) == "bad_code"  # one use only
    upd = msg("/help")
    assert _handle(settings, fake, upd) == "command:help"
    assert _handle(settings, fake, upd) == "duplicate"  # re-delivered update is ignored
    assert _handle(settings, fake, press("t:whatever", user=STRANGER, chat=CHAT)) == "unauthorized"


def test_pairing_with_bare_code_and_hint(client, settings):
    from app import vault
    from app.telegram import config as tgconfig

    vault.set_value(settings, "TELEGRAM_BOT_TOKEN", TOKEN, secret=True)
    fake = FakeClient()
    code = client.post("/api/telegram/pairing").json()["code"]
    assert _handle(settings, fake, msg("hello")) == "pair_hint"  # private chat answered while a code waits
    assert "Not paired yet" in fake.texts()[-1]
    assert _handle(settings, fake, msg(code.lower())) == "paired"  # the code alone works
    assert tgconfig.authorized(settings, ADMIN, CHAT)
    assert _handle(settings, fake, msg("ABCD2345", user=STRANGER, chat=STRANGER)) == "unauthorized"  # no code pending


# ------------------------------------------------------------------ approval flow
def test_preview_and_approve_from_telegram(settings, bot, video_job):
    from app import approvals
    from app.publish import service

    acc = _account(settings)
    j = _post(settings, video_job, acc)
    assert j["status"] == "awaiting_approval"
    assert _deliver(settings, bot) == 1
    kinds = [k for k, _ in bot.sent]
    assert kinds == ["video", "message"]
    card = bot.texts()[-1]
    assert "Angkor sunrise" in card and "#angkor" in card and "720×1280" in card and "Quality control" in card and "YouTube" in card and "WAITING_APPROVAL" in card
    data = bot.button("Approve all")
    assert _handle(settings, bot, press(data)) == "action:approve"
    assert service.get(settings, j["id"])["status"] == "queued"
    aid = approvals.list_requests(settings)[0]["id"]
    st = approvals.status(settings, aid)
    assert st["status"] == approvals.APPROVED and st["targets"][0]["approved_by"] == f"telegram:{ADMIN}"
    dec = [d for d in approvals.decisions(settings, aid) if d["action"] == "approve"][0]
    assert dec["content_hash"] and dec["fingerprint"] and dec["revision_id"] == st["revision_id"]
    assert _handle(settings, bot, press(data)) == "stale"  # replayed callback
    assert approvals.verify(settings, service.get(settings, j["id"])) == (True, "")


def test_platform_specific_approval_and_web_sync(client, settings, bot, video_job):
    from app import approvals
    from app.publish import service

    yt, fb = _account(settings), _account(settings, platform="facebook", remote="P1", name="My page")
    p1, p2 = _post(settings, video_job, yt), _post(settings, video_job, fb)
    _deliver(settings, bot)
    assert len([k for k, _ in bot.sent if k == "video"]) == 1  # one message for both accounts
    assert _handle(settings, bot, press(bot.button("✅ YouTube"))) == "action:approve_platform"
    aid = approvals.list_requests(settings)[0]["id"]
    assert approvals.status(settings, aid)["status"] == approvals.PARTIAL
    assert service.get(settings, p2["id"])["status"] == "awaiting_approval"
    r = client.post(f"/api/publish/jobs/{p2['id']}/approve")  # the web approves the other one: same request
    assert r.status_code == 200 and approvals.status(settings, aid)["status"] == approvals.APPROVED
    assert {t["approved_by"] for t in approvals.status(settings, aid)["targets"]} == {f"telegram:{ADMIN}", "web"}
    assert service.get(settings, p1["id"])["status"] == "queued"


@pytest.mark.parametrize("first", ["published", "draft", "failed", "queued"])
def test_second_platform_can_still_be_approved_after_the_first_was_posted(settings, video_job, first):  # noqa: ANN001
    from app import approvals
    from app.publish import service

    yt, fb = _account(settings), _account(settings, platform="facebook", remote="P1", name="My page")
    p1, p2 = _post(settings, video_job, yt), _post(settings, video_job, fb)
    aid = approvals.list_requests(settings)[0]["id"]
    approvals.approve(settings, aid, "web", platform="youtube")
    if first != "queued":
        service._update(settings, p1["id"], status=first)
    approvals.sync(settings, aid)
    assert approvals.status(settings, aid)["status"] == approvals.PARTIAL
    approvals.approve(settings, aid, "web", platform="facebook")
    assert service.get(settings, p2["id"])["status"] == "queued"


@pytest.mark.parametrize(("posts", "expected"), [
    (("published", "published"), "PUBLISHED"), (("published", "draft"), "PARTIALLY_PUBLISHED"), (("sent_to_inbox", "draft"), "DELIVERED"),
    (("scheduled", "scheduled"), "DELIVERED"), (("draft", "failed"), "DELIVERED"), (("published", "failed"), "PARTIALLY_PUBLISHED")])
def test_published_means_public(settings, video_job, posts, expected):  # noqa: ANN001
    """A Facebook draft, a TikTok inbox upload or a post scheduled on the platform is delivered, not published."""
    from app import approvals
    from app.publish import service

    ids = [_post(settings, video_job, a)["id"] for a in (_account(settings), _account(settings, platform="facebook", remote="P1", name="My page"))]
    aid = approvals.list_requests(settings)[0]["id"]
    approvals.approve(settings, aid, "web")
    for pid, st in zip(ids, posts, strict=True):
        service._update(settings, pid, status=st)
    assert approvals.sync(settings, aid) == expected


def test_edit_invalidates_approval_and_old_buttons(settings, bot, video_job):
    from app import approvals
    from app.publish import service

    j = _post(settings, video_job, _account(settings))
    _deliver(settings, bot)
    old_approve = bot.button("Approve all")
    aid = approvals.list_requests(settings)[0]["id"]
    approvals.approve(settings, aid, "web")
    assert _handle(settings, bot, press(bot.button("Title"))) == "action:edit"
    assert _handle(settings, bot, msg("ប្រាសាទអង្គរវត្ត ពេលព្រឹក")) == "input:title"  # Khmer title kept intact
    post = service.get(settings, j["id"])
    assert post["title"] == "ប្រាសាទអង្គរវត្ត ពេលព្រឹក" and post["status"] == "awaiting_approval"
    st = approvals.status(settings, aid)
    assert st["status"] == approvals.WAITING and st["meta_rev"] == 2 and st["targets"][0]["approval"] == "pending"
    assert _handle(settings, bot, press(old_approve)) == "refused:approve"  # made for the old title: refused
    assert service.get(settings, j["id"])["status"] == "awaiting_approval"
    _deliver(settings, bot)
    assert "ប្រាសាទអង្គរវត្ត ពេលព្រឹក" in bot.texts()[-1]
    assert [k for k, _ in bot.sent].count("video") == 1  # metadata change: new card, the video is not sent again
    assert _handle(settings, bot, press(bot.button("Approve all"))) == "action:approve"
    assert service.get(settings, j["id"])["status"] == "queued"


def test_publish_gate_blocks_unapproved_or_changed_posts(settings, bot, video_job, monkeypatch):
    from app import approvals
    from app.db import session
    from app.publish import base, service

    calls = []

    class Stub:
        label = "YouTube"

        def validate(self, info, job):  # noqa: ANN001
            return []

        def publish(self, ctx):  # noqa: ANN001
            calls.append(ctx.job["id"])
            return base.Outcome("published", "UP1", "https://youtu.be/x", "ok")
    monkeypatch.setattr(service, "platform", lambda s, name: Stub())
    acc = _account(settings)
    j = _post(settings, video_job, acc)
    with session(settings) as c:  # approved behind the approval system's back
        c.execute("UPDATE publish_jobs SET status='queued', approved_at=? WHERE id=?", (time.time() + 5, j["id"]))
    service.process(settings, service.claim(settings, "w1"))
    assert calls == [] and service.get(settings, j["id"])["status"] == "awaiting_approval"
    aid = approvals.list_requests(settings)[0]["id"]
    approvals.approve(settings, aid, f"telegram:{ADMIN}")
    with session(settings) as c:  # changed after approval, outside the approval system
        c.execute("UPDATE publish_jobs SET title='Something else' WHERE id=?", (j["id"],))
    service.process(settings, service.claim(settings, "w1"))
    assert calls == [] and "changed after approval" in service.get(settings, j["id"])["message"]
    aid2 = approvals.list_requests(settings)[0]["id"]
    approvals.approve(settings, aid2, "web")
    service.process(settings, service.claim(settings, "w1"))
    done = service.get(settings, j["id"])
    assert calls == [j["id"]] and done["status"] == "published", done["error"]
    approvals.tick(settings)
    _deliver(settings, bot)
    assert any("https://youtu.be/x" in t for t in bot.texts())  # publishing result with the link


def _set_channel(settings, ch: str) -> None:  # noqa: ANN001
    from app.telegram import config as tgconfig

    cfg = tgconfig.load(settings)
    cfg.approval_channel = ch
    tgconfig.save(settings, cfg)


def test_telegram_only_channel_blocks_web_and_outage(settings, bot, video_job, monkeypatch):
    from app import approvals
    from app.publish import base, service
    from app.telegram import runner

    calls = []

    class Stub:
        label = "YouTube"

        def validate(self, info, job):  # noqa: ANN001
            return []

        def publish(self, ctx):  # noqa: ANN001
            calls.append(ctx.job["id"])
            return base.Outcome("published", "UP1", "https://youtu.be/x", "ok")
    monkeypatch.setattr(service, "platform", lambda s, name: Stub())
    _set_channel(settings, "TELEGRAM_ONLY")
    acc = _account(settings)
    direct, _ = service.create(settings, video_job_id=video_job, account_id=acc["id"], title="Direct", privacy="private", approve=True,
                               actor="web")
    assert direct["status"] == "awaiting_approval" and "TELEGRAM_ONLY" in direct["message"]  # web cannot approve at creation
    aid = approvals.list_requests(settings)[0]["id"]
    with pytest.raises(approvals.ApprovalError, match="TELEGRAM_ONLY"):
        approvals.approve(settings, aid, "web")
    with pytest.raises(approvals.ApprovalError, match="not paired"):
        approvals.approve(settings, aid, "telegram:424242")  # a Telegram user who is not paired
    approvals.approve(settings, aid, f"telegram:{ADMIN}")
    assert service.get(settings, direct["id"])["status"] == "queued"
    runner.set_status(settings, state="offline", last_ok=time.time() - 3600)  # Telegram outage
    service.process(settings, service.claim(settings, "w1"))
    j = service.get(settings, direct["id"])
    assert calls == [] and j["status"] == "retry" and "cannot reach Telegram" in j["message"]
    runner.set_status(settings, state="connected", last_ok=time.time())
    from app.db import session

    with session(settings) as c:
        c.execute("UPDATE publish_jobs SET next_attempt_at=0 WHERE id=?", (direct["id"],))
    service.process(settings, service.claim(settings, "w1"))
    assert calls == [direct["id"]]  # the Telegram approval stayed valid through the outage


def test_web_approval_refused_at_upload_when_channel_switches(settings, bot, video_job):
    from app import approvals
    from app.publish import service
    from app.telegram import runner

    acc = _account(settings)
    j = _post(settings, video_job, acc)
    approvals.approve(settings, approvals.list_requests(settings)[0]["id"], "web")  # allowed under TELEGRAM_OR_WEB
    _set_channel(settings, "TELEGRAM_ONLY")
    runner.set_status(settings, state="connected", last_ok=time.time())
    gate_ok, why = approvals.verify(settings, service.get(settings, j["id"]))
    assert not gate_ok and "TELEGRAM_ONLY" in why
    _set_channel(settings, "WEB_ONLY")
    approvals.refresh(settings, approvals.list_requests(settings)[0]["id"], "web", "ask again")
    with pytest.raises(approvals.ApprovalError, match="WEB_ONLY"):
        approvals.approve(settings, approvals.list_requests(settings)[0]["id"], f"telegram:{ADMIN}")


def test_policy_approval_needs_a_person_by_default(settings, video_job):
    from app import approvals
    from app.publish import service

    acc = _account(settings)
    s1 = dataclasses.replace(settings, auto_publish_enabled=True, require_publish_approval=False)
    j, _ = service.create(s1, video_job_id=video_job, account_id=acc["id"], title="T", privacy="private", actor="policy:agent", approve=True)
    assert j["status"] == "awaiting_approval" and "TELEGRAM_REQUIRE_APPROVAL" in j["message"]
    s2 = dataclasses.replace(s1, telegram_require_approval=False)
    acc2 = _account(settings, platform="facebook", remote="P9")
    j2, _ = service.create(s2, video_job_id=video_job, account_id=acc2["id"], title="T", privacy="DRAFT", actor="policy:agent", approve=True)
    assert j2["status"] == "queued" and approvals.verify(s2, j2) == (True, "")
    assert approvals.verify(settings, j2)[0] is False  # turning the rule back on blocks policy approvals


def test_reject_cancels_and_records_reason(settings, bot, video_job):
    from app import approvals
    from app.publish import service

    j = _post(settings, video_job, _account(settings))
    _deliver(settings, bot)
    assert _handle(settings, bot, press(bot.button("Reject"))) == "action:reject_menu"
    assert service.get(settings, j["id"])["status"] == "cancelled"
    assert _handle(settings, bot, press(bot.button("Weak opening hook"))) == "action:reason"
    st = approvals.list_requests(settings)[0]
    assert st["status"] == approvals.REJECTED and st["reason"] == "hook"
    with pytest.raises(approvals.ApprovalError):
        approvals.approve(settings, st["id"], "web")


def test_reschedule_cover_accounts_and_expiry(settings, bot, video_job):
    from app import approvals
    from app.publish import service
    from app.telegram import handlers

    yt = _account(settings)
    fb = _account(settings, platform="facebook", remote="P1", name="My page")
    j = _post(settings, video_job, yt)
    _deliver(settings, bot)
    aid = approvals.list_requests(settings)[0]["id"]
    when = handlers.parse_when(settings, "schedule tomorrow at 7 pm")
    assert when and time.localtime(when) and approvals.reschedule(settings, aid, "web", when)["meta_rev"] == 2
    assert service.get(settings, j["id"])["scheduled_at"] == when
    st = approvals.set_accounts(settings, aid, "web", [fb["id"]])
    live = [t for t in st["targets"] if t["approval"] in ("pending", "approved")]
    assert [t["platform"] for t in live] == ["facebook"] and service.get(settings, j["id"])["status"] == "cancelled"
    approvals.tick(settings, now=time.time() + 3 * 86400)
    st = approvals.status(settings, aid)
    assert st["status"] == approvals.EXPIRED
    with pytest.raises(approvals.ApprovalError, match="expired"):
        approvals.approve(settings, aid, "web")
    _deliver(settings, bot)
    assert any("expired" in t.lower() for t in bot.texts())
    st = approvals.refresh(settings, aid, "web", "sent again")  # ask again: approvable
    assert st["status"] == approvals.WAITING and approvals.approve(settings, aid, "web")["status"] in (approvals.APPROVED, approvals.SCHEDULED)


def test_accounts_added_later_get_video_title_and_untitled_youtube_is_refused(settings, bot, video_job):
    from app import approvals
    from app.publish import service

    yt = _account(settings)
    req = approvals.open_request(settings, video_job, "reel.mp4", [], source="test")  # a video sent with no accounts
    st = approvals.set_accounts(settings, req["id"], "telegram:1", [yt["id"]])
    post = service.get(settings, next(t for t in st["targets"] if t["approval"] == "pending")["post_id"])
    assert post["title"] == "Angkor sunrise" and post["privacy"] == "private"  # not empty, not public
    service._update(settings, post["id"], title="")
    st = approvals.refresh(settings, req["id"], "web", "title removed")
    with pytest.raises(approvals.ApprovalError, match="no title"):
        approvals.approve(settings, req["id"], "web", meta_rev=st["meta_rev"])
    assert service.get(settings, post["id"])["status"] == "awaiting_approval"


def test_regenerate_makes_new_revision_needing_new_approval(settings, bot, video_job, vertical):  # noqa: F811
    import shutil

    from app import approvals
    from app.publish import service
    from app.repository import JobRepo

    acc = _account(settings)
    old = _post(settings, video_job, acc)
    _deliver(settings, bot)
    aid = approvals.list_requests(settings)[0]["id"]
    st = approvals.regenerate(settings, aid, f"telegram:{ADMIN}", "same")
    assert st["status"] == approvals.REGENERATING and service.get(settings, old["id"])["status"] == "cancelled"
    new_job = st["regen_job_id"]
    out = settings.jobs_dir / new_job / "out"
    out.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(vertical, out / "reel.mp4")
    with open(out / "reel.mp4", "ab") as f:
        f.write(b"\0" * 16)  # different bytes = a different revision
    JobRepo(settings).finish(new_job, ["reel.mp4"], {})
    approvals.tick(settings)
    reqs = approvals.list_requests(settings)
    new = next(r for r in reqs if r["video_job_id"] == new_job)
    assert new["status"] == approvals.WAITING and new["parent_id"] == aid and new["revision_id"] != st["revision_id"]
    assert new["revision"]["parent_id"] == st["revision_id"]
    assert all(t["approval"] == "pending" for t in new["targets"])  # the old approval does not carry over
    assert approvals.get(settings, aid)["superseded_by"] == new["id"]
    assert approvals.get(settings, aid)["status"] == approvals.REJECTED  # replaced version is closed, not "regenerating"


# ------------------------------------------------------------------ outbox, runner, commands
def test_outage_retries_and_dedup(settings, bot, video_job):
    from app.db import session
    from app.telegram import outbox
    from app.telegram.client import TelegramError

    _post(settings, video_job, _account(settings))
    assert outbox.notify(settings, "same-key", "system", "hello") == 1
    assert outbox.notify(settings, "same-key", "system", "hello") == 0  # deduplicated
    bot.fail = TelegramError("Network error", transient=True)
    assert _deliver(settings, bot) == 0
    with session(settings) as c:
        rows = c.execute("SELECT status, attempts, error FROM tg_outbox").fetchall()
    assert {r["status"] for r in rows} == {"pending"} and all(r["attempts"] == 1 for r in rows)
    bot.fail = TelegramError("Too Many Requests", transient=True, retry_after=3)
    _deliver(settings, bot)
    bot.fail = None
    assert _deliver(settings, bot) == 2


def test_single_poller_lease_and_conflict(settings, bot):
    from app.telegram import runner
    from app.telegram.client import TelegramError

    assert runner.acquire_lease(settings, "A", now=1000.0)
    assert not runner.acquire_lease(settings, "B", now=1010.0)
    assert runner.acquire_lease(settings, "B", now=1000.0 + runner.LEASE_TTL + 1)

    r = runner.Runner(settings)
    r.stop.set()  # no real waiting in the test
    with runner.session(settings) as c:
        c.execute("DELETE FROM tg_lease")

    class Conflicting(FakeClient):
        def get_updates(self, off, timeout=25):  # noqa: ANN001
            raise TelegramError("Conflict: terminated by other getUpdates request", conflict=True)
    r.client, r._token = Conflicting(), TOKEN
    assert r.once() == "error" and runner.get_status(settings)["state"] == "conflict"


def test_runner_processes_updates_and_offset(settings, bot):
    from app.telegram import runner

    class Polling(FakeClient):
        def __init__(self) -> None:
            super().__init__()
            self.offsets: list = []

        def get_updates(self, off, timeout=25):  # noqa: ANN001
            self.offsets.append(off)
            return [msg("/help")] if len(self.offsets) == 1 else []
    r = runner.Runner(settings)
    r.client, r._token = Polling(), TOKEN
    r._next_periodic = time.time() + 999
    assert r.once() == "ok" and r.once() == "ok"
    assert r.client.offsets[1] == r.client.offsets[0] + 1 if r.client.offsets[0] else r.client.offsets[1] is not None
    assert any("/pending" in t for t in r.client.texts())


def test_daily_report_and_commands(settings, bot):
    from datetime import datetime

    from app import agent
    from app.telegram import cards, runner

    tz = cards.tzinfo(settings)
    late = datetime.now(tz).replace(hour=22, minute=30).timestamp()
    assert runner.periodic(settings, now=late) == ["daily"]
    assert runner.periodic(settings, now=late) == []  # once per day
    _deliver(settings, bot)
    rep = next(t for t in bot.texts() if "Daily report" in t)
    assert "Daily report" in rep and "not measured" in rep and "AI cost: $0.00" in rep
    for cmd in ("/dashboard", "/pending", "/schedule", "/published", "/analytics", "/revenue", "/payout", "/agent", "/settings", "/report"):
        assert _handle(settings, bot, msg(cmd)) == "command:" + cmd[1:]
    assert "No official metrics" in [t for t in bot.texts() if "📈" in t][0]
    _handle(settings, bot, msg("/stop"))
    assert agent.state(settings)["mode"] == "stopped" and not agent.can_publish(settings)
    _handle(settings, bot, msg("/resume"))
    assert agent.state(settings)["mode"] == "running"


def test_approveall_requires_confirmation_of_listed_versions(settings, bot, video_job):
    from app import approvals
    from app.publish import service

    j = _post(settings, video_job, _account(settings))
    assert _handle(settings, bot, msg("/approveall")) == "command:approveall"
    assert service.get(settings, j["id"])["status"] == "awaiting_approval"  # nothing approved yet
    confirm = bot.button("Approve 1")
    aid = approvals.list_requests(settings)[0]["id"]
    approvals.edit_fields(settings, aid, "web", title="Changed after the list was shown")
    _handle(settings, bot, press(confirm))
    assert service.get(settings, j["id"])["status"] == "awaiting_approval"  # the listed version is no longer current
    assert "⚠️" in bot.texts()[-1]


def test_conversation_intents_confirm_first(settings, bot, video_job):
    from app.publish import service
    from app.telegram import handlers

    p = handlers.parse_intent
    assert p(settings, "Change title to Khmer") == {"intent": "translate_title", "lang": "km"}
    assert p(settings, "Make the description shorter")["intent"] == "shorter_description"
    assert p(settings, "Generate better hashtags")["intent"] == "better_hashtags"
    assert p(settings, "Improve the first three seconds")["intent"] == "improve_hook"
    assert p(settings, "Change voice to female") == {"intent": "change_voice", "gender": "female"}
    assert p(settings, "Translate this video into English") == {"intent": "translate", "lang": "en"}
    assert p(settings, "Schedule tomorrow at 7 PM")["intent"] == "schedule"
    assert p(settings, "Publish only to Facebook") == {"intent": "only_platform", "platform": "facebook"}
    assert p(settings, "Reject this video and create a new topic")["intent"] == "reject_new_topic"
    assert p(settings, "rm -rf / please") is None
    yt = _account(settings)
    fb = _account(settings, platform="facebook", remote="P1", name="My page")
    j1, j2 = _post(settings, video_job, yt), _post(settings, video_job, fb)
    assert _handle(settings, bot, msg("Publish only to Facebook")) == "intent:only_platform"
    assert service.get(settings, j1["id"])["status"] == "awaiting_approval"  # nothing changed before confirming
    assert "My page" in bot.texts()[-1] and "only to facebook" in bot.texts()[-1]
    _handle(settings, bot, press(bot.button("Yes")))
    assert service.get(settings, j1["id"])["status"] == "cancelled" and service.get(settings, j2["id"])["status"] == "awaiting_approval"


def test_khmer_card_and_preview_limits(settings, bot, video_job, monkeypatch):
    from app import approvals
    from app.telegram import cards, client
    from app.telegram import config as tgconfig

    cfg = tgconfig.load(settings)
    cfg.language = "km"
    tgconfig.save(settings, cfg)
    _post(settings, video_job, _account(settings), title="ព្រះអាទិត្យរះលើអង្គរវត្ត")
    _deliver(settings, bot)
    card = bot.texts()[-1]
    assert "វីដេអូកំពុងរង់ចាំការអនុម័ត" in card and "ព្រះអាទិត្យរះលើអង្គរវត្ត" in card
    assert any("អនុម័តទាំងអស់" in b["text"] for row in [r for k, kw in bot.sent if k == "message" for r in kw["keyboard"] or []] for b in row)
    st = approvals.list_requests(settings)[0]
    src = settings.jobs_dir / video_job / "out" / "reel.mp4"
    src_size = (settings.jobs_dir / video_job / "out" / "reel.mp4").stat().st_size
    monkeypatch.setattr(client, "MAX_UPLOAD", src_size - 1)  # pretend the final video is too big for Telegram
    path, compressed = cards.preview_file(settings, video_job, src, (st["revision"] or {}).get("info") or {"duration": 4})
    assert compressed and path != src and path.is_file() and "out" not in path.parts[-2:]
    assert src.stat().st_size > 0  # the original is untouched


def test_failed_quality_video_is_never_offered_for_approval(settings, bot, tmp_path):
    from app import approvals
    from tests.test_qc import _job, _meta

    jid = _job(settings, tmp_path, audio=None)  # narration requested, but the file has no audio stream
    _meta(settings, jid)
    acc = _account(settings)
    j = _post(settings, jid, acc)
    _deliver(settings, bot)
    kinds = [k for k, _ in bot.sent]
    assert "video" not in kinds and any("failed quality control" in x for x in bot.texts())
    aid = approvals.list_requests(settings)[0]["id"]
    with pytest.raises(approvals.ApprovalError, match="quality control"):
        approvals.approve(settings, aid, f"telegram:{ADMIN}")
    assert _handle(settings, bot, press(bot.button("Quality report"))) == "action:qc_report"
    assert any("Audio stream" in x and "No audio stream" in x for x in bot.texts())
    from app.publish import service

    assert service.get(settings, j["id"])["status"] == "awaiting_approval"


def _khmer_job(settings, vertical, text_lines):  # noqa: ANN001
    import shutil

    from app.repository import JobRepo

    sb = {"title": "Bayon", "lang": "km", "scenes": [{"narration": text_lines[0]}]}
    repo = JobRepo(settings)
    j = repo.create("story", {"mode": "text", "lang": "km", "storyboard": sb}, title="Bayon")
    out = settings.jobs_dir / j["id"] / "out"
    out.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(vertical, out / "reel.mp4")
    cues = "".join(f"{i + 1}\n00:00:0{i},000 --> 00:00:0{i},900\n{t}\n\n" for i, t in enumerate(text_lines))
    (out / "reel.srt").write_text(cues, encoding="utf-8")
    repo.finish(j["id"], ["reel.mp4"], {"storyboard": sb})
    return j["id"]


def test_khmer_check_is_done_by_the_person_approving(settings, bot, vertical):
    from app import approvals, qc
    from app.assistant import langreview, rights
    from app.publish import service
    from app.telegram import cards

    lines = ["ប្រាសាទបាយ័នមានមុខញញឹម។", "សូមអរគុណ។"]
    jid = _khmer_job(settings, vertical, lines)
    assert langreview.in_approval(settings, jid, "reel.mp4")
    r = qc.inspect(settings, jid, "reel.mp4", require_title=False)
    by = {c["id"]: c for c in r["checks"]}
    assert r["verdict"] != "fail" and by["rights"]["status"] == "pass" and by["langreview"]["status"] == "info"
    j = _post(settings, jid, _account(settings))
    aid = approvals.list_requests(settings)[0]["id"]
    card = cards.card_text(settings, approvals.status(settings, aid))
    assert all(x in card for x in lines) and "Approving confirms you checked this Khmer text." in card
    assert "not yet checked" not in card
    approvals.approve(settings, aid, f"telegram:{ADMIN}")
    st = langreview.status(settings, jid, "reel.mp4")
    assert st["status"] == "approved" and f"telegram:{ADMIN}" in st["note"]
    assert service.get(settings, j["id"])["status"] == "queued" and rights.blockers(settings, jid, "reel.mp4") == []


def test_khmer_check_stays_separate_when_it_cannot_be_shown_or_is_switched_off(settings, bot, vertical):
    from app import approvals
    from app.assistant import langreview

    long_job = _khmer_job(settings, vertical, ["ក" * 1000, "ខ" * 900])  # more than fits in one Telegram message
    assert not langreview.in_approval(settings, long_job, "reel.mp4")
    jid = _khmer_job(settings, vertical, ["សួស្តី។"])
    langreview.set_status(settings, jid, "reel.mp4", "changes_needed", "fix the name")
    assert not langreview.in_approval(settings, jid, "reel.mp4")  # the owner asked for changes: approval must not override
    off = dataclasses.replace(settings, khmer_review_in_approval=False)
    jid2 = _khmer_job(settings, vertical, ["សួស្តី។"])
    assert not langreview.in_approval(off, jid2, "reel.mp4") and langreview.in_approval(settings, jid2, "reel.mp4")
    _post(settings, long_job, _account(settings))
    aid = approvals.list_requests(settings)[0]["id"]
    with pytest.raises(approvals.ApprovalError):
        approvals.approve(settings, aid, f"telegram:{ADMIN}")
    assert langreview.status(settings, long_job, "reel.mp4")["status"] == "needs_review"
