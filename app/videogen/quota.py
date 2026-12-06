"""Local tracking of free provider quotas (GPU seconds per rolling window) and quota pauses.

The free providers do not expose "remaining quota" through an API, so the studio counts the wall-clock time of
each generation it sends (an upper bound of the GPU time actually billed against the free allowance) and also
records when a provider itself reports that the quota is used up. Before a request is sent, a provider whose
window is used up is skipped; when every permitted provider is out of quota the job pauses until the earliest
reset instead of failing or spending money.
"""

from __future__ import annotations

import re
import time

from ..config import Settings
from ..db import immediate, session
from .base import QuotaSpec

WINDOW_S = {"daily_rolling": 24 * 3600, "weekly_rolling": 7 * 24 * 3600}



def _row(settings: Settings, name: str) -> dict:
    with session(settings) as c:
        r = c.execute("SELECT * FROM quota_state WHERE provider=?", (name,)).fetchone()
    return dict(r) if r else {"provider": name, "window_start": None, "used_s": 0.0, "exhausted_until": None, "note": ""}


def state(settings: Settings, name: str, spec: QuotaSpec | None, now: float | None = None) -> dict:
    """{limit_s, used_s, remaining_s, reset_at, exhausted, note}. Expired windows count as fresh."""
    now = now or time.time()
    r = _row(settings, name)
    if spec is None:
        return {"tracked": False, "exhausted": False}
    win = WINDOW_S[spec.kind]
    start = r["window_start"]
    used = float(r["used_s"] or 0) if start and now < start + win else 0.0
    reset_at = start + win if start and now < start + win else None
    until = r["exhausted_until"] if r["exhausted_until"] and r["exhausted_until"] > now else None
    remaining = max(0.0, spec.limit_s - used)
    exhausted = bool(until) or remaining <= 0
    return {"tracked": True, "label": spec.label, "source": spec.source, "kind": spec.kind, "limit_s": spec.limit_s,
            "used_s": round(used, 1), "remaining_s": round(remaining, 1), "reset_at": until or reset_at,
            "exhausted": exhausted, "note": (r["note"] or "") if until else ""}


def check(settings: Settings, name: str, label: str, spec: QuotaSpec | None) -> None:
    """Raise a PolicyError carrying ``reset_at`` when the provider's free allowance is used up."""
    from . import PolicyError

    st = state(settings, name, spec)
    if st.get("exhausted"):
        when = fmt_time(settings, st.get("reset_at"))
        err = PolicyError(f"{label}: free quota used up ({st.get('note') or st.get('label', '')}); resets about {when}")
        err.reset_at = st.get("reset_at")  # type: ignore[attr-defined]
        raise err


def consume(settings: Settings, name: str, spec: QuotaSpec | None, seconds: float) -> None:
    if spec is None or seconds <= 0:
        return
    now = time.time()
    win = WINDOW_S[spec.kind]
    with session(settings) as c, immediate(c):
        r = c.execute("SELECT window_start, used_s FROM quota_state WHERE provider=?", (name,)).fetchone()
        if not r or not r["window_start"] or now >= r["window_start"] + win:
            c.execute("INSERT INTO quota_state (provider, window_start, used_s, exhausted_until, note) VALUES (?, ?, ?, NULL, '') "
                      "ON CONFLICT(provider) DO UPDATE SET window_start=excluded.window_start, used_s=excluded.used_s",
                      (name, now, seconds))
        else:
            c.execute("UPDATE quota_state SET used_s=used_s+? WHERE provider=?", (seconds, name))


def fmt_time(settings: Settings, ts: float | None) -> str:
    """Local time in the app time zone (Asia/Phnom_Penh by default), e.g. '2026-12-06 19:32'."""
    from datetime import datetime
    from zoneinfo import ZoneInfo

    if not ts:
        return "later"
    try:
        tz = ZoneInfo(settings.app_timezone)
    except Exception:  # noqa: BLE001
        tz = ZoneInfo("UTC")
    return datetime.fromtimestamp(ts, tz).strftime("%Y-%m-%d %H:%M")


def mark_exhausted(settings: Settings, name: str, until: float | None, note: str, spec: QuotaSpec | None = None) -> float:
    """The provider said the quota is used up. Without a usable reset time (missing, or "Try again in 0:00:00" as
    ZeroGPU answers when a request needs more seconds than are left), assume the end of the current window
    (or 24 h). Returns the time the provider will be tried again."""
    now = time.time()
    if not until or until < now + 60:
        st = state(settings, name, spec) if spec else {}
        until = st.get("reset_at") or now + 24 * 3600
    with session(settings) as c:
        c.execute("INSERT INTO quota_state (provider, window_start, used_s, exhausted_until, note) VALUES (?, ?, 0, ?, ?) "
                  "ON CONFLICT(provider) DO UPDATE SET exhausted_until=excluded.exhausted_until, note=excluded.note",
                  (name, now, until, note[:300]))
    return float(until)


def reset(settings: Settings, name: str) -> None:
    with session(settings) as c:
        c.execute("DELETE FROM quota_state WHERE provider=?", (name,))


_HMS = re.compile(r"(?i)try again in\s+(?:(\d+):)?(\d{1,2}):(\d{2})")


def parse_retry_after(message: str) -> float | None:
    """'... Try again in 13:16:25' / 'Try again in 5:07' -> epoch seconds, else None."""
    m = _HMS.search(message or "")
    if not m:
        return None
    h, mi, se = (int(m.group(1) or 0), int(m.group(2)), int(m.group(3)))
    return time.time() + h * 3600 + mi * 60 + se
