"""Monetization Center (program requirements vs your numbers) and the revenue ledger.

Requirements come from the platforms' own pages, each with its URL and the date it was checked; they change, so
the page says when and where to re-check. Your numbers are entered by you (copied from YouTube Studio, TikTok
Studio or the Facebook Professional Dashboard) or imported from a report; a number nobody entered is "unknown",
never zero. Meeting the numbers does not mean you are accepted: every platform reviews the channel itself.

Revenue: every entry is labelled actual (paid / finalised), reported (shown by the platform, may still change) or
estimate (your own projection). Totals keep the three apart and are never converted between currencies.
"""

from __future__ import annotations

import csv
import io
import json
import re
import time
import uuid
from datetime import date

from pydantic import BaseModel, Field

from ..config import Settings
from ..db import session
from ..providers import ProviderError

CHECKED = "2026-12-07"


class MoneyError(ProviderError):
    pass


def _src(name: str, url: str) -> dict:
    return {"name": name, "url": url, "checked": CHECKED}


YT = _src("YouTube Partner Program overview & eligibility", "https://support.google.com/youtube/answer/72851")
YT_EXP = _src("Overview of the expanded YouTube Partner Program", "https://support.google.com/youtube/answer/13429240")
TT = _src("TikTok Creator Rewards Program terms (US)", "https://www.tiktok.com/legal/page/global/creator-rewards-program-us/en")
FB_PMP = _src("Meta Partner Monetization Policies", "https://www.facebook.com/business/help/169845596919485")
FB_ADS = _src("Facebook in-stream ads", "https://creators.facebook.com/tools/ad-breaks/v2/")
FB_SUB = _src("Facebook Subscriptions", "https://creators.facebook.com/tools/subscriptions/")
FB_CM = _src("Facebook Creator Content Monetization Terms", "https://www.facebook.com/legal/creator_content_monetization_terms")

# metric id -> (platform, label, help)
METRICS = {
    "yt_subscribers": ("youtube", "Subscribers", "YouTube Studio → Analytics"),
    "yt_watch_hours_12m": ("youtube", "Public watch hours, last 12 months (long-form)", "YouTube Studio → Earn; Shorts feed hours do not count"),
    "yt_shorts_views_90d": ("youtube", "Valid public Shorts views, last 90 days", "YouTube Studio → Earn"),
    "yt_uploads_90d": ("youtube", "Public uploads, last 90 days", "YouTube Studio → Content"),
    "tt_followers": ("tiktok", "Followers", "TikTok Studio / profile"),
    "tt_views_30d": ("tiktok", "Video views, last 30 days", "TikTok Studio → Analytics"),
    "fb_followers": ("facebook", "Page / professional profile followers", "Professional Dashboard"),
    "fb_minutes_60d": ("facebook", "Minutes viewed, last 60 days", "Professional Dashboard → Insights"),
    "fb_return_viewers": ("facebook", "Return viewers", "Professional Dashboard → Insights"),
    "fb_engagements_60d": ("facebook", "Post engagements, last 60 days", "Professional Dashboard → Insights"),
}
# yes/no conditions only you can answer
FLAGS = {
    "yt_policies": "Follows YouTube monetization policies; no active Community Guidelines strike",
    "yt_2sv": "2-Step Verification is on for the Google account",
    "yt_country": "YPP is available in your country",
    "tt_age": "You are 18 or older (19 in South Korea) with a personal (not business) account",
    "tt_country": "Creator Rewards is available in your country of residence",
    "fb_30days": "Established presence on Facebook for at least 30 days, in professional mode or a Page",
    "fb_country": "The feature is available in your country",
    "fb_invited": "The Professional Dashboard shows you as eligible / invited for Content Monetization",
}


def _min(metric: str, target: float) -> dict:
    return {"type": "min", "metric": metric, "target": target}


def _any(*items: dict) -> dict:
    return {"type": "any", "items": list(items)}


def _flag(fid: str) -> dict:
    return {"type": "flag", "flag": fid}


PROGRAMS = [
    {"id": "yt_ypp", "platform": "youtube", "name": "YouTube Partner Program (ads revenue)", "source": YT,
     "rules": [_min("yt_subscribers", 1000), _any(_min("yt_watch_hours_12m", 4000), _min("yt_shorts_views_90d", 10_000_000)),
               _flag("yt_policies"), _flag("yt_2sv"), _flag("yt_country")],
     "notes": ["After you meet the numbers YouTube reviews the channel; acceptance is not automatic.",
               "YouTube has announced higher entry thresholds for new applicants from 1 Feb 2027 (8,000 watch hours or 20M Shorts "
               "views); re-check the page before relying on these numbers."]},
    {"id": "yt_expanded", "platform": "youtube", "name": "YouTube Partner Program, lower tier (fan funding, Shopping)", "source": YT_EXP,
     "rules": [_min("yt_subscribers", 500), _min("yt_uploads_90d", 3), _any(_min("yt_watch_hours_12m", 3000), _min("yt_shorts_views_90d", 3_000_000)),
               _flag("yt_country")],
     "notes": ["Only in countries where the expanded program is offered."]},
    {"id": "tt_rewards", "platform": "tiktok", "name": "TikTok Creator Rewards Program", "source": TT,
     "rules": [_min("tt_followers", 10_000), _min("tt_views_30d", 100_000), _flag("tt_age"), _flag("tt_country")],
     "notes": ["Only videos of at least 1 minute earn; Japan/Korea terms need 50,000 followers.",
               "Availability is limited to listed countries; check whether your country of residence is included."]},
    {"id": "fb_instream", "platform": "facebook", "name": "Facebook in-stream ads (video on demand)", "source": FB_ADS,
     "rules": [_min("fb_followers", 5000), _min("fb_minutes_60d", 60_000), _flag("fb_30days"), _flag("fb_country")],
     "notes": ["Also requires the Partner and Content Monetization Policies."], "policy": FB_PMP},
    {"id": "fb_subscriptions", "platform": "facebook", "name": "Facebook Subscriptions", "source": FB_SUB,
     "rules": [_any(_min("fb_followers", 10_000), _min("fb_return_viewers", 250)),
               _any(_min("fb_engagements_60d", 50_000), _min("fb_minutes_60d", 180_000)), _flag("fb_country")], "notes": []},
    {"id": "fb_content", "platform": "facebook", "name": "Facebook Content Monetization", "source": FB_CM,
     "rules": [_flag("fb_invited"), _flag("fb_30days")],
     "notes": ["Eligibility is decided by Meta and shown in the Professional Dashboard; there is no public number threshold to track here.",
               "Payout threshold: USD 25 in the US, USD 100 elsewhere."]},
]


# ------------------------------------------------------------------ your numbers
class MetricsIn(BaseModel):
    values: dict[str, float | None] = Field(default_factory=dict)
    flags: dict[str, bool | None] = Field(default_factory=dict)
    as_of: str = Field(default="", pattern=r"^(\d{4}-\d{2}-\d{2})?$")


def get_metrics(settings: Settings) -> dict:
    with session(settings) as c:
        rows = c.execute("SELECT * FROM monetization_metrics").fetchall()
    vals = {r["metric"]: dict(r) for r in rows}
    return {"metrics": {k: {"platform": p, "label": lab, "help": h, "value": (vals.get(k) or {}).get("value"),
                            "as_of": (vals.get(k) or {}).get("as_of", ""), "source": (vals.get(k) or {}).get("source", "")}
                        for k, (p, lab, h) in METRICS.items()},
            "flags": {k: {"label": lab, "value": None if k not in vals else bool(vals[k]["value"])} for k, lab in FLAGS.items()}}


def set_metrics(settings: Settings, b: MetricsIn, source: str = "manual") -> dict:
    as_of = b.as_of or date.today().isoformat()
    now = time.time()
    with session(settings) as c:
        for k, v in list(b.values.items()) + [(k, None if f is None else float(f)) for k, f in b.flags.items()]:
            if k not in METRICS and k not in FLAGS:
                raise MoneyError(f"Unknown metric '{k}'")
            if v is None:
                c.execute("DELETE FROM monetization_metrics WHERE metric=?", (k,))
                continue
            if v < 0:
                raise MoneyError(f"{k} cannot be negative")
            c.execute("INSERT INTO monetization_metrics (metric, value, source, as_of, updated_at) VALUES (?,?,?,?,?) "
                      "ON CONFLICT(metric) DO UPDATE SET value=excluded.value, source=excluded.source, as_of=excluded.as_of, "
                      "updated_at=excluded.updated_at", (k, v, source, as_of, now))
    _eligibility_changes(settings)
    return get_metrics(settings)


def _eligibility_changes(settings: Settings) -> None:
    """Telegram: tell the creator when a program's status (from their own numbers) changes."""
    from ..telegram import outbox

    try:
        for p in center(settings)["programs"]:
            outbox.safe_notify(settings, f"elig:{p.get('id', p.get('name'))}:{p['status']}", "money",
                               f"🏅 {p.get('name', p.get('id'))}: {p['status'].replace('_', ' ')} (your numbers vs the official requirements; "
                               "the platform still reviews eligibility)")
    except Exception:  # noqa: BLE001
        pass


def _eval(rule: dict, m: dict, f: dict) -> dict:
    if rule["type"] == "flag":
        v = f[rule["flag"]]["value"]
        return {"text": FLAGS[rule["flag"]], "status": "unknown" if v is None else "met" if v else "not_met", "flag": rule["flag"]}
    if rule["type"] == "min":
        v = m[rule["metric"]]["value"]
        st = "unknown" if v is None else "met" if v >= rule["target"] else "not_met"
        return {"text": METRICS[rule["metric"]][1], "metric": rule["metric"], "value": v, "target": rule["target"], "status": st,
                "progress": None if v is None else min(100, round(v / rule["target"] * 100, 1)), "as_of": m[rule["metric"]]["as_of"]}
    subs = [_eval(r, m, f) for r in rule["items"]]
    st = "met" if any(s["status"] == "met" for s in subs) else "unknown" if any(s["status"] == "unknown" for s in subs) else "not_met"
    return {"text": "One of", "any": subs, "status": st,
            "progress": max((s.get("progress") or 0) for s in subs) if any(s.get("progress") is not None for s in subs) else None}


def center(settings: Settings) -> dict:
    data = get_metrics(settings)
    out = []
    for p in PROGRAMS:
        checks = [_eval(r, data["metrics"], data["flags"]) for r in p["rules"]]
        sts = {c["status"] for c in checks}
        status = "numbers_met" if sts == {"met"} else "not_yet" if "not_met" in sts else "unknown"
        out.append({k: v for k, v in p.items() if k != "rules"} | {"checks": checks, "status": status})
    return {"programs": out, **data,
            "note": "Requirements from the official pages (checked " + CHECKED + "). Your numbers are what you entered; empty = unknown, "
                    "not zero. Meeting the numbers is not acceptance: each platform reviews your channel."}


# ------------------------------------------------------------------ revenue ledger
TYPES = ("platform", "ads", "affiliate", "sponsorship", "other_income", "cost")
STATUSES = ("actual", "reported", "estimate")


class EntryIn(BaseModel):
    day: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    platform: str = Field(default="", max_length=30)
    account: str = Field(default="", max_length=120)
    video_job_id: str = Field(default="", pattern=r"^([0-9a-f]{32})?$")
    video_title: str = Field(default="", max_length=200)
    lang: str = Field(default="", max_length=10)
    category: str = Field(default="", max_length=60)
    type: str = Field(default="platform", pattern="^(" + "|".join(TYPES) + ")$")
    status: str = Field(default="actual", pattern="^(" + "|".join(STATUSES) + ")$")
    amount: float = Field(ge=0, le=1e9)
    currency: str = Field(default="USD", pattern=r"^[A-Z]{3}$")
    note: str = Field(default="", max_length=500)


def add_entry(settings: Settings, e: EntryIn, source: str = "manual") -> dict:
    eid = uuid.uuid4().hex
    with session(settings) as c:
        c.execute("INSERT INTO revenue_entries (id, day, platform, account, video_job_id, video_title, lang, category, type, status, "
                  "amount, currency, note, source, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  (eid, e.day, e.platform.lower(), e.account, e.video_job_id, e.video_title, e.lang, e.category, e.type, e.status,
                   round(e.amount, 2), e.currency, e.note, source, time.time()))
    if e.type != "cost":
        from ..telegram import outbox

        outbox.safe_notify(settings, f"rev:{eid}", "money", f"💰 Revenue recorded: {e.amount:.2f} {e.currency} ({e.status}, {e.platform or e.type}) "
                           f"for {e.day}")
    return entry(settings, eid)  # type: ignore[return-value]


def entry(settings: Settings, eid: str) -> dict | None:
    with session(settings) as c:
        r = c.execute("SELECT * FROM revenue_entries WHERE id=?", (eid,)).fetchone()
    return dict(r) if r else None


def delete_entry(settings: Settings, eid: str) -> bool:
    with session(settings) as c:
        return c.execute("DELETE FROM revenue_entries WHERE id=?", (eid,)).rowcount > 0


class Filter(BaseModel):
    start: str = ""
    end: str = ""
    platform: str = ""
    account: str = ""
    lang: str = ""
    category: str = ""
    video_job_id: str = ""


def entries(settings: Settings, f: Filter, limit: int = 2000) -> list[dict]:
    where, args = [], []
    if f.start:
        where.append("day >= ?"), args.append(f.start)
    if f.end:
        where.append("day <= ?"), args.append(f.end)
    for k in ("platform", "account", "lang", "category", "video_job_id"):
        if getattr(f, k):
            where.append(f"{k} = ?"), args.append(getattr(f, k))
    q = "SELECT * FROM revenue_entries" + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY day DESC, created_at DESC LIMIT ?"
    with session(settings) as c:
        return [dict(r) for r in c.execute(q, (*args, limit)).fetchall()]


def _blank() -> dict:
    return {s: {"income": 0.0, "costs": 0.0, "net": 0.0} for s in STATUSES}


def summary(settings: Settings, f: Filter) -> dict:
    rows = entries(settings, f, limit=100_000)
    by_cur: dict[str, dict] = {}
    for r in rows:
        cur = by_cur.setdefault(r["currency"], {"totals": _blank(), "by": {k: {} for k in ("month", "platform", "account", "video", "lang", "category", "type")}})
        sign = -1 if r["type"] == "cost" else 1
        t = cur["totals"][r["status"]]
        t["costs" if sign < 0 else "income"] += r["amount"]
        t["net"] += sign * r["amount"]
        keys = {"month": r["day"][:7], "platform": r["platform"] or "—", "account": r["account"] or "—",
                "video": r["video_title"] or r["video_job_id"] or "—", "lang": r["lang"] or "—", "category": r["category"] or "—", "type": r["type"]}
        for dim, key in keys.items():
            g = cur["by"][dim].setdefault(key, _blank())[r["status"]]
            g["costs" if sign < 0 else "income"] += r["amount"]
            g["net"] += sign * r["amount"]
    for cur in by_cur.values():
        for t in [cur["totals"], *[g for d in cur["by"].values() for g in d.values()]]:
            for s in t.values():
                for k in s:
                    s[k] = round(s[k], 2)
        cur["by"] = {dim: [{"key": k, **v} for k, v in sorted(d.items(), key=lambda kv: kv[0] if dim == "month" else -kv[1]["actual"]["net"])]
                     for dim, d in cur["by"].items()}
    return {"currencies": by_cur, "entries": len(rows),
            "note": "Actual = paid/finalised, reported = shown by the platform but may change, estimate = your projection. "
                    "They are never added together; currencies are not converted."}


CSV_FIELDS = ["day", "platform", "account", "video_title", "video_job_id", "lang", "category", "type", "status", "amount", "currency", "note", "source"]


def export_csv(settings: Settings, f: Filter) -> str:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=CSV_FIELDS, extrasaction="ignore")
    w.writeheader()
    for r in entries(settings, f, limit=100_000):
        w.writerow({k: ("'" + v if isinstance(v, str) and v[:1] in "=+-@" else v) for k, v in r.items()})  # no spreadsheet formulas
    return buf.getvalue()


_DATE = re.compile(r"^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})")
_HEAD = {"day": ("date", "day", "month"), "amount": ("revenue", "earnings", "amount", "income", "estimated revenue"),
         "video_title": ("video title", "title", "content", "video"), "currency": ("currency",)}


def import_csv(settings: Settings, text: str, platform: str, status: str = "reported", currency: str = "USD", dry_run: bool = False) -> dict:
    """Import a platform report (e.g. a YouTube Studio revenue CSV): needs a date column and a revenue column."""
    if status not in STATUSES:
        raise MoneyError("Status must be actual, reported or estimate")
    if not re.fullmatch(r"[A-Z]{3}", currency):
        raise MoneyError("Currency must be a 3-letter code like USD")
    rd = csv.reader(io.StringIO(text.lstrip("﻿")))
    rows = [r for r in rd if any(x.strip() for x in r)]
    if len(rows) < 2:
        raise MoneyError("The file has no data rows")
    head = [h.strip().lower() for h in rows[0]]
    col = {}
    for field, names in _HEAD.items():
        for i, h in enumerate(head):
            if field not in col and any(h == n or h.startswith(n) for n in names):
                col[field] = i
    if "day" not in col or "amount" not in col:
        raise MoneyError("Could not find a date column and a revenue/amount column in the first row")
    cur_hint = re.search(r"\(([A-Z]{3})\)", rows[0][col["amount"]])
    added, skipped = [], []
    for n, r in enumerate(rows[1:], start=2):
        try:
            d = _DATE.match(r[col["day"]].strip())
            if not d:
                raise ValueError("date")
            day = f"{int(d.group(1)):04d}-{int(d.group(2)):02d}-{int(d.group(3)):02d}"
            amt = float(r[col["amount"]].replace(",", "").replace("$", "").strip() or "x")
        except (ValueError, IndexError):
            skipped.append(n)  # totals rows, blank cells
            continue
        if amt < 0:
            skipped.append(n)
            continue
        cur = (r[col["currency"]].strip().upper() if "currency" in col and len(r) > col["currency"] else "") or (cur_hint.group(1) if cur_hint else currency)
        e = EntryIn(day=day, platform=platform, amount=amt, currency=cur if re.fullmatch(r"[A-Z]{3}", cur) else currency, status=status,
                    video_title=(r[col["video_title"]][:200] if "video_title" in col and len(r) > col["video_title"] else ""),
                    note="imported report")
        added.append(e)
    if not dry_run:
        for e in added:
            add_entry(settings, e, source="import")
    return {"rows": len(rows) - 1, "imported": len(added), "skipped_rows": skipped[:50], "dry_run": dry_run,
            "preview": [json.loads(e.model_dump_json()) for e in added[:5]]}
