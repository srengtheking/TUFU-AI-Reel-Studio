"""Supervisor checks and recoveries, and the seven-day production trial report (counted, never simulated)."""

import time


def test_supervisor_reports_components_and_requeues_stale_render(settings):
    from app import supervisor
    from app.db import session
    from app.repository import JobRepo

    (settings.data_dir / "worker.alive").write_text(f"{time.time()}\nw1")
    repo = JobRepo(settings)
    j = repo.create("story", {"mode": "text"}, title="Stuck")
    with session(settings) as c:
        c.execute("UPDATE jobs SET status='running', worker_id='gone', heartbeat_at=?, updated_at=? WHERE id=?",
                  (time.time() - 3600, time.time() - 3600, j["id"]))
    r = supervisor.check(settings, deep_db=True)
    comp = r["components"]
    assert comp["database"]["status"] == "ok" and comp["database"]["checked"] == "quick_check"
    assert comp["ollama"]["status"] == "down"  # unreachable in tests: reported, not hidden
    assert comp["worker"]["status"] == "ok" and comp["disk"]["free_gb"] > 0
    assert any("re-queued" in a for a in r["actions"]) and repo.get(j["id"])["status"] in ("queued", "failed")
    assert supervisor.status(settings)["components"]["database"]["status"] == "ok"


def test_supervisor_never_retries_uncertain_upload_and_alerts(settings):
    from app import master, supervisor
    from app.db import session

    with session(settings) as c:
        c.execute("INSERT INTO publish_jobs (id, video_job_id, video_file, platform, account_id, status, title, description, hashtags, privacy, "
                  "options, idempotency_key, created_at, updated_at) VALUES ('up1','j','reel.mp4','youtube','a','uploading','t','','','private','{}',"
                  "'k1',?,?)", (time.time() - 5 * 3600, time.time() - 5 * 3600))
    r = supervisor.check(settings)
    assert r["components"]["stuck"]["uploads"][0]["id"] == "up1"
    with session(settings) as c:
        assert c.execute("SELECT status FROM publish_jobs WHERE id='up1'").fetchone()[0] == "uploading"  # untouched
    assert any("Upload needs checking" in n["title"] for n in master.notifications(settings))


def test_recoveries_are_bounded_per_day(settings):
    from app import supervisor

    day = "2026-12-07"
    for _ in range(supervisor.MAX_RECOVERIES_PER_DAY + 2):
        supervisor._count_recovery(settings, day)
    assert supervisor._recoveries_today(settings, day) == supervisor.MAX_RECOVERIES_PER_DAY + 2  # counted; check() stops acting at the cap


def test_trial_counts_real_records_only(settings):
    from app import master, trial
    from app.db import session

    st = trial.start(settings, "web")
    assert st["active"] and st["day"] == 1 and st["days"] == 7
    master.decide(settings, "video", "render", "Rendering 'A'")
    master.decide(settings, "quality", "pass", "'A' passed")
    master.decide(settings, "quality", "repair", "Repaired 'B'")
    master.decide(settings, "quality", "hold", "Held 'B'")
    now = time.time()
    with session(settings) as c:
        c.execute("INSERT INTO approval_decisions (id, approval_id, target_id, action, actor, revision_id, content_hash, meta_rev, fingerprint, detail, "
                  "created_at) VALUES ('d1','r1','', 'approve','telegram:1','', '', 1, '', '{}', ?)", (now,))
    r = trial.report(settings)
    today = r["days"][-1]
    assert (today["videos_generated"], today["quality_passed"], today["quality_failed"], today["auto_repairs"]) == (1, 1, 1, 1)
    assert today["approvals_telegram"] == 1 and today["published"] == 0
    assert today["revenue"] is None and today["views_fetched"] is None  # unavailable, not zero
    assert "Trial day 1/7" in trial.text(settings) and "none recorded" in trial.text(settings)
    assert trial.stop(settings)["active"] is False


def test_trial_reads_youtube_viewcount(settings):
    from app import trial

    assert trial._views({"viewCount": "12"}) == 12 and trial._views({"views": 3}) == 3 and trial._views({"likes": 1}) is None
