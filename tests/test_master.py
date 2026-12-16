"""Master Agent daily workflow, permission modes, gates, recovery, emergency stop; Payout Center; backups."""

from __future__ import annotations

import dataclasses
import time

import pytest

from tests.test_agent import GOOD, _video
from tests.test_publish import _account

LATER = 10**10  # "now" far in the future so waits/backoffs are due


@pytest.fixture()
def wired(settings, tmp_path, monkeypatch):
    """Offline providers: script, fact check, render and technical review are mocked; everything else is real."""
    from app import master
    from app.assistant import planner, research, review

    calls = {"prepare": 0, "render": 0}

    def prepare(s, iid, use_llm=True, wait=False):
        calls["prepare"] += 1
        return planner._update(s, iid, script=GOOD, hook="Why is the sky blue?", status="scripted",
                               storyboard={"source": calls.get("source", "ollama"), "warnings": calls.get("warnings", []), "scenes": []})

    def make_reel(s, iid, overrides=None):
        calls["render"] += 1
        jid = _video(s, tmp_path, GOOD)
        return planner._update(s, iid, status="rendering", job_id=jid)

    monkeypatch.setattr(planner, "prepare", prepare)
    monkeypatch.setattr(planner, "make_reel", make_reel)
    monkeypatch.setattr(research, "verify", lambda s, text, lang="en": {"data": {"claims": [{"status": "supported"}, {"status": "partial"}]}})
    monkeypatch.setattr(review, "review", lambda s, j, f, use_ai=True, **k: {"ready": True, "score": {"total": 80}, "checks": []})
    acc = _account(settings)
    cfg = master.MasterConfig(enabled=True, langs=["en"], daily_target=1, research=False, use_llm=False, account_ids=[acc["id"]],
                              times=["23:59"], platforms=["youtube"])
    master.save_config(settings, cfg)
    return {"calls": calls, "acc": acc, "cfg": master.config(settings)}


def _drain(settings, n=40):
    from app import master

    for _ in range(n):
        if not master.tick(settings, now=LATER)["processed"]:
            break


def test_daily_workflow_assisted(client, settings, wired):
    from app import master
    from app.publish import service

    _drain(settings)
    st = client.get("/api/master").json()
    run = master.runs(settings)[0]
    tasks = master.get_run(settings, run["id"])["tasks"]
    assert {t["kind"]: t["status"] for t in tasks} == {k: "done" for k in
                                                       ("analyze", "research", "plan", "script", "factcheck", "render", "review", "metadata", "queue", "report")}
    assert run["status"] == "finished" and st["items"][0]["status"] == "queued"
    posts = service.list_jobs(settings)
    assert len(posts) == 1 and posts[0]["status"] == "awaiting_approval" and posts[0]["privacy"] == "private"  # assisted: never auto
    acts = {d["action"] for d in master.decisions(settings)}
    assert {"run_created", "plan", "script", "verify", "render", "pass", "metadata", "queue"} <= acts
    rep = client.get("/api/reports/daily").json()[0]
    assert rep["posts"]["awaiting_approval"] == 1 and rep["costs"]["ai_usd"] == 0.0
    assert rep["audience"]["totals_latest"] is None  # no metrics = missing, not zero
    keys = {n["key"].split(":")[0] for n in client.get("/api/notifications").json()["items"]}
    assert {"approve", "report"} <= keys
    # one run per day; ticking again creates nothing and renders nothing new
    assert master.start_run(settings) is None or master.runs(settings)[0]["day"] != run["day"]
    before = wired["calls"]["render"]
    _drain(settings)
    assert wired["calls"]["render"] == before and len(service.list_jobs(settings)) == 1


def test_no_filler_and_copied_scripts(settings, wired):
    from app import master
    from app.assistant import planner

    wired["calls"]["source"] = "template"
    _drain(settings)
    run = master.get_run(settings, master.runs(settings)[0]["id"])
    by = {t["kind"]: t for t in run["tasks"]}
    assert by["script"]["status"] == "skipped" and "filler" in by["script"]["error"]
    assert by["render"]["status"] == "skipped" and wired["calls"]["render"] == 0
    assert planner.item(settings, by["script"]["item_id"])["status"] == "skipped"


def test_copied_source_script_waits_for_rewrite(settings, wired):
    from app import master

    wired["calls"].update(source="manual", warnings=["Offline script built from the Wikipedia source text; rewrite it"])
    _drain(settings)
    assert wired["calls"]["render"] == 0
    assert any(n["key"].startswith("needs-script:") for n in master.notifications(settings))


@pytest.mark.parametrize("second", ["អង្គរវត្តជាប្រាសាទដ៏ធំ។", "សកល្បា្ឋប័ទ្មខ្មែរ។"])
def test_broken_khmer_script_is_written_again_then_waits_for_you(settings, wired, monkeypatch, second):
    from app import khmer_quality, master, textlibrary
    from app.assistant import planner

    cfg = master.config(settings)
    cfg.langs, cfg.use_llm = ["km"], True
    master.save_config(settings, cfg)
    texts = ["ស្ថាបត៌៍អង្គរវត្ត។", second]
    monkeypatch.setattr(planner, "prepare", lambda s, iid, use_llm=True, wait=False: planner._update(
        s, iid, script=texts[0], ai_script=texts[0], quality=khmer_quality.check(s, texts.pop(0)), status="scripted",
        storyboard={"source": "gemini", "warnings": [], "scenes": []}))
    monkeypatch.setattr(khmer_quality, "can_judge", lambda s: True)
    monkeypatch.setattr(khmer_quality, "judge", lambda *a, **k: [])
    _drain(settings)
    by = {t["kind"]: t for t in master.get_run(settings, master.runs(settings)[0]["id"])["tasks"]}
    assert not texts and any(d["action"] == "rewrite" for d in master.decisions(settings))
    if second.startswith("អង្គរ"):
        assert by["script"]["status"] == "done"
    else:
        iid = by["script"]["item_id"]
        assert by["script"]["status"] == "waiting" and wired["calls"]["render"] == 0
        assert planner.item(settings, iid)["status"] == "needs_script"
        assert any(n["key"].startswith("needs-script:") for n in master.notifications(settings))
        # your correction goes into the library, and the video goes on by itself
        planner.patch(settings, iid, planner.ItemPatch(script="អង្គរវត្តជាប្រាសាទដ៏ធំ។", reason="Invented word"))
        kept = textlibrary.entries(settings, "km")[0]
        assert kept["original"] == second and kept["reason"] == "Invented word" and not kept["approved"]
        _drain(settings)
        assert wired["calls"]["render"] == 1


def test_khmer_waits_for_gemini_then_asks_you(settings, wired, monkeypatch):
    """No offline text and no weak local model in its place: the task tries again for three hours, then you are asked."""
    from app import master
    from app.assistant import planner
    from app.providers import ProviderError

    cfg = master.config(settings)
    cfg.langs, cfg.use_llm = ["km"], True
    master.save_config(settings, cfg)
    calls = []

    def prepare(s, iid, use_llm=True, wait=False):
        calls.append(wait)
        raise ProviderError("503 high demand")

    monkeypatch.setattr(planner, "prepare", prepare)
    _drain(settings, 60)
    assert calls == [True] * master.SCRIPT_TRIES and wired["calls"]["render"] == 0
    assert any("did not answer for three hours" in d["summary"] for d in master.decisions(settings))


def test_statement_without_proof_is_corrected_once(settings, wired, monkeypatch):
    from app import master
    from app.assistant import planner, research
    from app.providers import llm

    cfg = master.config(settings)
    cfg.use_llm = True
    master.save_config(settings, cfg)
    monkeypatch.setattr(planner, "prepare", lambda s, iid, use_llm=True, wait=False: planner._update(
        s, iid, script=GOOD, ai_script=GOOD, status="scripted", storyboard={"source": "gemini", "warnings": [], "scenes": []}))
    monkeypatch.setattr(llm, "order", lambda s: ["gemini"])
    row = {"claim": "It is 900 years old", "kind": "fact", "match": None}
    monkeypatch.setattr(research, "check_claims", lambda s, text, *a, **k: {"data": {"method": "sources", "claims": [
        row | {"status": "not_found" if text == GOOD else "supported"}]}})
    monkeypatch.setattr(research, "without_unproven", lambda s, text, lang, bad: "Corrected script.")
    _drain(settings)
    t = {x["kind"]: x for x in master.get_run(settings, master.runs(settings)[0]["id"])["tasks"]}
    assert planner.item(settings, t["factcheck"]["item_id"])["script"] == "Corrected script."
    assert any(d["action"] == "corrected" for d in master.decisions(settings)) and wired["calls"]["render"] == 1


def test_unproven_statement_holds_the_video(settings, wired, monkeypatch):
    from app import master
    from app.assistant import research
    from app.providers import llm
    from app.publish import service

    monkeypatch.setattr(llm, "order", lambda s: ["gemini"])
    monkeypatch.setattr(research, "check_claims", lambda s, *a, **k: {"data": {"method": "sources", "claims": [
        {"claim": "A", "kind": "fact", "status": "supported", "match": None}, {"claim": "It opened in 1066", "kind": "fact", "status": "not_found", "match": None}]}})
    _drain(settings)
    held = [d for d in master.decisions(settings) if d["action"] == "hold"]
    assert held and "It opened in 1066" in held[0]["summary"] and service.list_jobs(settings) == []


def test_manual_mode_waits_for_you(settings, wired):
    from app import master

    cfg = master.config(settings)
    cfg.mode = "manual"
    master.save_config(settings, cfg)
    _drain(settings)
    assert wired["calls"]["render"] == 0
    assert any(n["key"].startswith("manual-video:") for n in master.notifications(settings))


def test_held_video_release(client, settings, wired, monkeypatch):
    from app import agent
    from app.publish import service

    monkeypatch.setattr(agent, "gate", lambda s, job, file="reel.mp4": ["Rights check: imported footage not confirmed"])
    _drain(settings)
    st = client.get("/api/master").json()
    assert len(st["held"]) == 1 and service.list_jobs(settings) == []
    assert client.post(f"/api/master/tasks/{st['held'][0]['id']}/release").status_code == 200
    _drain(settings)
    posts = service.list_jobs(settings)
    assert len(posts) == 1 and posts[0]["status"] == "awaiting_approval"  # released ≠ approved
    assert client.post(f"/api/master/tasks/{st['held'][0]['id']}/release").status_code == 400


def test_no_fact_evidence_holds_video(client, settings, wired, monkeypatch):
    from app.assistant import research
    from app.publish import service

    monkeypatch.setattr(research, "verify", lambda s, text, lang="en": {"data": {"claims": [{"status": "not_found"}] * 6}})
    _drain(settings)
    st = client.get("/api/master").json()
    assert len(st["held"]) == 1 and service.list_jobs(settings) == []
    assert "no Wikipedia evidence for any of its 6" in st["held"][0]["error"] + st["held"][0].get("output", "")
    assert client.post(f"/api/master/tasks/{st['held'][0]['id']}/release").status_code == 200
    _drain(settings)
    assert [p["status"] for p in service.list_jobs(settings)] == ["awaiting_approval"]


def test_no_checkable_claims_is_not_held(settings, wired, monkeypatch):
    from app.assistant import research
    from app.publish import service

    monkeypatch.setattr(research, "verify", lambda s, text, lang="en": {"data": {"claims": []}})
    _drain(settings)
    assert [p["status"] for p in service.list_jobs(settings)] == ["awaiting_approval"]


def test_autonomous_only_with_env_permission(settings, wired, monkeypatch):
    from app import master
    from app.publish import service

    tt = _account(settings, platform="tiktok", remote="TT1", name="tt")
    cfg = master.config(settings)
    cfg.mode, cfg.platforms = "autonomous", ["youtube", "tiktok"]
    cfg.account_ids = [wired["acc"]["id"], tt["id"]]
    cfg.auto_publish_account_ids = cfg.account_ids
    master.save_config(settings, cfg)
    s1 = dataclasses.replace(settings, auto_publish_enabled=True, require_publish_approval=False)  # TELEGRAM_REQUIRE_APPROVAL=true
    _drain(s1)
    assert {p["status"] for p in service.list_jobs(s1)} == {"awaiting_approval"}  # a person must approve
    from app.db import session

    with session(s1) as c:  # queue the same video again, now with automatic approval allowed
        c.execute("DELETE FROM publish_jobs")
        c.execute("UPDATE agent_tasks SET status='pending', attempts=0, next_at=0 WHERE key LIKE '%:queue'")
        c.execute("UPDATE agent_runs SET status='running'")
    s2 = dataclasses.replace(s1, telegram_require_approval=False)
    _drain(s2)
    st = {p["platform"]: p["status"] for p in service.list_jobs(s2)}
    assert st["youtube"] == "queued"  # explicitly allowed account + env permission
    assert st.get("tiktok", "awaiting_approval") == "awaiting_approval"  # TikTok: per-post consent, never automatic
    # the same permission is not enough when the fact check could not run, or when the local text AI wrote the Khmer
    for change in ("UPDATE agent_tasks SET output='{\"available\": false}' WHERE key LIKE '%:factcheck'", "UPDATE plan_items SET lang='km'"):
        with session(s1) as c:
            c.execute("DELETE FROM publish_jobs")
            c.execute("UPDATE agent_tasks SET output='{\"available\": true, \"support\": 1}' WHERE key LIKE '%:factcheck'")
            c.execute(change)
            c.execute("UPDATE agent_tasks SET status='pending', attempts=0, next_at=0 WHERE key LIKE '%:queue'")
            c.execute("UPDATE agent_runs SET status='running'")
        _drain(s2)
        assert {p["status"] for p in service.list_jobs(s2)} == {"awaiting_approval"}, change


def test_recovery_retry_backoff_and_failure(settings, wired, monkeypatch):
    from app import master
    from app.db import session

    master.start_run(settings)
    t = master._claim(settings, LATER)
    assert t["kind"] == "analyze"
    with session(settings) as c:  # simulate a crash while running
        c.execute("UPDATE agent_tasks SET started_at=? WHERE id=?", (time.time() - 2 * master.STALE_RUNNING_S, t["id"]))
    assert master._recover(settings) == 1
    boom = {"n": 0}

    def fail(*a, **k):
        boom["n"] += 1
        raise RuntimeError("network down")

    monkeypatch.setitem(master.HANDLERS, "analyze", fail)
    _drain(settings)
    row = master._task_row(settings, t["id"])
    assert row["status"] == "failed" and boom["n"] == 2 and "network down" in row["error"]  # attempts 1 (crash) + 2 + 3
    plan = [x for x in master.get_run(settings, row["run_id"])["tasks"] if x["kind"] == "plan"][0]
    assert plan["status"] == "skipped"
    monkeypatch.setitem(master.HANDLERS, "analyze", lambda *a: {"ok": 1})
    master.retry_task(settings, t["id"])
    _drain(settings)
    assert master._task_row(settings, t["id"])["status"] == "done"


def test_emergency_stop_and_pause(client, settings, wired, monkeypatch):
    from app import master
    from app.repository import JobRepo

    from app.assistant import planner

    def running_job(s, iid, overrides=None):
        j = JobRepo(s).create("auto", {"topic": "x"}, title="x")
        return planner._update(s, iid, status="rendering", job_id=j["id"])

    monkeypatch.setattr(planner, "make_reel", running_job)  # the render job stays queued
    _drain(settings, 12)
    st = client.get("/api/master").json()
    render = [s for s in st["items"][0]["steps"] if s["kind"] == "render"][0]
    assert render["status"] == "waiting"
    r = client.post("/api/master/state", json={"mode": "stopped", "reason": "test"}).json()
    assert r["effects"]["agent_renders_cancelled"] == 1 and r["effects"]["tasks_cancelled"] >= 1
    assert master.tick(settings, now=LATER)["processed"] == 0
    assert master.runs(settings)[0]["status"] == "stopped"
    client.post("/api/master/state", json={"mode": "paused"})
    assert master.tick(settings, now=LATER)["created"] is None  # paused: no new run


def test_readiness_and_start(client, settings):
    r = client.get("/api/master/readiness").json()
    ids = {c["id"]: c["status"] for c in r["checks"]}
    assert r["ok"] and ids["accounts"] == "warn" and ids["budget"] == "ok" and ids["paid"] == "ok"
    assert client.post("/api/master/run-now").status_code == 400  # not started yet
    cfg = client.get("/api/master/config").json()
    assert cfg["enabled"] is False and cfg["daily_target"] == 3 and cfg["times"] == ["07:00", "12:00", "19:00"] and cfg["langs"] == ["km"]
    cfg["enabled"] = True  # ignored: starting goes through /start
    assert client.put("/api/master/config", json=cfg).json()["enabled"] is False
    assert client.post("/api/master/start", json={}).json()["config"]["enabled"] is True
    assert client.post("/api/master/stop").json()["config"]["enabled"] is False


def test_target_day(settings):
    from datetime import datetime

    from app import master
    from app.scheduler import tz

    cfg = master.MasterConfig()
    z = tz(settings)
    d, slots = master.target_day(settings, cfg, datetime(2026, 12, 7, 6, 0, tzinfo=z))
    assert d.isoformat() == "2026-12-07" and slots == ["12:00", "19:00"]  # 07:00 is too close (75 min lead)
    d, slots = master.target_day(settings, cfg, datetime(2026, 12, 7, 20, 0, tzinfo=z))
    assert d.isoformat() == "2026-12-08" and slots == ["07:00", "12:00", "19:00"]


def test_payout_center(client, settings):
    r = client.put("/api/payouts/profile", json={"platform": "youtube", "method": "bank", "last4": "1234 5678 9012"})
    assert r.status_code == 400 and "last 4" in r.json()["detail"]
    p = client.put("/api/payouts/profile", json={"platform": "youtube", "method": "bank", "last4": "9012", "status": "active"}).json()
    assert p["masked_ref"] == "•••• 9012"
    p2 = client.put("/api/payouts/profile", json={"platform": "youtube", "method": "bank", "status": "on_hold"}).json()
    assert p2["masked_ref"] == "•••• 9012" and p2["status"] == "on_hold"  # empty last4 keeps the stored mask
    assert client.post("/api/payouts", json={"platform": "youtube", "amount": 120.5, "status": "paid", "paid_on": "2026-11-24",
                                             "note": "acct 123456789012"}).status_code == 422
    pay = client.post("/api/payouts", json={"platform": "youtube", "amount": 120.5, "status": "paid", "paid_on": "2026-11-24"}).json()
    client.post("/api/money/entries", json={"day": "2026-11-30", "platform": "youtube", "type": "platform", "status": "reported",
                                            "amount": 130, "currency": "USD"})
    c = client.get("/api/payouts").json()
    yt = [x for x in c["platforms"] if x["id"] == "youtube"][0]
    assert yt["payout_totals"]["USD"]["paid"] == 120.5 and yt["reported_earnings"]["USD"] == 130
    assert yt["threshold"]["amount"] == 100 and "support.google.com" in yt["threshold"]["source"]
    assert [x for x in c["platforms"] if x["id"] == "tiktok"][0]["threshold"] is None  # not verified: not invented
    summ = client.get("/api/money/summary").json()
    assert "120.5" not in str(summ)  # payouts are never added to revenue
    assert client.delete(f"/api/payouts/{pay['id']}").status_code == 200


def test_backup(client, settings):
    r = client.post("/api/backups").json()
    assert (settings.data_dir / "backups" / r["name"]).stat().st_size > 0
    assert client.get("/api/backups").json()["items"][0]["name"] == r["name"]


def test_waiting_items_keep_their_status(settings, wired):
    from app import master
    from app.assistant import planner

    wired["calls"].update(source="manual", warnings=["Offline script built from the Wikipedia source text; rewrite it"])
    _drain(settings)
    run = master.get_run(settings, master.runs(settings)[0]["id"])
    iid = [t for t in run["tasks"] if t["kind"] == "script"][0]["item_id"]
    assert planner.item(settings, iid)["status"] == "needs_script"  # waits for your rewrite, not dropped


def test_continue_after_manual_make_reel(settings, wired):
    from app import master
    from app.publish import service

    cfg = master.config(settings)
    cfg.mode = "manual"
    master.save_config(settings, cfg)
    _drain(settings)
    run = master.get_run(settings, master.runs(settings)[0]["id"])
    render = [t for t in run["tasks"] if t["kind"] == "render"][0]
    assert render["status"] == "skipped" and wired["calls"]["render"] == 0
    from app.assistant import planner

    planner.make_reel(settings, render["item_id"])  # you press Make reel (mocked render)
    master.retry_task(settings, render["id"])  # Continue
    _drain(settings)
    assert wired["calls"]["render"] == 1  # the existing video is reused, not rendered again
    posts = service.list_jobs(settings)
    assert len(posts) == 1 and posts[0]["status"] == "awaiting_approval"


def test_queue_uses_current_account_permissions(client, settings, wired, monkeypatch):
    """The day's run keeps a settings snapshot, but which accounts may get posts is read live (2026-12-12: an account
    allowed after the morning run started was ignored, so the Khmer video was never posted)."""
    from app import agent, master
    from app.publish import service

    cfg = master.config(settings)
    cfg.account_ids = []  # the run starts with no allowed account
    master.save_config(settings, cfg)
    monkeypatch.setattr(agent, "gate", lambda s, job, file="reel.mp4": ["held for the test"])
    _drain(settings)
    held = client.get("/api/master").json()["held"]
    assert len(held) == 1 and master.get_run(settings, held[0]["run_id"])["config"]["account_ids"] == []
    cfg.account_ids = [wired["acc"]["id"]]  # allowed later in the day
    master.save_config(settings, cfg)
    client.post(f"/api/master/tasks/{held[0]['id']}/release")
    _drain(settings)
    assert [p["status"] for p in service.list_jobs(settings)] == ["awaiting_approval"]


def test_queue_stops_posting_to_an_account_removed_during_the_day(settings, wired, monkeypatch):
    from app import agent, master
    from app.publish import service

    monkeypatch.setattr(agent, "gate", lambda s, job, file="reel.mp4": ["held for the test"])
    _drain(settings)  # the run snapshot still allows the account
    cfg = master.config(settings)
    cfg.account_ids = []
    master.save_config(settings, cfg)
    monkeypatch.setattr(agent, "gate", lambda s, job, file="reel.mp4": [])
    from app.db import session

    with session(settings) as c:  # let the held review run again now
        c.execute("UPDATE agent_tasks SET next_at=0 WHERE status='waiting'")
    _drain(settings)
    assert service.list_jobs(settings) == []


def test_the_last_video_of_the_daily_limit_is_made(settings, wired, monkeypatch):
    from dataclasses import replace

    from app import capacity, master

    monkeypatch.setattr(capacity, "reel", lambda s: {"pc_minutes": 0.1})
    settings = replace(settings, daily_video_limit=2)
    master.save_config(settings, wired["cfg"].model_copy(update={"daily_target": 2, "times": ["23:58", "23:59"]}))
    _drain(settings, 60)
    tasks = master.get_run(settings, master.runs(settings)[0]["id"])["tasks"]
    assert [t["status"] for t in tasks if t["kind"] == "render"] == ["done", "done"]  # the second one counted itself and was skipped
    assert wired["calls"]["render"] == 2 and master._room_today(settings, master.config(settings)) == 0


def test_a_skipped_video_can_be_retried(settings, wired, monkeypatch):
    from app import master

    monkeypatch.setattr(master, "_room_today", lambda s, cfg, own="": 0 if own else 1)
    _drain(settings)
    run = master.runs(settings)[0]["id"]
    render = next(t for t in master.get_run(settings, run)["tasks"] if t["kind"] == "render")
    assert render["status"] == "skipped" and "limit" in render["error"]
    monkeypatch.setattr(master, "_room_today", lambda s, cfg, own="": 1)
    master.retry_task(settings, render["id"])
    _drain(settings)
    assert {t["status"] for t in master.get_run(settings, run)["tasks"]} == {"done"}
