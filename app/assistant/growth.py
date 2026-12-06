"""Analytics assistant, posting-time recommendation, Organic Boost and content strategy.

Only metrics stored from official platform APIs are used (``analytics`` table, written by the publisher). A metric
the platform did not return is ``None`` (missing), never 0. Recommendations say how much data they rest on; with too
little data the default schedule (07:00, 12:00, 19:00 Asia/Phnom_Penh) is returned and labelled as a default, not
as proven best. Nothing here buys engagement, posts comments or uses bots.
"""

from __future__ import annotations

import json
import statistics
from collections import defaultdict
from datetime import datetime

from ..config import Settings
from ..db import session
from ..repository import JobRepo
from . import common

DEFAULT_TIMES = ["07:00", "12:00", "19:00"]
MIN_POSTS_FOR_TIMES = 10
MIN_POSTS_PER_GROUP = 3
KEYS = {
    "views": ("viewCount", "view_count", "views", "plays", "video_views", "total_video_views"),
    "likes": ("likeCount", "like_count", "likes", "reactions"),
    "comments": ("commentCount", "comment_count", "comments"),
    "shares": ("share_count", "shares", "shareCount"),
    "watch_time_s": ("watch_time_s", "total_video_view_total_time", "estimatedMinutesWatched"),
    "avg_view_s": ("averageViewDuration", "total_video_avg_time_watched", "avg_view_s"),
}


def _num(m: dict, names: tuple[str, ...]) -> float | None:
    for n in names:
        v = m.get(n)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            return float(v) * (60 if n == "estimatedMinutesWatched" else 1)
        if isinstance(v, str) and v.replace(".", "", 1).isdigit():
            return float(v)
    return None


def normalize(m: dict) -> dict:
    out = {k: _num(m, names) for k, names in KEYS.items()}
    eng = [out[k] for k in ("likes", "comments", "shares") if out[k] is not None]
    out["engagement_rate"] = round(sum(eng) / out["views"], 4) if out["views"] and eng else None
    out["source"] = m.get("source", "")
    return out


def posts(settings: Settings) -> list[dict]:
    """Published posts with their latest official metrics (``metrics`` is None when never fetched)."""
    from ..scheduler import tz

    zone = tz(settings)
    with session(settings) as c:
        rows = c.execute(
            "SELECT p.id, p.platform, p.title, p.video_job_id, p.video_file, p.account_id, p.status, p.remote_url, "
            "p.scheduled_at, p.approved_at, p.updated_at, p.hashtags, a.metrics, a.fetched_at FROM publish_jobs p "
            "LEFT JOIN analytics a ON a.publish_job_id=p.id AND a.fetched_at=(SELECT MAX(fetched_at) FROM analytics b "
            "WHERE b.publish_job_id=p.id) WHERE p.status IN ('published','scheduled') ORDER BY p.updated_at DESC").fetchall()
    repo = JobRepo(settings)
    out = []
    for r in rows:
        job = repo.get(r["video_job_id"]) or {}
        posted = r["scheduled_at"] or r["approved_at"] or r["updated_at"]
        local = datetime.fromtimestamp(posted, zone)
        meta = common.clip_meta(settings, job, r["video_file"]) if job else {}
        dur = (meta.get("verify") or {}).get("duration") or meta.get("duration")
        out.append({
            "id": r["id"], "platform": r["platform"], "title": r["title"], "job_id": r["video_job_id"], "file": r["video_file"],
            "url": r["remote_url"], "posted_at": posted, "hour": local.hour, "weekday": local.weekday(),
            "lang": common.job_language(job) if job else None, "kind": job.get("kind"), "duration": dur,
            "hashtags": r["hashtags"], "metrics": normalize(json.loads(r["metrics"])) if r["metrics"] else None,
            "fetched_at": r["fetched_at"],
        })
    return out


def _group(items: list[dict], key, metric: str = "views") -> list[dict]:  # type: ignore[no-untyped-def]
    g: dict[object, list[float]] = defaultdict(list)
    for p in items:
        v = (p["metrics"] or {}).get(metric)
        k = key(p)
        if v is not None and k is not None:
            g[k].append(v)
    rows = [{"key": k, "posts": len(v), "median": statistics.median(v), "mean": round(statistics.fmean(v), 1)} for k, v in g.items()]
    return sorted(rows, key=lambda r: r["median"], reverse=True)


def _bucket(d: float | None) -> str | None:
    if not d:
        return None
    return "≤15s" if d <= 15 else "16–30s" if d <= 30 else "31–60s" if d <= 60 else "61–90s" if d <= 90 else ">90s"


def summary(settings: Settings) -> dict:
    ps = posts(settings)
    measured = [p for p in ps if p["metrics"] and p["metrics"]["views"] is not None]
    missing = {k: sum(1 for p in ps if p["metrics"] and p["metrics"][k] is None) for k in KEYS}
    top = sorted(measured, key=lambda p: p["metrics"]["views"], reverse=True)[:10]
    best_eng = sorted([p for p in measured if p["metrics"]["engagement_rate"] is not None],
                      key=lambda p: p["metrics"]["engagement_rate"], reverse=True)[:5]
    enough = len(measured) >= MIN_POSTS_PER_GROUP
    return {
        "posts": len(ps), "with_metrics": len(measured), "never_fetched": sum(1 for p in ps if not p["metrics"]),
        "missing_metrics": missing, "top_by_views": top, "top_by_engagement": best_eng,
        "by_platform": _group(measured, lambda p: p["platform"]) if enough else [],
        "by_language": _group(measured, lambda p: p["lang"]) if enough else [],
        "by_hour": _group(measured, lambda p: p["hour"]) if enough else [],
        "by_duration": _group(measured, lambda p: _bucket(p["duration"])) if enough else [],
        "enough_data": enough,
        "note": ("Figures are exactly what the platforms' official APIs returned. 'Missing' means the platform did not "
                 "return that metric (not zero). Groups need at least 3 measured posts."
                 if ps else "No published posts yet, so there are no analytics. Publish through Auto Publisher and fetch metrics."),
    }


def posting_times(settings: Settings, platform: str | None = None) -> dict:
    ps = [p for p in posts(settings) if p["metrics"] and p["metrics"]["views"] is not None and (not platform or p["platform"] == platform)]
    if len(ps) < MIN_POSTS_FOR_TIMES:
        return {"times": DEFAULT_TIMES, "basis": "default", "posts_used": len(ps), "timezone": settings.app_timezone,
                "note": f"Default schedule (07:00, 12:00, 19:00 {settings.app_timezone}). Not proven best for your audience: "
                        f"needs at least {MIN_POSTS_FOR_TIMES} posts with metrics (have {len(ps)})."}
    hours = [h for h in _group(ps, lambda p: p["hour"]) if h["posts"] >= 2][:3]
    if len(hours) < 2:
        return {"times": DEFAULT_TIMES, "basis": "default", "posts_used": len(ps), "timezone": settings.app_timezone,
                "note": "Posts are spread over too few hours to compare; keeping the default schedule."}
    times = sorted(f"{h['key']:02d}:00" for h in hours)
    return {"times": times, "basis": "analytics", "posts_used": len(ps), "hours": hours, "timezone": settings.app_timezone,
            "note": "Hours whose posts had the highest median views so far. Correlation only; keep testing."}


def organic(settings: Settings, job_id: str, file: str, use_ai: bool = False) -> dict:
    """Free, honest improvement plan for one video from its review, saved metadata and real history."""
    from . import metadata as md
    from . import review as rv

    if not settings.organic_boost_enabled:
        raise common.AssistantError("Organic Boost is turned off (ORGANIC_BOOST_ENABLED=false)")
    r = rv.review(settings, job_id, file, use_ai=use_ai)
    saved = md.load(settings, job_id, file) or {}
    recs: list[dict] = []
    for c in r["checks"]:
        if c["status"] in ("warn", "fail") and c["id"] in ("lead_silence", "black", "subtitles", "readability", "sync", "loudness", "duration", "framing"):
            recs.append({"area": "video", "text": f"{c['label']}: {c['detail']}", "basis": "verified"})
    if not saved.get("title"):
        recs.append({"area": "title", "text": "Generate and save a title (Assistant > Titles); a clear topic in the title helps search.", "basis": "rule"})
    tags = (saved.get("hashtags") or "").split()
    if not tags:
        recs.append({"area": "hashtags", "text": "Add 3-8 specific hashtags (topic + language/location); avoid #fyp-style spam.", "basis": "rule"})
    elif len(tags) > 15:
        recs.append({"area": "hashtags", "text": "More than 15 hashtags: YouTube ignores all of them. Keep 3-8.", "basis": "verified"})
    if not saved.get("cover"):
        recs.append({"area": "cover", "text": "Choose a cover frame (Assistant > Cover). YouTube accepts a custom thumbnail; TikTok uses a frame.", "basis": "rule"})
    hist = [p for p in posts(settings) if p["job_id"] == job_id and p["file"] == file]
    variations = [{"platform": p["platform"], "title": p["title"], "hashtags": p["hashtags"], "metrics": p["metrics"]} for p in hist]
    s = summary(settings)
    if s["enough_data"]:
        best_d = (s["by_duration"] or [{}])[0].get("key")
        if best_d:
            recs.append({"area": "duration", "text": f"Your {best_d} videos have the highest median views so far "
                         f"({s['by_duration'][0]['posts']} posts).", "basis": "analytics"})
        best_l = (s["by_language"] or [{}])[0].get("key")
        if best_l:
            recs.append({"area": "language", "text": f"{common.lang_name(str(best_l))} posts have the highest median views so far.", "basis": "analytics"})
    else:
        recs.append({"area": "analytics", "text": "Not enough published posts with metrics to compare yet; recommendations are rule-based.", "basis": "info"})
    for ai in (r.get("ai") or {}).get("recommendations", [])[:4]:
        recs.append({"area": "content", "text": ai, "basis": "ai"})
    recs.append({"area": "consistency", "text": "Post on a steady schedule (Auto Publisher > schedule) and reply to real comments yourself.", "basis": "rule"})
    return {"job_id": job_id, "file": file, "score": r["score"], "recommendations": recs, "variations": variations,
            "posting_times": posting_times(settings), "review_basis": r["basis"],
            "policy": "Organic only: no paid reach, fake views/likes/followers, bots or spam comments. No result is guaranteed."}


def strategy(settings: Settings, category: str, lang: str = "km", days: int = 7, per_day: int = 3, use_llm: bool = True,
             custom: list[str] | None = None) -> dict:
    """Daily/weekly plan from unused topics + follow-ups to the best real performers."""
    from .. import topics

    days, per_day = max(1, min(14, days)), max(1, min(6, per_day))
    if category not in topics.CATEGORIES and category != "custom":
        raise common.AssistantError("Unknown category")
    need = days * per_day
    sug = topics.suggest(settings, category, lang, custom=custom, n=min(20, need), use_llm=use_llm)
    s = summary(settings)
    follow = [{"topic": f"{p['title'][:80]} — part 2 / follow-up", "why": f"{int(p['metrics']['views'])} views on {p['platform']} (official metric)"}
              for p in s["top_by_views"][:3] if p["metrics"]["views"]]
    times = posting_times(settings)
    plan = []
    items = [{"topic": t, "why": "new topic (not used before)"} for t in sug.get("topics", [])]
    items = follow + items
    k = 0
    for d in range(days):
        for slot in range(per_day):
            if k >= len(items):
                break
            plan.append({"day": d + 1, "time": times["times"][slot % len(times["times"])], **items[k]})
            k += 1
    return {"category": category, "lang": lang, "plan": plan, "times": times, "topics_source": sug.get("source"),
            "note": "Check important facts (dates, names, numbers) before recording; the AI can be wrong. "
                    + (sug.get("note") or "")}
