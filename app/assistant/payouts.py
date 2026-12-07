"""Payout Center: payout setup status per platform account and payout records — information only.

The studio never receives, holds or moves money, has no withdrawal function (none of the platforms offers a payout
API to creators), and never stores bank passwords, PINs, OTP codes or full account numbers: only a masked reference
(last 4 characters) you type yourself. Identity, tax and bank changes are done by you in the official portal.

Payouts are transfers of earnings that are already in the revenue ledger, so they are kept in their own table and
are never added to revenue totals (no double counting).
"""

from __future__ import annotations

import re
import time
import uuid

from pydantic import BaseModel, Field, field_validator

from ..config import Settings
from ..db import session
from ..providers import ProviderError
from .money import TYPES  # noqa: F401 - documented relation to the revenue ledger

CHECKED = "2026-12-07"

# Official information only; a threshold is listed only where an official page states it.
PLATFORMS = {
    "youtube": {
        "name": "YouTube (AdSense for YouTube)",
        "settings_url": "https://studio.youtube.com/",
        "settings_path": "YouTube Studio → Earn → AdSense for YouTube (payments account)",
        "threshold": {"amount": 100, "currency": "USD", "note": "Payment threshold for USD accounts; other currencies differ. Earnings are "
                      "finalised monthly; if the balance reaches the threshold by the 20th, payment is issued between the 21st and 26th.",
                      "source": "https://support.google.com/youtube/answer/14727140"},
        "sources": [{"name": "Understand AdSense for YouTube's payment process", "url": "https://support.google.com/youtube/answer/14728151"},
                    {"name": "How to get paid on YouTube", "url": "https://support.google.com/youtube/answer/14732067"},
                    {"name": "AdSense for YouTube payment thresholds", "url": "https://support.google.com/youtube/answer/14727140"}],
        "methods": ["bank", "wire", "other"],
        "steps": ["Join the YouTube Partner Program in YouTube Studio → Earn (eligibility is decided by YouTube).",
                  "Link or create an AdSense for YouTube payments account.",
                  "Add tax information, verify your identity and address (PIN letter) when Google asks — at the stated thresholds.",
                  "Add a payment method (bank transfer / wire where available in your country)."],
    },
    "facebook": {
        "name": "Facebook (Meta payouts)",
        "settings_url": "https://www.facebook.com/professional_dashboard",
        "settings_path": "Professional Dashboard → Monetization → Payouts (payout account)",
        "threshold": {"amount": 25, "currency": "USD", "note": "Stated by Meta for US-based creators (Stars and Subscriptions first). "
                      "For Cambodia and other countries no figure was found on an official page: check your payout settings.",
                      "source": "https://creators.facebook.com/earn-money-on-facebook"},
        "sources": [{"name": "Earn money on Facebook (Meta for Creators)", "url": "https://creators.facebook.com/earn-money-on-facebook"},
                    {"name": "How to make money on Facebook", "url": "https://creators.facebook.com/how-make-money-facebook"}],
        "methods": ["bank", "paypal", "other"],
        "steps": ["Check eligibility for a monetization tool in the Professional Dashboard (Meta decides).",
                  "Set up a payout account: legal name, tax information and payout method offered for your country.",
                  "Meta may ask for identity verification; do it only in Facebook itself."],
    },
    "tiktok": {
        "name": "TikTok (Creator Rewards / Balance)",
        "settings_url": "https://www.tiktok.com/",
        "settings_path": "TikTok app → Profile → menu → TikTok Studio / Balance (rewards and withdrawals)",
        "threshold": None,
        "threshold_note": "No minimum withdrawal amount was found on an official TikTok page (third-party sites disagree). Check your Balance.",
        "sources": [{"name": "Creator Rewards Program eligibility", "url":
                     "https://support.tiktok.com/en/business-and-creator/creator-rewards-program/eligibility-for-creator-rewards-program"},
                    {"name": "TikTok Creator Fund (replaced by Creator Rewards; withdraw in Balance)",
                     "url": "https://support.tiktok.com/en/business-and-creator/tiktok-creator-fund-us"}],
        "methods": ["bank", "paypal", "other"],
        "steps": ["Creator Rewards is only available in some countries; check eligibility in TikTok Studio.",
                  "Add a withdrawal method in Balance and complete TikTok's identity verification in the app."],
    },
}
METHODS = ("unknown", "bank", "wire", "paypal", "other")
PROFILE_STATUS = ("not_started", "in_progress", "verification_needed", "active", "on_hold")
PAYOUT_STATUS = ("pending", "paid", "on_hold", "failed", "returned")


class PayoutError(ProviderError):
    pass


def _mask(ref: str) -> str:
    """Keep at most the last 4 letters/digits; refuse anything that looks like a full account number."""
    ref = (ref or "").strip()
    if not ref:
        return ""
    clean = re.sub(r"[\s•*xX-]", "", ref)
    if not re.fullmatch(r"[A-Za-z0-9]{1,4}", clean):
        raise PayoutError("Enter only the last 4 characters of the account (never the full number, password, PIN or code)")
    return "•••• " + clean


class ProfileIn(BaseModel):
    platform: str = Field(pattern=r"^(youtube|facebook|tiktok)$")
    account: str = Field(default="", max_length=120)
    method: str = Field(default="unknown", pattern=r"^(unknown|bank|wire|paypal|other)$")
    last4: str = Field(default="", max_length=40)
    currency: str = Field(default="USD", pattern=r"^[A-Z]{3}$")
    status: str = Field(default="not_started", pattern=r"^(not_started|in_progress|verification_needed|active|on_hold)$")
    note: str = Field(default="", max_length=300)
    checked_on: str = Field(default="", pattern=r"^(\d{4}-\d{2}-\d{2})?$")


class PayoutIn(BaseModel):
    platform: str = Field(pattern=r"^(youtube|facebook|tiktok)$")
    account: str = Field(default="", max_length=120)
    period: str = Field(default="", max_length=20)  # e.g. 2026-11
    amount: float = Field(gt=0, le=10_000_000)
    currency: str = Field(default="USD", pattern=r"^[A-Z]{3}$")
    status: str = Field(default="pending", pattern=r"^(pending|paid|on_hold|failed|returned)$")
    paid_on: str = Field(default="", pattern=r"^(\d{4}-\d{2}-\d{2})?$")
    last4: str = Field(default="", max_length=40)
    note: str = Field(default="", max_length=300)

    @field_validator("note")
    @classmethod
    def _no_secret(cls, v: str) -> str:
        if re.search(r"\b\d{8,}\b", v):
            raise ValueError("Do not put account numbers or codes in the note")
        return v


def save_profile(settings: Settings, b: ProfileIn) -> dict:
    masked = _mask(b.last4)
    now = time.time()
    with session(settings) as c:
        c.execute("INSERT INTO payout_profiles (id, platform, account, method, masked_ref, currency, status, note, checked_on, updated_at) "
                  "VALUES (?,?,?,?,?,?,?,?,?,?) ON CONFLICT(platform, account) DO UPDATE SET method=excluded.method, "
                  "masked_ref=CASE WHEN excluded.masked_ref='' THEN payout_profiles.masked_ref ELSE excluded.masked_ref END, "
                  "currency=excluded.currency, status=excluded.status, note=excluded.note, checked_on=excluded.checked_on, "
                  "updated_at=excluded.updated_at",
                  (uuid.uuid4().hex, b.platform, b.account, b.method, masked, b.currency, b.status, b.note, b.checked_on, now))
        r = c.execute("SELECT * FROM payout_profiles WHERE platform=? AND account=?", (b.platform, b.account)).fetchone()
    return dict(r)


def delete_profile(settings: Settings, pid: str) -> bool:
    with session(settings) as c:
        return c.execute("DELETE FROM payout_profiles WHERE id=?", (pid,)).rowcount > 0


def add_payout(settings: Settings, b: PayoutIn) -> dict:
    pid, now = uuid.uuid4().hex, time.time()
    with session(settings) as c:
        c.execute("INSERT INTO payouts (id, platform, account, period, amount, currency, status, paid_on, masked_ref, note, created_at, updated_at) "
                  "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", (pid, b.platform, b.account, b.period, round(b.amount, 2), b.currency, b.status,
                                                        b.paid_on, _mask(b.last4), b.note, now, now))
        row = dict(c.execute("SELECT * FROM payouts WHERE id=?", (pid,)).fetchone())
    _tell(settings, row)
    return row


def _tell(settings: Settings, p: dict) -> None:
    from ..telegram import outbox

    outbox.safe_notify(settings, f"payout:{p['id']}:{p['status']}:{p['amount']}", "money",
                       f"🏦 Payout {p['status']}: {p['amount']:.2f} {p['currency']} ({p['platform']}, {p['period'] or p['paid_on']}) — "
                       "recorded by you; check the official portal")


def update_payout(settings: Settings, pid: str, b: PayoutIn) -> dict:
    with session(settings) as c:
        n = c.execute("UPDATE payouts SET platform=?, account=?, period=?, amount=?, currency=?, status=?, paid_on=?, "
                      "masked_ref=CASE WHEN ?='' THEN masked_ref ELSE ? END, note=?, updated_at=? WHERE id=?",
                      (b.platform, b.account, b.period, round(b.amount, 2), b.currency, b.status, b.paid_on, _mask(b.last4), _mask(b.last4),
                       b.note, time.time(), pid)).rowcount
        if not n:
            raise PayoutError("Payout not found")
        row = dict(c.execute("SELECT * FROM payouts WHERE id=?", (pid,)).fetchone())
    _tell(settings, row)
    return row


def delete_payout(settings: Settings, pid: str) -> bool:
    with session(settings) as c:
        return c.execute("DELETE FROM payouts WHERE id=?", (pid,)).rowcount > 0


def center(settings: Settings) -> dict:
    """Everything for the Payout Center page. Pending earnings come from 'reported' ledger entries (platform figures)."""
    from ..publish import accounts

    with session(settings) as c:
        profiles = [dict(r) for r in c.execute("SELECT * FROM payout_profiles ORDER BY platform, account")]
        pays = [dict(r) for r in c.execute("SELECT * FROM payouts ORDER BY COALESCE(NULLIF(paid_on,''), period) DESC, created_at DESC")]
        rep = c.execute("SELECT platform, currency, SUM(amount) AS s FROM revenue_entries WHERE status='reported' AND type IN "
                        "('platform','ads') GROUP BY platform, currency").fetchall()
    totals: dict = {}
    for p in pays:
        t = totals.setdefault(p["platform"], {}).setdefault(p["currency"], {"paid": 0.0, "pending": 0.0, "other": 0.0})
        t["paid" if p["status"] == "paid" else "pending" if p["status"] == "pending" else "other"] += p["amount"]
    reported = {}
    for r in rep:
        reported.setdefault(r["platform"] or "unknown", {})[r["currency"]] = round(r["s"], 2)
    conn = {}
    for a in accounts.list_accounts(settings):
        conn.setdefault(a["platform"], []).append({"id": a["id"], "name": a["name"], "status": a["status"]})
    return {"platforms": [{"id": k, **v, "accounts": conn.get(k, []),
                           "profiles": [p for p in profiles if p["platform"] == k],
                           "payout_totals": totals.get(k, {}), "reported_earnings": reported.get(k, {})} for k, v in PLATFORMS.items()],
            "payouts": pays, "checked": CHECKED,
            "note": "Information only. The studio never receives or moves money and has no withdrawal function; payouts are made by "
                    "each platform to the method you set up in its official portal. Payout records are not added to revenue."}
