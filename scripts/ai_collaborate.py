"""Local Claude Code / Codex CLI bridge for Windows."""

from __future__ import annotations

import argparse
import contextlib
import ctypes
import hashlib
import json
import msvcrt
import os
import re
import sqlite3
import subprocess
import sys
import time
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
STATE = ROOT / ".ai-bridge"
CHILD = "TUFU_AI_BRIDGE_CHILD"
TASK_ID = re.compile(r"[0-9a-f]{32}")
SAFE_PATH = re.compile(r"[A-Za-z0-9_. /-]+")
LIMIT = re.compile(r"usage limit|rate.limit|too many requests|out of extra usage|hit your limit", re.I)
API_BILLING_ENV = {
    "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL", "OPENAI_API_KEY", "OPENAI_BASE_URL",
    "CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX", "CLAUDE_CODE_USE_FOUNDRY",
}
LEAD_PROMPT = """
You are the lead developer. Follow CLAUDE.md and read TASKS.md and PROGRESS.md.
Delegate suitable work with:
  python scripts/ai_collaborate.py run codex --task-file .ai-bridge/task.md
For implementation add --files followed by the exact repo-relative files. Create the task file
with the scope and tests before running the command. Keep those files exclusively assigned until
the command returns. If a tool times out, check bridge status before sending anything again.
Inspect the real diff and independently run relevant tests. For a correction, pass --correct ID
and the original --files list, with no more than two correction rounds total. Answer any Codex question
yourself and include the answer in the follow-up prompt. If a write task stops midway, inspect its diff
before further work. When a read-only task fails, use --retry ID after checking the recorded error.
Record evidence and the next action in the shared progress files as the lead.
Use read-only delegation for independent review. Respect all existing approvals.
"""


def cli_environment() -> dict[str, str]:
    return {key: value for key, value in os.environ.items() if key.upper() not in API_BILLING_ENV}


def connect() -> sqlite3.Connection:
    if os.environ.get(CHILD):
        raise ValueError("Bridge subprocesses cannot launch another bridge task.")
    STATE.mkdir(exist_ok=True)
    db = sqlite3.connect(STATE / "tasks.sqlite3", timeout=10, isolation_level=None)
    db.row_factory = sqlite3.Row
    db.execute(
        """CREATE TABLE IF NOT EXISTS tasks (
        id TEXT PRIMARY KEY, agent TEXT NOT NULL, state TEXT NOT NULL, created REAL NOT NULL,
        updated REAL NOT NULL, parent TEXT, round INTEGER NOT NULL, pid INTEGER,
        scope TEXT NOT NULL, fingerprints TEXT, log TEXT NOT NULL
        )"""
    )
    return db


@contextlib.contextmanager
def worker_lock():
    with (STATE / "worker.lock").open("a+b") as lock:
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            raise ValueError("A bridge task owns the workspace. Use status or cancel.") from exc
        yield


def task(db: sqlite3.Connection, task_id: str) -> sqlite3.Row:
    row = db.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
    if row is None:
        raise ValueError("Unknown task ID.")
    return row


def change(db: sqlite3.Connection, task_id: str, state: str, pid: int | None = None, fingerprints: dict | None = None) -> None:
    db.execute(
        "UPDATE tasks SET state = ?, updated = ?, pid = ?, fingerprints = ? WHERE id = ?",
        (state, time.time(), pid, json.dumps(fingerprints) if fingerprints is not None else None, task_id),
    )


def alive(pid: int | None) -> bool:
    if pid is None:
        return False
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = ctypes.c_void_p
    kernel.GetExitCodeProcess.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong)]
    kernel.CloseHandle.argtypes = [ctypes.c_void_p]
    handle = kernel.OpenProcess(0x1000, False, pid)
    if not handle:
        return ctypes.get_last_error() != 87  # ERROR_INVALID_PARAMETER means the PID is absent.
    try:
        code = ctypes.c_ulong()
        return not kernel.GetExitCodeProcess(handle, ctypes.byref(code)) or code.value == 259
    finally:
        kernel.CloseHandle(handle)


def recover(db: sqlite3.Connection) -> None:
    for row in db.execute("SELECT * FROM tasks WHERE state IN ('running', 'cancelling')").fetchall():
        if alive(row["pid"]):
            raise ValueError(f"Task {row['id']} still has a live process. Wait for it to exit before resuming.")
        # The wrapper also owns an exclusive lock. Check it before allowing a new run.
        wrapper_lock = ROOT / ".codex-runs" / "codex.lock"
        if wrapper_lock.exists():
            try:
                with wrapper_lock.open("rb"):
                    pass
            except PermissionError as exc:
                raise ValueError("The Codex wrapper still owns its lock.") from exc
        change(db, row["id"], "interrupted")


def validate_files(paths: list[str]) -> list[str]:
    result = []
    for value in paths:
        path = Path(value)
        if (
            not SAFE_PATH.fullmatch(value) or path.is_absolute() or ".." in path.parts
            or path.as_posix() != value or path.parts[0].startswith(".") or path.parts[0].lower() in {"data", "models"}
            or path.name.upper() in {"AGENTS.MD", "CLAUDE.MD", "PROGRESS.MD", "TASKS.MD"}
            or any(part.startswith(".") for part in path.parts)
            or (ROOT / path).resolve() != ROOT / path or (ROOT / path).is_dir()
        ):
            raise ValueError(f"Expected an exact repository source file path: {value}")
        result.append(value)
    return sorted(set(result))


def fingerprints(files: list[str]) -> dict[str, str | None]:
    return {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() if (ROOT / name).is_file() else None for name in files}


def eligible_correction(db: sqlite3.Connection, parent_id: str, files: list[str]) -> int:
    parent = task(db, parent_id)
    if parent["agent"] != "codex" or parent["state"] != "done" or parent["round"] >= 2:
        raise ValueError("Corrections require a completed Codex task and at most two correction rounds.")
    if db.execute("SELECT 1 FROM tasks WHERE parent = ? LIMIT 1", (parent_id,)).fetchone():
        raise ValueError("A correction already exists. Check its status before continuing.")
    if not files or json.loads(parent["scope"]) != files or json.loads(parent["fingerprints"]) != fingerprints(files):
        raise ValueError("Correction scope or contents changed since the prior task. Review the workspace first.")
    return parent["round"] + 1


# Windows closes the entire owned process tree on cancellation or bridge interruption.
class JobBasicLimits(ctypes.Structure):
    _fields_ = [
        ("process_time", ctypes.c_int64), ("job_time", ctypes.c_int64), ("flags", ctypes.c_ulong),
        ("min_working_set", ctypes.c_size_t), ("max_working_set", ctypes.c_size_t), ("active_processes", ctypes.c_ulong),
        ("affinity", ctypes.c_size_t), ("priority", ctypes.c_ulong), ("scheduling", ctypes.c_ulong),
    ]


class JobLimits(ctypes.Structure):
    _fields_ = [("basic", JobBasicLimits), ("io", ctypes.c_uint64 * 6), ("memory", ctypes.c_size_t * 4)]


@contextlib.contextmanager
def own_process(process: subprocess.Popen):
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    handle = ctypes.c_void_p
    kernel.CreateJobObjectW.restype = handle
    kernel.OpenProcess.restype = handle
    kernel.CloseHandle.argtypes = [handle]
    kernel.SetInformationJobObject.argtypes = [handle, ctypes.c_int, handle, ctypes.c_ulong]
    kernel.AssignProcessToJobObject.argtypes = [handle, handle]
    job_handle = kernel.CreateJobObjectW(None, None)
    if not job_handle:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        limits = JobLimits()
        limits.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not kernel.SetInformationJobObject(job_handle, 9, ctypes.byref(limits), ctypes.sizeof(limits)):
            raise ctypes.WinError(ctypes.get_last_error())
        process_handle = kernel.OpenProcess(0x0101, False, process.pid)  # SET_QUOTA | TERMINATE
        if not process_handle:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            if not kernel.AssignProcessToJobObject(job_handle, process_handle):
                raise ctypes.WinError(ctypes.get_last_error())
        finally:
            kernel.CloseHandle(process_handle)
        yield
    finally:
        kernel.CloseHandle(job_handle)


def run(db: sqlite3.Connection, args: argparse.Namespace) -> int:
    files = validate_files(args.files)
    if args.agent == "claude" and (files or args.correct):
        raise ValueError("Claude bridge responses use text-only review. Run lead for development.")
    with worker_lock():
        recover(db)
        round_number = eligible_correction(db, args.correct, files) if args.correct else 0
        retry = getattr(args, "retry", None)
        if retry:
            prior = task(db, retry)
            if (
                args.task_file or files or prior["agent"] != args.agent or json.loads(prior["scope"])
                or prior["state"] not in {"failed", "usage_limited", "timed_out", "interrupted", "cancelled"}
                or prior["round"] >= 2 or db.execute("SELECT 1 FROM tasks WHERE parent = ?", (retry,)).fetchone()
            ):
                raise ValueError("Retry requires an eligible failed read-only task for this agent, up to two retries.")
            round_number = prior["round"] + 1
            prompt = Path(prior["log"]).with_name("request.md").read_text(encoding="utf-8")
        else:
            if args.task_file is None:
                raise ValueError("Specify --task-file or --retry.")
            prompt = args.task_file.read_text(encoding="utf-8-sig")
            if not prompt.strip():
                raise ValueError("The task file is empty.")
            prompt = (
                "You are responding to a local bridge task. Do not launch any other agent or delegate. "
                "If blocked, include a single actionable question in your response.\n\n" + prompt
            )
        task_id = uuid4().hex
        folder = STATE / task_id
        folder.mkdir()
        log_file = folder / "response.log"
        request = folder / "request.md"
        request.write_text(prompt, encoding="utf-8")
        now = time.time()
        db.execute(
            "INSERT INTO tasks VALUES (?, ?, 'running', ?, ?, ?, ?, NULL, ?, NULL, ?)",
            (task_id, args.agent, now, now, args.correct or retry, round_number, json.dumps(files), str(log_file)),
        )
        print(f"{args.agent} received task {task_id}. Executing.", flush=True)
        state = execute(db, args, task_id, files, request, log_file)
        change(db, task_id, state, fingerprints=fingerprints(files) if state == "done" else None)
        print(f"{args.agent} response for {task_id} ({state})", flush=True)
        if log_file.exists():
            print(read_log(log_file))
        return 0 if state == "done" else 1


def read_log(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig", errors="replace")


def execute(db: sqlite3.Connection, args: argparse.Namespace, task_id: str, files: list[str], request: Path, log: Path) -> str:
    env = {**cli_environment(), CHILD: "1", "TUFU_AI_BRIDGE_TASK": str(request), "TUFU_AI_BRIDGE_ID": task_id}
    start_file = request.with_name("start")
    env["TUFU_AI_BRIDGE_START"] = str(start_file)
    if args.agent == "codex":
        env["TUFU_AI_BRIDGE_SCOPE"] = ",".join(files)
        env["TUFU_AI_BRIDGE_CORRECTION"] = "1" if args.correct else ""
        script = """
[Console]::OutputEncoding = New-Object Text.UTF8Encoding $false
$params = @{ Name = $env:TUFU_AI_BRIDGE_ID; TaskFile = $env:TUFU_AI_BRIDGE_TASK; TimeoutMin = 240 }
if ($env:TUFU_AI_BRIDGE_SCOPE) {
    $params.Sandbox = 'workspace-write'
    $params.Files = $env:TUFU_AI_BRIDGE_SCOPE -split ','
    $params.AllowDirty = $env:TUFU_AI_BRIDGE_CORRECTION -eq '1'
}
$ErrorActionPreference = 'Stop'
& ./scripts/codex_task.ps1 @params
exit $LASTEXITCODE
"""
    else:
        script = """
[Console]::OutputEncoding = New-Object Text.UTF8Encoding $false
$OutputEncoding = [Console]::OutputEncoding
Get-Content -Raw -Encoding UTF8 -LiteralPath $env:TUFU_AI_BRIDGE_TASK |
    claude.cmd -p --tools '' --strict-mcp-config --max-turns 1
exit $LASTEXITCODE
"""
    gate = """
$startBy = [DateTime]::UtcNow.AddSeconds(15)
while (-not (Test-Path -LiteralPath $env:TUFU_AI_BRIDGE_START)) {
    if ([DateTime]::UtcNow -ge $startBy) { exit 1 }
    Start-Sleep -Milliseconds 100
}
"""
    with log.open("wb") as output:
        try:
            process = subprocess.Popen(
                ["powershell.exe", "-NoProfile", "-Command", gate + script], cwd=ROOT, env=env,
                stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT,
            )
        except OSError as exc:
            output.write(str(exc).encode("utf-8"))
            return "failed"
        state = None
        try:
            with own_process(process):
                db.execute("UPDATE tasks SET pid = ? WHERE id = ?", (process.pid, task_id))
                start_file.touch(exist_ok=False)
                deadline = time.monotonic() + args.timeout
                while process.poll() is None:
                    if task(db, task_id)["state"] == "cancelling":
                        state = "cancelled"
                        break
                    if time.monotonic() >= deadline:
                        state = "timed_out"
                        break
                    time.sleep(0.25)
        except KeyboardInterrupt:
            state = "interrupted"
        except OSError as exc:
            state = "failed"
            output.write(f"Process ownership failed: {exc}\n".encode())
        finally:
            # If ownership setup failed, the gate prevented the CLI from starting.
            if not start_file.exists() and process.poll() is None:
                process.kill()
            process.wait(timeout=15)
        if state:
            return state
    report = read_log(log)
    if process.returncode:
        return "usage_limited" if LIMIT.search(report) else "failed"
    return "done"


def monitor(db: sqlite3.Connection) -> None:
    print("Codex Assistant online. Waiting for Claude. Press Ctrl+C to close the monitor.", flush=True)
    cursor = time.time()
    seen = {}
    while True:
        for row in db.execute("SELECT * FROM tasks WHERE updated >= ? OR state IN ('running', 'cancelling') ORDER BY created", (cursor,)):
            entry = row["id"]
            if seen.get(entry) != row["state"]:
                seen[entry] = row["state"]
                print(f"{row['agent']} {entry} {row['state']}", flush=True)
                if row["state"] not in {"running", "cancelling"} and Path(row["log"]).exists():
                    print(read_log(Path(row["log"])), flush=True)
        time.sleep(1)


def main() -> int:
    # Redirected Windows consoles may otherwise fail on Khmer or other provider output.
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    runner = commands.add_parser("run")
    runner.add_argument("agent", choices=("codex", "claude"))
    runner.add_argument("--task-file", type=Path)
    runner.add_argument("--files", nargs="+", default=[])
    followup = runner.add_mutually_exclusive_group()
    followup.add_argument("--correct")
    followup.add_argument("--retry")
    runner.add_argument("--timeout", type=int, metavar="SECONDS", default=1800)
    lead = commands.add_parser("lead")
    lead.add_argument("--monitor", action="store_true", help="Open the assistant monitor in a new console.")
    commands.add_parser("watch")
    commands.add_parser("recover")
    status = commands.add_parser("status")
    status.add_argument("id", nargs="?")
    cancel = commands.add_parser("cancel")
    cancel.add_argument("id")
    args = parser.parse_args()
    try:
        with contextlib.closing(connect()) as db:
            if args.command == "run":
                if not 1 <= args.timeout <= 7200:
                    raise ValueError("Timeout must be 1–7200 seconds.")
                return run(db, args)
            if args.command == "lead":
                watcher = None
                try:
                    if args.monitor:
                        watcher = subprocess.Popen(
                            [sys.executable, __file__, "watch"], cwd=ROOT, creationflags=subprocess.CREATE_NEW_CONSOLE,
                        )
                    return subprocess.call(
                        ["powershell.exe", "-NoProfile", "-Command", "claude.cmd --append-system-prompt $env:TUFU_AI_LEAD_PROMPT"],
                        cwd=ROOT, env={**cli_environment(), "TUFU_AI_LEAD_PROMPT": LEAD_PROMPT},
                    )
                finally:
                    if watcher is not None and watcher.poll() is None:
                        watcher.terminate()
                        watcher.wait()
            if args.command == "watch":
                monitor(db)
            if args.command == "recover":
                with worker_lock():
                    recover(db)
            if args.command == "status":
                rows = [task(db, args.id)] if args.id else db.execute("SELECT * FROM tasks ORDER BY created DESC LIMIT 20")
                for row in rows:
                    print(f"{row['id']} {row['agent']} {row['state']} {row['log']}")
            if args.command == "cancel":
                if not TASK_ID.fullmatch(args.id) or not db.execute(
                    "UPDATE tasks SET state = 'cancelling', updated = ? WHERE id = ? AND state = 'running'",
                    (time.time(), args.id),
                ).rowcount:
                    raise ValueError("No running task with that ID.")
    except (ValueError, OSError, sqlite3.Error, subprocess.SubprocessError) as exc:
        print(exc, file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
