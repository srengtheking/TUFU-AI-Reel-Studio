"""Seven-day production trial: the owner starts it, the autopilot runs normally, and every number in the daily and
weekly trial report is counted from the app's own records (decisions, approvals, posts, official analytics fetched
from the platforms, revenue entries you added). Nothing is simulated or estimated; missing data is reported as
"unavailable", never as zero.
"""

from __future__ import annotations

import json
import time
from datetime import date, timedelta

from .config import Settings
from .db import session

KEY = "production_trial"
DAYS = 7


def get(settings: Settings) -> dict:
    with session(settings) as c:
        r = c.execute("SELECT value FROM app_settings WHERE key=?", (KEY,)).fetchone()
    return json.loads(r["value"]) if r else {}


def _put(settings: Settings, v: dict) -> None:
    with session(settings) as c:
        c.execute("INSERT INTO app_settings (key, value, secret, updated_at) VALUES (?,?,0,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value, "
                  "updated_at=excluded.updated_at", (KEY, json.dumps(v), time.time()))


def start(settings: Settings, actor: str = "web") -> dict:
    """Begin the trial today (local time). The Master Agent must be started separately by the owner."""
    from . import master

    today = master._local_now(settings).date()
    v = {"active": True, "start_day": today.isoformat(), "end_day": (today + timedelta(days=DAYS - 1)).isoformat(),
         "started_at": time.time(), "started_by": actor}
    _put(settings, v)
    master.decide(settings, "system", "trial", f"Seven-day production trial started by {actor} ({v['start_day']} to {v['end_day']})")
    return status(settings)


def stop(settings: Settings, actor: str = "web") -> dict:
    v = get(settings)
    if v:
        v |= {"active": False, "stopped_at": time.time(), "stopped_by": actor}
        _put(settings, v)
    return status(settings)


def status(settings: Settings) -> dict:
    from . import master

    v = get(settings)
    if not v:
        return {"active": False}
    today = master._local_now(settings).date()
    end = date.fromisoformat(v["end_day"])
    if v.get("active") and today > end:  # finished: keep the record, stop counting new days
        v["active"] = False
        v["finished"] = True
        _put(settings, v)
    day_no = (min(today, end) - date.fromisoformat(v["start_day"])).days + 1
    return v | {"day": max(1, day_no), "days": DAYS}


def _count(c, q: str, a: tuple) -> int:  # type: ignore[no-untyped-def]
    return int(c.execute(q, a).fetchone()[0] or 0)


def day_metrics(settings: Settings, day: str) -> dict:
    """Counted facts for one local day."""
    from . import master

    s, e = master._day_bounds(settings, day)
    with session(settings) as c:
        d = {
            "videos_generated": _count(c, "SELECT COUNT(*) FROM agent_decisions WHERE agent='video' AND action='render' AND created_at>=? AND created_at<?", (s, e)),
            "quality_passed": _count(c, "SELECT COUNT(*) FROM agent_decisions WHERE agent='quality' AND action='pass' AND created_at>=? AND created_at<?", (s, e)),
            "quality_failed": _count(c, "SELECT COUNT(*) FROM agent_decisions WHERE agent='quality' AND action='hold' AND created_at>=? AND created_at<?", (s, e)),
            "auto_repairs": _count(c, "SELECT COUNT(*) FROM agent_decisions WHERE agent='quality' AND action='repair' AND created_at>=? AND created_at<?", (s, e)),
            "approvals_telegram": _count(c, "SELECT COUNT(*) FROM approval_decisions WHERE action='approve' AND actor LIKE 'telegram:%' AND created_at>=? AND created_at<?", (s, e)),
            "approvals_web": _count(c, "SELECT COUNT(*) FROM approval_decisions WHERE action='approve' AND actor='web' AND created_at>=? AND created_at<?", (s, e)),
            "rejections": _count(c, "SELECT COUNT(*) FROM approval_decisions WHERE action='reject' AND created_at>=? AND created_at<?", (s, e)),
            "published": _count(c, "SELECT COUNT(*) FROM publish_jobs WHERE status='published' AND published_at>=? AND published_at<?", (s, e)),
            "publish_failed": _count(c, "SELECT COUNT(*) FROM publish_jobs WHERE status='failed' AND updated_at>=? AND updated_at<?", (s, e)),
        }
        cost = c.execute("SELECT SUM(cost_usd) FROM provider_usage WHERE day=?", (day,)).fetchone()[0]
        rev = c.execute("SELECT currency, SUM(amount) FROM revenue_entries WHERE day=? AND type!='cost' GROUP BY currency", (day,)).fetchall()
        rows = c.execute("SELECT a.metrics FROM analytics a JOIN publish_jobs p ON p.id=a.publish_job_id WHERE a.fetched_at>=? AND a.fetched_at<? "
                         "ORDER BY a.fetched_at", (s, e)).fetchall()
    d["api_cost_usd"] = round(float(cost or 0), 4)
    d["revenue"] = {r[0]: round(r[1], 2) for r in rev} or None  # None = nothing recorded (not zero)
    views = [_views(json.loads(r["metrics"])) for r in rows]
    views = [v for v in views if isinstance(v, (int, float))]
    d["views_fetched"] = int(sum(views)) if views else None  # official metrics fetched that day; None = unavailable
    return d


def _views(m: dict) -> float | None:
    """View count as each official API names it (YouTube Data API: viewCount; Facebook/TikTok: views/plays)."""
    for k in ("views", "viewCount", "video_views", "plays", "play_count"):
        v = m.get(k)
        if isinstance(v, (int, float)):
            return v
        if isinstance(v, str) and v.isdigit():
            return int(v)
    return None


def report(settings: Settings) -> dict:
    """Daily rows for the trial so far plus totals. Includes the current resource snapshot from the supervisor."""
    from . import supervisor

    st = status(settings)
    if not st.get("start_day"):
        return {"trial": st, "days": [], "totals": {}}
    start_d, end_d = date.fromisoformat(st["start_day"]), date.fromisoformat(st["end_day"])
    from . import master

    today = master._local_now(settings).date()
    days = []
    d = start_d
    while d <= min(today, end_d):
        days.append({"day": d.isoformat()} | day_metrics(settings, d.isoformat()))
        d += timedelta(days=1)
    keys = [k for k in (days[0] if days else {}) if k not in ("day", "revenue", "views_fetched")]
    totals = {k: round(sum(x[k] for x in days), 4) if k == "api_cost_usd" else sum(x[k] for x in days) for k in keys}
    res = (supervisor.status(settings).get("components") or {})
    return {"trial": st, "days": days, "totals": totals,
            "resources": {k: res.get(k) for k in ("memory", "cpu", "disk")},
            "note": "Counted from app records. Views come only from official analytics already fetched; revenue only from entries you added."}


def text(settings: Settings) -> str:
    """Short trial section for the Telegram daily report."""
    r = report(settings)
    st = r["trial"]
    if not st.get("start_day") or not (st.get("active") or st.get("finished")):
        return ""
    t = r["totals"]
    today = r["days"][-1] if r["days"] else {}
    rev = today.get("revenue")
    return (f"🧪 Trial day {st['day']}/{st['days']}: generated {today.get('videos_generated', 0)}, QC passed {today.get('quality_passed', 0)}, "
            f"held {today.get('quality_failed', 0)}, repairs {today.get('auto_repairs', 0)}, approved {today.get('approvals_telegram', 0)}, "
            f"rejected {today.get('rejections', 0)}, published {today.get('published', 0)}, failed {today.get('publish_failed', 0)}; "
            f"views {today.get('views_fetched') if today.get('views_fetched') is not None else 'unavailable'}; "
            f"revenue {rev if rev else 'none recorded'}; API cost ${today.get('api_cost_usd', 0):g}. "
            f"Trial totals: published {t.get('published', 0)}, approvals {t.get('approvals_telegram', 0)}.")
