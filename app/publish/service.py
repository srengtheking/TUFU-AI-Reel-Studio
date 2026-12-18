"""Publish jobs: one row per (video, account). Durable, idempotent and independent per platform.

Life cycle: awaiting_approval -> queued -> uploading -> processing -> published | scheduled | draft | sent_to_inbox,
or retry (transient error, exponential backoff) / failed / cancelled. A worker claims a row atomically (lock with
expiry), saves resumable progress in ``state`` after every step, and a crashed upload resumes from that state.
"""

from __future__ import annotations

import hashlib
import json
import logging
import subprocess
import time
import uuid
from pathlib import Path

from .. import entitlements, vault
from ..config import Settings
from ..db import immediate, session
from ..providers import ProviderError
from ..repository import JobRepo
from . import accounts, platform
from .base import PublishContext, PublishError

log = logging.getLogger("tufu.publish")

LOCK_TTL = 15 * 60
POLL_EVERY = 20.0
PROCESSING_TIMEOUT = 3 * 3600
FINAL = {"published", "scheduled", "draft", "sent_to_inbox", "failed", "cancelled"}
NATIVE_SCHEDULE = {"youtube", "facebook"}  # these platforms hold the post until the scheduled time themselves


class CancelledPublish(Exception):
    pass


def _decode(row) -> dict:  # type: ignore[no-untyped-def]
    d = dict(row)
    d["options"] = json.loads(d.get("options") or "{}")
    d["state"] = json.loads(d.get("state") or "{}")
    return d


def get(settings: Settings, pid: str) -> dict | None:
    with session(settings) as c:
        r = c.execute("SELECT * FROM publish_jobs WHERE id=?", (pid,)).fetchone()
    return _decode(r) if r else None


def public(job: dict) -> dict:
    """API view: no internal upload URLs / session URIs (they are bearer-like secrets)."""
    out = {k: v for k, v in job.items() if k not in ("state", "locked_by")}
    st = job.get("state") or {}
    out["notes"] = [st[k] for k in ("thumbnail_note",) if st.get(k)]
    out["options"] = {k: v for k, v in (job.get("options") or {}).items() if k not in ("thumbnail_path",)}
    return out


def list_jobs(settings: Settings, *, video_job_id: str | None = None, status: str | None = None, platform_name: str | None = None,
              limit: int = 200) -> list[dict]:
    q, args = "SELECT * FROM publish_jobs WHERE 1=1", []
    if video_job_id:
        q += " AND video_job_id=?"
        args.append(video_job_id)
    if status:
        q += " AND status=?"
        args.append(status)
    if platform_name:
        q += " AND platform=?"
        args.append(platform_name)
    with session(settings) as c:
        rows = c.execute(q + " ORDER BY COALESCE(scheduled_at, created_at) DESC LIMIT ?", (*args, limit)).fetchall()
    return [_decode(r) for r in rows]


def _update(settings: Settings, pid: str, **f) -> None:
    f["updated_at"] = time.time()
    for k in ("options", "state"):
        if k in f and not isinstance(f[k], str):
            f[k] = json.dumps(f[k])
    with session(settings) as c:
        c.execute(f"UPDATE publish_jobs SET {', '.join(f'{k}=?' for k in f)} WHERE id=?", (*f.values(), pid))


# ------------------------------------------------------------------ video helpers
def video_path(settings: Settings, video_job_id: str, name: str) -> Path:
    job = JobRepo(settings).get(video_job_id)
    if job and job["kind"] == "anime_dub":
        raise PublishError("Episode review copies cannot be published")
    if not job or job["status"] != "done":
        raise PublishError("The video job is not finished")
    if name not in job["outputs"] or not name.endswith(".mp4"):
        raise PublishError(f"{name} is not an MP4 output of this job")
    p = (settings.jobs_dir / video_job_id / "out" / name).resolve()
    if not p.is_relative_to(settings.data_dir.resolve()) or not p.is_file():
        raise PublishError("The video file is missing")
    return p


def video_info(path: Path) -> dict:
    from ..media.ffmpeg import probe

    d = probe(path)
    v = next((s for s in d.get("streams", []) if s.get("codec_type") == "video"), {})
    a = next((s for s in d.get("streams", []) if s.get("codec_type") == "audio"), {})
    num, _, den = str(v.get("avg_frame_rate") or v.get("r_frame_rate") or "30/1").partition("/")
    try:
        fps = float(num) / float(den or 1)
    except (ValueError, ZeroDivisionError):
        fps = 0.0
    return {"width": int(v.get("width") or 0), "height": int(v.get("height") or 0), "fps": round(fps, 2),
            "duration": float((d.get("format") or {}).get("duration") or 0), "vcodec": v.get("codec_name"),
            "acodec": a.get("codec_name"), "sample_rate": int(a.get("sample_rate") or 0), "size": path.stat().st_size}


def thumbnail(settings: Settings, video_job_id: str, video: Path, at: float = 1.0) -> Path:
    """A JPEG frame for platforms that accept a custom thumbnail (stored next to the job outputs, not served)."""
    out = settings.jobs_dir / video_job_id / "publish-thumb.jpg"
    if not out.exists():
        subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{at:.2f}", "-i", str(video),
                        "-frames:v", "1", "-q:v", "3", str(out)], check=True, timeout=60, capture_output=True)
    return out


# ------------------------------------------------------------------ create / approve / cancel / retry
def idempotency_key(video_job_id: str, video_file: str, account_id: str) -> str:
    return hashlib.sha256(f"{video_job_id}|{video_file}|{account_id}".encode()).hexdigest()


def create(settings: Settings, *, video_job_id: str, account_id: str, title: str, description: str = "", hashtags: str = "",
           privacy: str = "", options: dict | None = None, scheduled_at: float | None = None, video_file: str = "reel.mp4",
           approve: bool = False, require_approval: bool = False, actor: str = "web", open_approval: bool = True,
           source: str = "", plan_item_id: str = "") -> tuple[dict, bool]:
    """Returns (job, created). The same video is never queued twice for the same account.

    ``require_approval`` keeps the post waiting even when AUTO_PUBLISH_ENABLED allows automatic approval (used by the
    Master Agent for accounts you did not allow for autonomous posting and for TikTok's per-post consent).
    ``actor`` "policy" marks an automatic approval: refused while TELEGRAM_REQUIRE_APPROVAL=true (a person must approve).
    Every post is bound to an approval record (``app.approvals``); waiting posts open/join an approval request."""
    uid = entitlements.actor.get()
    with session(settings) as c:
        if uid is None:
            source_job = c.execute("SELECT studio_user_id FROM jobs WHERE id=?", (video_job_id,)).fetchone()
            uid = source_job[0] if source_job else None
        if uid is not None:
            state = entitlements.account(c, uid)
            if not state["production"]:
                raise PublishError(state["status"])
            if state["role"] != "super_admin":
                require_approval = True
    acc = accounts.get(settings, account_id)
    if not acc:
        raise PublishError("Unknown social account")
    p = platform(settings, acc["platform"])
    path = video_path(settings, video_job_id, video_file)
    key = idempotency_key(video_job_id, video_file, account_id)
    with session(settings) as c:
        dup = c.execute("SELECT * FROM publish_jobs WHERE idempotency_key=?", (key,)).fetchone()
    if dup:
        return _decode(dup), False
    opts = dict(options or {})
    cover_name = str(opts.pop("cover", "") or "")
    if cover_name:  # a cover made on the Assistant page (validated name inside jobs/<id>/covers/)
        from ..assistant import cover as covers

        try:
            if acc["platform"] == "youtube":
                opts["thumbnail_path"] = str(covers.file_for(settings, video_job_id, video_file, cover_name))
            elif acc["platform"] == "tiktok" and cover_name.startswith("cand-"):
                t = covers.frame_time(settings, video_job_id, video_file, cover_name)
                if t is not None:
                    opts["cover_timestamp_ms"] = int(t * 1000)
        except ProviderError as e:
            raise PublishError(f"Cover: {e}") from e
    if acc["platform"] == "youtube" and opts.get("thumbnail", True) and "thumbnail_path" not in opts:
        try:
            opts["thumbnail_path"] = str(thumbnail(settings, video_job_id, path))
        except (subprocess.SubprocessError, OSError):
            pass
    job = {"title": title.strip(), "description": description.strip(), "hashtags": hashtags.strip(), "privacy": privacy,
           "options": opts, "scheduled_at": scheduled_at}
    if acc["platform"] == "tiktok" and opts.get("tiktok_mode", "direct") == "direct" and not opts.get("creator_info"):
        raise PublishError("Load the TikTok creator info (privacy options) before posting")
    probs = p.validate(video_info(path), job)
    if probs:
        raise PublishError("Cannot publish: " + "; ".join(probs))
    now = time.time()
    policy = actor.startswith("policy") or (not approve and settings.auto_publish_enabled and not settings.require_publish_approval)
    approved = not require_approval and (approve or (settings.auto_publish_enabled and not settings.require_publish_approval))
    hold = ""
    if approved and policy and settings.telegram_require_approval:
        approved, hold = False, "Waiting for a person's approval (TELEGRAM_REQUIRE_APPROVAL=true)"
    if approved and not policy:
        from .. import approvals

        why = approvals.channel_refusal(settings, actor)
        if why:
            approved, hold = False, why
    if approved:
        from ..assistant import rights

        block = rights.blockers(settings, video_job_id, video_file)
        if block:  # never auto-approve past a rights problem: keep it waiting with the reason
            approved, hold = False, "Rights check: " + " ".join(block)
    pid = uuid.uuid4().hex
    with session(settings) as c, immediate(c):
        if c.execute("SELECT 1 FROM publish_jobs WHERE idempotency_key=?", (key,)).fetchone():
            return _decode(c.execute("SELECT * FROM publish_jobs WHERE idempotency_key=?", (key,)).fetchone()), False
        reason = entitlements.denial(c, uid)
        if reason:
            raise PublishError(reason)
        c.execute("INSERT INTO publish_jobs (id, video_job_id, video_file, platform, account_id, status, title, description, "
                  "hashtags, privacy, options, scheduled_at, approved_at, idempotency_key, created_at, updated_at, message, studio_user_id) "
                  "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  (pid, video_job_id, video_file, acc["platform"], account_id, "queued" if approved else "awaiting_approval",
                   job["title"], job["description"], job["hashtags"], privacy, json.dumps(opts), scheduled_at,
                   now if approved else None, key, now, now, "" if approved else (hold or "Waiting for your approval"), uid))
    from .. import approvals

    post = get(settings, pid)
    if approved:
        approvals.record_policy_or_direct(settings, post, "policy" if policy and not approve else actor)  # type: ignore[arg-type]
    elif open_approval:
        approvals.open_request(settings, video_job_id, video_file, [pid], source=source or actor, plan_item_id=plan_item_id, actor=actor)
    return get(settings, pid), True  # type: ignore[return-value]


def _rights_gate(settings: Settings, video_job_id: str, video_file: str) -> None:
    from ..assistant import rights

    block = rights.blockers(settings, video_job_id, video_file)
    if block:
        raise PublishError("Rights check: " + " ".join(block) + " (Assistant → Rights & monetization).")


def approve(settings: Settings, pid: str, actor: str = "web") -> dict:
    """A person approves one post (web Auto Publisher). Recorded as an approval bound to the current video + settings."""
    from .. import approvals

    return approvals.approve_post(settings, pid, actor)


def cancel(settings: Settings, pid: str) -> dict:
    j = get(settings, pid)
    if not j:
        raise PublishError("Unknown publish job")
    if j["status"] in FINAL:
        raise PublishError(f"Already {j['status']}")
    if j["status"] == "processing" or j["remote_id"]:
        raise PublishError("The video is already on the platform; delete or edit it there")
    st = j["state"] | {"cancel": True}
    with session(settings) as c:
        c.execute("UPDATE publish_jobs SET state=?, updated_at=?, status=CASE WHEN status='uploading' THEN status ELSE 'cancelled' END, "
                  "message=CASE WHEN status='uploading' THEN 'Cancelling...' ELSE 'Cancelled' END WHERE id=?",
                  (json.dumps(st), time.time(), pid))
    return get(settings, pid)  # type: ignore[return-value]


def retry(settings: Settings, pid: str) -> dict:
    j = get(settings, pid)
    if not j or j["status"] not in ("failed", "cancelled"):
        raise PublishError("Only failed or cancelled publish jobs can be retried")
    st = {k: v for k, v in j["state"].items() if k != "cancel"}
    status = "processing" if j["remote_id"] else "queued"
    _update(settings, pid, status=status, attempts=0, error="", message="Retry requested", next_attempt_at=None, state=st,
            approved_at=j["approved_at"] or time.time(), locked_by=None, locked_at=None)
    return get(settings, pid)  # type: ignore[return-value]


def delete(settings: Settings, pid: str) -> bool:
    j = get(settings, pid)
    if j and j["status"] in ("uploading",):
        raise PublishError("Cancel the upload first")
    with session(settings) as c:
        return c.execute("DELETE FROM publish_jobs WHERE id=?", (pid,)).rowcount > 0


# ------------------------------------------------------------------ processing
def _due(j: dict, now: float) -> bool:
    if j["status"] == "processing":
        return (j["next_attempt_at"] or 0) <= now
    if j["status"] == "retry" and (j["next_attempt_at"] or 0) > now:
        return False
    sched = j["scheduled_at"]
    if sched and sched > now and j.get("studio_user_id") is not None:
        return False  # Recheck member access locally when the post is due.
    if sched and sched > now and not (j["platform"] in NATIVE_SCHEDULE and j["options"].get("native_schedule", True)):
        return False
    return True


def claim(settings: Settings, worker_id: str) -> dict | None:
    now = time.time()
    with session(settings) as c, immediate(c):
        rows = c.execute(
            "SELECT * FROM publish_jobs WHERE ((status IN ('queued','retry','processing') AND approved_at IS NOT NULL) "
            "OR status='uploading') AND (locked_by IS NULL OR locked_at < ?) ORDER BY COALESCE(scheduled_at, created_at) LIMIT 50",
            (now - LOCK_TTL,)).fetchall()
        for r in rows:
            j = _decode(r)
            if j["status"] != "uploading" and not _due(j, now):
                continue
            c.execute("UPDATE publish_jobs SET locked_by=?, locked_at=?, updated_at=? WHERE id=?", (worker_id, now, now, j["id"]))
            j["locked_by"] = worker_id
            return j
    return None


def _backoff(attempts: int) -> float:
    return min(3600.0, 60.0 * 2 ** max(0, attempts - 1))


def process(settings: Settings, j: dict) -> dict:
    """Run one step for a claimed job (upload or one status poll). Never raises."""
    pid = j["id"]
    p = platform(settings, j["platform"])

    def save_state(d: dict) -> None:
        j["state"].update(d)
        _update(settings, pid, state=j["state"], locked_at=time.time())

    def progress(pct: int, msg: str) -> None:
        _update(settings, pid, progress=max(0, min(100, pct)), message=msg[:300], locked_at=time.time())

    def check() -> None:
        cur = get(settings, pid)
        if cur and cur["state"].get("cancel"):
            raise CancelledPublish()

    polling = j["status"] == "processing"

    def check_membership() -> None:
        if j.get("studio_user_id") is not None and not polling:
            with session(settings) as c:
                reason = entitlements.denial(c, j["studio_user_id"])
            if reason:
                raise PublishError(reason)

    try:
        check_membership()
        acc = accounts.get(settings, j["account_id"])
        if not acc:
            raise PublishError("The social account was disconnected")
        tok = accounts.token(settings, acc["id"])
        path = video_path(settings, j["video_job_id"], j["video_file"])
        info = video_info(path)
        ctx = PublishContext(settings, j, acc, tok, path, info, progress, save_state, check)
        if polling:
            out = p.poll(ctx)
        else:
            # a stale "uploading" row (worker crash) resumes from its saved state and also counts as an attempt
            from .. import approvals

            if approvals.channel(settings) == "TELEGRAM_ONLY" and not approvals.telegram_reachable(settings):
                # approval channel down: wait (the approval stays valid), never upload in the meantime
                _update(settings, pid, message="Waiting: the Telegram bot cannot reach Telegram (APPROVAL_CHANNEL=TELEGRAM_ONLY)",
                        next_attempt_at=time.time() + 300, status="retry", locked_by=None, locked_at=None)
                return get(settings, pid)  # type: ignore[return-value]
            ok, why = approvals.verify(settings, j)  # independent check right before any external request
            if not ok:
                approvals.reopen_after_failed_gate(settings, j, why)
                log.warning("publish job %s blocked by the approval gate: %s", pid, why)
                return get(settings, pid)  # type: ignore[return-value]
            j["attempts"] += 1
            _update(settings, pid, status="uploading", attempts=j["attempts"], message="Starting upload", error="")
            if j["attempts"] > j["max_attempts"] + 1:
                raise PublishError("Upload kept failing; giving up (see the earlier errors)")
            probs = p.validate(info, j)
            if probs:
                raise PublishError("Cannot publish: " + "; ".join(probs))
            check()
            check_membership()
            out = p.publish(ctx)
        done = out.status != "processing"
        if out.status == "processing" and polling and time.time() - (j["state"].get("uploaded_at") or j["updated_at"]) > PROCESSING_TIMEOUT:
            raise PublishError(f"{p.label} is still processing after {PROCESSING_TIMEOUT // 3600} h; check the platform")
        fields: dict = {"status": out.status, "message": out.message[:300], "progress": 100 if done else max(90, j["progress"]),
                        "locked_by": None, "locked_at": None, "next_attempt_at": None if done else time.time() + POLL_EVERY}
        if out.remote_id:
            fields["remote_id"] = out.remote_id
        if out.url:
            fields["remote_url"] = out.url
        if not polling:
            save_state({"uploaded_at": time.time()})
        if out.status in ("published", "scheduled", "draft", "sent_to_inbox"):
            fields["published_at"] = time.time()
            accounts.mark(settings, j["account_id"], published=out.status == "published")
        _update(settings, pid, **fields)
    except CancelledPublish:
        _update(settings, pid, status="cancelled", message="Cancelled before the upload finished", locked_by=None, locked_at=None)
    except PublishError as e:
        msg = vault.redact(settings, str(e))
        if e.reconnect:
            accounts.mark(settings, j["account_id"], error=msg, status="reconnect")
        if e.transient and polling:
            _update(settings, pid, message=f"Status check failed, retrying: {msg}"[:300], locked_by=None, locked_at=None,
                    next_attempt_at=time.time() + 60)
        elif e.transient and j["attempts"] < j["max_attempts"]:
            wait = _backoff(j["attempts"])
            _update(settings, pid, status="retry", error=msg, message=f"Will retry in {int(wait // 60) or 1} min",
                    next_attempt_at=time.time() + wait, locked_by=None, locked_at=None)
        else:
            _update(settings, pid, status="failed", error=msg, message=msg[:300], locked_by=None, locked_at=None)
    except Exception as e:  # noqa: BLE001 - one platform failing must never stop the others
        log.exception("publish job %s crashed", pid)
        _update(settings, pid, status="failed", error=vault.redact(settings, f"{e.__class__.__name__}: {e}")[:1000],
                message="Unexpected error", locked_by=None, locked_at=None)
    return get(settings, pid)  # type: ignore[return-value]


def tick(settings: Settings, worker_id: str, max_jobs: int = 5) -> int:
    from .. import agent

    if not agent.can_publish(settings):
        return 0  # emergency stop: no upload starts, continues or retries
    n = 0
    while n < max_jobs:
        j = claim(settings, worker_id)
        if not j:
            break
        process(settings, j)
        n += 1
    return n
