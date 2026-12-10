"""Paid Promotion preparation. Disabled by default (PAID_BOOST_ENABLED=false). It never spends money.

Evaluation (2026-12): the Meta Marketing API, TikTok API for Business and Google Ads API can create campaigns, but
each needs a separately approved developer/advertiser account, a payment method on the ad account and (Google) a
developer token. None of those exist in this app, and creating paid campaigns automatically is outside the free-only
rules. So this module only prepares a plan; the user creates the promotion themselves in the official ads tool.
A plan's budget must be approved explicitly (typed amount must match); changing the budget needs a new approval,
and nothing here ever raises a budget.
"""

from __future__ import annotations

import json
import time
import uuid

from ..config import Settings
from ..db import session
from . import common

OFFICIAL = {
    "facebook": {"name": "Meta Ads Manager / Boost in Meta Business Suite", "url": "https://adsmanager.facebook.com/",
                 "api": "Meta Marketing API (not used: needs your ad account, payment method and app review)"},
    "tiktok": {"name": "TikTok Promote (in the TikTok app) / TikTok Ads Manager", "url": "https://ads.tiktok.com/",
               "api": "TikTok API for Business (not used: needs an approved advertiser app and payment method)"},
    "youtube": {"name": "Google Ads (Video campaign promoting your Short)", "url": "https://ads.google.com/",
                "api": "Google Ads API (not used: needs a developer token and billing)"},
}
OBJECTIVES = ("views", "engagement", "followers", "website")
MAX_BUDGET = 10000.0


class PaidDisabled(common.AssistantError):
    pass


def _enabled(settings: Settings) -> None:
    if not settings.paid_boost_enabled:
        raise PaidDisabled("Paid Promotion is off (PAID_BOOST_ENABLED=false). The studio stays free; enable it in .env only "
                           "if you want help preparing a paid promotion that you create yourself.")


def status(settings: Settings) -> dict:
    return {"enabled": settings.paid_boost_enabled, "free_only": settings.free_only, "spends_money": False,
            "official": OFFICIAL, "objectives": OBJECTIVES,
            "note": "This app never creates, activates or funds ad campaigns. It prepares a plan you can copy into the official tool."}


def _decode(r) -> dict:  # type: ignore[no-untyped-def]
    d = dict(r)
    d["data"] = json.loads(d["data"] or "{}")
    d["approved"] = d["approved_at"] is not None and d["approved_budget_usd"] == d["budget_usd"]
    return d


def plans(settings: Settings) -> list[dict]:
    with session(settings) as c:
        return [_decode(r) for r in c.execute("SELECT * FROM paid_plans ORDER BY created_at DESC LIMIT 200")]


def get(settings: Settings, pid: str) -> dict | None:
    with session(settings) as c:
        r = c.execute("SELECT * FROM paid_plans WHERE id=?", (pid,)).fetchone()
    return _decode(r) if r else None


def create(settings: Settings, *, platform: str, job_id: str, file: str, budget_usd: float, days: int, objective: str = "views",
           audience: str = "", lang: str = "") -> dict:
    _enabled(settings)
    if platform not in OFFICIAL:
        raise common.AssistantError("Unknown platform")
    if objective not in OBJECTIVES:
        raise common.AssistantError("Unknown objective")
    if not (0 < budget_usd <= MAX_BUDGET) or not (1 <= days <= 30):
        raise common.AssistantError("Budget must be between 0 and 10000 USD and duration 1-30 days")
    ctx = common.video_context(settings, job_id, file)
    data = {"objective": objective, "audience": audience[:500], "lang": lang or ctx["lang"], "title": ctx["title"],
            "daily_usd": round(budget_usd / days, 2), "official": OFFICIAL[platform],
            "checklist": [f"Open {OFFICIAL[platform]['name']} ({OFFICIAL[platform]['url']}) and sign in yourself.",
                          "Choose the already-published post/video (publish it first through Auto Publisher).",
                          f"Objective: {objective}. Total budget {budget_usd:.2f} USD over {days} day(s) (about {budget_usd / days:.2f} USD/day).",
                          f"Audience: {audience or 'set it in the ads tool (location, age, language)'}.",
                          "Check the platform's estimated results and price there; this app does not estimate reach.",
                          "Review ad policies (AI disclosure, rights to the music/footage) before paying."]}
    pid = uuid.uuid4().hex
    now = time.time()
    with session(settings) as c:
        c.execute("INSERT INTO paid_plans (id, platform, job_id, file, status, budget_usd, days, data, created_at, updated_at) "
                  "VALUES (?,?,?,?,?,?,?,?,?,?)", (pid, platform, job_id, file, "draft", round(budget_usd, 2), days, json.dumps(data), now, now))
    return get(settings, pid)  # type: ignore[return-value]


def approve(settings: Settings, pid: str, confirm_budget_usd: float, confirm_text: str) -> dict:
    """Explicit approval of THIS plan and THIS budget. Still nothing is spent by the app."""
    _enabled(settings)
    p = get(settings, pid)
    if not p:
        raise common.AssistantError("Unknown plan")
    if p["status"] == "cancelled":
        raise common.AssistantError("This plan was cancelled")
    if round(float(confirm_budget_usd), 2) != p["budget_usd"]:
        raise common.AssistantError(f"The confirmed budget must match the plan exactly ({p['budget_usd']:.2f} USD)")
    if confirm_text.strip().upper() != f"APPROVE {p['budget_usd']:.2f} USD":
        raise common.AssistantError(f"Type exactly: APPROVE {p['budget_usd']:.2f} USD")
    with session(settings) as c:
        c.execute("UPDATE paid_plans SET status='approved', approved_budget_usd=?, approved_at=?, updated_at=? WHERE id=?",
                  (p["budget_usd"], time.time(), time.time(), pid))
    return get(settings, pid) | {"note": "Approved for you to create in the official ads tool. The app has not spent or activated anything."}  # type: ignore[operator]


def update_budget(settings: Settings, pid: str, budget_usd: float, days: int) -> dict:
    """Any budget change clears the approval (no silent increases)."""
    _enabled(settings)
    p = get(settings, pid)
    if not p:
        raise common.AssistantError("Unknown plan")
    if not (0 < budget_usd <= MAX_BUDGET) or not (1 <= days <= 30):
        raise common.AssistantError("Budget must be between 0 and 10000 USD and duration 1-30 days")
    data = p["data"] | {"daily_usd": round(budget_usd / days, 2)}
    with session(settings) as c:
        c.execute("UPDATE paid_plans SET budget_usd=?, days=?, data=?, status='draft', approved_budget_usd=NULL, approved_at=NULL, "
                  "updated_at=? WHERE id=?", (round(budget_usd, 2), days, json.dumps(data), time.time(), pid))
    return get(settings, pid)  # type: ignore[return-value]


def cancel(settings: Settings, pid: str) -> dict:
    with session(settings) as c:
        n = c.execute("UPDATE paid_plans SET status='cancelled', updated_at=? WHERE id=?", (time.time(), pid)).rowcount
    if not n:
        raise common.AssistantError("Unknown plan")
    return get(settings, pid)  # type: ignore[return-value]
