"""A restored backup starts with the agent held (no publishing) without cancelling pending work."""

from __future__ import annotations

from app import agent


def test_restore_marker_holds_agent_once(settings):
    marker = settings.data_dir / agent.RESTORE_MARKER
    marker.write_text("restored", encoding="utf-8")
    assert agent.apply_restore_hold(settings) is True
    st = agent.state(settings)
    assert st["mode"] == "stopped" and "Restored" in st["reason"]
    assert not agent.can_publish(settings) and not agent.can_generate(settings)
    assert not marker.exists() and marker.with_suffix(".applied.txt").exists()
    agent.set_mode(settings, "running")
    assert agent.apply_restore_hold(settings) is False  # once only
    assert agent.state(settings)["mode"] == "running"


def test_restore_hold_keeps_queued_jobs(settings):
    from app.repository import JobRepo

    repo = JobRepo(settings)
    job = repo.create("story", {}, title="pending before backup")
    (settings.data_dir / agent.RESTORE_MARKER).write_text("restored", encoding="utf-8")
    agent.apply_restore_hold(settings)
    assert repo.get(job["id"])["status"] == "queued"


def test_no_marker_no_change(settings):
    assert agent.apply_restore_hold(settings) is False
