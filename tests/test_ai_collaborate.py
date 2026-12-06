"""Bridge coordination tests. Live CLI calls are verified separately."""

import argparse
import importlib.util
import os
import subprocess
import sys
import time
from pathlib import Path
from uuid import uuid4

import pytest

if os.name != "nt":
    pytest.skip("The local CLI bridge targets Windows.", allow_module_level=True)

spec = importlib.util.spec_from_file_location("ai_collaborate", Path(__file__).resolve().parents[1] / "scripts/ai_collaborate.py")
bridge = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bridge)


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(bridge, "ROOT", tmp_path)
    monkeypatch.setattr(bridge, "STATE", tmp_path / ".ai-bridge")
    with bridge.connect() as connection:
        yield connection
    connection.close()


def test_worker_lock_and_interrupted_task_recovery(db):
    task_id = uuid4().hex
    now = time.time()
    db.execute("INSERT INTO tasks VALUES (?, 'codex', 'running', ?, ?, NULL, 0, NULL, '[]', NULL, '')", (task_id, now, now))
    with bridge.worker_lock():
        with pytest.raises(ValueError, match="owns the workspace"):
            with bridge.worker_lock():
                pytest.fail("The second worker must never acquire the lock.")
        bridge.recover(db)
    assert bridge.task(db, task_id)["state"] == "interrupted"


def test_recovery_waits_for_live_process_then_recovers(db):
    process = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        task_id = uuid4().hex
        now = time.time()
        db.execute("INSERT INTO tasks VALUES (?, 'codex', 'running', ?, ?, NULL, 0, ?, '[]', NULL, '')", (task_id, now, now, process.pid))
        with pytest.raises(ValueError, match="still has a live process"):
            bridge.recover(db)
    finally:
        process.terminate()
        process.wait(timeout=10)
    bridge.recover(db)
    assert bridge.task(db, task_id)["state"] == "interrupted"


def test_closing_job_leaves_other_processes_running():
    command = [sys.executable, "-c", "import time; time.sleep(30)"]
    target = subprocess.Popen(command)
    unrelated = subprocess.Popen(command)
    try:
        with bridge.own_process(target):
            assert target.poll() is None
        target.wait(timeout=10)
        assert target.poll() is not None
        assert unrelated.poll() is None
    finally:
        for process in (target, unrelated):
            if process.poll() is None:
                process.kill()
                process.wait(timeout=10)


def test_run_records_response_and_rejects_conflicting_correction(db, monkeypatch):
    def execute(_db, _args, _task_id, _files, _request, log):
        path.write_text("Codex edit", encoding="utf-8")
        log.write_text("tests passed", encoding="utf-8")
        return "done"

    monkeypatch.setattr(bridge, "execute", execute)
    path = bridge.ROOT / "feature.py"
    prompt = bridge.ROOT / "prompt.md"
    prompt.write_text("Implement", encoding="utf-8")
    args = argparse.Namespace(agent="codex", files=["feature.py"], task_file=prompt, correct=None)
    assert bridge.run(db, args) == 0
    row = db.execute("SELECT * FROM tasks").fetchone()
    assert row["state"] == "done"
    assert Path(row["log"]).read_text(encoding="utf-8") == "tests passed"
    assert bridge.eligible_correction(db, row["id"], ["feature.py"]) == 1
    path.write_text("subsequent user edit", encoding="utf-8")
    with pytest.raises(ValueError, match="contents changed"):
        bridge.eligible_correction(db, row["id"], ["feature.py"])


@pytest.mark.parametrize("path", ["../outside.py", ".env", "app/../../outside.py", "PROGRESS.md", "data/media.mp4", "app/"])
def test_protected_paths(db, path):
    with pytest.raises(ValueError, match="exact repository source"):
        bridge.validate_files([path])


def test_recursive_launch_is_refused(db, monkeypatch):
    monkeypatch.setenv(bridge.CHILD, "1")
    with pytest.raises(ValueError, match="cannot launch"):
        bridge.connect()
