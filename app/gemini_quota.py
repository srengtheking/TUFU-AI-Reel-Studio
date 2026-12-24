"""How many Gemini requests were made since the free daily limit was last reset, for the whole studio and across restarts.

Google resets the free daily limits at midnight Pacific time. The numbers here are the studio's own count of answered requests made by jobs.
Google's real count can be higher (other programs with the same project), so a refusal by Google always counts more than this number."""

from __future__ import annotations

import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from .config import Settings
from .db import session

GOOGLE = ZoneInfo("America/Los_Angeles")


def day(now: float | None = None) -> str:
    return datetime.fromtimestamp(now or time.time(), GOOGLE).strftime("%Y-%m-%d")


def reset_at(now: float | None = None) -> float:
    """The next midnight in California, also on the days when the clock changes there."""
    here = datetime.fromtimestamp(now or time.time(), GOOGLE)
    return datetime.combine(here.date() + timedelta(days=1), datetime.min.time(), GOOGLE).timestamp()


def used(s: Settings, now: float | None = None) -> dict[str, int]:
    with session(s) as db:
        return {r["model"]: r["requests"] for r in db.execute("SELECT model,requests FROM gemini_requests WHERE day=? AND requests>0", (day(now),))}


def closed(s: Settings, now: float | None = None) -> dict[str, float]:
    """Models whose daily limit is used up, with the time Google named for the end."""
    with session(s) as db:
        return {r["model"]: r["until"] for r in db.execute("SELECT model,MAX(closed_until) AS until FROM gemini_requests GROUP BY model HAVING until>?", (now or time.time(),))}


class Ledger:
    """Counts the requests of one job. ``limit`` is the owner's own daily maximum; 0 = none."""

    def __init__(self, settings: Settings, limit: int = 0):
        self.s, self.limit = settings, limit

    def allow(self) -> None:
        if self.limit and sum(used(self.s).values()) >= self.limit:
            from .providers.gemini import QuotaExceeded

            raise QuotaExceeded(f"Your own daily limit of {self.limit} Gemini requests is reached. Finished work is kept.")

    def add(self, model: str) -> None:
        with session(self.s) as db:
            db.execute("INSERT INTO gemini_requests(day,model,requests) VALUES(?,?,1) ON CONFLICT(day,model) DO UPDATE SET requests=requests+1", (day(), model))

    def shut(self, model: str, seconds: float) -> None:
        with session(self.s) as db:
            db.execute("INSERT INTO gemini_requests(day,model,requests,closed_until) VALUES(?,?,0,?) ON CONFLICT(day,model) DO UPDATE SET closed_until=excluded.closed_until",
                       (day(), model, time.time() + seconds))
