"""Publishing approvals: one request per video revision, one target per post (video x account).

An approval is bound to a *fingerprint* of everything that is published: the video file's content hash, title,
description, hashtags, privacy, schedule, account, platform and publish options. Any change after approval (a new
render, an edit from Telegram or the web, another account or time) gives a different fingerprint, so the approval no
longer matches and the publishing worker refuses to upload (``verify``) and asks again.

Channels: the web app and the Telegram bot both call these functions, so their states are the same rows. With
``TELEGRAM_REQUIRE_APPROVAL=true`` (default) only a person can approve (no automatic approval by policy).
"""

from __future__ import annotations

import hashlib
import json
import logging
import secrets
import time
from pathlib import Path

from .config import Settings
from .db import immediate, session

log = logging.getLogger("tufu.approvals")

# Request states (stored); per-post publishing status stays in publish_jobs
GENERATING, QUALITY_REVIEW, WAITING, APPROVED, PARTIAL = "GENERATING", "QUALITY_REVIEW", "WAITING_APPROVAL", "APPROVED", "PARTIALLY_APPROVED"
REJECTED, CHANGES, REGENERATING, EXPIRED, SCHEDULED = "REJECTED", "CHANGES_REQUESTED", "REGENERATING", "EXPIRED", "SCHEDULED"
PUBLISHING, PUBLISHED, PARTIAL_PUB, FAILED, CANCELLED = "PUBLISHING", "PUBLISHED", "PARTIALLY_PUBLISHED", "FAILED", "CANCELLED"
DELIVERED = "DELIVERED"  # accepted by the platform but not public: Facebook draft, TikTok inbox, or scheduled there
STATES = [GENERATING, QUALITY_REVIEW, WAITING, APPROVED, PARTIAL, REJECTED, CHANGES, REGENERATING, EXPIRED, SCHEDULED, PUBLISHING,
          PUBLISHED, PARTIAL_PUB, DELIVERED, FAILED, CANCELLED]
OPEN = (GENERATING, QUALITY_REVIEW, WAITING, PARTIAL, CHANGES)  # a person can still decide
DECIDABLE = (WAITING, PARTIAL, CHANGES)
FROZEN = (REJECTED, CANCELLED, REGENERATING, EXPIRED)  # derived status is not recomputed
POST_DONE = {"published", "scheduled", "draft", "sent_to_inbox"}
REJECT_REASONS = ["quality", "facts", "voice", "subtitles", "hook", "title", "copyright", "topic", "other"]
EDITABLE = ("title", "description", "hashtags")
VOLATILE_OPTIONS = {"creator_info"}  # fetched platform data, not a publishing choice


class ApprovalError(Exception):
    pass


def default_privacy(platform: str, youtube: str = "private") -> str:
    """Safe per-platform default: YouTube private (or the agent's choice), Facebook DRAFT (not public),
    TikTok none (posts go to the TikTok inbox, where you choose the privacy yourself)."""
    return {"youtube": youtube or "private", "facebook": "DRAFT"}.get(platform, "")


def _privacy_like(base: dict, platform: str) -> str:
    return base.get("privacy") if base.get("platform") == platform and base.get("privacy") else default_privacy(platform)


# ------------------------------------------------------------------ hashing
_hash_cache: dict[tuple[str, int, int], str] = {}


def content_hash(path: Path) -> str:
    st = path.stat()
    k = (str(path), st.st_size, st.st_mtime_ns)
    if k not in _hash_cache:
        h = hashlib.sha256()
        with path.open("rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        _hash_cache[k] = h.hexdigest()
    return _hash_cache[k]


def _video_file(settings: Settings, video_job_id: str, video_file: str) -> Path:
    from .publish import service

    return service.video_path(settings, video_job_id, video_file)


def fingerprint(settings: Settings, post: dict, chash: str | None = None) -> str:
    chash = chash or content_hash(_video_file(settings, post["video_job_id"], post["video_file"]))
    opts = {k: v for k, v in (post.get("options") or {}).items() if k not in VOLATILE_OPTIONS}
    sched = post.get("scheduled_at")
    doc = {"content": chash, "job": post["video_job_id"], "file": post["video_file"], "platform": post["platform"],
           "account": post["account_id"], "title": post.get("title") or "", "description": post.get("description") or "",
           "hashtags": post.get("hashtags") or "", "privacy": post.get("privacy") or "",
           "scheduled_at": int(sched // 60) if sched else None, "options": opts}
    return hashlib.sha256(json.dumps(doc, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


# ------------------------------------------------------------------ rows
def _req(row) -> dict:  # type: ignore[no-untyped-def]
    d = dict(row)
    d["data"] = json.loads(d.get("data") or "{}")
    return d


def get(settings: Settings, aid: str) -> dict | None:
    with session(settings) as c:
        r = c.execute("SELECT * FROM approval_requests WHERE id=?", (aid,)).fetchone()
    return _req(r) if r else None


def targets(settings: Settings, aid: str) -> list[dict]:
    with session(settings) as c:
        rows = c.execute("SELECT * FROM approval_targets WHERE approval_id=? ORDER BY created_at", (aid,)).fetchall()
    return [dict(r) for r in rows]


def revision(settings: Settings, rid: str) -> dict | None:
    with session(settings) as c:
        r = c.execute("SELECT * FROM video_revisions WHERE id=?", (rid,)).fetchone()
    return dict(r) | {"info": json.loads(r["info"] or "{}")} if r else None


def decisions(settings: Settings, aid: str) -> list[dict]:
    with session(settings) as c:
        rows = c.execute("SELECT * FROM approval_decisions WHERE approval_id=? ORDER BY created_at", (aid,)).fetchall()
    return [dict(r) | {"detail": json.loads(r["detail"] or "{}")} for r in rows]


def _log(c, aid: str, action: str, actor: str, *, target_id: str = "", req: dict | None = None, fp: str = "",  # type: ignore[no-untyped-def]
         detail: dict | None = None) -> None:
    req = req or {}
    rev = req.get("_rev") or {}
    c.execute("INSERT INTO approval_decisions (id, approval_id, target_id, action, actor, revision_id, content_hash, meta_rev, fingerprint, "
              "detail, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
              (secrets.token_hex(16), aid, target_id, action, actor[:80], req.get("revision_id", ""), rev.get("content_hash", ""),
               req.get("meta_rev", 0), fp, json.dumps(detail or {}, ensure_ascii=False)[:4000], time.time()))


def get_or_create_revision(settings: Settings, video_job_id: str, video_file: str, *, parent_id: str = "", reason: str = "") -> dict:
    from .publish import service

    path = _video_file(settings, video_job_id, video_file)
    chash = content_hash(path)
    with session(settings) as c, immediate(c):
        r = c.execute("SELECT * FROM video_revisions WHERE video_job_id=? AND video_file=? AND content_hash=?",
                      (video_job_id, video_file, chash)).fetchone()
        if r:
            return dict(r) | {"info": json.loads(r["info"] or "{}")}
        try:
            info = service.video_info(path)
        except Exception:  # noqa: BLE001 - ffprobe problems are reported by the review, not here
            info = {"size": path.stat().st_size}
        rid = secrets.token_hex(16)
        c.execute("INSERT INTO video_revisions (id, video_job_id, video_file, content_hash, size, info, parent_id, reason, created_at) "
                  "VALUES (?,?,?,?,?,?,?,?,?)", (rid, video_job_id, video_file, chash, path.stat().st_size, json.dumps(info), parent_id,
                                                  reason[:300], time.time()))
    return revision(settings, rid)  # type: ignore[return-value]


def _timeout_s(settings: Settings) -> float:
    from .telegram import config as tgconfig

    return tgconfig.load(settings).approval_timeout_hours * 3600.0


# ------------------------------------------------------------------ open / track
def track(settings: Settings, video_job_id: str, video_file: str, status: str, *, source: str = "", plan_item_id: str = "") -> dict:
    """An early request for a video the agent is still making (GENERATING / QUALITY_REVIEW), visible on both channels."""
    now = time.time()
    with session(settings) as c, immediate(c):
        r = c.execute("SELECT * FROM approval_requests WHERE video_job_id=? AND video_file=? AND status IN (?,?) ORDER BY created_at DESC",
                      (video_job_id, video_file, GENERATING, QUALITY_REVIEW)).fetchone()
        if r:
            c.execute("UPDATE approval_requests SET status=?, updated_at=? WHERE id=?", (status, now, r["id"]))
            aid = r["id"]
        else:
            aid = secrets.token_hex(8)
            c.execute("INSERT INTO approval_requests (id, revision_id, video_job_id, video_file, status, source, plan_item_id, created_at, "
                      "updated_at) VALUES (?,?,?,?,?,?,?,?,?)", (aid, "", video_job_id, video_file, status, source, plan_item_id, now, now))
    return get(settings, aid)  # type: ignore[return-value]


def open_request(settings: Settings, video_job_id: str, video_file: str, post_ids: list[str], *, source: str = "",
                 plan_item_id: str = "", parent_id: str = "", actor: str = "system") -> dict:
    """Ask for approval of these posts. One open request per video revision: new posts join it."""
    from .publish import service

    rev = get_or_create_revision(settings, video_job_id, video_file)
    posts = [p for p in (service.get(settings, pid) for pid in post_ids) if p]
    fps = {p["id"]: fingerprint(settings, p, rev["content_hash"]) for p in posts}
    now = time.time()
    with session(settings) as c, immediate(c):
        r = c.execute("SELECT * FROM approval_requests WHERE video_job_id=? AND video_file=? AND status IN (?,?,?,?,?) "
                      "AND revision_id IN (?, '') ORDER BY created_at DESC",
                      (video_job_id, video_file, *OPEN, rev["id"])).fetchone()
        if r:
            aid = r["id"]
            c.execute("UPDATE approval_requests SET revision_id=?, status=CASE WHEN status IN (?,?) THEN ? ELSE status END, "
                      "plan_item_id=CASE WHEN plan_item_id='' THEN ? ELSE plan_item_id END, "
                      "expires_at=COALESCE(expires_at, ?), updated_at=? WHERE id=?",
                      (rev["id"], GENERATING, QUALITY_REVIEW, WAITING, plan_item_id, now + _timeout_s(settings), now, aid))
        else:
            aid = secrets.token_hex(8)
            c.execute("INSERT INTO approval_requests (id, revision_id, video_job_id, video_file, status, source, plan_item_id, expires_at, "
                      "data, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                      (aid, rev["id"], video_job_id, video_file, WAITING, source, plan_item_id, now + _timeout_s(settings),
                       json.dumps({"parent_id": parent_id} if parent_id else {}), now, now))
        added = 0
        for p in posts:
            # a post moves to the newest request: older requests stop holding it
            c.execute("UPDATE approval_targets SET status='superseded' WHERE publish_job_id=? AND approval_id<>? AND status IN ('pending','approved')",
                      (p["id"], aid))
            exists = c.execute("SELECT id FROM approval_targets WHERE approval_id=? AND publish_job_id=?", (aid, p["id"])).fetchone()
            if exists:
                c.execute("UPDATE approval_targets SET fingerprint=?, status=CASE WHEN status='approved' THEN status ELSE 'pending' END "
                          "WHERE id=?", (fps[p["id"]], exists["id"]))
                continue
            c.execute("INSERT INTO approval_targets (id, approval_id, publish_job_id, platform, account_id, status, fingerprint, settings, "
                      "created_at) VALUES (?,?,?,?,?,?,?,?,?)",
                      (secrets.token_hex(8), aid, p["id"], p["platform"], p["account_id"], "pending", fps[p["id"]],
                       json.dumps({"privacy": p.get("privacy"), "scheduled_at": p.get("scheduled_at")}), now))
            added += 1
        req = _req(c.execute("SELECT * FROM approval_requests WHERE id=?", (aid,)).fetchone()) | {"_rev": rev}
        if added:
            _log(c, aid, "requested", actor, req=req, detail={"posts": [p["id"] for p in posts]})
    if added:
        _announce(settings, aid)
    return get(settings, aid)  # type: ignore[return-value]


def announce(settings: Settings, aid: str) -> None:
    _announce(settings, aid)


def _announce(settings: Settings, aid: str) -> None:
    from .telegram import outbox

    try:
        outbox.queue_approval(settings, aid)
    except Exception:  # noqa: BLE001 - a notification problem never blocks the approval itself
        log.exception("could not queue the Telegram approval message for %s", aid)


def _notify(settings: Settings, key: str, category: str, text: str, aid: str = "") -> None:
    from .telegram import outbox

    try:
        outbox.notify(settings, key, category, text, approval_id=aid)
    except Exception:  # noqa: BLE001
        log.exception("could not queue Telegram notification %s", key)


# ------------------------------------------------------------------ decisions
def _scope(tgs: list[dict], platform: str | None, target_ids: list[str] | None) -> list[dict]:
    out = [t for t in tgs if t["status"] == "pending"]
    if platform:
        out = [t for t in out if t["platform"] == platform]
    if target_ids is not None:
        out = [t for t in out if t["id"] in target_ids]
    return out


def approve(settings: Settings, aid: str, actor: str, *, platform: str | None = None, target_ids: list[str] | None = None,
            meta_rev: int | None = None, revision_id: str | None = None) -> dict:
    """A person approves the pending posts of this request (all, one platform, or chosen targets).

    ``meta_rev``/``revision_id`` are what the person saw (Telegram buttons carry them): if the request changed since,
    the approval is refused instead of approving something the person did not see."""
    from .publish import service
    from .publish.base import PublishError

    req = get(settings, aid)
    if not req:
        raise ApprovalError("Unknown approval request")
    if req["status"] == EXPIRED or (req["expires_at"] and req["expires_at"] < time.time() and req["status"] in DECIDABLE):
        raise ApprovalError("This approval request has expired. Send it again to approve.")
    if req["status"] not in DECIDABLE:
        raise ApprovalError(f"This request is {req['status'].replace('_', ' ').lower()}; nothing to approve")
    if meta_rev is not None and meta_rev != req["meta_rev"]:
        raise ApprovalError("The title, text, accounts or schedule changed after this message. Use the newest message.")
    if revision_id is not None and revision_id != req["revision_id"]:
        raise ApprovalError("This is not the newest version of the video.")
    why = channel_refusal(settings, actor)
    if why:
        raise ApprovalError(why)
    qcr = qc_for(settings, aid)
    if qcr.get("verdict") == "fail":
        raise ApprovalError("This video failed quality control (" + "; ".join(qcr.get("failed") or [])[:200] + "). It cannot be approved.")
    todo = _scope(targets(settings, aid), platform, target_ids)
    if not todo:
        raise ApprovalError("Nothing waiting for approval here" + (f" on {platform}" if platform else ""))
    rev = revision(settings, req["revision_id"]) or {}
    from .assistant import langreview, rights

    if langreview.in_approval(settings, req["video_job_id"], req["video_file"]):
        other = rights.blockers(settings, req["video_job_id"], req["video_file"], include_review=False)
        if other:  # never record the Khmer check while something else still blocks the post
            raise ApprovalError("Rights check: " + " ".join(other))
        langreview.confirm_by_approval(settings, req["video_job_id"], req["video_file"], actor)
    try:
        service._rights_gate(settings, req["video_job_id"], req["video_file"])
    except PublishError as e:
        raise ApprovalError(str(e)) from e
    for t in todo:
        p = service.get(settings, t["publish_job_id"]) or {}
        if p.get("platform") == "youtube" and not (p.get("title") or "").strip():
            raise ApprovalError("This YouTube post has no title yet. Set a title first.")
    cur = {t["id"]: fingerprint(settings, service.get(settings, t["publish_job_id"]) or {}, rev.get("content_hash")) for t in todo
           if service.get(settings, t["publish_job_id"])}
    now = time.time()
    done, stale = [], []
    with session(settings) as c, immediate(c):
        r = c.execute("SELECT status, meta_rev, revision_id FROM approval_requests WHERE id=?", (aid,)).fetchone()
        if r["status"] not in DECIDABLE or (meta_rev is not None and r["meta_rev"] != meta_rev):
            raise ApprovalError("The request changed while approving; try again with the newest message")
        for t in todo:
            row = c.execute("SELECT status, fingerprint FROM approval_targets WHERE id=?", (t["id"],)).fetchone()
            if row["status"] != "pending":
                continue  # approved by the other channel a moment ago: no duplicate
            if cur.get(t["id"]) != row["fingerprint"]:
                stale.append(t)
                continue
            n = c.execute("UPDATE publish_jobs SET status='queued', approved_at=?, message='Approved', updated_at=? "
                          "WHERE id=? AND status='awaiting_approval'", (now, now, t["publish_job_id"])).rowcount
            if not n:
                continue
            c.execute("UPDATE approval_targets SET status='approved', approved_by=?, approved_at=? WHERE id=?", (actor[:80], now, t["id"]))
            _log(c, aid, "approve", actor, target_id=t["id"], req=req | {"_rev": rev}, fp=row["fingerprint"],
                 detail={"platform": t["platform"], "account": t["account_id"], "post": t["publish_job_id"]})
            done.append(t)
        if done:
            c.execute("UPDATE approval_requests SET decided_by=?, decided_at=?, updated_at=? WHERE id=?", (actor[:80], now, now, aid))
    if stale:
        refresh(settings, aid, actor="system", reason="changed since the request was sent")
    sync(settings, aid)
    if not done:
        raise ApprovalError("Nothing approved: the video or its settings changed; a new request was sent" if stale else
                            "Already decided")
    return status(settings, aid)


# ------------------------------------------------------------------ quality control of the requested revision
def qc_for(settings: Settings, aid: str) -> dict:
    """Mandatory quality inspection of this request's video (cached per content hash), stored on the request."""
    from . import qc

    req = get(settings, aid)
    if not req:
        return {"verdict": "fail", "failed": ["Unknown approval request"]}
    try:
        r = qc.inspect(settings, req["video_job_id"], req["video_file"], require_title=False)
        out = {"verdict": r["verdict"], "failed": r["failed"][:6], "summary": qc.summary_line(r), "content_hash": r["content_hash"],
               "audio": r["audio"], "repairs": r.get("repairs", 0),
               "warnings": [f"{c['label']}: {c['detail']}" for c in r["checks"] if c["status"] == "warn"][:8]}
    except Exception as e:  # noqa: BLE001 - a video that cannot be inspected never passes
        out = {"verdict": "fail", "failed": [f"Quality inspection could not run: {str(e)[:200]}"], "summary": "❌ inspection failed"}
    if (req.get("data") or {}).get("qc") != out:
        with session(settings) as c:
            c.execute("UPDATE approval_requests SET data=? WHERE id=?", (json.dumps((req.get("data") or {}) | {"qc": out}), aid))
    return out


# ------------------------------------------------------------------ approval channel (who may approve)
def channel(settings: Settings) -> str:
    """TELEGRAM_ONLY | WEB_ONLY | TELEGRAM_OR_WEB: the choice saved on the Telegram page, else APPROVAL_CHANNEL."""
    from .telegram import config as tgconfig

    return tgconfig.load(settings).approval_channel or settings.approval_channel


def _actor_channel(actor: str) -> str:
    return "telegram" if actor.startswith("telegram:") else "policy" if actor.startswith("policy") else "web"


def channel_refusal(settings: Settings, actor: str) -> str:
    """Why this actor may not approve under the current channel ("" = allowed)."""
    ch, kind = channel(settings), _actor_channel(actor)
    if kind == "telegram":
        if ch == "WEB_ONLY":
            return "Approvals are set to the web page only (APPROVAL_CHANNEL=WEB_ONLY)"
        if not _telegram_user_ok(settings, actor):
            return "This Telegram user is not paired any more"
    elif kind == "web" and ch == "TELEGRAM_ONLY":
        return "Only your paired Telegram account can approve publishing (APPROVAL_CHANNEL=TELEGRAM_ONLY)"
    return ""


def _telegram_user_ok(settings: Settings, actor: str) -> bool:
    from .telegram import config as tgconfig

    uid = actor.split(":", 1)[1] if ":" in actor else ""
    active = {u["user_id"] for u in tgconfig.users(settings) if u["status"] == "active"} | tgconfig.env_admins(settings)
    return uid in active


def telegram_reachable(settings: Settings) -> bool:
    """The bot reached Telegram recently (TELEGRAM_ONLY blocks uploads during an outage)."""
    from .telegram import runner

    st = runner.get_status(settings)
    return st.get("state") == "connected" and time.time() - float(st.get("last_ok") or 0) < settings.telegram_outage_blocks_s


def approve_post(settings: Settings, pid: str, actor: str = "web") -> dict:
    """Web Auto Publisher approval of one post: goes through the same request so both channels agree."""
    from .publish import service
    from .publish.base import PublishError

    j = service.get(settings, pid)
    if not j or j["status"] != "awaiting_approval":
        raise PublishError("Only jobs awaiting approval can be approved")
    with session(settings) as c:
        r = c.execute("SELECT t.id, t.approval_id, r.status, r.expires_at FROM approval_targets t JOIN approval_requests r ON r.id=t.approval_id "
                      "WHERE t.publish_job_id=? AND t.status='pending' ORDER BY t.created_at DESC", (pid,)).fetchone()
    if r and r["status"] in DECIDABLE and not (r["expires_at"] and r["expires_at"] < time.time()):
        aid = r["approval_id"]
    else:  # no open request (legacy post, expired or older request): a fresh one, approved right away by this person
        aid = open_request(settings, j["video_job_id"], j["video_file"], [pid], source="web", actor=actor)["id"]
    tid = next((t["id"] for t in targets(settings, aid) if t["publish_job_id"] == pid), None)
    try:
        approve(settings, aid, actor, target_ids=[tid] if tid else [])
    except ApprovalError as e:
        raise PublishError(str(e)) from e
    return service.get(settings, pid)  # type: ignore[return-value]


def record_policy_or_direct(settings: Settings, post: dict, actor: str) -> None:
    """A post created already approved (by a person on the web, or by policy when allowed): store the approval."""
    req = open_request(settings, post["video_job_id"], post["video_file"], [], source="web", actor=actor)
    rev = revision(settings, req["revision_id"]) or {}
    fp = fingerprint(settings, post, rev.get("content_hash"))
    now = time.time()
    with session(settings) as c, immediate(c):
        c.execute("UPDATE approval_targets SET status='superseded' WHERE publish_job_id=? AND status IN ('pending','approved')", (post["id"],))
        tid = secrets.token_hex(8)
        c.execute("INSERT OR IGNORE INTO approval_targets (id, approval_id, publish_job_id, platform, account_id, status, fingerprint, approved_by, "
                  "approved_at, settings, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                  (tid, req["id"], post["id"], post["platform"], post["account_id"], "approved", fp, actor[:80], now,
                   json.dumps({"privacy": post.get("privacy"), "scheduled_at": post.get("scheduled_at")}), now))
        c.execute("UPDATE approval_targets SET status='approved', fingerprint=?, approved_by=?, approved_at=? WHERE approval_id=? AND publish_job_id=?",
                  (fp, actor[:80], now, req["id"], post["id"]))
        _log(c, req["id"], "approve", actor, target_id=tid, req=req | {"_rev": rev}, fp=fp, detail={"post": post["id"], "at_create": True})
    sync(settings, req["id"])


def reject(settings: Settings, aid: str, actor: str, reason: str = "", note: str = "") -> dict:
    req = get(settings, aid)
    if not req:
        raise ApprovalError("Unknown approval request")
    if req["status"] in (REJECTED, CANCELLED):
        return status(settings, aid)
    blocked = _stop_posts(settings, aid)
    now = time.time()
    with session(settings) as c, immediate(c):
        c.execute("UPDATE approval_requests SET status=?, reason=?, reason_note=?, decided_by=?, decided_at=?, updated_at=? WHERE id=?",
                  (REJECTED, reason if reason in REJECT_REASONS else "", note[:500], actor[:80], now, now, aid))
        c.execute("UPDATE approval_targets SET status='rejected' WHERE approval_id=? AND status IN ('pending','approved')", (aid,))
        _log(c, aid, "reject", actor, req=req, detail={"reason": reason, "note": note[:500], "not_stopped": blocked})
    _notify(settings, f"rejected:{aid}", "approvals", f"❌ Rejected: {_label(settings, req)}" + (f" ({reason})" if reason else ""), aid)
    return status(settings, aid)


def set_reason(settings: Settings, aid: str, actor: str, reason: str, note: str = "") -> dict:
    if reason not in REJECT_REASONS:
        raise ApprovalError("Unknown reason")
    with session(settings) as c, immediate(c):
        c.execute("UPDATE approval_requests SET reason=?, reason_note=CASE WHEN ?<>'' THEN ? ELSE reason_note END, updated_at=? WHERE id=?",
                  (reason, note, note[:500], time.time(), aid))
        _log(c, aid, "reason", actor, detail={"reason": reason, "note": note[:500]})
    return status(settings, aid)


def cancel(settings: Settings, aid: str, actor: str) -> dict:
    req = get(settings, aid)
    if not req:
        raise ApprovalError("Unknown approval request")
    blocked = _stop_posts(settings, aid)
    with session(settings) as c, immediate(c):
        c.execute("UPDATE approval_requests SET status=?, decided_by=?, decided_at=?, updated_at=? WHERE id=?",
                  (CANCELLED, actor[:80], time.time(), time.time(), aid))
        c.execute("UPDATE approval_targets SET status='cancelled' WHERE approval_id=? AND status IN ('pending','approved')", (aid,))
        _log(c, aid, "cancel", actor, req=req, detail={"not_stopped": blocked})
    return status(settings, aid)


def _stop_posts(settings: Settings, aid: str) -> list[str]:
    """Cancel every post of this request that has not reached the platform. Returns posts that could not be stopped."""
    from .publish import service
    from .publish.base import PublishError

    left = []
    for t in targets(settings, aid):
        j = service.get(settings, t["publish_job_id"])
        if not j or j["status"] in service.FINAL:
            continue
        try:
            service.cancel(settings, j["id"])
        except PublishError as e:
            left.append(f"{j['platform']}: {e}")
    return left


# ------------------------------------------------------------------ edits (each one invalidates earlier approvals)
def _posts(settings: Settings, aid: str, include_approved: bool = True) -> list[dict]:
    from .publish import service

    out = []
    for t in targets(settings, aid):
        if t["status"] not in ("pending", "approved") or (t["status"] == "approved" and not include_approved):
            continue
        j = service.get(settings, t["publish_job_id"])
        if j and j["status"] in ("awaiting_approval", "queued", "retry"):
            out.append(j)
    return out


def _editable(settings: Settings, aid: str) -> dict:
    req = get(settings, aid)
    if not req:
        raise ApprovalError("Unknown approval request")
    if req["status"] not in DECIDABLE + (APPROVED, SCHEDULED, EXPIRED):
        raise ApprovalError(f"This request is {req['status'].replace('_', ' ').lower()} and cannot be edited")
    return req


def _after_change(settings: Settings, aid: str, actor: str, what: str, detail: dict) -> dict:
    """Bump the metadata revision, put every not-yet-uploaded post of the request back to 'awaiting approval' and ask again."""
    from .publish import service

    now = time.time()
    posts = [service.get(settings, t["publish_job_id"]) for t in targets(settings, aid) if t["status"] in ("pending", "approved", "expired")]
    posts = [p for p in posts if p and p["status"] in ("awaiting_approval", "queued", "retry")]
    req = get(settings, aid) or {}
    rev = revision(settings, req.get("revision_id", "")) or {}
    fps = {p["id"]: fingerprint(settings, p, rev.get("content_hash")) for p in posts}
    with session(settings) as c, immediate(c):
        for p in posts:
            c.execute("UPDATE publish_jobs SET status='awaiting_approval', approved_at=NULL, message='Changed: waiting for your approval', "
                      "updated_at=? WHERE id=? AND status IN ('awaiting_approval','queued','retry')", (now, p["id"]))
            c.execute("UPDATE approval_targets SET status='pending', fingerprint=?, approved_by='', approved_at=NULL "
                      "WHERE approval_id=? AND publish_job_id=? AND status IN ('pending','approved','expired')", (fps[p["id"]], aid, p["id"]))
        c.execute("UPDATE approval_requests SET meta_rev=meta_rev+1, status=?, expires_at=?, reminded_at=NULL, updated_at=? WHERE id=?",
                  (WAITING, now + _timeout_s(settings), now, aid))
        _log(c, aid, "edit:" + what, actor, req=req | {"_rev": rev}, detail=detail | {"invalidated": [p["id"] for p in posts]})
    _announce(settings, aid)
    return status(settings, aid)


def refresh(settings: Settings, aid: str, actor: str = "system", reason: str = "") -> dict:
    """Re-fingerprint and ask again (used when a post changed outside this module, e.g. a re-render in place)."""
    return _after_change(settings, aid, actor, "refresh", {"reason": reason})


def edit_fields(settings: Settings, aid: str, actor: str, **fields: str) -> dict:
    from .publish import platform, service

    _editable(settings, aid)
    clean = {k: str(v).strip() for k, v in fields.items() if k in EDITABLE and v is not None}
    if not clean:
        raise ApprovalError("Nothing to change")
    posts = _posts(settings, aid)
    if not posts:
        raise ApprovalError("No post of this video can still be changed (already uploading or published)")
    for p in posts:
        job = p | clean
        try:
            probs = platform(settings, p["platform"]).validate(service.video_info(_video_file(settings, p["video_job_id"], p["video_file"])), job)
        except Exception as e:  # noqa: BLE001
            probs = [str(e)]
        if probs:
            raise ApprovalError(f"{p['platform']}: " + "; ".join(probs))
    for p in posts:
        service._update(settings, p["id"], **clean)
    _sync_meta(settings, posts[0], clean)
    return _after_change(settings, aid, actor, ",".join(clean), {k: v[:200] for k, v in clean.items()})


def _sync_meta(settings: Settings, post: dict, clean: dict) -> None:
    """Keep the Assistant's saved metadata in step (title / hashtags; descriptions per platform)."""
    from .assistant import metadata

    try:
        cur = metadata.load(settings, post["video_job_id"], post["video_file"]) or {}
        if "title" in clean:
            cur["title"] = clean["title"]
        if "hashtags" in clean:
            cur["hashtags"] = clean["hashtags"]
        if "description" in clean:
            cur["descriptions"] = {k: clean["description"] for k in (cur.get("descriptions") or {"youtube": "", "facebook": "", "tiktok": ""})}
        metadata.save(settings, post["video_job_id"], post["video_file"], cur)
    except Exception:  # noqa: BLE001 - the posts are the source of truth for publishing
        log.info("metadata sync skipped for %s", post["video_job_id"])


def reschedule(settings: Settings, aid: str, actor: str, when: float | None) -> dict:
    from .publish import service

    _editable(settings, aid)
    if when is not None and when < time.time() + 60:
        raise ApprovalError("Choose a time at least one minute from now (or 'now')")
    posts = _posts(settings, aid)
    if not posts:
        raise ApprovalError("No post of this video can still be rescheduled")
    for p in posts:
        service._update(settings, p["id"], scheduled_at=when)
    return _after_change(settings, aid, actor, "schedule", {"scheduled_at": when})


def set_cover(settings: Settings, aid: str, actor: str, cover_name: str) -> dict:
    """Use another candidate frame as the cover (YouTube thumbnail / TikTok cover time)."""
    from .assistant import cover as covers
    from .publish import service

    req = _editable(settings, aid)
    try:
        path = covers.file_for(settings, req["video_job_id"], req["video_file"], cover_name)
        t = covers.frame_time(settings, req["video_job_id"], req["video_file"], cover_name)
    except Exception as e:  # noqa: BLE001
        raise ApprovalError(f"Cover: {e}") from e
    posts = _posts(settings, aid)
    for p in posts:
        opts = dict(p["options"])
        if p["platform"] == "youtube":
            opts["thumbnail_path"] = str(path)
        elif p["platform"] == "tiktok" and t is not None:
            opts["cover_timestamp_ms"] = int(t * 1000)
        opts["cover"] = cover_name
        service._update(settings, p["id"], options=opts)
    return _after_change(settings, aid, actor, "cover", {"cover": cover_name})


def _video_meta_defaults(settings: Settings, video_job_id: str) -> dict:
    """Title / description / hashtags for the first post of a video: from its metadata.json, else the job title."""
    from .repository import JobRepo

    job = JobRepo(settings).get(video_job_id) or {}
    meta: dict = {}
    for d in (settings.jobs_dir / video_job_id / "out", settings.jobs_dir / video_job_id):
        f = d / "metadata.json"
        if f.is_file():
            try:
                meta = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                meta = {}
            break
    title = str(meta.get("title") or job.get("title") or "").strip()
    if len(title) > 100:
        title = title[:99].rstrip() + "…"
    tags = meta.get("hashtags") or ""
    if isinstance(tags, list):
        tags = " ".join(str(x) for x in tags)
    desc = meta.get("description") or ""
    return {"title": title, "description": str(desc)[:5000] if isinstance(desc, str) else "", "hashtags": str(tags)[:500]}


def set_accounts(settings: Settings, aid: str, actor: str, account_ids: list[str]) -> dict:
    """Publish to exactly these accounts: removed ones are cancelled, new ones get a post that waits for approval."""
    from .publish import PublishError, accounts, service

    req = _editable(settings, aid)
    if not account_ids:
        raise ApprovalError("Choose at least one account (or cancel publishing)")
    cur = _posts(settings, aid)
    base = cur[0] if cur else _video_meta_defaults(settings, req["video_job_id"])
    have = {p["account_id"]: p for p in cur}
    for acc_id in account_ids:
        a = accounts.get(settings, acc_id)
        if not a or a["status"] != "connected":
            raise ApprovalError("An account is not connected; reconnect it first")
    for acc_id, p in have.items():
        if acc_id not in account_ids:
            try:
                service.cancel(settings, p["id"])
            except PublishError:
                pass
            with session(settings) as c:
                c.execute("UPDATE approval_targets SET status='cancelled' WHERE approval_id=? AND publish_job_id=?", (aid, p["id"]))
    new_ids = []
    for acc_id in account_ids:
        if acc_id in have:
            continue
        a = accounts.get(settings, acc_id)
        opts = {"tiktok_mode": "inbox"} if a["platform"] == "tiktok" else {}
        try:
            j, _ = service.create(settings, video_job_id=req["video_job_id"], video_file=req["video_file"], account_id=acc_id,
                                  title=(base or {}).get("title") or "", description=(base or {}).get("description") or "",
                                  hashtags=(base or {}).get("hashtags") or "", privacy=_privacy_like(base or {}, a["platform"]),
                                  scheduled_at=(base or {}).get("scheduled_at"), options=opts, require_approval=True, open_approval=False)
        except PublishError as e:
            raise ApprovalError(f"{a['platform']}: {e}") from e
        if j["status"] in service.FINAL:  # an older post for the same video + account (idempotency) was cancelled: reuse it
            service._update(settings, j["id"], status="awaiting_approval", approved_at=None, message="Waiting for your approval",
                            state={k: v for k, v in j["state"].items() if k != "cancel"})
        new_ids.append(j["id"])
    if new_ids:
        open_request(settings, req["video_job_id"], req["video_file"], new_ids, actor=actor)
    return _after_change(settings, aid, actor, "accounts", {"accounts": account_ids})


# ------------------------------------------------------------------ regenerate (always a new revision + new request)
def _voice_for(lang: str, gender: str) -> str:
    table = {("km", "female"): "km-KH-SreymomNeural", ("km", "male"): "km-KH-PisethNeural",
             ("en", "female"): "en-US-JennyNeural", ("en", "male"): "en-US-GuyNeural"}
    return table.get((lang, gender), "")


def regenerate(settings: Settings, aid: str, actor: str, how: str = "same", **kw: str) -> dict:
    """Make an improved video as a NEW job. The old revision and its history stay; its posts are cancelled; the new
    video gets a new request when it is ready. ``how``: same | hook | voice | translate | new_topic."""
    from .assistant import common, hook
    from .repository import JobRepo

    req = get(settings, aid)
    if not req:
        raise ApprovalError("Unknown approval request")
    if req["status"] == REGENERATING:
        raise ApprovalError("A new version is already being made")
    repo = JobRepo(settings)
    job = repo.get(req["video_job_id"])
    if not job:
        raise ApprovalError("The original video job is gone")
    params = dict(job["params"])
    title = job["title"][:150]
    if how == "same":
        new = repo.create(job["kind"], params, title=f"{title} (regenerated)", notes=f"Regenerated from {job['id']} on request")
    elif how == "voice":
        gender = kw.get("gender", "female")
        lang = params.get("lang") or "en"
        opts = params.get("options")
        if not isinstance(opts, dict) or "voice" not in opts or not _voice_for(lang, gender):
            raise ApprovalError("This kind of video cannot change its voice automatically; make it again in the editor")
        opts = dict(opts)
        opts["voice"] = dict(opts["voice"]) | {"provider": "edge", "voice": _voice_for(lang, gender)}
        new = repo.create(job["kind"], params | {"options": opts}, title=f"{title} ({gender} voice)", notes=f"Voice changed from {job['id']}")
    elif how == "hook":
        h = hook.analyze(settings, job["id"], req["video_file"], use_ai=kw.get("use_ai", "1") == "1")
        trim = float((h.get("verified") or {}).get("suggested_trim_start") or 0)
        hooks = (h.get("ai") or {}).get("hooks") or []
        overlay = (hooks[0]["overlay_text"] if hooks else "")[:80]
        if not trim and not overlay:
            raise ApprovalError("No automatic hook improvement found (no silence to trim and no AI overlay idea)")
        new = repo.create("revision", {"job_id": job["id"], "file": req["video_file"], "trim_start": trim, "overlay_text": overlay,
                                       "overlay_seconds": 3, "preview": False}, title=f"{title} (stronger hook)")
    elif how == "translate":
        target = kw.get("lang", "")
        ctx = common.video_context(settings, job["id"], req["video_file"])
        if target not in ("km", "en") or target == ctx["lang"]:
            raise ApprovalError("Choose the other language (Khmer or English)")
        if not ctx["cues"]:
            raise ApprovalError("This video has no subtitles to translate")
        new = repo.create("translate", {"job_id": job["id"], "file": req["video_file"], "target_lang": target, "audio": "dub",
                                        "voice_gender": kw.get("gender", "female"), "voice": "", "rate": 0, "original_volume": 0.15},
                          title=f"{title} → {target}")
    elif how == "new_topic":
        from . import topics

        lang = params.get("lang") or "en"
        sug = topics.suggest(settings, kw.get("category") or "cambodian_history", lang, n=1)
        items = sug.get("topics") if isinstance(sug, dict) else sug
        topic = (items or [None])[0]
        topic = topic.get("topic") if isinstance(topic, dict) else topic
        if not topic:
            raise ApprovalError("No new topic found")
        from .schemas import AutoReelRequest

        body = AutoReelRequest.model_validate({"topic": str(topic)[:300], "lang": lang, "seconds": int(params.get("seconds") or 30)})
        new = repo.create("auto", body.model_dump(), title=str(topic)[:80], notes=f"New topic after rejecting {job['id']}")
    else:
        raise ApprovalError("Unknown regeneration")
    blocked = _stop_posts(settings, aid)
    accs = sorted({t["account_id"] for t in targets(settings, aid) if t["status"] in ("pending", "approved", "rejected", "expired")})
    data = req["data"] | {"regen_job_id": new["id"], "regen_how": how, "regen_accounts": accs}
    with session(settings) as c, immediate(c):
        c.execute("UPDATE approval_requests SET status=?, data=?, updated_at=? WHERE id=?", (REGENERATING, json.dumps(data), time.time(), aid))
        c.execute("UPDATE approval_targets SET status='superseded' WHERE approval_id=? AND status IN ('pending','approved')", (aid,))
        _log(c, aid, "regenerate:" + how, actor, req=req, detail={"new_job": new["id"], "not_stopped": blocked} | {k: str(v)[:80] for k, v in kw.items()})
    _notify(settings, f"regen:{aid}", "approvals", f"🔄 Making a new version of {_label(settings, req)} ({how})", aid)
    return status(settings, aid)


def _main_mp4(job: dict) -> str | None:
    outs = [o for o in job.get("outputs") or [] if o.endswith(".mp4")]
    return "reel.mp4" if "reel.mp4" in outs else (outs[0] if outs else None)


def _finish_regen(settings: Settings, req: dict) -> None:
    from .publish import PublishError, accounts, service
    from .repository import JobRepo

    jid = req["data"].get("regen_job_id")
    job = JobRepo(settings).get(jid) if jid else None
    if not job or job["status"] in ("queued", "running"):
        return
    if job["status"] != "done" or not _main_mp4(job):
        data = req["data"] | {"regen_failed": job["status"] if job else "missing"}
        with session(settings) as c:
            c.execute("UPDATE approval_requests SET status=?, data=?, updated_at=? WHERE id=?", (FAILED, json.dumps(data), time.time(), req["id"]))
        _notify(settings, f"regen-failed:{req['id']}", "approvals", f"⚠️ The new version of {_label(settings, req)} failed: "
                f"{(job or {}).get('error', '')[:200]}", req["id"])
        return
    file = _main_mp4(job)
    old = [service.get(settings, t["publish_job_id"]) for t in targets(settings, req["id"])]
    base = next((p for p in old if p), None) or {}
    ids = []
    for acc_id in req["data"].get("regen_accounts") or []:
        a = accounts.get(settings, acc_id)
        if not a or a["status"] != "connected":
            continue
        try:
            j, _ = service.create(settings, video_job_id=job["id"], video_file=file, account_id=acc_id, title=base.get("title") or job["title"][:100],
                                  description=base.get("description") or "", hashtags=base.get("hashtags") or "",
                                  privacy=_privacy_like(base, a["platform"]), scheduled_at=base.get("scheduled_at"),
                                  options={"tiktok_mode": "inbox"} if a["platform"] == "tiktok" else {}, require_approval=True, open_approval=False)
            ids.append(j["id"])
        except PublishError as e:
            log.info("regenerated post for %s not created: %s", acc_id, e)
    old_rev = req["revision_id"]
    rev = get_or_create_revision(settings, job["id"], file, parent_id=old_rev, reason=req["data"].get("regen_how", ""))
    new = open_request(settings, job["id"], file, ids, source="regenerate", plan_item_id=req["plan_item_id"], parent_id=req["id"])
    with session(settings) as c:
        # the old version is finished: replaced by the new revision (never approvable again)
        c.execute("UPDATE approval_requests SET status=?, superseded_by=?, data=?, updated_at=? WHERE id=?",
                  (REJECTED, new["id"], json.dumps(req["data"] | {"done": True}), time.time(), req["id"]))
    if not ids:  # no account to post to: still show the new version for review
        _announce(settings, new["id"])
    log.info("regenerated %s -> request %s (revision %s)", req["id"], new["id"], rev["id"])


def _finish_requested(settings: Settings, req: dict) -> None:
    """A video requested with /generate: when it is ready, prepare posts (waiting for approval) for the accounts the
    Master Agent may use for its language, and send it for approval."""
    from . import master
    from .publish import PublishError, accounts, service
    from .repository import JobRepo

    job = JobRepo(settings).get(req["video_job_id"])
    if not job or job["status"] in ("queued", "running"):
        return
    if job["status"] != "done" or not _main_mp4(job):
        with session(settings) as c:
            c.execute("UPDATE approval_requests SET status=?, updated_at=? WHERE id=?", (FAILED, time.time(), req["id"]))
        _notify(settings, f"gen-failed:{req['id']}", "approvals", f"⚠️ The requested video failed: {(job or {}).get('error', '')[:200]}", req["id"])
        return
    cfg = master.config(settings)
    lang = (job.get("params") or {}).get("lang") or "en"
    ids = []
    for a in accounts.for_language(accounts.list_accounts(settings), lang):
        if a["id"] not in cfg.account_ids or a["status"] != "connected" or (a.get("langs") and lang not in a["langs"]):
            continue
        try:
            j, _ = service.create(settings, video_job_id=job["id"], video_file="reel.mp4", account_id=a["id"], title=job["title"][:100],
                                  privacy=default_privacy(a["platform"], cfg.privacy),
                                  options={"tiktok_mode": "inbox"} if a["platform"] == "tiktok" else {}, require_approval=True, open_approval=False)
            ids.append(j["id"])
        except PublishError as e:
            log.info("post for %s not prepared: %s", a["id"], e)
    r = open_request(settings, job["id"], _main_mp4(job) or "reel.mp4", ids, source="telegram")
    if not ids:
        _announce(settings, r["id"])


# ------------------------------------------------------------------ publishing gate (called by the worker before every upload)
def verify(settings: Settings, post: dict) -> tuple[bool, str]:
    """Independent check right before an external publishing request: a person's (or allowed policy) approval of
    exactly this video content + metadata + account + settings, not expired, not rejected, not superseded."""
    with session(settings) as c:
        t = c.execute("SELECT t.*, r.status AS rstatus FROM approval_targets t JOIN approval_requests r ON r.id=t.approval_id "
                      "WHERE t.publish_job_id=? AND t.status='approved' ORDER BY t.approved_at DESC", (post["id"],)).fetchone()
        since = c.execute("SELECT value FROM app_settings WHERE key='approvals_since'").fetchone()
    if not t:
        if post.get("approved_at") and since and post["approved_at"] < float(since["value"] or 0) and channel(settings) != "TELEGRAM_ONLY":
            record_policy_or_direct(settings, post, "legacy (approved before approval records)")
            return True, ""
        return False, "No approval on record for this post"
    if t["rstatus"] in FROZEN:
        return False, f"The approval request is {t['rstatus'].lower()}"
    if t["approved_by"].startswith("policy") and settings.telegram_require_approval:
        return False, "A person must approve this post (TELEGRAM_REQUIRE_APPROVAL=true)"
    why = channel_refusal(settings, t["approved_by"])
    if why and not t["approved_by"].startswith("policy"):
        return False, why
    try:
        cur = fingerprint(settings, post)
    except Exception as e:  # noqa: BLE001
        return False, f"The video cannot be checked: {e}"
    if cur != t["fingerprint"]:
        return False, "The video or its publishing settings changed after approval"
    return True, ""


def reopen_after_failed_gate(settings: Settings, post: dict, reason: str) -> None:
    from .publish import service

    service._update(settings, post["id"], status="awaiting_approval", approved_at=None, locked_by=None, locked_at=None,
                    message=f"Needs approval again: {reason}"[:300])
    with session(settings) as c:
        c.execute("UPDATE approval_targets SET status='pending' WHERE publish_job_id=? AND status='approved'", (post["id"],))
    open_request(settings, post["video_job_id"], post["video_file"], [post["id"]], actor="publish-gate")


# ------------------------------------------------------------------ status, sync, expiry
def _label(settings: Settings, req: dict) -> str:
    from .repository import JobRepo

    j = JobRepo(settings).get(req["video_job_id"]) or {}
    return f"“{(j.get('title') or req['video_job_id'])[:60]}” [{req['id'][:6]}]"


def derive(settings: Settings, aid: str) -> str:
    from .publish import service

    req = get(settings, aid)
    if not req:
        return ""
    if req["status"] in FROZEN or req["status"] in (GENERATING, QUALITY_REVIEW, CHANGES):
        return req["status"]
    tgs = [t for t in targets(settings, aid) if t["status"] in ("pending", "approved", "expired")]
    if not tgs:  # nothing to post to (no account): only a person's review, which can expire
        expired = req["status"] in DECIDABLE and req["expires_at"] and req["expires_at"] <= time.time()
        return EXPIRED if expired else req["status"]
    ap = [t for t in tgs if t["status"] == "approved"]
    if not ap:
        return EXPIRED if all(t["status"] == "expired" for t in tgs) else WAITING
    if any(t["status"] == "pending" for t in tgs):
        return PARTIAL  # the others can still be decided, whatever happened to the approved posts meanwhile
    posts = [service.get(settings, t["publish_job_id"]) for t in ap]
    st = [p["status"] for p in posts if p]
    if any(s in ("uploading", "processing") for s in st):
        return PUBLISHING
    if "published" in st:
        return PUBLISHED if st.count("published") == len(tgs) else PARTIAL_PUB
    if any(s in POST_DONE for s in st) and not any(s in ("queued", "retry") for s in st):
        return DELIVERED
    if st and all(s in ("failed", "cancelled") for s in st):
        return FAILED
    if any(p and p["status"] in ("queued", "retry") and (p.get("scheduled_at") or 0) > time.time() + 60 for p in posts):
        return SCHEDULED
    return APPROVED if len(ap) == len(tgs) else PARTIAL


def sync(settings: Settings, aid: str) -> str:
    new = derive(settings, aid)
    with session(settings) as c:
        old = c.execute("SELECT status FROM approval_requests WHERE id=?", (aid,)).fetchone()
        if old and old["status"] != new:
            c.execute("UPDATE approval_requests SET status=?, updated_at=? WHERE id=?", (new, time.time(), aid))
    return new


def status(settings: Settings, aid: str) -> dict:
    from .publish import accounts, service

    req = get(settings, aid)
    if not req:
        raise ApprovalError("Unknown approval request")
    out = []
    for t in targets(settings, aid):
        j = service.get(settings, t["publish_job_id"]) or {}
        a = accounts.get(settings, t["account_id"]) or {}
        out.append({"id": t["id"], "platform": t["platform"], "account_id": t["account_id"], "account": a.get("name") or a.get("remote_name") or "",
                    "approval": t["status"], "approved_by": t["approved_by"], "approved_at": t["approved_at"], "post_id": t["publish_job_id"],
                    "post_status": j.get("status"), "post_message": j.get("message", ""), "url": j.get("remote_url") or "",
                    "title": j.get("title", ""), "description": j.get("description", ""), "hashtags": j.get("hashtags", ""),
                    "privacy": j.get("privacy", ""), "scheduled_at": j.get("scheduled_at")})
    return {k: v for k, v in req.items() if k != "data"} | {
        "targets": out, "revision": revision(settings, req["revision_id"]) if req["revision_id"] else None,
        "regen_job_id": req["data"].get("regen_job_id", ""), "parent_id": req["data"].get("parent_id", "")}


def list_requests(settings: Settings, status_in: tuple[str, ...] | None = None, limit: int = 50) -> list[dict]:
    q, args = "SELECT id FROM approval_requests", []
    if status_in:
        q += f" WHERE status IN ({','.join('?' * len(status_in))})"
        args = list(status_in)
    with session(settings) as c:
        ids = [r["id"] for r in c.execute(q + " ORDER BY updated_at DESC LIMIT ?", (*args, limit)).fetchall()]
    return [status(settings, i) for i in ids]


def pending(settings: Settings, limit: int = 10) -> list[dict]:
    return list_requests(settings, DECIDABLE, limit)


def tick(settings: Settings, now: float | None = None) -> dict:
    """Expiry, reminders, regeneration results, status sync and publishing-result notifications."""
    from .publish import service

    now = now or time.time()
    out = {"expired": 0, "reminded": 0, "regenerated": 0}
    with session(settings) as c:
        rows = [_req(r) for r in c.execute("SELECT * FROM approval_requests WHERE status NOT IN (?,?,?) OR updated_at > ?",
                                           (REJECTED, CANCELLED, EXPIRED, now - 7 * 86400)).fetchall()]
    for req in rows:
        aid = req["id"]
        if req["status"] == REGENERATING and not req["data"].get("done"):
            _finish_regen(settings, req)
            out["regenerated"] += 1
            continue
        if req["status"] == GENERATING and req["source"] == "telegram":
            _finish_requested(settings, req)
            continue
        if req["status"] in DECIDABLE and req["expires_at"]:
            if req["expires_at"] <= now:
                with session(settings) as c, immediate(c):
                    c.execute("UPDATE approval_targets SET status='expired' WHERE approval_id=? AND status='pending'", (aid,))
                    _log(c, aid, "expired", "system", req=req)
                _notify(settings, f"expired:{aid}:{req['meta_rev']}", "approvals",
                        f"⌛ Approval expired (nothing was published): {_label(settings, req)}", aid)
                out["expired"] += 1
            elif not req["reminded_at"] and now >= req["expires_at"] - (req["expires_at"] - req["created_at"]) / 2:
                with session(settings) as c:
                    c.execute("UPDATE approval_requests SET reminded_at=? WHERE id=?", (now, aid))
                hours = max(1, int((req["expires_at"] - now) // 3600))
                _notify(settings, f"remind:{aid}:{req['meta_rev']}", "approvals",
                        f"⏰ Still waiting for your decision ({hours} h left): {_label(settings, req)} — /pending", aid)
                out["reminded"] += 1
        sync(settings, aid)
        for t in targets(settings, aid):
            if t["status"] != "approved":
                continue
            j = service.get(settings, t["publish_job_id"])
            if not j:
                continue
            if j["status"] in POST_DONE:
                link = f"\n{j['remote_url']}" if j.get("remote_url") else ""
                _notify(settings, f"pub:{j['id']}:{j['status']}", "publishing",
                        f"✅ {j['platform']}: {j['status'].replace('_', ' ')} — {_label(settings, req)}{link}", aid)
            elif j["status"] == "failed":
                _notify(settings, f"pubfail:{j['id']}:{j['attempts']}", "publishing",
                        f"⚠️ {j['platform']} failed — {_label(settings, req)}: {(j.get('error') or j.get('message') or '')[:300]}", aid)
            elif j["status"] == "queued" and (j.get("scheduled_at") or 0) > now + 60:
                from .scheduler import tz

                from datetime import datetime

                when = datetime.fromtimestamp(j["scheduled_at"], tz(settings)).strftime("%Y-%m-%d %H:%M")
                _notify(settings, f"sched:{j['id']}:{int(j['scheduled_at'])}", "publishing",
                        f"🗓 {j['platform']} scheduled for {when} — {_label(settings, req)}", aid)
    return out
