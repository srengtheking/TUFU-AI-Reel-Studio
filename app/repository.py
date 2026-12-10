"""Persistence for jobs (durable queue) and library assets."""

from __future__ import annotations

import json
import sqlite3
import time
import uuid
from typing import Any

from .config import Settings
from .db import immediate, session

ACTIVE = ("queued", "running")
TERMINAL = ("done", "failed", "cancelled")
JSON_FIELDS = ("params", "result", "outputs")


def _row_to_job(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    job = dict(row)
    for f in JSON_FIELDS:
        try:
            job[f] = json.loads(job[f] or ("[]" if f == "outputs" else "{}"))
        except json.JSONDecodeError:
            job[f] = [] if f == "outputs" else {}
    job["cancel_requested"] = bool(job["cancel_requested"])
    return job


class JobRepo:
    def __init__(self, settings: Settings):
        self.s = settings

    def create(
        self,
        kind: str,
        params: dict,
        title: str = "",
        scheduled_for: str = "",
        notes: str = "",
    ) -> dict:
        now = time.time()
        jid = uuid.uuid4().hex
        with session(self.s) as c:
            c.execute(
                "INSERT INTO jobs (id, kind, title, status, progress, message, params, max_attempts, created_at, updated_at, scheduled_for, notes)"
                " VALUES (?, ?, ?, 'queued', 0, 'Waiting in queue', ?, ?, ?, ?, ?, ?)",
                (
                    jid,
                    kind,
                    title[:200],
                    json.dumps(params),
                    self.s.max_attempts,
                    now,
                    now,
                    scheduled_for[:40],
                    notes[:2000],
                ),
            )
        return self.get(jid)  # type: ignore[return-value]

    def get(self, jid: str) -> dict | None:
        with session(self.s) as c:
            return _row_to_job(
                c.execute("SELECT * FROM jobs WHERE id=?", (jid,)).fetchone()
            )

    def list(
        self,
        limit: int = 50,
        offset: int = 0,
        status: str | None = None,
        kind: str | None = None,
    ) -> tuple[list[dict], int]:
        where, args = [], []
        if status:
            where.append("status=?")
            args.append(status)
        if kind:
            where.append("kind=?")
            args.append(kind)
        clause = ("WHERE " + " AND ".join(where)) if where else ""
        with session(self.s) as c:
            total = c.execute(f"SELECT COUNT(*) FROM jobs {clause}", args).fetchone()[0]
            rows = c.execute(
                f"SELECT * FROM jobs {clause} ORDER BY created_at DESC LIMIT ? OFFSET ?",
                [*args, limit, offset],
            ).fetchall()
        return [_row_to_job(r) for r in rows], total  # type: ignore[misc]

    def claim_next(self, worker_id: str) -> dict | None:
        """Atomically move the oldest queued job to running for this worker."""
        now = time.time()
        with session(self.s) as c, immediate(c):
            row = c.execute(
                "SELECT id FROM jobs WHERE status='queued' AND (not_before IS NULL OR not_before <= ?) ORDER BY created_at LIMIT 1",
                (now,),
            ).fetchone()
            if not row:
                return None
            cur = c.execute(
                "UPDATE jobs SET status='running', worker_id=?, heartbeat_at=?, started_at=?, updated_at=?,"
                " attempts=attempts+1, message='Starting' WHERE id=? AND status='queued'",
                (worker_id, now, now, now, row["id"]),
            )
            if cur.rowcount != 1:
                return None
            return _row_to_job(
                c.execute("SELECT * FROM jobs WHERE id=?", (row["id"],)).fetchone()
            )

    @staticmethod
    def _owned(worker_id: str | None) -> tuple[str, tuple]:
        """Fencing clause: a worker may only change a job it still owns (a recovered job may belong to another worker)."""
        return (" AND worker_id=? AND status='running'", (worker_id,)) if worker_id else ("", ())

    def pause(self, jid: str, resume_at: float, message: str, worker_id: str | None = None) -> bool:
        """Quota pause: back to the queue, not claimable before ``resume_at``; the attempt is not counted."""
        own, args = self._owned(worker_id)
        with session(self.s) as c:
            return c.execute(
                "UPDATE jobs SET status='queued', worker_id=NULL, not_before=?, attempts=MAX(0, attempts-1), message=?,"
                " updated_at=? WHERE id=? AND status='running'" + own,
                (resume_at, message[:500], time.time(), jid, *args),
            ).rowcount > 0

    HOLD_UNTIL = 4102444800.0  # 2100-01-01: "paused by the user" (resume clears it)

    def hold(self, jid: str) -> dict | None:
        """User pause of a queued job (a running job must be cancelled; it can be retried later)."""
        with session(self.s) as c:
            n = c.execute("UPDATE jobs SET not_before=?, message='Paused (press Resume to continue)', updated_at=? "
                          "WHERE id=? AND status='queued'", (self.HOLD_UNTIL, time.time(), jid)).rowcount
        return self.get(jid) if n else None

    def resume(self, jid: str) -> dict | None:
        with session(self.s) as c:
            n = c.execute("UPDATE jobs SET not_before=NULL, message='Waiting in queue', updated_at=? "
                          "WHERE id=? AND status='queued'", (time.time(), jid)).rowcount
        return self.get(jid) if n else None

    def heartbeat(self, jid: str, worker_id: str) -> bool:
        """Refresh the claim. False means this worker no longer owns the job (recovered, cancelled or finished)."""
        with session(self.s) as c:
            return c.execute(
                "UPDATE jobs SET heartbeat_at=? WHERE id=? AND worker_id=? AND status='running'",
                (time.time(), jid, worker_id),
            ).rowcount > 0

    def progress(self, jid: str, progress: int, message: str) -> None:
        with session(self.s) as c:
            c.execute(
                "UPDATE jobs SET progress=?, message=?, updated_at=?, heartbeat_at=? WHERE id=? AND status='running'",
                (
                    max(0, min(99, int(progress))),
                    message[:500],
                    time.time(),
                    time.time(),
                    jid,
                ),
            )

    def finish(self, jid: str, outputs: list[str], result: dict, worker_id: str | None = None) -> bool:
        now = time.time()
        own, args = self._owned(worker_id)
        with session(self.s) as c:
            return c.execute(
                "UPDATE jobs SET status='done', progress=100, message='Ready', outputs=?, result=?, error='',"
                " finished_at=?, updated_at=? WHERE id=?" + own,
                (json.dumps(outputs), json.dumps(result), now, now, jid, *args),
            ).rowcount > 0

    def fail(
        self, jid: str, error: str, status: str = "failed", result: dict | None = None,
        worker_id: str | None = None, category: str | None = None,
    ) -> bool:
        now = time.time()
        msg = (
            "Cancelled"
            if status == "cancelled"
            else error.strip().splitlines()[-1][:300] if error.strip() else "Failed"
        )
        own, args = self._owned(worker_id)
        # the failure category is merged into the existing result so partial results stay visible
        with session(self.s) as c:
            return c.execute(
                "UPDATE jobs SET status=?, message=?, error=?, finished_at=?, updated_at=?, result=CASE WHEN ? IS NULL "
                "THEN COALESCE(?, result) ELSE json_set(CASE WHEN json_valid(COALESCE(?, result)) THEN COALESCE(?, result) "
                "ELSE '{}' END, '$.error_category', ?) END WHERE id=?" + own,
                (
                    status,
                    msg,
                    error[-4000:],
                    now,
                    now,
                    category,
                    *([json.dumps(result) if result is not None else None] * 3),
                    category,
                    jid,
                    *args,
                ),
            ).rowcount > 0

    def request_cancel(self, jid: str) -> dict | None:
        now = time.time()
        with session(self.s) as c, immediate(c):
            job = c.execute("SELECT status FROM jobs WHERE id=?", (jid,)).fetchone()
            if not job:
                return None
            if job["status"] == "queued":
                c.execute(
                    "UPDATE jobs SET status='cancelled', message='Cancelled', cancel_requested=1, finished_at=?, updated_at=? WHERE id=?",
                    (now, now, jid),
                )
            elif job["status"] == "running":
                c.execute(
                    "UPDATE jobs SET cancel_requested=1, message='Cancelling…', updated_at=? WHERE id=?",
                    (now, jid),
                )
        return self.get(jid)

    def is_cancel_requested(self, jid: str) -> bool:
        with session(self.s) as c:
            row = c.execute(
                "SELECT cancel_requested FROM jobs WHERE id=?", (jid,)
            ).fetchone()
        return bool(row and row[0])

    def retry(self, jid: str) -> dict | None:
        """Re-queue a failed or cancelled job (same id, attempts reset)."""
        now = time.time()
        with session(self.s) as c, immediate(c):
            cur = c.execute(
                "UPDATE jobs SET status='queued', progress=0, message='Waiting in queue (retry)', error='', attempts=0,"
                " cancel_requested=0, worker_id=NULL, outputs='[]', finished_at=NULL, updated_at=? "
                "WHERE id=? AND status IN ('failed','cancelled') AND kind!='legacy'",
                (now, jid),
            )
            if cur.rowcount != 1:
                return None
        return self.get(jid)

    def rerun(self, jid: str, message: str = "Re-rendering") -> dict | None:
        """Render a finished job again with the same parameters (quality repair). Outputs stay on disk until replaced."""
        with session(self.s) as c, immediate(c):
            cur = c.execute(
                "UPDATE jobs SET status='queued', progress=0, message=?, error='', attempts=0, cancel_requested=0, worker_id=NULL, "
                "finished_at=NULL, updated_at=? WHERE id=? AND status='done' AND kind!='legacy'",
                (message[:300], time.time(), jid),
            )
            if cur.rowcount != 1:
                return None
        return self.get(jid)

    def requeue(self, jid: str, message: str = "Re-queued (worker stopped)", worker_id: str | None = None) -> bool:
        """Put a running job back in the queue without counting the interrupted attempt."""
        own, args = self._owned(worker_id)
        with session(self.s) as c:
            return c.execute(
                "UPDATE jobs SET status='queued', worker_id=NULL, progress=0, message=?, attempts=MAX(0, attempts-1), updated_at=? "
                "WHERE id=? AND status='running'" + own,
                (message, time.time(), jid, *args),
            ).rowcount > 0

    def recover_stale(self, stale_after: float) -> list[str]:
        """Requeue (or fail) running jobs whose worker stopped heart-beating."""
        cutoff = time.time() - stale_after
        changed: list[str] = []
        now = time.time()
        with session(self.s) as c, immediate(c):
            rows = c.execute(
                "SELECT id, attempts, max_attempts, cancel_requested FROM jobs WHERE status='running' AND (heartbeat_at IS NULL OR heartbeat_at < ?)",
                (cutoff,),
            ).fetchall()
            for r in rows:
                if r["cancel_requested"]:
                    c.execute(
                        "UPDATE jobs SET status='cancelled', message='Cancelled', finished_at=?, updated_at=? WHERE id=?",
                        (now, now, r["id"]),
                    )
                elif r["attempts"] < r["max_attempts"]:
                    c.execute(
                        "UPDATE jobs SET status='queued', worker_id=NULL, progress=0, message='Re-queued after interrupted worker', updated_at=? WHERE id=?",
                        (now, r["id"]),
                    )
                else:
                    c.execute(
                        "UPDATE jobs SET status='failed', message='Interrupted (worker restarted too many times)', error='interrupted', finished_at=?, updated_at=? WHERE id=?",
                        (now, now, r["id"]),
                    )
                changed.append(r["id"])
        return changed

    def update_meta(
        self, jid: str, title: str | None, scheduled_for: str | None, notes: str | None
    ) -> dict | None:
        sets, args = [], []
        for col, val, n in (
            ("title", title, 200),
            ("scheduled_for", scheduled_for, 40),
            ("notes", notes, 2000),
        ):
            if val is not None:
                sets.append(f"{col}=?")
                args.append(val[:n])
        if sets:
            with session(self.s) as c:
                c.execute(
                    f"UPDATE jobs SET {', '.join(sets)}, updated_at=? WHERE id=?",
                    [*args, time.time(), jid],
                )
        return self.get(jid)

    def delete(self, jid: str) -> bool:
        with session(self.s) as c:
            return (
                c.execute(
                    "DELETE FROM jobs WHERE id=? AND status NOT IN ('queued','running')",
                    (jid,),
                ).rowcount
                == 1
            )

    def last_heartbeat(self) -> float | None:
        with session(self.s) as c:
            row = c.execute(
                "SELECT MAX(heartbeat_at) FROM jobs WHERE status='running'"
            ).fetchone()
        return row[0] if row else None

    def counts(self) -> dict[str, int]:
        with session(self.s) as c:
            return {
                r[0]: r[1]
                for r in c.execute("SELECT status, COUNT(*) FROM jobs GROUP BY status")
            }


class AssetRepo:
    def __init__(self, settings: Settings):
        self.s = settings

    def add(self, asset: dict) -> dict:
        asset = {**asset, "created_at": time.time()}
        cols = ", ".join(asset)
        with session(self.s) as c:
            c.execute(
                f"INSERT INTO assets ({cols}) VALUES ({', '.join('?' * len(asset))})",
                list(asset.values()),
            )
        return self.get(asset["id"])  # type: ignore[return-value]

    def get(self, aid: str) -> dict | None:
        with session(self.s) as c:
            row = c.execute("SELECT * FROM assets WHERE id=?", (aid,)).fetchone()
        if not row:
            return None
        d = dict(row)
        d["has_audio"] = bool(d["has_audio"])
        return d

    def list(self, kind: str | None = None, limit: int = 200) -> list[dict]:
        with session(self.s) as c:
            if kind:
                rows = c.execute(
                    "SELECT * FROM assets WHERE kind=? ORDER BY created_at DESC LIMIT ?",
                    (kind, limit),
                ).fetchall()
            else:
                rows = c.execute(
                    "SELECT * FROM assets ORDER BY created_at DESC LIMIT ?", (limit,)
                ).fetchall()
        return [{**dict(r), "has_audio": bool(r["has_audio"])} for r in rows]

    def find_by_origin(self, origin: str) -> dict | None:
        if not origin:
            return None
        with session(self.s) as c:
            row = c.execute(
                "SELECT id FROM assets WHERE origin=? ORDER BY created_at DESC LIMIT 1",
                (origin,),
            ).fetchone()
        return self.get(row["id"]) if row else None

    def find_by_sha256(self, sha: str, kind: str | None = None) -> dict | None:
        if not sha:
            return None
        with session(self.s) as c:
            row = c.execute(
                "SELECT id FROM assets WHERE sha256=? AND (? IS NULL OR kind=?) ORDER BY created_at LIMIT 1",
                (sha, kind, kind),
            ).fetchone()
        return self.get(row["id"]) if row else None

    def search(
        self,
        words: list[str],
        kinds: tuple[str, ...] = ("image", "video"),
        limit: int = 20,
    ) -> list[dict]:
        """Library assets whose name or tags contain any of ``words`` (case-insensitive), best match first."""
        words = [w.lower() for w in words if len(w) >= 3][:8]
        if not words:
            return []
        rows = [a for a in self.list(limit=2000) if a["kind"] in kinds]
        scored = []
        for a in rows:
            hay = f"{a.get('original_name', '')} {a.get('tags', '')}".lower()
            score = sum(1 for w in words if w in hay)
            if score:
                scored.append((score, a["created_at"], a))
        scored.sort(key=lambda x: (-x[0], -x[1]))
        return [a for *_, a in scored[:limit]]

    def update_tags(self, aid: str, tags: str) -> dict | None:
        with session(self.s) as c:
            c.execute("UPDATE assets SET tags=? WHERE id=?", (tags[:300], aid))
        return self.get(aid)

    def update_license(
        self, aid: str, source: str | None, license: str | None
    ) -> dict | None:
        with session(self.s) as c:
            if source is not None:
                c.execute("UPDATE assets SET source=? WHERE id=?", (source[:300], aid))
            if license is not None:
                c.execute(
                    "UPDATE assets SET license=? WHERE id=?", (license[:300], aid)
                )
        return self.get(aid)

    def delete(self, aid: str) -> bool:
        with session(self.s) as c:
            return c.execute("DELETE FROM assets WHERE id=?", (aid,)).rowcount == 1


class VoicePresetRepo:
    FIELDS = (
        "name",
        "engine",
        "lang",
        "edge_voice",
        "rate",
        "design",
        "emotion",
        "ref_asset_id",
        "ref_text",
        "consent",
        "consent_at",
        "cfg",
        "steps",
        "seed",
        "profile",
        "delivery",
    )

    def __init__(self, settings: Settings):
        self.s = settings

    @staticmethod
    def _out(row) -> dict:  # type: ignore[no-untyped-def]
        d = dict(row)
        try:
            d["profile"] = json.loads(d.get("profile") or "{}")
        except ValueError:
            d["profile"] = {}
        return d

    def add(self, preset: dict) -> dict:
        row = {
            "id": uuid.uuid4().hex,
            **{k: preset[k] for k in self.FIELDS if k in preset},
            "created_at": time.time(),
        }
        if isinstance(row.get("profile"), dict):
            row["profile"] = json.dumps(row["profile"], ensure_ascii=False)
        with session(self.s) as c:
            c.execute(
                f"INSERT INTO voice_presets ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})",
                list(row.values()),
            )
        return self.get(row["id"])  # type: ignore[return-value]

    def get(self, pid: str) -> dict | None:
        with session(self.s) as c:
            row = c.execute("SELECT * FROM voice_presets WHERE id=?", (pid,)).fetchone()
        return self._out(row) if row else None

    def list(self) -> list[dict]:
        with session(self.s) as c:
            return [
                self._out(r)
                for r in c.execute(
                    "SELECT * FROM voice_presets ORDER BY created_at DESC"
                )
            ]

    def update(self, pid: str, changes: dict) -> dict | None:
        changes = {k: (json.dumps(v, ensure_ascii=False) if k == "profile" and isinstance(v, dict) else v)
                   for k, v in changes.items() if k in self.FIELDS}
        if changes:
            with session(self.s) as c:
                c.execute(
                    f"UPDATE voice_presets SET {', '.join(f'{k}=?' for k in changes)} WHERE id=?",
                    [*changes.values(), pid],
                )
        return self.get(pid)

    def delete(self, pid: str) -> bool:
        with session(self.s) as c:
            return (
                c.execute("DELETE FROM voice_presets WHERE id=?", (pid,)).rowcount > 0
            )

    def using_asset(self, aid: str) -> list[dict]:
        with session(self.s) as c:
            return [
                self._out(r)
                for r in c.execute(
                    "SELECT * FROM voice_presets WHERE ref_asset_id=?", (aid,)
                )
            ]
