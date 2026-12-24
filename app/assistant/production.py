"""Daily episode production: some episodes a day, within Gemini's free daily limit.

A schedule belongs to one episode plan. ``tick`` runs every few seconds in the worker, looks at what is saved and starts the next job; it never
waits for one. Two lanes run beside each other: texts (Gemini) and voices with rendering (this computer). When Gemini's limit is reached only the
text lane waits. Everything a restart needs is in SQLite: the jobs, their saved batches and ``episode_schedules``.

Nothing is published here, no paid service is used, and voices are the ones the owner gave to the characters."""

from __future__ import annotations

import json
import logging
import re
import subprocess
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException
from pydantic import Field, StrictBool, field_validator

from .. import gemini_quota
from .. import owner as studio_owner
from ..config import Settings, get_settings
from ..db import immediate, session
from ..media.ffmpeg import media_info
from ..providers import ProviderError, gemini, voxcpm
from ..repository import JobRepo
from . import devmode, episodes
from .movie_director import cue_states, voice_of
from .movie_dubbing import Cue, Id, Movie, load_memory, owner, save_project

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/assistant/episodes")
BACKOFF = (60, 120, 300, 900, 1800, 3600)  # seconds before the same step is tried again
TRIES = {"translate": 6, "review": 4, "cast": 2, "voices": 5, "fit": 3, "make": 3}
LEASE_S = 180
REQUESTS_PER_LINE = 0.5  # before anything was measured: writing, checking and reviewing one line
ACTIVE = ("queued", "running")
OFF = "The local voice program (VoxCPM2) is off. Production goes on by itself when it runs."


class Setup(episodes.Strict):
    per_day: int = Field(default=3, ge=1, le=20)
    start: str = ""  # "HH:MM" in the studio's time zone; empty = just after Google's reset
    auto_next: StrictBool = True
    max_requests: int = Field(default=800, ge=10, le=20000)
    quota_aware: StrictBool = True  # start an episode only when the rest of today's requests is likely to be enough
    auto_resume: StrictBool = True
    consent: StrictBool = False  # dialogue goes to Gemini
    authorized: StrictBool = False  # permission to process the film
    online_voice: StrictBool = False  # Edge TTS for the characters that use it
    volume: float = Field(default=1.0, ge=0, le=1)

    @field_validator("start")
    @classmethod
    def clock(cls, v: str) -> str:
        if v and not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", v):
            raise ValueError("Use a time such as 15:05")
        return v


# --- time -----------------------------------------------------------------------------------------------------------


def start_time(s: Settings, setup: Setup, now: float | None = None) -> tuple[int, int]:
    if setup.start:
        return int(setup.start[:2]), int(setup.start[3:])
    after = datetime.fromtimestamp(gemini_quota.reset_at(now) + 300, ZoneInfo(s.app_timezone))
    return after.hour, after.minute


def next_start(s: Settings, setup: Setup, now: float) -> float:
    zone = ZoneInfo(s.app_timezone)
    hour, minute = start_time(s, setup, now)
    here = datetime.fromtimestamp(now, zone)
    at = here.replace(hour=hour, minute=minute, second=0, microsecond=0)
    return (at if at > here else at + timedelta(days=1)).timestamp()


def production_day(s: Settings, setup: Setup, now: float) -> str:
    """A day lasts from one start time to the next, so an evening's work may end after midnight."""
    at = datetime.fromtimestamp(next_start(s, setup, now), ZoneInfo(s.app_timezone))
    return (at - timedelta(days=1)).strftime("%Y-%m-%d")


# --- storage --------------------------------------------------------------------------------------------------------


def _row(s: Settings, eid: str) -> dict | None:
    with session(s) as db:
        row = db.execute("SELECT * FROM episode_schedules WHERE plan=?", (eid,)).fetchone()
    return dict(row) if row else None


@contextmanager
def held(s: Settings, eid: str, wait: float = 0.0) -> Iterator[dict]:
    """One at a time changes a schedule: a worker or a button. Yields ``status``, ``setup`` and ``state``; what is in them at the end is saved."""
    until, mark = time.monotonic() + wait, 0.0
    while True:
        now = time.time()
        with session(s) as db:
            if db.execute("UPDATE episode_schedules SET lease=? WHERE plan=? AND lease<?", (now + LEASE_S, eid, now)).rowcount:
                mark = now + LEASE_S
                break
        if time.monotonic() >= until:
            raise HTTPException(409, "The schedule is busy. Try again in a moment.")
        time.sleep(0.1)
    try:
        row = _row(s, eid) or {}
        box = {"plan": eid, "status": row["status"], "setup": Setup.model_validate_json(row["settings"]), "state": json.loads(row["state"])}
        yield box
        with session(s) as db:
            db.execute("UPDATE episode_schedules SET status=?,settings=?,state=?,updated=? WHERE plan=? AND lease=?",
                       (box["status"], box["setup"].model_dump_json(), json.dumps(box["state"], ensure_ascii=False), time.time(), eid, mark))
    finally:
        with session(s) as db:
            db.execute("UPDATE episode_schedules SET lease=0 WHERE plan=? AND lease=?", (eid, mark))


def _jobs(s: Settings, eid: str, active_only: bool = True) -> list[dict]:
    """Jobs this schedule has started, and renders of the plan's episodes."""
    more = " AND status IN ('queued','running')" if active_only else ""
    with session(s) as db:
        rows = db.execute(f"SELECT id FROM jobs WHERE (json_extract(params,'$.schedule')=? OR (json_extract(params,'$.plan_id')=? AND kind IN ('anime_dub','episode_cut'))){more}"
                          " ORDER BY created_at", (eid, eid)).fetchall()
    repo = JobRepo(s)
    return [j for r in rows if (j := repo.get(r["id"]))]


# --- Gemini -----------------------------------------------------------------------------------------------------------


def quota(s: Settings, setup: Setup, state: dict, now: float) -> dict:
    """May texts be asked for now? ``until`` = when it is worth trying again."""
    used = gemini_quota.used(s, now)
    total = sum(used.values())
    shut = gemini_quota.closed(s, now)
    reset = gemini_quota.reset_at(now)
    out = {"used": total, "models": used, "limit": setup.max_requests, "resets_at": reset, "open": True, "why": "", "until": None}
    if not gemini.configured(s):
        return out | {"open": False, "why": "no_key", "until": now + 600}
    if total >= setup.max_requests:
        return out | {"open": False, "why": "own_limit", "until": reset + 60}
    models = {gemini.model(s), *gemini.BACKUP_MODELS}  # the owner's choice is asked first, then the others
    if models <= set(shut):
        return out | {"open": False, "why": "google", "until": min(shut[m] for m in models) + 60}
    if state.get("quota_until", 0) > now:
        return out | {"open": False, "why": "google", "until": state["quota_until"]}
    return out


# --- one step ---------------------------------------------------------------------------------------------------------


class Step:
    """One look at one schedule."""

    def __init__(self, s: Settings, box: dict, now: float):
        self.s, self.box, self.now = s, box, now
        self.eid: str = box["plan"]
        self.setup: Setup = box["setup"]
        self.state: dict = box["state"]
        self.records: dict[str, dict] = self.state.setdefault("parts", {})
        self.repo = JobRepo(s)
        self.plan, _ = episodes._load(s, self.eid)
        if not self.plan.project_id:
            raise ProviderError("Daily production needs a movie project")
        self.pid = self.plan.project_id
        self.movie: Movie = load_memory(s, self.pid)
        self.today = production_day(s, self.setup, now)
        self.until = devmode.until(s, self.pid)  # Development Mode ends after the third episode
        self.quota = quota(s, self.setup, self.state, now)

    # .. helpers

    def cues(self, part: episodes.Part) -> list[Cue]:
        return [c for c in sorted(self.movie.lines, key=lambda c: c.start) if part.start <= c.start < part.end]

    def rendered(self, part: episodes.Part) -> dict | None:
        """The finished render of a Khmer episode."""
        job = self.repo.get(part.job) if part.job and part.source in ("project", "film") else None
        return job if job and job["status"] == "done" and (job["result"] or {}).get("rendered") is not False else None

    def wait(self, rec: dict, key: str) -> bool:
        return rec.get("again", {}).get(key, 0) > self.now

    def later(self, rec: dict, key: str, why: str) -> bool:
        """Count a failed try. False when it was the last one."""
        n = rec.setdefault("tries", {}).get(key, 0) + 1
        rec["tries"][key] = n
        rec["error"] = why[:300]
        rec.setdefault("again", {})[key] = self.now + BACKOFF[min(n, len(BACKOFF)) - 1]
        return n < TRIES[key]

    def fail(self, rec: dict, why: str) -> None:
        if rec.get("redo"):  # the finished episode with the earlier voices stays
            self.keep_old(rec)
            rec.update(made=True, stage="done", redo=False, redo_error=why[:300], error=why[:300])
            return
        rec.update(failed=True, error=why[:300], stage="failed", day=self.today)  # its place of today is used up: a common cause must not burn through the whole film

    def keep_old(self, rec: dict) -> None:
        def back(plan: episodes.Plan) -> None:
            for x in plan.parts:
                if x.id == rec["id"] and rec.get("old"):
                    x.job, x.source, x.review, x.note = rec["old"]["job"], rec["old"]["source"], rec["old"]["review"], rec["old"]["note"]

        episodes._change(self.s, self.eid, back)

    def launch(self, rec: dict, key: str, kind: str, params: dict, title: str) -> None:
        """The number of the step is saved in the job. After a crash between creating and saving, the same job is found instead of a second one."""
        step = f"{self.eid}:{rec['id']}:{key}:{rec.setdefault('n', {}).get(key, 0)}"
        with session(self.s) as db:
            old = db.execute("SELECT id FROM jobs WHERE json_extract(params,'$.step')=? LIMIT 1", (step,)).fetchone()
        jid = old["id"] if old else self.repo.create(
            kind, params | {"project_id": self.pid, "asset_id": self.plan.asset_id, "schedule": self.eid, "step": step, "gemini_limit": self.setup.max_requests}, title=title[:200])["id"]
        rec.setdefault("jobs", {})[key] = jid

    def settled(self, rec: dict, key: str) -> dict | None:
        """The finished job of a step, once. While it runs: None."""
        jid = rec.get("jobs", {}).get(key)
        job = self.repo.get(jid) if jid else None
        if job and job["status"] in ACTIVE:
            return None
        rec.get("jobs", {}).pop(key, None)
        rec.setdefault("n", {})[key] = rec.get("n", {}).get(key, 0) + 1
        if not job:
            return {"status": "failed", "error": "The job was removed", "result": {}}
        spent = sum(x["requests"] for x in ((job["result"] or {}).get("gemini_usage") or {}).values())
        rec["requests"] = rec.get("requests", 0) + spent
        return job

    def running(self, rec: dict, key: str) -> bool:
        return key in rec.get("jobs", {})

    def refused(self, errors: list[str]) -> bool:
        """Did Gemini's or the owner's daily limit stop this job? Then waiting costs no try."""
        if not any("daily limit" in e.lower() for e in errors):
            return False
        self.quota = quota(self.s, self.setup, self.state, self.now)
        if self.quota["open"] and gemini_quota.closed(self.s, self.now):
            return False  # another model still answers: try again soon
        if self.quota["open"]:  # Google named no time
            hours = [float(x) for e in errors for x in re.findall(r"about ([0-9.]+) hours", e)]
            self.state["quota_until"] = min([self.now + h * 3600 for h in hours] or [self.quota["resets_at"]]) + 60
            self.quota = quota(self.s, self.setup, self.state, self.now)
        return True

    def change(self, edit: Callable[[Movie], int]) -> int:
        """Save a small change into the newest version of the project. The owner may be editing at the same time."""
        for attempt in range(6):
            movie = load_memory(self.s, self.pid)
            count = edit(movie)
            if not count:
                self.movie = movie
                return 0
            try:
                save_project(movie, self.pid)
                self.movie = load_memory(self.s, self.pid)
                return count
            except HTTPException as exc:
                if exc.status_code != 409 or attempt == 5:
                    raise
        return 0

    # .. choosing episodes

    def choose(self) -> None:
        """Take the next incomplete episode when today has room for one more."""
        for part in self.plan.parts:  # finished by hand or before the schedule existed
            rec = self.records.get(part.id)
            if self.rendered(part) and not (rec and rec.get("stage") != "failed" and not rec.get("made")):
                if rec:
                    rec.update(made=True, failed=False)
        active = [r for r in self.records.values() if not r.get("made") and not r.get("failed") and not r.get("redo")]
        done = sum(r.get("day") == self.today for r in self.records.values())
        extra = self.state.get("extra", {})
        more = extra.get("n", 0) if extra.get("day") == self.today else 0
        if any(not r.get("text") for r in active) or done + len(active) >= (self.setup.per_day if self.setup.auto_next else 0) + more:
            return
        if self.now < self.state.get("first_at", 0) and not more:
            return
        busy = {j["params"].get("part") for j in _jobs(self.s, self.eid)}
        part = next((p for p in self.plan.parts if p.id not in self.records and not self.rendered(p) and p.id not in busy), None)
        if not part:
            return
        if part.end > self.until + 1:
            self.state["waiting"] = "development"
            return
        need = self.needed(part)
        room = self.setup.max_requests - self.quota["used"]
        if need and (not self.quota["open"] or (self.setup.quota_aware and self.quota["used"] and room < min(need, self.setup.max_requests // 2))):
            self.state["waiting"] = "quota"
            return
        self.records[part.id] = {"id": part.id, "stage": "text", "taken": time.time()}

    def rate(self) -> float:
        """Requests per line as measured in finished episodes."""
        spent = lines = 0
        by = {p.id: p for p in self.plan.parts}
        for rec in self.records.values():
            if rec.get("checked") and rec.get("requests") and rec.get("lines") and rec["id"] in by:
                spent, lines = spent + rec["requests"], lines + rec["lines"]
        return spent / lines if lines >= 50 else REQUESTS_PER_LINE

    def needed(self, part: episodes.Part) -> int:
        return round(self.rate() * sum(bool(c.source.strip()) and not c.text.strip() for c in self.cues(part)))

    # .. texts (Gemini)

    def texts(self) -> None:
        for number, part in enumerate(self.plan.parts, 1):
            rec = self.records.get(part.id)
            if rec and not rec.get("failed") and not (rec.get("text") and rec.get("checked")):
                self.write(number, part, rec) if not rec.get("text") else self.check(number, part, rec)
                if any(self.running(r, k) for r in self.records.values() for k in ("translate", "review")):
                    return  # one text job at a time, in the order of the story

    def write(self, number: int, part: episodes.Part, rec: dict) -> None:
        if self.running(rec, "translate"):
            job = self.settled(rec, "translate")
            if not job:
                return
            result = job["result"] or {}
            got = result.get("texts") or {}

            def fill(movie: Movie) -> int:
                n = 0
                for c in movie.lines:
                    if not c.text.strip() and got.get(c.id):
                        c.text, n = got[c.id], n + 1
                known = {k.casefold() for k in movie.glossary}
                if n:
                    movie.glossary.update({k: v for k, v in (result.get("glossary") or {}).items() if k.casefold() not in known})
                return n

            new = self.change(fill)
            left = [c for c in self.cues(part) if c.source.strip() and not c.text.strip()]
            errors = [job["error"] or ""] + [x["error"] for x in result.get("failed") or []]
            if left and not self.refused(errors):
                if new:
                    rec["tries"] = {}  # it moves on
                if not self.later(rec, "translate", next((e for e in errors if e), "Lines without Khmer text")):
                    return self.fail(rec, f"{len(left)} lines have no accepted Khmer text. Write them yourself or try again. {rec['error']}")
        cues = self.cues(part)
        missing = [c.id for c in cues if c.source.strip() and not c.text.strip()]
        if not missing:
            if silent := sum(not c.source.strip() and not c.text.strip() for c in cues):
                return self.fail(rec, f"{silent} lines have neither the original words nor a Khmer text")
            rec.update(text=True, stage="voices", lines=rec.get("lines") or len(cues), error="")
            return
        rec["lines"] = rec.get("lines") or len(missing)
        if self.quota["open"] and not self.wait(rec, "translate"):
            self.launch(rec, "translate", "dub_director", {"task": "translate", "consent": True, "cues": missing, "scenes": []}, f"EP{number:02d} Khmer dialogue · {self.plan.title}")

    def check(self, number: int, part: episodes.Part, rec: dict) -> None:
        """Another model compares the finished text with the original. What it questions stays open for a person; nothing is rewritten unasked."""
        if self.running(rec, "review"):
            job = self.settled(rec, "review")
            if not job:
                return
            result = job["result"] or {}
            failed = result.get("failed") or []
            issues, clean = result.get("issues") or {}, result.get("clean") or {}

            def mark(movie: Movie) -> int:
                n = 0
                for c in movie.lines:
                    if c.id in issues and issues[c.id]["text"] == c.text and c.unchecked != c.text:
                        c.unchecked, n = c.text, n + 1
                    elif c.unchecked and clean.get(c.id) == c.text:
                        c.unchecked, n = "", n + 1
                return n

            if job["status"] == "done":
                self.change(mark)
                skipped = {q for f in failed for q in f["cues"]}
                rec["seen"] = sorted(set(rec.get("seen", [])) | ({c.id for c in self.cues(part)} - skipped))
                rec["questioned"] = sorted(set(rec.get("questioned", [])) | set(issues))
            errors = [job["error"] or ""] + [x["error"] for x in failed]
            if any(errors) and not self.refused(errors) and not self.later(rec, "review", next(e for e in errors if e)):
                rec.update(checked=True, check_note="The second model could not check every line")
                return
        todo = [c.id for c in self.cues(part) if c.source.strip() and c.text.strip() and c.id not in set(rec.get("seen", []))]
        if not todo:
            rec["checked"] = True
        elif self.quota["open"] and not self.wait(rec, "review"):
            self.launch(rec, "review", "dub_director", {"task": "review", "consent": True, "cues": todo, "scenes": []}, f"EP{number:02d} Khmer check · {self.plan.title}")

    # .. voices and picture (this computer)

    def make(self) -> None:
        for number, part in enumerate(self.plan.parts, 1):
            rec = self.records.get(part.id)
            if part.end > self.until + 1:
                continue
            if rec and rec.get("text") and not rec.get("made") and not rec.get("failed") and self.speak(number, part, rec):
                return  # one episode at a time: they share the graphics card

    def speak(self, number: int, part: episodes.Part, rec: dict) -> bool:
        """True while this episode uses the computer. False: it waits for something else, the next one may go on."""
        if self.running(rec, "cast"):
            job = self.settled(rec, "cast")
            if not job:
                return True
            self.movie, rec["cast_done"] = load_memory(self.s, self.pid), job["status"] == "done"
            if job["status"] != "done" and not self.later(rec, "cast", job["error"] or "The voices were not designed"):
                self.fail(rec, "Character voices: " + rec["error"])
                return False
        if self.running(rec, "voices"):
            job = self.settled(rec, "voices")
            if not job:
                return True
            if job["status"] != "done" and not self.later(rec, "voices", job["error"] or "Voices stopped"):
                self.fail(rec, "Voices: " + rec["error"])
                return False
        if self.running(rec, "fit"):
            job = self.settled(rec, "fit")
            if not job:
                return True
            issues = (job["result"] or {}).get("issues") or {}

            def shorter(movie: Movie) -> int:
                n = 0
                for c in movie.lines:
                    x = issues.get(c.id)
                    if x and x["text"] == c.text and x.get("better") and not x.get("lost"):  # a lost fact is the owner's decision
                        if c.unchecked == c.text:
                            c.unchecked = x["better"]
                        c.text, n = x["better"], n + 1
                return n

            errors = [job["error"] or "", (job["result"] or {}).get("error") or ""]
            if not self.change(shorter) and not self.refused(errors) and not self.later(rec, "fit", next((e for e in errors if e), "No shorter text was found")):
                self.fail(rec, "Some lines are too long for their time and no good shorter text was found. Shorten them yourself.")
                return False
        if self.rendering(part, rec):
            return True
        if rec.get("made") or rec.get("failed"):
            return False
        states = cue_states(self.s, self.pid, self.movie)
        cues = self.cues(part)
        open_ = {c.id: states[c.id] for c in cues if states[c.id]["state"] != "ready"}
        if not open_:
            if self.wait(rec, "make"):
                return False
            rec["stage"] = "render"
            episodes.make(self.eid, episodes.Make(source="project", parts=[part.id], authorized=True, online_voice=self.setup.online_voice, volume=self.setup.volume))
            return True
        if uncast := sorted({c.character for c in cues if open_.get(c.id, {}).get("state") == "uncast"}):
            # A new character gets an own designed voice, for the rest of the film. Never a stock voice.
            if self.wait(rec, "cast"):
                return False
            if rec.pop("cast_done", False):  # designed, and still nothing usable
                names = {c.id: c.name for c in self.movie.characters}
                self.fail(rec, "No usable voice was found for " + ", ".join(names[x] for x in uncast[:5]) + ". Choose one in the voice manager.")
                return False
            if not voxcpm.status(self.s).get("model_present"):
                rec["error"] = OFF
                return False
            rec["stage"] = "voices"
            self.launch(rec, "cast", "dub_cast", {"authorized": True, "characters": uncast, "versions": 3, "apply": True}, f"EP{number:02d} character voices · {self.plan.title}")
            return True
        if any(x["state"] == "untranslated" for x in open_.values()):  # emptied by the owner meanwhile
            rec.update(text=False, stage="text")
            return False
        rec["stage"] = "voices"
        long = [k for k, x in open_.items() if x.get("problem") == "long"]
        rest = [k for k in open_ if k not in long]
        if rest and self.wait(rec, "voices") or not rest and (self.wait(rec, "fit") or not self.quota["open"]):
            return False
        if rest:
            if rec.get("tries", {}).get("spoken", 0) >= 6:
                self.fail(rec, f"{len(rest)} lines could not be spoken. {open_[rest[0]].get('detail', '')}")
                return False
            actors = {c.id: c for c in self.movie.characters}
            wanted = set(rest)
            if any(not c.recording and len(voice_of(c, actors[c.character])) == 32 for c in cues if c.id in wanted) and not voxcpm.status(self.s).get("model_present"):
                rec["error"] = OFF
                return False
            rec["error"] = ""
            rec.setdefault("tries", {})["spoken"] = rec.get("tries", {}).get("spoken", 0) + 1
            self.launch(rec, "voices", "dub_voices", {"authorized": True, "online_voice": self.setup.online_voice, "cues": rest, "scenes": []}, f"EP{number:02d} voices · {self.plan.title}")
            return True
        self.launch(rec, "fit", "dub_director", {"task": "fit", "consent": True, "authorized": True, "online_voice": self.setup.online_voice, "cues": long, "scenes": []},
                    f"EP{number:02d} lines that are too long · {self.plan.title}")
        return True

    def rendering(self, part: episodes.Part, rec: dict) -> bool:
        """True while the episode is rendered. A finished render is checked once."""
        for job in _jobs(self.s, self.eid):  # started just before a crash: take it over instead of making a second one
            if job["params"].get("part") == part.id and job["id"] != part.job:
                episodes._change(self.s, self.eid, lambda plan, jid=job["id"]: [setattr(x, "job", jid) or setattr(x, "source", "project") for x in plan.parts if x.id == part.id])
                return True
        job = self.repo.get(part.job) if part.job else None
        if not job or job["id"] == rec.get("judged"):
            return False
        if job["status"] in ACTIVE:
            rec["stage"] = "render"
            return True
        if job["created_at"] < rec["taken"]:
            return False
        rec["judged"] = job["id"]
        if job["status"] != "done":
            why = job["error"] or "The render was cancelled"
        elif (job["result"] or {}).get("rendered") is False:
            bad = [x for x in ((job["result"] or {}).get("quality") or {}).get("lines", []) if x.get("class") == "failed"]
            why = "The render was held. Change these lines: " + "; ".join(f"{x['number']} {x.get('text', '')[:60]} ({', '.join(x.get('flags', []))})" for x in bad[:4])
            rec.setdefault("tries", {})["make"] = max(1, rec.get("tries", {}).get("make", 0))  # the same words mostly give the same result: only one more render
        else:
            why = verify(self.s, job, part)
        if why:
            if not self.later(rec, "make", why):
                self.fail(rec, why)
            return False
        rec.update(made=True, stage="done", done_at=self.now, day=rec.get("day") if rec.get("redo") else self.today, redo=False, error="", tries={}, again={})
        log.info("daily production: %s finished", job["title"])
        return False


def verify(s: Settings, job: dict, part: episodes.Part) -> str:
    """Technical check of a finished episode: every picture, both sounds, their length, no lost line. Empty = good. It says nothing about how natural it sounds."""
    folder = s.jobs_dir / job["id"] / "out"
    video = folder / next((x for x in job["outputs"] if x.endswith((".mp4", ".mkv"))), "missing")
    if not video.is_file():
        return "The finished video is missing"
    if part.pictures and (n := episodes._packets(video)) != part.pictures:
        return f"The episode has {n} pictures instead of {part.pictures}"
    if abs(media_info(video).duration - (part.end - part.start)) > 1.0:
        return "The episode has another length than planned"
    if job["kind"] != "anime_dub":
        return ""
    for name in ("khmer.m4a", "original.m4a"):
        if why := _sound(folder / name, part.end - part.start):
            return f"{name}: {why}"
    report = (job["result"] or {}).get("quality") or {}
    if n := len(report.get("missing") or []) + (report.get("classes") or {}).get("failed", 0):
        return f"{n} lines are missing or failed in the finished sound"
    return ""


def _sound(path: Path, seconds: float) -> str:
    if not path.is_file():
        return "missing"
    if abs(media_info(path).duration - seconds) > 1.0:
        return "wrong length"
    said = subprocess.run(["ffmpeg", "-nostdin", "-hide_banner", "-i", str(path), "-af", "volumedetect", "-vn", "-f", "null", "-"], capture_output=True, text=True, errors="replace", timeout=300).stderr
    peak = re.search(r"max_volume: (-?[0-9.]+) dB", said)
    return "" if peak and float(peak[1]) > -50 else "silent"


def outdated(s: Settings, plan: episodes.Plan, movie: Movie) -> list[episodes.Part]:
    """Finished Khmer episodes in which a character speaks with another voice than the project has now."""
    from .movie_director import EDGE

    repo, now = JobRepo(s), {c.id: c.voice for c in movie.characters}
    voice = {c.id: "" if c.recording else c.override or now[c.character] for c in movie.lines}
    found = []
    for p in plan.parts:
        job = repo.get(p.job) if p.job and p.source == "project" else None
        if job and job["status"] == "done" and any(x.get("cue_id") in voice and not x.get("recording") and (x.get("preset") or x.get("voice")) != EDGE.get(voice[x["cue_id"]], voice[x["cue_id"]]) for x in job["params"].get("lines", [])):
            found.append(p)
    return found


def step(s: Settings, eid: str, now: float | None = None) -> None:
    now = now or time.time()
    with held(s, eid) as box:
        if box["status"] != "running":
            return
        state = box["state"]
        token = studio_owner.actor.set((_row(s, eid) or {})["owner"])
        try:
            state["waiting"] = ""
            one = Step(s, box, now)
            one.choose()
            one.texts()
            one.make()
            if not one.quota["open"] and one.quota["why"] in ("google", "own_limit") and not box["setup"].auto_resume and any(not r.get("text") for r in one.records.values()):
                local = any(r.get("text") and not r.get("made") and not r.get("failed") for r in one.records.values())
                if not local:  # what is translated is finished first
                    box["status"], state["paused_by"] = "paused", "quota"
            if all(one.rendered(p) for p in one.plan.parts) and all(r.get("checked") for r in one.records.values() if r.get("made") and r.get("text")):
                box["status"] = "finished"
            state["error"] = ""
        except (HTTPException, ProviderError) as exc:
            state["error"] = str(getattr(exc, "detail", None) or exc)[:300]
        except Exception as exc:  # noqa: BLE001 - shown on the page; the next look tries again
            log.exception("daily production of %s", eid)
            state["error"] = f"{type(exc).__name__}: {exc}"[:300]
        finally:
            studio_owner.actor.reset(token)


def tick(s: Settings, now: float | None = None) -> None:
    with session(s) as db:
        plans = [r["plan"] for r in db.execute("SELECT plan FROM episode_schedules WHERE status='running' ORDER BY updated")]
    for eid in plans:
        try:
            step(s, eid, now)
        except HTTPException:
            pass  # a button or another worker has it


# --- API --------------------------------------------------------------------------------------------------------------


def dashboard(s: Settings, eid: str, now: float | None = None) -> dict:
    now = now or time.time()
    plan, facts = episodes._load(s, eid)
    row = _row(s, eid)
    setup = Setup.model_validate_json(row["settings"]) if row else Setup()
    state = json.loads(row["state"]) if row else {}
    records: dict[str, dict] = state.get("parts", {})
    movie = load_memory(s, plan.project_id) if plan.project_id else None
    repo = JobRepo(s)
    today = production_day(s, setup, now)
    limits = quota(s, setup, state, now)
    lines: dict[str, list[Cue]] = {p.id: [] for p in plan.parts}
    for c in movie.lines if movie else []:
        if p := next((p for p in plan.parts if p.start <= c.start < p.end), None):
            lines[p.id].append(c)
    changed = {p.id for p in outdated(s, plan, movie)} if movie else set()
    rows, current = [], []
    left = 0
    for number, p in enumerate(plan.parts, 1):
        rec = records.get(p.id, {})
        job = repo.get(p.job) if p.job else None
        made = bool(job and p.source in ("project", "film") and job["status"] == "done" and (job["result"] or {}).get("rendered") is not False)
        missing = sum(bool(c.source.strip()) and not c.text.strip() for c in lines[p.id])
        left += 0 if made else missing
        works = [j for k in rec.get("jobs", {}).values() if (j := repo.get(k)) and j["status"] in ACTIVE]
        if job and job["status"] in ACTIVE:
            works.append(job)
        entry = {
            "id": p.id, "number": number, "start": p.start, "end": p.end, "title": p.title, "review": p.review,
            "redo": bool(rec.get("redo")), "voices_changed": p.id in changed,
            "stage": rec["stage"] if rec.get("redo") else "done" if made and not rec.get("failed") else "failed" if rec.get("failed") else rec.get("stage", "waiting"),
            "lines": len(lines[p.id]), "missing": missing, "to_check": sum(c.text_open for c in lines[p.id]), "who_open": sum(c.review for c in lines[p.id]),
            "questioned": len(rec.get("questioned", [])), "checked": bool(rec.get("checked")) if rec else None, "requests": rec.get("requests", 0),
            "error": rec.get("error", ""), "again": max(rec.get("again", {}).values(), default=0) if not made else 0, "day": rec.get("day"),
            "work": [{"id": j["id"], "kind": j["kind"], "title": j["title"], "status": j["status"], "progress": j["progress"], "message": j["message"]} for j in works],
        }
        rows.append(entry)
        if entry["work"]:
            current.append(number)
    done = sum(x["stage"] == "done" or x["redo"] for x in rows)
    used_today = sum(r.get("day") == today for r in records.values())
    done_today = sum(r.get("day") == today and not r.get("failed") for r in records.values())
    extra = state.get("extra", {})
    pending = len(rows) - done - sum(x["stage"] == "failed" for x in rows)
    room = max(0, setup.per_day - used_today)
    by_count = 0 if pending <= 0 else 1 + max(0, -(-(pending - room) // setup.per_day))
    measured = [(x["requests"], records[x["id"]].get("lines", 0)) for x in rows if x["checked"] and x["requests"]]
    rate = sum(a for a, _ in measured) / sum(b for _, b in measured) if sum(b for _, b in measured) >= 50 else REQUESTS_PER_LINE
    need = round(left * rate)
    by_quota = 0 if not need else 1 + max(0, -(-(need - max(0, setup.max_requests - limits["used"])) // setup.max_requests))
    status = row["status"] if row else "new"
    begins = state.get("first_at", 0)
    if status != "running":
        upcoming = None
    elif begins > now:
        upcoming = begins
    elif not limits["open"] and left:
        upcoming = limits["until"]
    elif not current and pending:
        waits = [x["again"] for x in rows if x["again"] > now]
        upcoming = min(waits) if waits else next_start(s, setup, now) if used_today >= setup.per_day + (extra.get("n", 0) if extra.get("day") == today else 0) else None
    else:
        upcoming = None
    hour, minute = start_time(s, setup, now)
    return {
        "status": status, "settings": setup.model_dump(), "start": f"{hour:02d}:{minute:02d}", "timezone": s.app_timezone, "day": today, "possible": bool(movie and movie.lines),
        "duration": facts.duration if facts else None, "episodes": rows, "total": len(rows), "completed": done, "pending": pending, "failed": [x["number"] for x in rows if x["stage"] == "failed"],
        "target_today": setup.per_day + (extra.get("n", 0) if extra.get("day") == today else 0), "completed_today": done_today, "current": current,
        "days_left": max(by_count, by_quota), "requests_needed": need, "quota": limits, "next_at": upcoming, "waiting": state.get("waiting", ""),
        "paused_by": state.get("paused_by", ""), "error": state.get("error", ""), "voices_ready": bool(voxcpm.status(s).get("model_present")),
    }


@router.get("/{eid}/schedule")
def read_schedule(eid: Id) -> dict:
    return dashboard(get_settings(), eid)


@router.put("/{eid}/schedule")
def save_schedule(eid: Id, b: Setup) -> dict:
    """Settings only. Nothing starts."""
    s = get_settings()
    plan, _ = episodes._load(s, eid)
    if not plan.project_id:
        raise HTTPException(422, "Daily production needs a movie project with its dialogue")
    with session(s) as db, immediate(db):
        db.execute("INSERT OR IGNORE INTO episode_schedules(plan,owner,status,settings,state,updated) VALUES(?,?,'stopped',?,'{}',?)", (eid, owner(), b.model_dump_json(), time.time()))
    with held(s, eid, 15) as box:
        old: Setup = box["setup"]
        box["setup"] = b
        if box["status"] == "running" and not (b.consent and b.authorized):
            raise HTTPException(409, "Stop the production before you take back a permission")
        if box["state"].get("first_at", 0) > time.time() and old.start != b.start:
            box["state"]["first_at"] = next_start(s, b, time.time())
    return dashboard(s, eid)


@router.post("/{eid}/schedule/{action}")
def control(eid: Id, action: Literal["start", "pause", "resume", "stop", "next", "retry", "revoice"], part: Id | None = None) -> dict:
    s = get_settings()
    plan, _ = episodes._load(s, eid)
    if not _row(s, eid):
        raise HTTPException(409, "Save the production settings first")
    repo, now = JobRepo(s), time.time()
    with held(s, eid, 15) as box:
        setup, state, status = box["setup"], box["state"], box["status"]
        if action in ("start", "resume", "next"):
            if not setup.consent:
                raise HTTPException(403, "Confirm sharing the dialogue with Gemini")
            if not setup.authorized:
                raise HTTPException(403, "Confirm permission to process this film")
            if not plan.parts or not load_memory(s, plan.project_id or "").lines:
                raise HTTPException(409, "The movie project has no dialogue yet. Detect the dialogue and the speakers first.")
        if action == "start":
            if status == "running":
                raise HTTPException(409, "The production is already running")
            hour, minute = start_time(s, setup, now)
            here = datetime.fromtimestamp(now, ZoneInfo(s.app_timezone))
            state["first_at"] = next_start(s, setup, now) if (here.hour, here.minute) < (hour, minute) else 0
            box["status"], state["paused_by"] = "running", ""
            _release(s, repo, eid)
        elif action == "resume":
            if status != "paused":
                raise HTTPException(409, "The production is not paused")
            box["status"], state["paused_by"] = "running", ""
            _release(s, repo, eid)
        elif action == "pause":
            if status != "running":
                raise HTTPException(409, "The production is not running")
            box["status"], state["paused_by"] = "paused", "owner"
            with session(s) as db:
                for job in _jobs(s, eid):
                    db.execute("UPDATE jobs SET not_before=?,message='Pause requested',updated_at=? WHERE id=? AND status IN ('running','queued') AND cancel_requested=0", (repo.HOLD_UNTIL, now, job["id"]))
        elif action == "stop":
            box["status"], state["paused_by"], state["extra"] = "stopped", "", {}
            for job in _jobs(s, eid):
                repo.request_cancel(job["id"])
            for rec in state.get("parts", {}).values():  # the steps begin again on the next start; saved batches and takes are found again
                for key in rec.pop("jobs", {}):
                    rec.setdefault("n", {})[key] = rec.get("n", {}).get(key, 0) + 1
        elif action == "next":
            if status != "running":
                raise HTTPException(409, "Start or resume the production first")
            day = production_day(s, setup, now)
            old = state.get("extra", {})
            state["extra"] = {"day": day, "n": (old.get("n", 0) if old.get("day") == day else 0) + 1}
            state["first_at"] = 0
        elif action == "revoice":
            if status != "running":
                raise HTTPException(409, "Start or resume the production first")
            end = devmode.until(s, plan.project_id) + 1
            if part and any(p.id == part and p.end > end for p in plan.parts):
                raise HTTPException(403, devmode.STOP)
            parts = [p for p in outdated(s, plan, load_memory(s, plan.project_id or "")) if (not part or p.id == part) and p.end <= end]
            if not parts:
                raise HTTPException(409, "Every finished episode has the present voices")
            for p in parts:
                old = state.setdefault("parts", {}).get(p.id, {})
                if old.get("redo") or old.get("id") and not old.get("made"):
                    continue
                state["parts"][p.id] = {"day": None, **old} | {"id": p.id, "redo": True, "made": False, "failed": False, "text": True, "checked": old.get("checked", True), "stage": "voices", "taken": now,
                                                              "old": {"job": p.job, "source": p.source, "review": p.review, "note": p.note}, "tries": {}, "again": {}, "error": "", "judged": None,
                                                              "n": {k: old.get("n", {}).get(k, 0) + 1 for k in TRIES}, "jobs": {}}
        elif action == "retry":
            if not state.get("parts", {}).get(part or "", {}).get("failed"):
                raise HTTPException(409, "This episode has not failed")
            state["parts"][part].update(failed=False, stage="text", text=False, made=False, tries={}, again={}, error="", jobs={}, day=None)
            state["parts"][part].setdefault("n", {})
            state["parts"][part]["n"] = {k: state["parts"][part]["n"].get(k, 0) + 1 for k in TRIES}
    return dashboard(s, eid)


def _release(s: Settings, repo: JobRepo, eid: str) -> None:
    with session(s) as db:
        for job in _jobs(s, eid):
            db.execute("UPDATE jobs SET not_before=NULL,message=CASE status WHEN 'queued' THEN 'Waiting in queue' ELSE message END,updated_at=? WHERE id=? AND not_before=?", (time.time(), job["id"], repo.HOLD_UNTIL))
