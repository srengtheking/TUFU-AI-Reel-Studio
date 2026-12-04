"""SQLite connection helpers and schema migrations."""

from __future__ import annotations

import json
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from .config import Settings

MIGRATIONS: list[str] = [
    # v1: durable job queue + asset library
    """
    CREATE TABLE IF NOT EXISTS jobs (
        id TEXT PRIMARY KEY,
        kind TEXT NOT NULL,
        title TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL,
        progress INTEGER NOT NULL DEFAULT 0,
        message TEXT NOT NULL DEFAULT '',
        params TEXT NOT NULL DEFAULT '{}',
        result TEXT NOT NULL DEFAULT '{}',
        outputs TEXT NOT NULL DEFAULT '[]',
        error TEXT NOT NULL DEFAULT '',
        attempts INTEGER NOT NULL DEFAULT 0,
        max_attempts INTEGER NOT NULL DEFAULT 2,
        cancel_requested INTEGER NOT NULL DEFAULT 0,
        worker_id TEXT,
        heartbeat_at REAL,
        created_at REAL NOT NULL,
        updated_at REAL NOT NULL,
        started_at REAL,
        finished_at REAL,
        legacy_dir TEXT
    );
    CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status, created_at);
    CREATE TABLE IF NOT EXISTS assets (
        id TEXT PRIMARY KEY,
        kind TEXT NOT NULL,
        filename TEXT NOT NULL,
        original_name TEXT NOT NULL DEFAULT '',
        mime TEXT NOT NULL DEFAULT '',
        bytes INTEGER NOT NULL DEFAULT 0,
        width INTEGER,
        height INTEGER,
        duration REAL,
        has_audio INTEGER NOT NULL DEFAULT 0,
        source TEXT NOT NULL DEFAULT 'user-upload',
        license TEXT NOT NULL DEFAULT 'user-owned',
        sha256 TEXT NOT NULL DEFAULT '',
        created_at REAL NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_assets_kind ON assets(kind, created_at);
    """,
    # v2: content calendar / export metadata
    """
    ALTER TABLE jobs ADD COLUMN scheduled_for TEXT NOT NULL DEFAULT '';
    ALTER TABLE jobs ADD COLUMN notes TEXT NOT NULL DEFAULT '';
    """,
    # v3: provenance for stock / AI-generated assets and keyword tags for library matching
    """
    ALTER TABLE assets ADD COLUMN origin TEXT NOT NULL DEFAULT '';
    ALTER TABLE assets ADD COLUMN attribution TEXT NOT NULL DEFAULT '';
    ALTER TABLE assets ADD COLUMN tags TEXT NOT NULL DEFAULT '';
    CREATE INDEX IF NOT EXISTS idx_assets_origin ON assets(origin);
    """,
    # v4: reusable voice presets (Edge voice, VoxCPM2 voice design / emotion / authorised cloning)
    """
    CREATE TABLE IF NOT EXISTS voice_presets (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        engine TEXT NOT NULL,              -- edge | voxcpm
        lang TEXT NOT NULL DEFAULT 'any',  -- en | km | any
        edge_voice TEXT NOT NULL DEFAULT '',
        rate INTEGER NOT NULL DEFAULT 0,
        design TEXT NOT NULL DEFAULT '',   -- VoxCPM voice description, e.g. "warm young female voice"
        emotion TEXT NOT NULL DEFAULT '',
        ref_asset_id TEXT,                 -- reference audio for cloning (library asset)
        ref_text TEXT NOT NULL DEFAULT '', -- exact transcript of the reference (optional, better similarity)
        consent TEXT NOT NULL DEFAULT '',  -- consent statement recorded for a cloned voice
        consent_at REAL,
        cfg REAL NOT NULL DEFAULT 2.0,
        steps INTEGER NOT NULL DEFAULT 10,
        seed INTEGER,
        created_at REAL NOT NULL,
        FOREIGN KEY (ref_asset_id) REFERENCES assets(id) ON DELETE RESTRICT
    );
    """,
]


def connect(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(
        path, timeout=30, isolation_level=None
    )  # autocommit; explicit BEGIN where needed
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=30000")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


@contextmanager
def session(settings: Settings) -> Iterator[sqlite3.Connection]:
    conn = connect(settings.db_path)
    try:
        yield conn
    finally:
        conn.close()


@contextmanager
def immediate(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """Write transaction that takes the RESERVED lock up front (atomic claims)."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    else:
        conn.execute("COMMIT")


def migrate(settings: Settings) -> int:
    with session(settings) as conn:
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        for i, sql in enumerate(MIGRATIONS[version:], start=version + 1):
            with immediate(conn):
                for stmt in [s.strip() for s in sql.split(";") if s.strip()]:
                    conn.execute(stmt)
                conn.execute(f"PRAGMA user_version={i}")
            version = i
        _import_legacy(settings, conn)
        return version


def _import_legacy(settings: Settings, conn: sqlite3.Connection) -> None:
    """Copy jobs from the original MVP database (data/jobs.db) without modifying it."""
    legacy = settings.data_dir / "jobs.db"
    if not legacy.exists():
        return
    marker = settings.data_dir / ".legacy_imported"
    if marker.exists():
        return
    try:
        old = sqlite3.connect(legacy)
        rows = old.execute(
            "SELECT id, status, progress, message, outputs FROM jobs"
        ).fetchall()
        old.close()
    except sqlite3.Error:
        return
    now = time.time()
    with immediate(conn):
        for jid, status, progress, message, outputs in rows:
            status = status if status in ("done", "failed") else "failed"
            conn.execute(
                "INSERT OR IGNORE INTO jobs (id, kind, title, status, progress, message, outputs, created_at, updated_at, legacy_dir)"
                " VALUES (?, 'legacy', 'Imported MVP job', ?, ?, ?, ?, ?, ?, ?)",
                (
                    jid,
                    status,
                    progress or 0,
                    message or "",
                    outputs or "[]",
                    now,
                    now,
                    str(settings.data_dir / jid),
                ),
            )
    marker.write_text(json.dumps({"imported": len(rows), "at": now}))
