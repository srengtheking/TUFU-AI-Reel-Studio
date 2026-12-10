"""Automatic analytics refresh and the weekly performance report.

* Metrics come only from the platforms' official APIs (the same adapter call as "Fetch metrics"). Every fetch is a
  snapshot in the ``analytics`` table; nothing is estimated. A metric the platform did not return stays missing.
* The worker re-fetches published posts every ``ANALYTICS_REFRESH_HOURS`` (0 = off), at most a few per tick, with
  backoff after failures, and only for posts published in the last ``REFRESH_DAYS`` days.
* Weekly gain of a post = value at the end of the week minus value at the start (0 for posts published during the
  week). A post published earlier with no snapshot from before the week has an unknown gain and is counted as
  "not measurable", never as zero. Snapshots up to ``GRACE_H`` hours after a boundary count for that boundary, so the
  Monday-morning refresh closes the previous week.
* Every Monday at ``WEEKLY_REPORT_HOUR`` (APP_TIMEZONE) the previous week's report is built and stored once.
"""

from __future__ import annotations

import json
import logging
import time
from datetime import date, datetime, timedelta

from ..config import Settings
from ..db import session
from ..scheduler import tz
from . import growth

log = logging.getLogger("tufu.report")

REFRESH_DAYS = 90
GRACE_H = 12
METRICS = ("views", "likes", "comments", "shares")
PER_TICK = 5
TICK_EVERY_S = 600
_last_tick = {"at": 0.0}


class ReportError(ValueError):
    pass


# ------------------------------------------------------------------ fetching
def _posted_at(r) -> float:  # type: ignore[no-untyped-def]
    return r["published_at"] or r["scheduled_at"] or r["approved_at"] or r["updated_at"]


def fetch_and_store(settings: Settings, pid: str, now: float | None = None) -> dict:
    """Fetch one post's official metrics and store a snapshot. Never raises for platform errors."""
    from .. import vault
    from ..publish import accounts, platform, service

    j = service.get(settings, pid)
    if not j or not j["remote_id"] or j["status"] not in ("published", "scheduled"):
        raise ReportError("Metrics are available for published posts only")
    now = now or time.time()
    try:
        m = platform(settings, j["platform"]).metrics(accounts.token(settings, j["account_id"]), j["remote_id"])
    except Exception as e:  # noqa: BLE001 - one bad account must not stop the others
        msg = vault.redact(settings, str(e))[:300] or e.__class__.__name__
        with session(settings) as c:
            c.execute("INSERT INTO analytics_refresh (publish_job_id, last_attempt, last_error, failures) VALUES (?,?,?,1) "
                      "ON CONFLICT(publish_job_id) DO UPDATE SET last_attempt=excluded.last_attempt, "
                      "last_error=excluded.last_error, failures=failures+1", (pid, now, msg))
        return {"ok": False, "message": msg}
    import uuid

    with session(settings) as c:
        c.execute("INSERT INTO analytics (id, publish_job_id, fetched_at, metrics) VALUES (?, ?, ?, ?)",
                  (uuid.uuid4().hex, pid, now, json.dumps(m)))
        c.execute("INSERT INTO analytics_refresh (publish_job_id, last_attempt, last_error, failures) VALUES (?,?,'',0) "
                  "ON CONFLICT(publish_job_id) DO UPDATE SET last_attempt=excluded.last_attempt, last_error='', failures=0",
                  (pid, now))
    return {"ok": True, "metrics": m}


def _eligible(settings: Settings, now: float) -> list[dict]:
    with session(settings) as c:
        rows = c.execute(
            "SELECT p.id, p.platform, p.title, p.published_at, p.scheduled_at, p.approved_at, p.updated_at, "
            "(SELECT MAX(fetched_at) FROM analytics a WHERE a.publish_job_id=p.id) AS last_fetch, "
            "r.last_attempt, r.last_error, r.failures FROM publish_jobs p LEFT JOIN analytics_refresh r ON r.publish_job_id=p.id "
            "WHERE p.status IN ('published','scheduled') AND p.remote_id != ''").fetchall()
    return [dict(r) | {"posted_at": _posted_at(r)} for r in rows if _posted_at(r) >= now - REFRESH_DAYS * 86400]


def refresh_due(settings: Settings, *, now: float | None = None, limit: int = PER_TICK, force: bool = False) -> dict:
    """Refresh posts whose newest snapshot is older than the refresh interval (all eligible posts when ``force``)."""
    now = now or time.time()
    every = max(1, settings.analytics_refresh_hours) * 3600
    due = []
    for p in _eligible(settings, now):
        if not force:
            if p["last_fetch"] and now - p["last_fetch"] < every:
                continue
            backoff = every * min(2 ** (p["failures"] or 0), 8) if p["failures"] else every
            if p["last_attempt"] and now - p["last_attempt"] < backoff:
                continue
        due.append(p)
    due.sort(key=lambda p: p["last_fetch"] or 0)
    ok = failed = 0
    errors = []
    for p in due[:limit]:
        r = fetch_and_store(settings, p["id"], now)
        if r["ok"]:
            ok += 1
        else:
            failed += 1
            errors.append({"id": p["id"], "title": p["title"], "platform": p["platform"], "message": r["message"]})
    return {"due": len(due), "refreshed": ok, "failed": failed, "errors": errors, "remaining": max(0, len(due) - limit)}


def status(settings: Settings) -> dict:
    now = time.time()
    ps = _eligible(settings, now)
    with session(settings) as c:
        last = c.execute("SELECT MAX(fetched_at) FROM analytics").fetchone()[0]
        reports = c.execute("SELECT COUNT(*) FROM weekly_reports").fetchone()[0]
    return {
        "refresh_hours": settings.analytics_refresh_hours, "auto_refresh": settings.analytics_refresh_hours > 0,
        "weekly_enabled": settings.weekly_report_enabled, "weekly_hour": settings.weekly_report_hour,
        "timezone": settings.app_timezone, "tracked_posts": len(ps), "last_fetch": last, "reports": reports,
        "failing": [{"id": p["id"], "title": p["title"], "platform": p["platform"], "message": p["last_error"]}
                    for p in ps if p["failures"]],
        "next_report_week": (last_week_start(settings) + timedelta(days=7)).isoformat(),
    }


# ------------------------------------------------------------------ report
def last_week_start(settings: Settings, now: float | None = None) -> date:
    today = datetime.fromtimestamp(now or time.time(), tz(settings)).date()
    return today - timedelta(days=today.weekday() + 7)


def week_bounds(settings: Settings, week: date) -> tuple[float, float]:
    start = datetime(week.year, week.month, week.day, tzinfo=tz(settings))
    return start.timestamp(), (start + timedelta(days=7)).timestamp()


def parse_week(settings: Settings, s: str | None) -> date:
    if not s:
        return last_week_start(settings)
    try:
        d = date.fromisoformat(s)
    except ValueError as e:
        raise ReportError("week must be YYYY-MM-DD") from e
    if d.weekday() != 0:
        raise ReportError("week must start on a Monday")
    if d > datetime.now(tz(settings)).date():
        raise ReportError("That week has not started yet")
    return d


def _snapshots(settings: Settings) -> tuple[list[dict], dict[str, list[tuple[float, dict]]]]:
    with session(settings) as c:
        posts = [dict(r) | {"posted_at": _posted_at(r)} for r in c.execute(
            "SELECT id, platform, title, remote_url, video_job_id, published_at, scheduled_at, approved_at, updated_at "
            "FROM publish_jobs WHERE status IN ('published','scheduled')")]
        snaps: dict[str, list[tuple[float, dict]]] = {}
        for r in c.execute("SELECT publish_job_id, fetched_at, metrics FROM analytics ORDER BY fetched_at"):
            snaps.setdefault(r["publish_job_id"], []).append((r["fetched_at"], growth.normalize(json.loads(r["metrics"]))))
    return posts, snaps


def _at(snaps: list[tuple[float, dict]], ts: float) -> tuple[float, dict] | None:
    best = None
    for at, m in snaps:
        if at <= ts + GRACE_H * 3600:
            best = (at, m)
    return best


def _week(posts: list[dict], snaps: dict, start: float, end: float) -> dict:
    rows, unmeasurable, no_data = [], [], []
    for p in posts:
        if p["posted_at"] >= end:
            continue
        new = p["posted_at"] >= start
        e = _at(snaps.get(p["id"], []), end)
        if not e:
            if new:
                no_data.append(p)
            continue
        b = None if new else _at(snaps.get(p["id"], []), start)
        if not new and (not b or b[0] > end):
            unmeasurable.append(p)
            continue
        gain = {}
        for k in METRICS:
            ev, bv = e[1].get(k), (0.0 if new else b[1].get(k))  # type: ignore[index]
            gain[k] = None if ev is None or bv is None else ev - bv
        rows.append({"id": p["id"], "platform": p["platform"], "title": p["title"], "url": p["remote_url"], "new": new,
                     "posted_at": p["posted_at"], "measured_at": e[0], "gain": gain, "total": {k: e[1].get(k) for k in METRICS}})
    totals = {k: (sum(r["gain"][k] for r in rows if r["gain"][k] is not None) if any(r["gain"][k] is not None for r in rows) else None)
              for k in METRICS}
    return {"rows": rows, "totals": totals, "unmeasurable": unmeasurable, "no_data": no_data,
            "new_posts": sum(1 for p in posts if start <= p["posted_at"] < end)}


def _pct(a: float | None, b: float | None) -> float | None:
    return None if a is None or not b else round((a - b) / b * 100, 1)


def build(settings: Settings, week: date) -> dict:
    start, end = week_bounds(settings, week)
    posts, snaps = _snapshots(settings)
    cur = _week(posts, snaps, start, end)
    prev = _week(posts, snaps, start - 7 * 86400, start)
    change = {k: _pct(cur["totals"][k], prev["totals"][k]) for k in METRICS} if prev["rows"] else {k: None for k in METRICS}
    top = sorted([r for r in cur["rows"] if r["gain"]["views"] is not None], key=lambda r: r["gain"]["views"], reverse=True)[:5]
    by_platform: dict[str, dict] = {}
    for r in cur["rows"]:
        g = by_platform.setdefault(r["platform"], {"platform": r["platform"], "posts": 0, "views": None, "likes": None})
        g["posts"] += 1
        for k in ("views", "likes"):
            if r["gain"][k] is not None:
                g[k] = (g[k] or 0) + r["gain"][k]
    data = {
        "week_start": week.isoformat(), "week_end": (week + timedelta(days=6)).isoformat(), "timezone": settings.app_timezone,
        "generated_at": time.time(), "new_posts": cur["new_posts"], "measured_posts": len(cur["rows"]),
        "totals": cur["totals"], "previous_totals": prev["totals"] if prev["rows"] else None, "change_pct": change,
        "top_posts": top, "by_platform": sorted(by_platform.values(), key=lambda g: g["views"] or 0, reverse=True),
        "unmeasurable": [{"id": p["id"], "title": p["title"], "platform": p["platform"]} for p in cur["unmeasurable"]],
        "no_data": [{"id": p["id"], "title": p["title"], "platform": p["platform"]} for p in cur["no_data"]],
        "posting_times": growth.posting_times(settings),
    }
    data["recommendations"] = _recommend(data)
    data["note"] = {
        "en": "Numbers come only from the platforms' official APIs. Weekly gain = value at week end minus value at week "
              "start; posts without a snapshot from before the week are listed as not measurable, not counted as zero.",
        "km": "លេខទាំងអស់មកពី API ផ្លូវការរបស់វេទិកាតែប៉ុណ្ណោះ។ កំណើនប្រចាំសប្ដាហ៍ = តម្លៃចុងសប្ដាហ៍ ដក តម្លៃដើមសប្ដាហ៍។ "
              "ប្រកាសដែលគ្មានទិន្នន័យពីមុនសប្ដាហ៍ ត្រូវបានរាយថា «វាស់មិនបាន» មិនមែនរាប់ជាសូន្យទេ។",
    }
    return data


def _recommend(d: dict) -> list[dict]:
    out: list[dict] = []
    if d["new_posts"] == 0:
        out.append({"basis": "rule", "en": "No posts were published this week. Posting regularly (for example 1–3 reels a day) "
                    "gives the platforms and these reports more to work with.",
                    "km": "សប្ដាហ៍នេះមិនមានការផ្សាយទេ។ ការផ្សាយជាប្រចាំ (ឧ. ១–៣ វីដេអូក្នុងមួយថ្ងៃ) ជួយទាំងវេទិកា និងរបាយការណ៍នេះ។"})
    new_top = [p for p in d["top_posts"] if p["new"] and p["gain"]["views"]]
    if new_top:
        p = new_top[0]
        v = int(p["gain"]["views"])
        out.append({"basis": "analytics", "en": f"\"{p['title'][:80]}\" was this week's best new post ({v:,} views). "
                    "Consider a follow-up or part 2 on the same topic.",
                    "km": f"«{p['title'][:80]}» ជាប្រកាសថ្មីល្អបំផុតសប្ដាហ៍នេះ ({v:,} ដងមើល)។ សូមពិចារណាធ្វើភាគបន្ត ឬភាគ ២ លើប្រធានបទដដែល។"})
    plats = [g for g in d["by_platform"] if g["views"]]
    if len(plats) >= 2:
        g = plats[0]
        out.append({"basis": "analytics", "en": f"{g['platform'].title()} brought the most views this week ({int(g['views']):,}).",
                    "km": f"{g['platform'].title()} ទទួលបានចំនួនមើលច្រើនជាងគេសប្ដាហ៍នេះ ({int(g['views']):,})។"})
    ch = d["change_pct"]["views"]
    if ch is not None and ch <= -30:
        out.append({"basis": "analytics", "en": f"Views fell {abs(ch):.0f}% from the previous week. Check the hooks of this week's "
                    "posts in AI Assistant → Hook, and compare titles with your best posts.",
                    "km": f"ចំនួនមើលធ្លាក់ {abs(ch):.0f}% ធៀបនឹងសប្ដាហ៍មុន។ សូមពិនិត្យ Hook នៃប្រកាសសប្ដាហ៍នេះក្នុង ជំនួយការ AI → Hook "
                          "ហើយប្រៀបធៀបចំណងជើងជាមួយប្រកាសល្អបំផុតរបស់អ្នក។"})
    t = d["posting_times"]
    times = ", ".join(t["times"])
    if t["basis"] == "analytics":
        out.append({"basis": "analytics", "en": f"Best posting hours so far: {times} ({t['timezone']}), from {t['posts_used']} posts. "
                    "Correlation only; keep testing.",
                    "km": f"ម៉ោងផ្សាយល្អបំផុតរហូតមកដល់ពេលនេះ៖ {times} ({t['timezone']}) ពី {t['posts_used']} ប្រកាស។ "
                          "នេះគ្រាន់តែជាទំនាក់ទំនង សូមបន្តសាកល្បង។"})
    else:
        out.append({"basis": "default", "en": f"Default posting times {times} ({t['timezone']}) until there are enough measured posts "
                    f"to compare ({t['posts_used']} so far).",
                    "km": f"ម៉ោងផ្សាយលំនាំដើម {times} ({t['timezone']}) រហូតដល់មានប្រកាសដែលបានវាស់គ្រប់គ្រាន់ ({t['posts_used']} រហូតមកដល់ពេលនេះ)។"})
    if d["unmeasurable"]:
        n = len(d["unmeasurable"])
        out.append({"basis": "info", "en": f"{n} older post(s) had no metrics snapshot from before this week, so their weekly gain "
                    "is unknown. With automatic refresh on, next week's report will include them.",
                    "km": f"ប្រកាសចាស់ {n} គ្មានទិន្នន័យពីមុនសប្ដាហ៍នេះ ដូច្នេះកំណើនប្រចាំសប្ដាហ៍មិនដឹង។ "
                          "បើបើកការធ្វើបច្ចុប្បន្នភាពស្វ័យប្រវត្តិ របាយការណ៍សប្ដាហ៍ក្រោយនឹងរាប់បញ្ចូល។"})
    if d["no_data"]:
        out.append({"basis": "info", "en": f"{len(d['no_data'])} post(s) from this week have no metrics yet. Use \"Refresh metrics now\".",
                    "km": f"ប្រកាស {len(d['no_data'])} ពីសប្ដាហ៍នេះ មិនទាន់មានទិន្នន័យ។ សូមចុច «ទាញទិន្នន័យឥឡូវ»។"})
    return out


# ------------------------------------------------------------------ storage
def save(settings: Settings, data: dict, *, auto: bool = False) -> dict:
    with session(settings) as c:
        c.execute("INSERT INTO weekly_reports (week_start, created_at, auto, data) VALUES (?,?,?,?) ON CONFLICT(week_start) "
                  "DO UPDATE SET created_at=excluded.created_at, auto=excluded.auto, data=excluded.data",
                  (data["week_start"], data["generated_at"], 1 if auto else 0, json.dumps(data)))
    return data | {"auto": auto}


def get(settings: Settings, week: str) -> dict | None:
    with session(settings) as c:
        r = c.execute("SELECT data, auto FROM weekly_reports WHERE week_start=?", (week,)).fetchone()
    return json.loads(r["data"]) | {"auto": bool(r["auto"])} if r else None


def list_reports(settings: Settings, limit: int = 52) -> list[dict]:
    with session(settings) as c:
        rows = c.execute("SELECT week_start, created_at, auto, data FROM weekly_reports ORDER BY week_start DESC LIMIT ?", (limit,)).fetchall()
    out = []
    for r in rows:
        d = json.loads(r["data"])
        out.append({"week_start": r["week_start"], "created_at": r["created_at"], "auto": bool(r["auto"]),
                    "views": d["totals"]["views"], "new_posts": d["new_posts"]})
    return out


def generate(settings: Settings, week: date, *, refresh: bool = True, auto: bool = False) -> dict:
    refreshed = refresh_due(settings, force=True, limit=50) if refresh else None
    data = build(settings, week)
    data["refresh"] = refreshed
    return save(settings, data, auto=auto)


# ------------------------------------------------------------------ markdown export
def _n(v: float | None, missing: str) -> str:
    return missing if v is None else f"{int(round(v)):,}"


def markdown(d: dict, lang: str = "en") -> str:
    km = lang == "km"
    L = {  # noqa: N806
        "title": "របាយការណ៍ប្រចាំសប្ដាហ៍" if km else "Weekly report", "missing": "មិនមាន" if km else "missing",
        "summary": "សង្ខេប" if km else "Summary", "new": "ប្រកាសថ្មី" if km else "New posts",
        "measured": "ប្រកាសដែលបានវាស់" if km else "Measured posts", "vs": "ធៀបសប្ដាហ៍មុន" if km else "vs previous week",
        "top": "ប្រកាសល្អបំផុត" if km else "Top posts", "plat": "តាមវេទិកា" if km else "By platform",
        "recs": "អនុសាសន៍" if km else "Recommendations", "unm": "វាស់មិនបាន" if km else "Not measurable",
        "views": "ចំនួនមើល" if km else "Views", "likes": "ចូលចិត្ត" if km else "Likes",
        "comments": "មតិ" if km else "Comments", "shares": "ចែករំលែក" if km else "Shares",
    }
    lines = [f"# TUFU AI Reel Studio — {L['title']} {d['week_start']} → {d['week_end']} ({d['timezone']})", "",
             f"## {L['summary']}", "", f"- {L['new']}: {d['new_posts']}", f"- {L['measured']}: {d['measured_posts']}"]
    for k in METRICS:
        ch = d["change_pct"][k]
        extra = f" ({'+' if ch > 0 else ''}{ch}% {L['vs']})" if ch is not None else ""
        lines.append(f"- {L[k]}: {_n(d['totals'][k], L['missing'])}{extra}")
    if d["top_posts"]:
        lines += ["", f"## {L['top']}", "", f"| # | {'ចំណងជើង' if km else 'Title'} | {'វេទិកា' if km else 'Platform'} | {L['views']} | {L['likes']} |",
                  "|---|---|---|---|---|"]
        for i, p in enumerate(d["top_posts"], 1):
            t = p["title"].replace("|", "/")
            lines.append(f"| {i} | {f'[{t}]({p['url']})' if p['url'] else t} | {p['platform']} | "
                         f"{_n(p['gain']['views'], L['missing'])} | {_n(p['gain']['likes'], L['missing'])} |")
    if d["by_platform"]:
        lines += ["", f"## {L['plat']}", ""]
        lines += [f"- {g['platform']}: {_n(g['views'], L['missing'])} {L['views'].lower()}, {g['posts']} {'ប្រកាស' if km else 'posts'}" for g in d["by_platform"]]
    lines += ["", f"## {L['recs']}", ""] + [f"- {r[lang if lang in r else 'en']}" for r in d["recommendations"]]
    if d["unmeasurable"]:
        lines += ["", f"## {L['unm']}", ""] + [f"- {p['title']} ({p['platform']})" for p in d["unmeasurable"]]
    lines += ["", f"_{d['note'][lang if lang in d['note'] else 'en']}_", ""]
    return "\n".join(lines)


# ------------------------------------------------------------------ worker hook
def tick(settings: Settings, now: float | None = None) -> dict | None:
    """Called by the worker's background loop. Throttled to once per ``TICK_EVERY_S``."""
    now = now or time.time()
    if now - _last_tick["at"] < TICK_EVERY_S:
        return None
    _last_tick["at"] = now
    out: dict = {}
    if settings.weekly_report_enabled:
        local = datetime.fromtimestamp(now, tz(settings))
        week = last_week_start(settings, now)
        if (local.weekday() > 0 or local.hour >= settings.weekly_report_hour) and not get(settings, week.isoformat()):
            out["report"] = generate(settings, week, refresh=True, auto=True)["week_start"]
            log.info("weekly report %s generated", out["report"])
            return out
    if settings.analytics_refresh_hours > 0:
        out["refresh"] = refresh_due(settings, now=now)
    return out
