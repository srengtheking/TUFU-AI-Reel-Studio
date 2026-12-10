"""Comment reply assistant for your own published YouTube videos (official YouTube Data API v3 only).

* Reads top-level comments with ``commentThreads.list`` (1 quota unit per video). Google requires the
  ``youtube.force-ssl`` scope for this even when only reading (``youtube.readonly`` gets 403, verified live), so
  reading uses the account once "Allow comment access" was granted, or a saved API key (public videos only).
  Facebook/TikTok comments need permissions this app does not request, so they are not read.
* Sorts each comment (question / complaint / praise / spam / other) with transparent rules, and drafts a reply with
  the text AI (the comment is quoted as untrusted data) or a labelled template.
* Nothing is ever posted automatically, in bulk or on a schedule. A reply is sent only by an explicit request for
  that single comment (``confirm=true`` from the Post button), needs the YouTube comment permission
  (``youtube.force-ssl``, opt-in via "Allow comment access"), costs 50 units, contains no links, and is capped at
  ``COMMENT_REPLIES_PER_HOUR``. Suspected spam cannot be answered from here.
"""

from __future__ import annotations

import logging
import re
import time
from datetime import datetime

import httpx

from ..config import Settings
from ..db import session
from ..providers import ProviderError
from . import common, trends

log = logging.getLogger("tufu.comments")

API = "https://www.googleapis.com/youtube/v3"
TIMEOUT = 20
FORCE_SSL = "https://www.googleapis.com/auth/youtube.force-ssl"
READ_COST, REPLY_COST = 1, 50
DAYS = 60
PER_TICK = 5
KINDS = ("question", "complaint", "praise", "spam", "other")
_last_tick = {"at": 0.0}


class CommentError(ProviderError):
    pass


def _spend(settings: Settings, units: int) -> None:
    trends.spend(
        settings,
        units,
        api="youtube_comments",
        limit=settings.comments_daily_units,
        label="Comment assistant",
        env="COMMENTS_DAILY_UNITS",
        err=CommentError,
    )


# ------------------------------------------------------------------ classification (rules, explainable)
_LINK = re.compile(
    r"https?://|www\.|\b[\w-]+\.(com|net|org|ly|me|xyz|io|link|site|top)\b|t\.me/|wa\.me/",
    re.I,
)
_SPAM = re.compile(
    r"sub\s*4\s*sub|subscribe (to )?my|check (out )?my (channel|profile)|follow me|telegram|whats\s*app|"
    r"crypto|bitcoin|forex|earn \$|giveaway|dm me|ចុចតាមលីង|ឆែកឆាណែល|ជាវឆាណែលខ្ញុំ",
    re.I,
)
_Q_EN = re.compile(
    r"\?|^(how|what|why|when|where|who|which|can|could|is|are|do|does|did|will|would|should)\b",
    re.I,
)
_Q_KM = (
    "?",
    "？",
    "ម៉េច",
    "យ៉ាងម៉េច",
    "ហេតុអ្វី",
    "ហេតុអី",
    "ប៉ុន្មាន",
    "នៅណា",
    "អ្វី",
    "អី",
    "ឬទេ",
    "មែនទេ",
    "ទេបង",
    "បានទេ",
    "អត់",
)
_NEG = re.compile(
    r"\b(bad|fake|wrong|boring|hate|worst|mistake|error|terrible|awful|misleading|lie|liar|scam|stupid|clickbait)\b",
    re.I,
)
_NEG_KM = (
    "មិនល្អ",
    "ខុស",
    "អាក្រក់",
    "ធុញ",
    "ក្លែងក្លាយ",
    "កុហក",
    "មិនពិត",
    "ឆ្គួត",
    "ខូច",
)
_POS = re.compile(
    r"\b(great|nice|love|thanks?|thank you|awesome|good|beautiful|wow|amazing|cool|best|helpful|perfect)\b",
    re.I,
)
_POS_KM = (
    "ល្អ",
    "អរគុណ",
    "ស្អាត",
    "ចូលចិត្ត",
    "ពូកែ",
    "អស្ចារ្យ",
    "សុដន្ត",
    "គាំទ្រ",
    "ឡូយ",
)
_POS_EMOJI = ("👍", "❤", "🙏", "😍", "🥰", "👏", "🔥", "💯")


def classify(text: str) -> str:
    t = (text or "").strip()
    if not t:
        return "other"
    emoji = len(re.findall(r"[\U0001F300-\U0001FAFF]", t))
    if _LINK.search(t) or _SPAM.search(t) or (emoji >= 12 and emoji > len(t) / 3):
        return "spam"
    if _Q_EN.search(t) or any(w in t for w in _Q_KM):
        return "question"
    if _NEG.search(t) or any(w in t for w in _NEG_KM):
        return "complaint"
    if (
        _POS.search(t)
        or any(w in t for w in _POS_KM)
        or any(e in t for e in _POS_EMOJI)
    ):
        return "praise"
    return "other"


def lang_of(text: str) -> str:
    return "km" if len(re.findall(r"[ក-៿]", text or "")) >= 2 else "en"


# ------------------------------------------------------------------ fetching
def _posts(settings: Settings, pid: str | None = None) -> list[dict]:
    since = time.time() - DAYS * 86400
    with session(settings) as c:
        q = (
            "SELECT p.id, p.title, p.remote_id, p.remote_url, p.account_id, COALESCE(p.published_at, p.updated_at) AS posted, "
            "f.last_fetch, f.last_error FROM publish_jobs p LEFT JOIN comment_fetch f ON f.publish_job_id=p.id "
            "WHERE p.platform='youtube' AND p.status='published' AND p.remote_id != ''"
        )
        rows = [
            dict(r)
            for r in c.execute(
                q + (" AND p.id=?" if pid else ""), ((pid,) if pid else ())
            )
        ]
    return [r for r in rows if pid or (r["posted"] or 0) >= since]


def _account(settings: Settings, aid: str) -> dict:
    from ..publish import accounts

    a = accounts.get(settings, aid)
    if not a:
        raise CommentError("The YouTube account for this video is no longer connected")
    return a


NEED_PERMISSION = (
    "Google only lets this app read and answer comments with the YouTube comment permission. Click "
    "'Allow comment access' to reconnect YouTube (or save a YouTube API key on the Trend Finder page to read "
    "comments on public videos)."
)


def has_comment_scope(acc: dict) -> bool:
    return FORCE_SSL in (acc.get("scopes") or "").split()


def _read_auth(settings: Settings, acc: dict) -> str:
    """'account' when the account has the comment permission, else 'key' when an API key is saved (public videos)."""
    from .. import vault

    if has_comment_scope(acc):
        return "account"
    if vault.get(settings, "YOUTUBE_API_KEY"):
        return "key"
    raise CommentError(NEED_PERMISSION)


def _call(
    settings: Settings,
    method: str,
    endpoint: str,
    aid: str,
    *,
    params: dict,
    json: dict | None = None,
    auth: str = "account",
) -> dict:
    from .. import vault
    from ..publish import PublishError, accounts

    headers = {}
    if auth == "key":
        params = params | {"key": vault.get(settings, "YOUTUBE_API_KEY")}
    else:
        try:
            headers = {"Authorization": f"Bearer {accounts.token(settings, aid)}"}
        except PublishError as e:
            raise CommentError(f"YouTube account needs reconnecting: {e}") from e
    try:
        r = httpx.request(
            method,
            f"{API}/{endpoint}",
            params=params,
            json=json,
            headers=headers,
            timeout=TIMEOUT,
        )
    except httpx.HTTPError as e:
        raise CommentError(f"Cannot reach YouTube ({e.__class__.__name__})") from e
    if r.status_code >= 400:
        try:
            err = r.json().get("error", {})
            reason = ((err.get("errors") or [{}])[0]).get("reason", "")
            msg = err.get("message") or r.text[:200]
        except ValueError:
            reason, msg = "", r.text[:200]
        hint = {
            "commentsDisabled": " Comments are turned off for this video.",
            "insufficientPermissions": " Use 'Allow comment access' to reconnect YouTube with the comment permission.",
            "quotaExceeded": " The project's daily YouTube quota is used up; try after midnight Pacific Time.",
            "videoNotFound": " The video was deleted or is not visible to this account.",
        }.get(reason, "")
        e = CommentError(
            vault.redact(
                settings,
                f"YouTube API error {r.status_code}: {str(msg).rstrip('.')}.{hint}",
            )[:400]
        )
        e.reason = reason  # type: ignore[attr-defined]
        raise e
    return r.json() if r.content else {}


def _ts(s: str | None) -> float | None:
    try:
        return datetime.fromisoformat((s or "").replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def fetch_post(settings: Settings, post: dict, now: float | None = None) -> dict:
    """Read the newest 100 comment threads of one video and store new ones (drafts/status are never overwritten)."""
    now = now or time.time()
    acc = _account(settings, post["account_id"])
    auth = _read_auth(
        settings, acc
    )  # before spending quota: without permission no request is sent
    _spend(settings, READ_COST)
    try:
        data = _call(
            settings,
            "GET",
            "commentThreads",
            post["account_id"],
            auth=auth,
            params={
                "part": "snippet,replies",
                "videoId": post["remote_id"],
                "maxResults": 100,
                "order": "time",
                "textFormat": "plainText",
            },
        )
    except CommentError as e:
        with session(settings) as c:
            c.execute(
                "INSERT INTO comment_fetch (publish_job_id, last_fetch, last_error) VALUES (?,?,?) ON CONFLICT(publish_job_id) "
                "DO UPDATE SET last_fetch=excluded.last_fetch, last_error=excluded.last_error",
                (post["id"], now, str(e)),
            )
        if getattr(e, "reason", "") == "commentsDisabled":
            return {"new": 0, "seen": 0, "note": str(e)}
        raise
    me = acc["remote_id"]
    new = seen = 0
    with session(settings) as c:
        for th in data.get("items", []):
            top = (th.get("snippet") or {}).get("topLevelComment") or {}
            sn = top.get("snippet") or {}
            cid = str(top.get("id", ""))
            if not cid or (sn.get("authorChannelId") or {}).get("value") == me:
                continue  # our own comments are not "to answer"
            seen += 1
            text = str(sn.get("textOriginal") or sn.get("textDisplay") or "")[:3000]
            answered = any(
                ((r.get("snippet") or {}).get("authorChannelId") or {}).get("value")
                == me
                for r in ((th.get("replies") or {}).get("comments") or [])
            )
            cur = c.execute("SELECT status FROM comments WHERE id=?", (cid,)).fetchone()
            if cur:
                c.execute(
                    "UPDATE comments SET like_count=?, reply_count=?, fetched_at=?, text=?, "
                    "status=CASE WHEN ? AND status IN ('new','drafted') THEN 'replied' ELSE status END WHERE id=?",
                    (
                        sn.get("likeCount"),
                        (th.get("snippet") or {}).get("totalReplyCount"),
                        now,
                        text,
                        1 if answered else 0,
                        cid,
                    ),
                )
                continue
            new += 1
            c.execute(
                "INSERT INTO comments (id, platform, publish_job_id, video_id, thread_id, author, text, like_count, reply_count, "
                "published_at, fetched_at, kind, lang, status) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    cid,
                    "youtube",
                    post["id"],
                    post["remote_id"],
                    str(th.get("id", cid)),
                    str(sn.get("authorDisplayName", ""))[:120],
                    text,
                    sn.get("likeCount"),
                    (th.get("snippet") or {}).get("totalReplyCount"),
                    _ts(sn.get("publishedAt")),
                    now,
                    classify(text),
                    lang_of(text),
                    "replied" if answered else "new",
                ),
            )
        c.execute(
            "INSERT INTO comment_fetch (publish_job_id, last_fetch, last_error) VALUES (?,?,'') ON CONFLICT(publish_job_id) "
            "DO UPDATE SET last_fetch=excluded.last_fetch, last_error=''",
            (post["id"], now),
        )
    return {"new": new, "seen": seen}


def fetch(
    settings: Settings,
    *,
    pid: str | None = None,
    force: bool = True,
    now: float | None = None,
    limit: int = 30,
) -> dict:
    now = now or time.time()
    every = max(1, settings.comments_refresh_hours) * 3600
    posts = [
        p
        for p in _posts(settings, pid)
        if force or not p["last_fetch"] or now - p["last_fetch"] >= every
    ]
    posts.sort(key=lambda p: p["last_fetch"] or 0)
    out = {
        "videos": 0,
        "new": 0,
        "errors": [],
        "notes": [],
        "remaining": max(0, len(posts) - limit),
    }
    for p in posts[:limit]:
        try:
            r = fetch_post(settings, p, now)
        except CommentError as e:
            out["errors"].append(
                {"id": p["id"], "title": p["title"], "message": str(e)}
            )
            if "quota budget" in str(e) or str(e) == NEED_PERMISSION:
                break
            continue
        out["videos"] += 1
        out["new"] += r["new"]
        if r.get("note"):
            out["notes"].append({"title": p["title"], "message": r["note"]})
    return out


# ------------------------------------------------------------------ listing
def _row(r) -> dict:  # type: ignore[no-untyped-def]
    return dict(r)


def get(settings: Settings, cid: str) -> dict | None:
    with session(settings) as c:
        r = c.execute(
            "SELECT c.*, p.title AS video_title, p.remote_url AS video_url, p.account_id FROM comments c "
            "LEFT JOIN publish_jobs p ON p.id=c.publish_job_id WHERE c.id=?",
            (cid,),
        ).fetchone()
    return _row(r) if r else None


def list_comments(
    settings: Settings, status: str = "", kind: str = "", limit: int = 200
) -> list[dict]:
    q, args = (
        "SELECT c.*, p.title AS video_title, p.remote_url AS video_url FROM comments c "
        "LEFT JOIN publish_jobs p ON p.id=c.publish_job_id WHERE 1=1"
    ), []
    if status:
        q += " AND c.status=?"
        args.append(status)
    if kind:
        q += " AND c.kind=?"
        args.append(kind)
    order = " ORDER BY CASE c.kind WHEN 'question' THEN 0 WHEN 'complaint' THEN 1 WHEN 'praise' THEN 2 WHEN 'other' THEN 3 ELSE 4 END, c.published_at DESC LIMIT ?"
    with session(settings) as c:
        return [_row(r) for r in c.execute(q + order, (*args, limit))]


def can_reply(settings: Settings) -> dict:
    from ..publish import accounts

    from .. import vault

    acc = [
        a
        for a in accounts.list_accounts(settings, "youtube")
        if a.get("status") == "connected"
    ]
    ok = [a for a in acc if has_comment_scope(a)]
    key = bool(vault.get(settings, "YOUTUBE_API_KEY"))
    return {
        "accounts": len(acc),
        "reply_enabled": bool(ok),
        "read_enabled": bool(ok) or (key and bool(acc)),
        "read_via": "account" if ok else "api_key" if key else "",
        "note": "" if ok else NEED_PERMISSION,
    }


def status(settings: Settings) -> dict:
    with session(settings) as c:
        counts = {
            f"{r['status']}:{r['kind']}": r["n"]
            for r in c.execute(
                "SELECT status, kind, COUNT(*) AS n FROM comments GROUP BY status, kind"
            )
        }
        last = c.execute("SELECT MAX(last_fetch) FROM comment_fetch").fetchone()[0]
        errs = [
            dict(r)
            for r in c.execute(
                "SELECT f.publish_job_id, f.last_error, p.title FROM comment_fetch f JOIN publish_jobs p "
                "ON p.id=f.publish_job_id WHERE f.last_error != ''"
            )
        ]
    by_status = {
        s: sum(v for k, v in counts.items() if k.startswith(s + ":"))
        for s in ("new", "drafted", "replied", "ignored")
    }
    by_kind_open = {
        k: sum(
            v
            for key, v in counts.items()
            if key.endswith(":" + k) and key.split(":")[0] in ("new", "drafted")
        )
        for k in KINDS
    }
    access = can_reply(settings)
    return {
        "by_status": by_status,
        "open_by_kind": by_kind_open,
        "last_fetch": last,
        "errors": errs if access["read_enabled"] else [],
        "tracked_videos": len(_posts(settings)),
        "refresh_hours": settings.comments_refresh_hours,
        "quota": trends.quota(
            settings, "youtube_comments", settings.comments_daily_units
        ),
        "replies_per_hour": settings.comment_replies_per_hour,
        **access,
    }


# ------------------------------------------------------------------ drafting
TEMPLATES = {
    "en": {
        "question": "Thanks for your question! We'll check and answer it in a future video.",
        "complaint": "Thank you for the honest feedback. We'll look into it and try to do better.",
        "praise": "Thank you so much for watching and for the kind words! 🙏",
        "other": "Thanks for watching and commenting!",
    },
    "km": {
        "question": "អរគុណសម្រាប់សំណួរ! យើងនឹងពិនិត្យ ហើយឆ្លើយក្នុងវីដេអូបន្ទាប់។",
        "complaint": "អរគុណសម្រាប់មតិត្រង់ៗ។ យើងនឹងពិនិត្យ និងព្យាយាមធ្វើឱ្យកាន់តែប្រសើរ។",
        "praise": "អរគុណច្រើនសម្រាប់ការទស្សនា និងពាក្យល្អៗ! 🙏",
        "other": "អរគុណសម្រាប់ការទស្សនា និងការបញ្ចេញមតិ!",
    },
}


def _save_draft(settings: Settings, cid: str, text: str, basis: str) -> dict:
    with session(settings) as c:
        c.execute(
            "UPDATE comments SET draft=?, draft_basis=?, status=CASE WHEN status='new' THEN 'drafted' ELSE status END, error='' "
            "WHERE id=?",
            (text, basis, cid),
        )
    return get(settings, cid)  # type: ignore[return-value]


def draft(
    settings: Settings, cid: str, lang: str | None = None, use_llm: bool = True
) -> dict:
    cm = get(settings, cid)
    if not cm:
        raise CommentError("Unknown comment")
    if cm["kind"] == "spam":
        raise CommentError(
            "This looks like spam (links or self-promotion). It is better to ignore it or hide it on YouTube."
        )
    lang = lang or cm["lang"] or "en"
    if use_llm:
        from . import metadata

        prompt = (
            f"You manage the YouTube channel that posted the video titled below. Write ONE short, warm reply in "
            f"{common.lang_name(lang)} to the viewer comment (type: {cm['kind']}). Rules: at most 2 sentences and 250 "
            "characters; no links, no hashtags, no requests to subscribe or like; never promise anything or invent facts "
            "about the video; if it is a question you cannot answer from the title, thank them and say you will check; "
            "if it is a complaint, be polite and do not argue. Reply text only.\n"
            + common.untrusted("video title", cm.get("video_title") or "", 300)
            + "\n"
            + common.untrusted("viewer comment", cm["text"], 1500)
        )
        schema = {
            "type": "object",
            "properties": {"reply": {"type": "string"}},
            "required": ["reply"],
        }
        try:
            d = metadata.common_llm(
                settings, prompt, schema, temperature=0.6, lang=lang
            )
            text = _clean(str(d.get("reply", "")))
            if text:
                return _save_draft(settings, cid, text, "ai")
        except ProviderError:
            pass
    return _save_draft(
        settings, cid, TEMPLATES["km" if lang == "km" else "en"][cm["kind"]], "template"
    )


def _clean(text: str) -> str:
    text = re.sub(r"\s+", " ", text).strip().strip('"“”')
    text = _LINK.sub("", text)
    return text[:500]


def set_draft(settings: Settings, cid: str, text: str) -> dict:
    if not get(settings, cid):
        raise CommentError("Unknown comment")
    return _save_draft(settings, cid, text.strip()[:1000], "edited")


def set_ignored(settings: Settings, cid: str, ignored: bool) -> dict:
    cm = get(settings, cid)
    if not cm:
        raise CommentError("Unknown comment")
    if cm["status"] == "replied":
        raise CommentError("Already replied")
    new = "ignored" if ignored else ("drafted" if cm["draft"] else "new")
    with session(settings) as c:
        c.execute("UPDATE comments SET status=? WHERE id=?", (new, cid))
    return get(settings, cid)  # type: ignore[return-value]


# ------------------------------------------------------------------ posting (explicit, one at a time)
def reply(
    settings: Settings, cid: str, text: str, *, confirm: bool, now: float | None = None
) -> dict:
    now = now or time.time()
    if not confirm:
        raise CommentError("Posting a reply needs your explicit confirmation")
    cm = get(settings, cid)
    if not cm:
        raise CommentError("Unknown comment")
    if cm["status"] == "replied":
        raise CommentError("This comment already has your reply")
    if cm["kind"] == "spam":
        raise CommentError("Replies to suspected spam are blocked")
    text = " ".join((text or "").split())
    if not 1 <= len(text) <= 1000:
        raise CommentError("The reply must be 1–1000 characters")
    if _LINK.search(text):
        raise CommentError("Replies with links are blocked (they look like spam)")
    acc = _account(settings, cm["account_id"])
    if not has_comment_scope(acc):
        raise CommentError(NEED_PERMISSION)
    with session(settings) as c:
        n = c.execute(
            "SELECT COUNT(*) FROM comments WHERE replied_at > ?", (now - 3600,)
        ).fetchone()[0]
    if n >= settings.comment_replies_per_hour:
        raise CommentError(
            f"At most {settings.comment_replies_per_hour} replies per hour (COMMENT_REPLIES_PER_HOUR). Try again later."
        )
    _spend(settings, REPLY_COST)
    try:
        d = _call(
            settings,
            "POST",
            "comments",
            cm["account_id"],
            params={"part": "snippet"},
            json={"snippet": {"parentId": cm["thread_id"], "textOriginal": text}},
        )
    except CommentError as e:
        with session(settings) as c:
            c.execute("UPDATE comments SET error=? WHERE id=?", (str(e)[:400], cid))
        raise
    with session(settings) as c:
        c.execute(
            "UPDATE comments SET status='replied', reply_id=?, reply_text=?, replied_at=?, error='' WHERE id=?",
            (str(d.get("id", ""))[:100], text, now, cid),
        )
    log.info("reply posted to comment %s", cid)
    return get(settings, cid)  # type: ignore[return-value]


def tick(settings: Settings, now: float | None = None) -> dict | None:
    """Worker hook: only READS new comments; never drafts with AI or posts."""
    now = now or time.time()
    if settings.comments_refresh_hours <= 0 or now - _last_tick["at"] < 600:
        return None
    _last_tick["at"] = now
    return fetch(settings, force=False, now=now, limit=PER_TICK)
