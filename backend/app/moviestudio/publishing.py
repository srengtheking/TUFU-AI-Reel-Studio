"""Publishing an approved movie piece (movie, trailer or reel) through the normal publishing path.

Creative approval (``review.py``) is not publishing approval. This module only lets an owner *request* publishing of a
piece whose exact current file is approved: it places a copy of that file as the output of a finished ``movie_export``
job (so the existing publisher, approval records, Telegram publishing approval, platform checks and analytics work
unchanged) and creates the posts with ``require_approval`` — they wait for the separate publishing approval and are
never approved automatically here. Posters are pictures and are not published by this path."""

from __future__ import annotations

import json
import os
import shutil
import time
import uuid

from .. import vault
from ..approvals import ApprovalError, content_hash
from ..config import Settings
from ..db import session
from . import review, scenerender

VIDEO_PIECES = ("movie", "trailer", "reel1", "reel2", "reel3")


def export(settings: Settings, rid: str) -> dict:
    """A finished job whose output is a byte-identical copy of the approved piece (reused while it still matches)."""
    r = review.get(settings, rid)
    if not r:
        raise ApprovalError("Unknown review")
    if r["piece"] not in VIDEO_PIECES:
        raise ApprovalError("Only the movie, the trailer and the reels can be published (posters are pictures)")
    if r["status"] != review.APPROVED or not review.is_approved(settings, r["project_id"], r["version"], r["rkey"], r["piece"]):
        raise ApprovalError("Publish only a piece you approved, whose file has not changed since (and whose movie did not fail QC)")
    src = scenerender.movie_dir(settings, r["project_id"]) / r["file"]
    if not src.is_file() or content_hash(src) != r["content_hash"]:
        raise ApprovalError("The approved file changed or is missing; review it again")
    info = r.get("info") or {}
    name = f"{r['piece']}.mp4"
    with session(settings) as c:
        for row in c.execute("SELECT id, params FROM jobs WHERE kind='movie_export' AND status='done' ORDER BY created_at DESC").fetchall():
            if json.loads(row["params"] or "{}").get("review_id") == rid:
                out = settings.jobs_dir / row["id"] / "out" / name
                if out.is_file() and content_hash(out) == r["content_hash"]:
                    return {"video_job_id": row["id"], "video_file": name, "reused": True}
    jid = uuid.uuid4().hex
    out_dir = settings.jobs_dir / jid / "out"
    out_dir.mkdir(parents=True, exist_ok=True)
    dst = out_dir / name
    try:
        os.link(src, dst)  # same volume: no second copy on disk; the publisher only reads it
    except OSError:
        shutil.copy2(src, dst)
    if content_hash(dst) != r["content_hash"]:
        shutil.rmtree(settings.jobs_dir / jid, ignore_errors=True)
        raise ApprovalError("The copy does not match the approved file")
    now = time.time()
    title = f"{info.get('title') or 'Movie'} — {review.label(r['piece'])}"
    params = {"review_id": rid, "project_id": r["project_id"], "version": r["version"], "rkey": r["rkey"], "piece": r["piece"],
              "content_hash": r["content_hash"], "lang": "km"}
    with session(settings) as c:
        c.execute("INSERT INTO jobs (id, kind, title, status, progress, message, params, max_attempts, created_at, updated_at, "
                  "scheduled_for, notes, outputs, result, finished_at) VALUES (?,?,?,'done',100,'Ready',?,?,?,?,'','',?,?,?)",
                  (jid, "movie_export", title[:200], json.dumps(params), settings.max_attempts, now, now, json.dumps([name]),
                   json.dumps({"source": "approved movie piece", "review_id": rid}), now))
    return {"video_job_id": jid, "video_file": name, "reused": False}


def request_publish(settings: Settings, rid: str, account_ids: list[str], *, title: str, description: str = "", hashtags: str = "",
                    privacy: str = "", scheduled_at: float | None = None, actor: str = "web") -> dict:
    """Create the posts; each one waits for the publishing approval (Telegram / web per APPROVAL_CHANNEL)."""
    from ..approvals import default_privacy
    from ..publish import accounts, service
    from ..publish.base import PublishError

    if not account_ids:
        raise ApprovalError("Choose at least one account")
    ex = export(settings, rid)
    results = []
    for aid in account_ids:
        try:
            acc = accounts.get(settings, aid) or {}
            job, created = service.create(settings, video_job_id=ex["video_job_id"], account_id=aid, title=title, description=description,
                                          hashtags=hashtags, privacy=privacy or default_privacy(acc.get("platform", "")), scheduled_at=scheduled_at, video_file=ex["video_file"],
                                          approve=False, require_approval=True, actor=actor, source="movie")
            results.append({"account_id": aid, "ok": True, "duplicate": not created, "job": service.public(job)})
        except PublishError as e:
            results.append({"account_id": aid, "ok": False, "error": vault.redact(settings, str(e))})
    return ex | {"results": results}
