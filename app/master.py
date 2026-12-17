"""Master Agent: one persistent daily workflow that coordinates the existing studio functions ("specialized agents").

The agents are logical roles over real code that already exists — no agent can run shell commands, touch files
outside the studio, call paid services or publish on its own authority:

    Strategy  growth.summary / posting times (real metrics only)     Research  Wikimedia research, sources stored
    Script    planner.prepare (text AI, else sourced/offline)          Fact check research.verify (evidence, not proof)
    Video     planner.make_reel → one-click render job (worker)        Quality   agent.gate + review.review (measured)
    Copyright rights.blockers (inside the gate and at approval)        Marketing topics.metadata → video_meta
    Publishing publish.service.create (approval rules below)           Reporter  daily business report

Daily run (one per local date, ``UNIQUE(day)``): analyze → research → plan → per item [script → factcheck → render
→ review → metadata → queue] → report. Tasks are rows in ``agent_tasks`` claimed atomically (``BEGIN IMMEDIATE``),
processed one at a time (one heavy model at a time), retried with backoff, recovered after a restart, and skipped
when the task they depend on failed. Every decision is written to ``agent_decisions``.

Permission modes (stored config; AUTO_PUBLISH/REQUIRE_PUBLISH_APPROVAL still apply on top):
    manual      plans + scripts are prepared; each video waits for you ("Make video") and every post needs approval.
    assisted    videos are made automatically; every post waits for your approval (default).
    autonomous  posts to accounts you allowed are approved automatically only if AUTO_PUBLISH_ENABLED=true and
                REQUIRE_PUBLISH_APPROVAL=false; TikTok, failed rights/Khmer checks and weak fact checks always wait.
The global agent state (agent.py: running / paused / emergency stop) governs this workflow as well.
"""

from __future__ import annotations

import json
import logging
import shutil
import time
import uuid
from datetime import date, datetime, timedelta

from pydantic import BaseModel, Field, field_validator

from .config import Settings
from .db import immediate, session

log = logging.getLogger("tufu.master")

CONFIG_KEY = "master_config"
MODES = ("manual", "assisted", "autonomous")
AGENTS = ("strategy", "research", "script", "factcheck", "video", "quality", "marketing", "publishing", "reporter", "system")
LEAD_MIN = 75  # a slot is planned only if at least this many minutes remain before it (render + review time)
STALE_RUNNING_S = 45 * 60  # a task "running" this long was interrupted (restart): retried
WAIT_POLL_S = 30
MAX_PER_TICK = 3


class MasterError(ValueError):
    pass


class MasterConfig(BaseModel):
    enabled: bool = False
    mode: str = Field(default="assisted", pattern=r"^(manual|assisted|autonomous)$")
    categories: list[str] = Field(default_factory=lambda: ["cambodian_history"], min_length=1, max_length=10)
    custom_topics: list[str] = Field(default_factory=list, max_length=200)
    langs: list[str] = Field(default_factory=lambda: ["km"], min_length=1, max_length=2)
    daily_target: int = Field(default=3, ge=1, le=6)
    seconds: int = Field(default=30, ge=15, le=180)
    export: str = Field(default="standard", pattern=r"^(standard|high|small)$")
    times: list[str] = Field(default_factory=lambda: ["07:00", "12:00", "19:00"], min_length=1, max_length=6)
    platforms: list[str] = Field(default_factory=lambda: ["youtube", "facebook", "tiktok"], min_length=1, max_length=3)
    account_ids: list[str] = Field(default_factory=list, max_length=20)  # accounts the agent may prepare posts for
    auto_publish_account_ids: list[str] = Field(default_factory=list, max_length=20)  # autonomous mode only
    privacy: str = Field(default="private", pattern=r"^(private|unlisted|public|)$")  # YouTube default while testing
    research: bool = True
    use_llm: bool = True
    min_fact_support: float = Field(default=0.0, ge=0, le=1)  # share of supported claims needed for auto-approval

    @field_validator("times")
    @classmethod
    def _times(cls, v: list[str]) -> list[str]:
        for t in v:
            datetime.strptime(t, "%H:%M")
        return sorted(set(v))

    @field_validator("langs")
    @classmethod
    def _langs(cls, v: list[str]) -> list[str]:
        from . import languages

        for x in v:
            if languages.is_disabled(x):
                raise ValueError(f"{x}: Thai is not supported by TUFU AI Studio; choose Khmer and/or English")
        out = [languages.normalize(x) for x in v if languages.normalize(x) in ("km", "en")]
        if not out:
            raise ValueError("Choose Khmer and/or English")
        return out


# ------------------------------------------------------------------ config
def config(settings: Settings) -> MasterConfig:
    with session(settings) as c:
        r = c.execute("SELECT value FROM app_settings WHERE key=?", (CONFIG_KEY,)).fetchone()
    base = {"enabled": settings.agent_enabled, "daily_target": settings.daily_video_target}
    try:
        return MasterConfig.model_validate(base | (json.loads(r["value"]) if r else {}))
    except ValueError:
        return MasterConfig.model_validate(base)


def save_config(settings: Settings, cfg: MasterConfig, reason: str = "settings saved") -> MasterConfig:
    from .publish import accounts

    known = {a["id"] for a in accounts.list_accounts(settings)}
    cfg.account_ids = [a for a in cfg.account_ids if a in known]
    cfg.auto_publish_account_ids = [a for a in cfg.auto_publish_account_ids if a in cfg.account_ids]
    old = config(settings)
    with session(settings) as c:
        c.execute("INSERT INTO app_settings (key, value, secret, updated_at) VALUES (?,?,0,?) "
                  "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
                  (CONFIG_KEY, cfg.model_dump_json(), time.time()))
    changed = {k: v for k, v in cfg.model_dump().items() if old.model_dump().get(k) != v}
    if changed:
        decide(settings, "system", "config", f"Agent configuration changed ({reason}): {', '.join(sorted(changed))}", changed)
    return cfg


# ------------------------------------------------------------------ audit log + notifications
def decide(settings: Settings, agent: str, action: str, summary: str, detail: dict | None = None, *, run_id: str = "",
           item_id: str = "") -> None:
    with session(settings) as c:
        c.execute("INSERT INTO agent_decisions (id, run_id, item_id, agent, action, summary, detail, created_at) VALUES (?,?,?,?,?,?,?,?)",
                  (uuid.uuid4().hex, run_id, item_id, agent, action, summary[:500], json.dumps(detail or {}, ensure_ascii=False, default=str)[:8000],
                   time.time()))


def decisions(settings: Settings, limit: int = 100, run_id: str = "") -> list[dict]:
    q, a = "SELECT * FROM agent_decisions", []
    if run_id:
        q, a = q + " WHERE run_id=?", [run_id]
    with session(settings) as c:
        rows = c.execute(q + " ORDER BY created_at DESC LIMIT ?", (*a, limit)).fetchall()
    return [dict(r) | {"detail": json.loads(r["detail"] or "{}")} for r in rows]


def notify(settings: Settings, key: str, level: str, title: str, body: str = "", link: str = "") -> bool:
    """In-app notification, once per key (no repeats). Returns True when new."""
    with session(settings) as c:
        cur = c.execute("INSERT OR IGNORE INTO notifications (id, key, level, title, body, link, created_at) VALUES (?,?,?,?,?,?,?)",
                        (uuid.uuid4().hex, key[:200], level, title[:200], body[:1000], link[:200], time.time()))
        new = cur.rowcount > 0
    if new and not key.startswith(("ready-manual", "approve")):  # those two are covered by the Telegram approval message itself
        from .telegram import outbox

        cat = "system" if key.startswith(("disk", "reconnect")) else "reports" if key.startswith("report") else "agent"
        icon = {"warn": "⚠️", "error": "🛑"}.get(level, "ℹ️")
        outbox.safe_notify(settings, "n:" + key, cat, f"{icon} {title}\n{body}".strip())
    return new


def notifications(settings: Settings, unread_only: bool = False, limit: int = 100) -> list[dict]:
    q = "SELECT * FROM notifications" + (" WHERE read_at IS NULL" if unread_only else "")
    with session(settings) as c:
        return [dict(r) for r in c.execute(q + " ORDER BY created_at DESC LIMIT ?", (limit,))]


def mark_read(settings: Settings, nid: str | None = None) -> int:
    with session(settings) as c:
        if nid:
            return c.execute("UPDATE notifications SET read_at=? WHERE id=? AND read_at IS NULL", (time.time(), nid)).rowcount
        return c.execute("UPDATE notifications SET read_at=? WHERE read_at IS NULL", (time.time(),)).rowcount


# ------------------------------------------------------------------ readiness
def readiness(settings: Settings) -> dict:
    """Checks shown before starting. ``ok`` false only for blockers; warnings explain reduced automation."""
    from .assistant import money
    from .providers import llm
    from .publish import accounts

    cfg = config(settings)
    checks: list[dict] = []

    def add(cid: str, status: str, detail: str, link: str = "") -> None:
        checks.append({"id": cid, "status": status, "detail": detail, "link": link})

    accs = accounts.list_accounts(settings)
    connected = [a for a in accs if a["status"] == "connected"]
    if connected:
        add("accounts", "ok", f"{len(connected)} account(s) connected through official login: "
            + ", ".join(f"{a['platform']}: {a['name']}" for a in connected[:6]), "#/accounts")
    else:
        add("accounts", "warn", "No social account connected. Videos are still made; use the posting kit to post by hand.", "#/accounts")
    allowed = [a for a in connected if a["id"] in cfg.account_ids]
    if connected and not allowed:
        add("allowed_accounts", "warn", "No account is allowed for the agent yet (step 7): posts will not be prepared.", "#/master/setup")
    try:
        ready = bool(llm.status(settings)["available"])
    except Exception:  # noqa: BLE001
        ready = False
    add("text_ai", "ok" if ready else "warn",
        "Text AI available for scripts and titles." if ready else
        "No text AI reachable (Ollama or a free Gemini key). Scripts will be built from the Wikipedia source and wait for your rewrite; "
        "no generic filler is rendered.", "#/providers")
    if "km" in cfg.langs:
        local = llm.order(settings)[0] == "ollama"
        add("khmer_text", "warn" if local else "ok",
            "Khmer scripts are written by the local text AI. In our test most of them contained nonsense words: read and correct every script. "
            "They are never published automatically." if local else "Khmer scripts are written by Gemini, checked by rules, a dictionary and a second AI model, and corrected once. "
            "What still has faults waits for you. The check is not a native reader: read every script.", "#/planner")
    add("facts", "ok" if settings.wikimedia_contact else "warn",
        "Research and fact checks can use Wikipedia." if settings.wikimedia_contact else
        "Fact checks use Wikipedia. Set WIKIMEDIA_CONTACT (email or website) in .env: in Docker, Wikipedia refuses the studio without it. When it refuses, "
        "factual scripts wait for you.", "#/research")
    usage = shutil.disk_usage(settings.data_dir)
    free = usage.free / 1024**3
    add("disk", "ok" if free > 10 else ("warn" if free > 3 else "fail"), f"{free:.1f} GB free on the data drive.", "#/system")
    budget_ok = settings.free_only and settings.daily_ai_budget_usd <= 0
    add("budget", "ok" if budget_ok else "warn",
        "Free-only: FREE_ONLY=true and DAILY_AI_BUDGET_USD=0 (no paid AI is called)." if budget_ok else
        "FREE_ONLY is off or a budget is set. The agent still only uses free providers; nothing is purchased.")
    add("paid", "ok" if not settings.paid_boost_enabled else "warn",
        "Paid promotion off (never spends money)." if not settings.paid_boost_enabled else "PAID_BOOST_ENABLED=true: plans only; you pay in the official ads tool.")
    auto = settings.auto_publish_enabled and not settings.require_publish_approval
    add("publishing", "ok", "Every post waits for your approval." if not (auto and cfg.mode == "autonomous") else
        f"Autonomous publishing allowed for {len(cfg.auto_publish_account_ids)} account(s); TikTok and anything with a rights, Khmer or "
        "fact-check issue still waits for you.")
    if cfg.mode == "autonomous" and not auto:
        add("autonomous", "warn", "Autonomous mode is selected but AUTO_PUBLISH_ENABLED=false or REQUIRE_PUBLISH_APPROVAL=true in .env: "
            "posts will wait for approval (assisted behaviour).")
    if "km" in cfg.langs and settings.require_khmer_review:
        add("khmer_review", "ok", "Khmer videos need your Language check approval before they can be published.", "#/language")
    m = money.center(settings)
    known = sum(1 for p in m.get("programs", []) for r in p.get("checks", []) if r.get("status") != "unknown")
    add("monetization", "ok" if known else "warn", "Monetization numbers entered." if known else
        "No monetization numbers yet (Monetization Center): eligibility stays unknown, never assumed.", "#/money")
    from . import agent

    ast = agent.state(settings)
    add("agent_state", "ok" if ast["mode"] == "running" else "warn",
        f"Global agent state: {ast['mode']}" + (f" ({ast['reason']})" if ast["reason"] else ""), "#/master")
    return {"ok": not any(c["status"] == "fail" for c in checks), "checks": checks, "config": cfg.model_dump()}


# ------------------------------------------------------------------ runs and tasks
def _local_now(settings: Settings) -> datetime:
    from .scheduler import tz

    return datetime.now(tz(settings))


def target_day(settings: Settings, cfg: MasterConfig, now: datetime | None = None) -> tuple[date, list[str]]:
    """Today if a slot is still far enough ahead, else tomorrow. Returns (day, slot times to plan)."""
    now = now or _local_now(settings)
    lead = now + timedelta(minutes=LEAD_MIN)
    times = cfg.times[: cfg.daily_target]
    today_left = [t for t in times if datetime.strptime(t, "%H:%M").time() >= lead.time() and lead.date() == now.date()]
    if today_left:
        return now.date(), today_left
    return now.date() + timedelta(days=1), times


def get_run(settings: Settings, rid: str) -> dict | None:
    with session(settings) as c:
        r = c.execute("SELECT * FROM agent_runs WHERE id=?", (rid,)).fetchone()
        if not r:
            return None
        tasks = [dict(t) | {"output": json.loads(t["output"] or "{}")} for t in
                 c.execute("SELECT * FROM agent_tasks WHERE run_id=? ORDER BY seq", (rid,)).fetchall()]
    return dict(r) | {"config": json.loads(r["config"] or "{}"), "tasks": tasks}


def runs(settings: Settings, limit: int = 30) -> list[dict]:
    with session(settings) as c:
        return [dict(r) | {"config": json.loads(r["config"] or "{}")} for r in
                c.execute("SELECT * FROM agent_runs ORDER BY day DESC LIMIT ?", (limit,))]


def _add_task(c, run_id: str, key: str, seq: int, agent: str, kind: str, *, item_id: str = "", after: str = "",  # type: ignore[no-untyped-def]
              max_attempts: int = 3) -> None:
    now = time.time()
    c.execute("INSERT OR IGNORE INTO agent_tasks (id, run_id, key, seq, agent, kind, item_id, after, max_attempts, created_at, updated_at) "
              "VALUES (?,?,?,?,?,?,?,?,?,?,?)", (uuid.uuid4().hex, run_id, key, seq, agent, kind, item_id, after, max_attempts, now, now))


def start_run(settings: Settings, cfg: MasterConfig | None = None, now: datetime | None = None) -> dict | None:
    """Create the run for the next day that still has slots (idempotent: one run per day)."""
    cfg = cfg or config(settings)
    day, slots = target_day(settings, cfg, now)
    rid = uuid.uuid4().hex
    ts = time.time()
    with session(settings) as c, immediate(c):
        if c.execute("SELECT 1 FROM agent_runs WHERE day=?", (day.isoformat(),)).fetchone():
            return None
        c.execute("INSERT INTO agent_runs (id, day, status, config, message, created_at, updated_at) VALUES (?,?,?,?,?,?,?)",
                  (rid, day.isoformat(), "running", json.dumps(cfg.model_dump() | {"slots": slots}), f"Planning {len(slots)} video(s)", ts, ts))
        _add_task(c, rid, "analyze", 10, "strategy", "analyze")
        _add_task(c, rid, "research", 20, "research", "research", after="analyze")
        _add_task(c, rid, "plan", 30, "strategy", "plan", after="research")
        _add_task(c, rid, "report", 9000, "reporter", "report", after="plan")
    decide(settings, "system", "run_created", f"Daily run for {day.isoformat()} ({len(slots)} slot(s): {', '.join(slots)}; mode {cfg.mode})",
           {"slots": slots}, run_id=rid)
    return get_run(settings, rid)


def _recover(settings: Settings) -> int:
    """Tasks left 'running' by a crash/restart go back to pending (attempt already counted)."""
    with session(settings) as c:
        return c.execute("UPDATE agent_tasks SET status='pending', error='Interrupted (restart); retried', updated_at=? "
                         "WHERE status='running' AND started_at < ?", (time.time(), time.time() - STALE_RUNNING_S)).rowcount


def _claim(settings: Settings, now: float) -> dict | None:
    with session(settings) as c, immediate(c):
        rows = c.execute("SELECT t.* FROM agent_tasks t JOIN agent_runs r ON r.id=t.run_id WHERE r.status='running' "
                         "AND t.status IN ('pending','waiting') AND t.next_at<=? ORDER BY r.day, t.seq LIMIT 50", (now,)).fetchall()
        for t in rows:
            if t["after"]:
                dep = c.execute("SELECT status FROM agent_tasks WHERE run_id=? AND key=?", (t["run_id"], t["after"])).fetchone()
                if not dep or dep["status"] not in ("done",):
                    if dep and dep["status"] in ("failed", "skipped", "cancelled"):
                        c.execute("UPDATE agent_tasks SET status='skipped', error=?, updated_at=? WHERE id=?",
                                  (f"Skipped: '{t['after']}' {dep['status']}", now, t["id"]))
                    continue
            if t["kind"] == "report" and c.execute(
                    "SELECT 1 FROM agent_tasks WHERE run_id=? AND kind!='report' AND status IN ('pending','running','waiting')",
                    (t["run_id"],)).fetchone():
                continue  # the report waits until everything else of the day has finished
            n = c.execute("UPDATE agent_tasks SET status='running', attempts=attempts+?, started_at=?, updated_at=? "
                          "WHERE id=? AND status IN ('pending','waiting')", (0 if t["status"] == "waiting" else 1, now, now, t["id"])).rowcount
            if n:
                return dict(t) | {"attempts": t["attempts"] + (0 if t["status"] == "waiting" else 1)}
    return None


def _finish(settings: Settings, t: dict, status: str, output: dict | None = None, error: str = "", next_at: float = 0) -> None:
    now = time.time()
    with session(settings) as c:
        c.execute("UPDATE agent_tasks SET status=?, output=?, error=?, next_at=?, finished_at=?, updated_at=? WHERE id=?",
                  (status, json.dumps(output or {}, ensure_ascii=False, default=str)[:20000], error[:500], next_at,
                   now if status in ("done", "failed", "skipped", "cancelled") else None, now, t["id"]))


class Wait(Exception):  # noqa: N818 - control flow: check again later
    def __init__(self, msg: str, after_s: float = WAIT_POLL_S):
        super().__init__(msg)
        self.after_s = after_s


class Skip(Exception):  # noqa: N818 - deliberate decision not to continue this item
    def __init__(self, msg: str, item_status: str = "skipped"):
        super().__init__(msg)
        self.item_status = item_status  # e.g. "needs_script" / "scripted": the item waits for you, it is not dropped


def tick(settings: Settings, now: float | None = None) -> dict:
    """Called by the worker's background loop. Creates the daily run and processes up to a few tasks."""
    from . import agent

    now = now or time.time()
    cfg = config(settings)
    st = agent.state(settings)["mode"]
    out = {"mode": st, "enabled": cfg.enabled, "processed": 0, "created": None}
    if not cfg.enabled or st == "stopped":
        return out
    _recover(settings)
    if st == "running":
        r = start_run(settings, cfg)
        out["created"] = r["day"] if r else None
    for _ in range(MAX_PER_TICK):
        t = _claim(settings, now)
        if not t:
            break
        if st == "paused" and t["kind"] not in ("render", "report"):
            _finish(settings, t, "pending", error="Paused", next_at=now + 60)  # paused: only finish renders already started
            break
        run_task(settings, t)
        out["processed"] += 1
    _close_runs(settings)
    return out


def run_task(settings: Settings, t: dict) -> None:
    run = get_run(settings, t["run_id"]) or {}
    cfg = MasterConfig.model_validate({k: v for k, v in run.get("config", {}).items() if k != "slots"}) if run else config(settings)
    fn = HANDLERS[t["kind"]]
    try:
        res = fn(settings, run, cfg, t)
        _finish(settings, t, "done", res)
    except Wait as w:  # keep what the task stored so far (render job id, "released" flag)
        prev = json.loads(_task_row(settings, t["id"]).get("output") or "{}")
        _finish(settings, t, "waiting", prev | {"waiting": str(w)}, next_at=time.time() + w.after_s)
    except Skip as s:
        _finish(settings, t, "skipped", error=str(s))
        decide(settings, t["agent"], "skip", str(s), run_id=t["run_id"], item_id=t["item_id"])
        _item_status(settings, t["item_id"], s.item_status, str(s))
    except Exception as e:  # noqa: BLE001 - a provider/IO error: retry with backoff, then give up visibly
        msg = f"{e.__class__.__name__}: {str(e)[:300]}"
        if t["attempts"] < t["max_attempts"]:
            _finish(settings, t, "pending", error=msg, next_at=time.time() + 60 * 2 ** t["attempts"])
        else:
            _finish(settings, t, "failed", error=msg)
            decide(settings, t["agent"], "failed", f"{t['kind']} failed after {t['attempts']} attempt(s): {msg}", run_id=t["run_id"], item_id=t["item_id"])
            notify(settings, f"task-failed:{t['id']}", "error", f"Agent task failed: {t['kind']}", msg, "#/master")
            _item_status(settings, t["item_id"], "failed", msg)
        log.warning("master task %s %s: %s", t["kind"], t["key"], msg)


def _item_status(settings: Settings, item_id: str, status: str, note: str = "") -> None:  # noqa: ARG001 - note kept in decisions
    if not item_id:
        return
    with session(settings) as c:
        c.execute("UPDATE plan_items SET status=?, updated_at=? WHERE id=? AND status NOT IN ('published')", (status, time.time(), item_id))


def _close_runs(settings: Settings) -> None:
    with session(settings) as c:
        for r in c.execute("SELECT id FROM agent_runs WHERE status='running'").fetchall():
            left = c.execute("SELECT COUNT(*) FROM agent_tasks WHERE run_id=? AND status IN ('pending','running','waiting')", (r["id"],)).fetchone()[0]
            if not left:
                c.execute("UPDATE agent_runs SET status='finished', message='All tasks finished', updated_at=? WHERE id=?", (time.time(), r["id"]))


# ------------------------------------------------------------------ handlers (the specialized agents)
def _analyze(settings: Settings, run: dict, cfg: MasterConfig, t: dict) -> dict:
    """Strategy: real performance by category/language/length/time. Orders categories; never invents numbers."""
    from .assistant import growth

    s = growth.summary(settings)
    order = list(cfg.categories)
    with session(settings) as c:
        cat_of = {r["job_id"]: r["category"] for r in c.execute("SELECT job_id, category FROM content_topics WHERE job_id IS NOT NULL")}
    views: dict[str, list[float]] = {}
    for p in growth.posts(settings):
        v = (p["metrics"] or {}).get("views")
        if v is not None and cat_of.get(p["job_id"]):
            views.setdefault(cat_of[p["job_id"]], []).append(float(v))
    by_cat = {k: {"posts": len(v), "avg": sum(v) / len(v)} for k, v in views.items()}
    measurable = [c for c in order if by_cat.get(c, {}).get("posts", 0) >= growth.MIN_POSTS_PER_GROUP]
    note = "Not enough published posts with official metrics to rank topics yet; using your category order."
    if len(measurable) >= 2:
        order = sorted(order, key=lambda c: -by_cat.get(c, {}).get("avg", 0) if c in measurable else 0)
        note = "Categories ordered by average official views per post: " + ", ".join(
            f"{c} ({by_cat[c]['avg']:.0f})" if c in measurable else f"{c} (not enough data)" for c in order)
    top = [{"title": p["title"], "views": p["metrics"].get("views"), "platform": p["platform"]} for p in s.get("top_by_views", [])[:3]
           if p["metrics"].get("views")]
    decide(settings, "strategy", "analyze", note, {"top": top, "posts_measured": s.get("with_metrics"), "by_category": by_cat,
                                                   "by_language": s.get("by_language")}, run_id=run["id"])
    return {"categories": order, "top": top, "note": note, "by_category": by_cat}


def _research(settings: Settings, run: dict, cfg: MasterConfig, t: dict) -> dict:
    """Research: what people read today (Wikimedia, free). Failure is not fatal: the planner still uses unused topics."""
    from .assistant import research
    from .providers import ProviderError

    if not cfg.research:
        return {"skipped": "research off"}
    found: dict = {}
    for lg in cfg.langs:
        try:
            d = research.discover(settings, lg)
            found[lg] = [{"title": x.get("title"), "views": x.get("views")} for x in (d["data"].get("wikipedia_top") or [])[:10]]
        except ProviderError as e:
            found[lg] = {"error": str(e)[:200]}
    decide(settings, "research", "discover", "Looked up today's most-read articles (Wikimedia, sources stored in Content research)",
           found, run_id=run["id"])
    return {"discover": found}


def _plan(settings: Settings, run: dict, cfg: MasterConfig, t: dict) -> dict:
    """Strategy: create the day's plan (planner) for the slots, then the per-item tasks."""
    from .assistant import planner

    analyze = _task_output(settings, run["id"], "analyze")
    slots = run.get("config", {}).get("slots") or cfg.times[: cfg.daily_target]
    room = _room_today(settings, cfg)
    slots = slots[:room]
    if not slots:
        raise Skip(f"Daily video limit reached (DAILY_VIDEO_LIMIT={settings.daily_video_limit}); nothing planned")
    plan = planner.create(settings, planner.PlanIn(name=f"Agent {run['day']}", start=run["day"], days=1, per_day=len(slots),
                                                   categories=analyze.get("categories") or cfg.categories, custom_topics=cfg.custom_topics,
                                                   langs=cfg.langs, platforms=cfg.platforms, seconds=cfg.seconds, use_llm=cfg.use_llm,
                                                   research=cfg.research))
    items = plan["items"]
    with session(settings) as c, immediate(c):
        c.execute("UPDATE agent_runs SET plan_id=?, message=?, updated_at=? WHERE id=?",
                  (plan["id"], f"{len(items)} video(s) planned", time.time(), run["id"]))
        for i, it in enumerate(items):
            slot = slots[i % len(slots)]
            c.execute("UPDATE plan_items SET time=? WHERE id=?", (slot, it["id"]))
            base = 100 + i * 10
            k = f"item{i}"
            steps = [("script", "script"), ("factcheck", "factcheck"), ("render", "video"), ("review", "quality"),
                     ("metadata", "marketing"), ("queue", "publishing")]
            prev = ""
            for j, (kind, agent) in enumerate(steps):
                key = f"{k}:{kind}"
                _add_task(c, run["id"], key, base * 10 + j, agent, kind, item_id=it["id"], after=prev,
                          max_attempts=1 if kind == "render" else 3)
                prev = key
    dups = [it["topic"] for it in items if it.get("duplicate_of")]
    decide(settings, "strategy", "plan", f"Planned {len(items)} original video(s) for {run['day']}: " + "; ".join(i["topic"] for i in items),
           {"plan_id": plan["id"], "duplicates_flagged": dups, "slots": slots}, run_id=run["id"])
    return {"plan_id": plan["id"], "items": [i["id"] for i in items]}


def _room_today(settings: Settings, cfg: MasterConfig, own: str = "") -> int:
    """Videos still allowed today under DAILY_VIDEO_LIMIT, counting scheduler and agent renders together. ``own``: the asking
    render task, which is already marked running and must not count itself."""
    from .scheduler import _generated_today

    limit = settings.daily_video_limit or 99
    start = _local_now(settings).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    with session(settings) as c:
        sched = _generated_today(c, settings)
        mine = c.execute("SELECT COUNT(*) FROM agent_tasks WHERE kind='render' AND status IN ('done','waiting','running') AND started_at>=? AND id<>?",
                         (start, own)).fetchone()[0]
    from . import capacity

    # one heavy job at a time: never plan more than fits before midnight, with a margin for other work
    left = (start + 86400 - _local_now(settings).timestamp()) / 60
    fits = int(left * 0.7 // max(0.5, capacity.reel(settings)["pc_minutes"]))
    return max(0, min(cfg.daily_target, limit - sched - mine, fits))


def _task_output(settings: Settings, run_id: str, key: str) -> dict:
    with session(settings) as c:
        r = c.execute("SELECT output FROM agent_tasks WHERE run_id=? AND key=?", (run_id, key)).fetchone()
    return json.loads(r["output"]) if r and r["output"] else {}


def _item(settings: Settings, t: dict) -> dict:
    from .assistant import planner

    it = planner.item(settings, t["item_id"])
    if not it:
        raise Skip("The plan item was deleted")
    if it["status"] in ("skipped", "cancelled"):
        raise Skip(f"Item {it['status']}")
    return it


SCRIPT_WAIT_S = 900
SCRIPT_TRIES = 12  # three hours without Gemini: the owner is asked


def _script(settings: Settings, run: dict, cfg: MasterConfig, t: dict) -> dict:
    from .assistant import planner
    from .providers import ProviderError

    it = _item(settings, t)
    out = _out(settings, t)
    if out.get("asked"):  # waiting for your correction: go on as soon as you saved the script or approved it
        if it["status"] == "needs_script" and time.time() - out["asked"] < 3 * 86400:
            raise Wait(out.get("why") or "Waiting for your correction of the script", after_s=300)
        if it["status"] == "needs_script":
            raise Skip(f"'{it['topic']}': the script was not corrected within three days", "needs_script")
        decide(settings, "script", "script", f"You corrected the script for '{it['topic']}'", run_id=run["id"], item_id=it["id"])
        return {"chars": len(it["script"]), "source": "owner"}
    fresh = not it.get("script")  # a script you wrote yourself is never replaced or held
    if fresh:
        try:
            it = planner.prepare(settings, it["id"], use_llm=cfg.use_llm, wait=it["lang"] == "km" and cfg.use_llm)
            if cfg.use_llm and it["lang"] == "km" and _bad_khmer(it):  # already corrected once: one new script is the last try
                decide(settings, "script", "rewrite", f"Script for '{it['topic']}' failed the Khmer check ({_bad_khmer(it)}): written again",
                       run_id=run["id"], item_id=it["id"])
                it = planner.prepare(settings, it["id"], use_llm=True, wait=True)
        except ProviderError as e:
            n = int(out.get("tries") or 0) + 1
            if n < SCRIPT_TRIES:
                _keep(settings, t, {"tries": n})
                raise Wait(f"The text AI for Khmer cannot answer now ({str(e)[:140]}); trying again", after_s=SCRIPT_WAIT_S) from e
            _ask_owner(settings, t, it, "The text AI for Khmer did not answer for three hours. Write the script yourself.")
    src = (it.get("storyboard") or {}).get("source", "")
    warns = (it.get("storyboard") or {}).get("warnings") or []
    if src == "template":
        raise Skip(f"No real script for '{it['topic']}' (text AI unavailable, no source): not making a generic filler video")
    if src == "manual" and any("Wikipedia source" in w for w in warns):
        notify(settings, f"needs-script:{it['id']}", "warn", "Script needs your rewrite",
               f"'{it['topic']}': text AI was unavailable, so the script was copied from the Wikipedia source. Rewrite it in the "
               "Content planner, then press Make reel.", "#/planner")
        raise Skip(f"'{it['topic']}': script copied from the source (text AI unavailable) — waits for your rewrite", "needs_script")
    if fresh and it["lang"] == "km" and (why := _bad_khmer(it)):
        _ask_owner(settings, t, it, why)
    decide(settings, "script", "script", f"Script ready for '{it['topic']}' ({len(it['script'])} characters, {src or 'AI'})",
           {"hook": it.get("hook")}, run_id=run["id"], item_id=it["id"])
    return {"chars": len(it["script"]), "source": src}


def _out(settings: Settings, t: dict) -> dict:
    return json.loads(_task_row(settings, t["id"]).get("output") or "{}")


def _keep(settings: Settings, t: dict, changes: dict) -> None:
    with session(settings) as c:
        c.execute("UPDATE agent_tasks SET output=? WHERE id=?", (json.dumps(_out(settings, t) | changes, ensure_ascii=False), t["id"]))


def _bad_khmer(it: dict) -> str:
    """Why this AI-written Khmer may not go on by itself ("" = it passed the quality director)."""
    from . import khmer_quality

    q = it.get("quality") or khmer_quality.rules(it.get("script") or "") | {"status": "unchecked", "note": "Meaning and grammar were not checked."}
    return "" if q.get("status") == "pass" else khmer_quality.summary(q) or "not checked"


def _ask_owner(settings: Settings, t: dict, it: dict, why: str) -> None:
    """The script waits in the Content planner; saving a correction (or approving the text) lets the video go on."""
    why = why[:400]
    _item_status(settings, it["id"], "needs_script")
    _keep(settings, t, {"asked": time.time(), "why": f"Waiting for your correction: {why}"})
    notify(settings, f"needs-script:{it['id']}", "warn", "Khmer script needs your correction",
           f"'{it['topic']}': {why} Correct or approve it in the Content planner; the video then goes on by itself.", "#/planner")
    decide(settings, "script", "needs_owner", f"'{it['topic']}': {why}", run_id=t["run_id"], item_id=it["id"])
    raise Wait(f"Waiting for your correction: {why}", after_s=300)


def _factcheck(settings: Settings, run: dict, cfg: MasterConfig, t: dict) -> dict:
    from . import khmer_quality
    from .assistant import planner, research
    from .providers import ProviderError, llm

    it = _item(settings, t)
    if it["category"] in planner.FICTION:
        decide(settings, "factcheck", "fiction", f"'{it['topic']}' is an original story: there are no facts to check", run_id=run["id"], item_id=it["id"])
        return {"available": True, "fiction": True, "counts": {}, "support": None}
    try:
        if llm.order(settings)[0] == "gemini":
            v = research.check_claims(settings, it["script"], it["lang"], it.get("sources"), it["topic"])
        else:
            v = research.verify(settings, it["script"], it["lang"])
    except ProviderError as e:
        decide(settings, "factcheck", "unavailable", f"Fact check unavailable for '{it['topic']}': {e}", run_id=run["id"], item_id=it["id"])
        return {"available": False, "error": str(e)[:200]}
    claims = v["data"].get("claims", [])
    bad = [x for x in claims if x.get("status") in ("contradicted", "not_found")]
    if v["data"].get("method") == "sources" and bad and cfg.use_llm and it.get("ai_script") == it["script"]:  # never your own words
        try:
            new = research.without_unproven(settings, it["script"], it["lang"], bad)
            if new and it["lang"] == "km":
                q = khmer_quality.improve(settings, new, it["topic"])
                new = q["text"] if q["status"] == "pass" else ""
            again = research.check_claims(settings, new, it["lang"], it.get("sources"), it["topic"]) if new else v
            left = [x for x in again["data"]["claims"] if x["status"] in ("contradicted", "not_found")]
            if new and len(left) < len(bad):
                planner.rewrite(settings, it["id"], new)
                decide(settings, "factcheck", "corrected", f"'{it['topic']}': {len(bad) - len(left)} statements without proof were corrected or removed",
                       {"before": [x["claim"] for x in bad][:5]}, run_id=run["id"], item_id=it["id"])
                claims, v = again["data"]["claims"], again
        except ProviderError as e:
            log.info("Fact correction not possible: %s", e)
    counts: dict[str, int] = {}
    for x in claims:
        counts[x.get("status", "?")] = counts.get(x.get("status", "?"), 0) + 1
    facts = [x for x in claims if x.get("status") not in ("opinion", "fiction")]
    support = (counts.get("supported", 0) / len(facts)) if facts else None
    decide(settings, "factcheck", "verify", f"'{it['topic']}': {counts or 'no checkable claims'} (evidence from Wikipedia, not proof)",
           {"counts": counts}, run_id=run["id"], item_id=it["id"])
    return {"available": True, "counts": counts, "support": support, "contradicted": [str(x.get("claim", ""))[:200] for x in facts if x["status"] == "contradicted"][:5],
            "unverified": [str(x.get("claim", ""))[:200] for x in facts if x["status"] == "not_found"][:5], "strict": v["data"].get("method") == "sources"}


def _render(settings: Settings, run: dict, cfg: MasterConfig, t: dict) -> dict:
    from .assistant import planner
    from .repository import JobRepo

    it = _item(settings, t)
    out = json.loads(_task_row(settings, t["id"]).get("output") or "{}")
    job_id = out.get("job_id") or it.get("job_id")
    if not job_id:
        if cfg.mode == "manual":
            notify(settings, f"manual-video:{it['id']}", "info", "Video waiting for you (manual mode)",
                   f"'{it['topic']}' is scripted. Check it and press Make reel in the Content planner.", "#/planner")
            raise Skip("Manual mode: the video is made when you press Make reel", "scripted")
        if _room_today(settings, cfg, t["id"]) <= 0:
            raise Skip(f"Daily video limit reached (DAILY_VIDEO_LIMIT={settings.daily_video_limit})")
        over = {"options": {"export": cfg.export}} if cfg.export != "standard" else None
        try:
            it = planner.make_reel(settings, it["id"], over)
        except ValueError:
            it = planner.make_reel(settings, it["id"])
        job_id = it["job_id"]
        _finish(settings, t, "running", {"job_id": job_id})
        decide(settings, "video", "render", f"Rendering '{it['topic']}' (job {job_id[:8]})", {"job_id": job_id}, run_id=run["id"], item_id=it["id"])
        from . import approvals

        approvals.track(settings, job_id, "reel.mp4", approvals.GENERATING, source="agent", plan_item_id=it["id"])
    job = JobRepo(settings).get(job_id)
    if not job:
        raise RuntimeError("The render job was deleted")
    if job["status"] in ("queued", "running"):
        with session(settings) as c:
            c.execute("UPDATE agent_tasks SET output=? WHERE id=?", (json.dumps({"job_id": job_id}), t["id"]))
        raise Wait(f"Rendering ({int(job.get('progress') or 0)} %)")
    if job["status"] != "done":
        raise RuntimeError(f"Render {job['status']}: {job.get('message', '')[:200]}")
    _item_status(settings, it["id"], "rendered")
    return {"job_id": job_id}


def _task_row(settings: Settings, tid: str) -> dict:
    with session(settings) as c:
        r = c.execute("SELECT * FROM agent_tasks WHERE id=?", (tid,)).fetchone()
    return dict(r) if r else {}


def _job_of(settings: Settings, run: dict, t: dict) -> dict:
    from .repository import JobRepo

    jid = _task_output(settings, run["id"], t["key"].split(":")[0] + ":render").get("job_id")
    job = JobRepo(settings).get(jid) if jid else None
    if not job or job["status"] != "done":
        raise Skip("No finished video for this item")
    return job


def _review(settings: Settings, run: dict, cfg: MasterConfig, t: dict) -> dict:
    """Quality + copyright: the same gate as scheduled videos plus the measured technical review."""
    from . import agent

    it = _item(settings, t)
    job = _job_of(settings, run, t)
    if job["status"] in ("queued", "running"):  # an automatic repair is re-rendering it
        raise Wait(f"Re-rendering after a quality problem ({int(job.get('progress') or 0)} %)", after_s=60)
    if job["status"] != "done":
        raise RuntimeError(f"Re-render {job['status']}: {job.get('message', '')[:200]}")
    released = bool(json.loads(_task_row(settings, t["id"]).get("output") or "{}").get("released"))
    from . import approvals, qc

    approvals.track(settings, job["id"], "reel.mp4", approvals.QUALITY_REVIEW, source="agent", plan_item_id=it["id"])
    hold = [] if released else agent.gate(settings, job)
    fc = _task_output(settings, run["id"], t["key"].split(":")[0] + ":factcheck")
    if not released and fc.get("support") == 0:
        n = sum(v for k, v in (fc.get("counts") or {}).items() if k not in ("opinion", "fiction"))
        hold.append(f"Fact check found no Wikipedia evidence for any of its {n} statements; check the script before posting")
    elif not released and fc.get("contradicted"):
        hold.append("Wikipedia says something different: " + "; ".join(fc["contradicted"]))
    elif not released and fc.get("strict") and fc.get("unverified"):
        hold.append("Not verified, check before posting: " + "; ".join(fc["unverified"]))
    elif not released and fc.get("available") is False:
        hold.append("The fact check could not run; check the statements yourself")
    tech: dict = {}
    try:
        rep = qc.auto_repair(settings, job["id"], "reel.mp4", require_title=False)  # metadata is written in the next step
        q = rep["qc"]
        tech = {"verdict": q["verdict"], "failed": q["failed"], "repairs": rep["done"], "state": rep["state"]}
        if rep["done"]:
            decide(settings, "quality", "repair", f"Repaired '{it['topic']}': " + "; ".join(rep["done"]), tech, run_id=run["id"], item_id=it["id"])
        if rep["state"] == "rendering":
            decide(settings, "quality", "repair", f"Re-rendering '{it['topic']}': " + "; ".join(q["failed"])[:300], tech, run_id=run["id"], item_id=it["id"])
            raise Wait("Re-rendering to fix: " + "; ".join(q["failed"])[:200], after_s=60)
        if q["verdict"] == "fail":  # never released past a failed objective check
            n = qc.attempts(settings, job["id"])
            hold.append(f"Quality control failed after {n} automatic repair(s): " + "; ".join(q["failed"]))
    except qc.QCError as e:  # a file that cannot be inspected must not pass
        hold.append(f"Quality inspection failed: {str(e)[:200]}")
    if hold:
        _item_status(settings, it["id"], "held")
        notify(settings, f"held:{it['id']}", "warn", "Video held for your review", f"'{it['topic']}': " + "; ".join(hold), "#/master")
        decide(settings, "quality", "hold", f"Held '{it['topic']}': " + "; ".join(hold), {"technical": tech}, run_id=run["id"], item_id=it["id"])
        raise Wait("Held for your review: " + "; ".join(hold)[:300], after_s=3600)
    decide(settings, "quality", "pass", f"'{it['topic']}' passed quality and rights checks" + (" (released by you)" if released else ""),
           {"technical": tech}, run_id=run["id"], item_id=it["id"])
    return {"technical": tech, "released": released}


def _metadata(settings: Settings, run: dict, cfg: MasterConfig, t: dict) -> dict:
    from . import channels, topics
    from .assistant import metadata

    it = _item(settings, t)
    job = _job_of(settings, run, t)
    meta = topics.metadata(settings, it["topic"], it.get("script", ""), it["lang"], use_llm=cfg.use_llm)
    existing = metadata.load(settings, job["id"], "reel.mp4") or {}
    if not existing.get("title"):  # never overwrite text you edited on the Assistant page
        texts = {p: channels.post_text(settings, p, meta["description"], "")[0] for p in ("youtube", "facebook", "tiktok")}
        tags = meta["hashtags"]
        for p in it["platforms"]:
            tags = channels.post_text(settings, p, "", tags)[1]
        metadata.save(settings, job["id"], "reel.mp4", {"title": meta["title"], "lang": it["lang"], "descriptions": texts, "hashtags": tags,
                                                        "ai_disclosure": True})
    decide(settings, "marketing", "metadata", f"Title for '{it['topic']}': {meta['title']} ({meta['source']})", meta, run_id=run["id"], item_id=it["id"])
    return meta


def _queue(settings: Settings, run: dict, cfg: MasterConfig, t: dict) -> dict:
    from . import approvals
    from .assistant import metadata
    from .publish import PublishError, accounts, service

    it = _item(settings, t)
    job = _job_of(settings, run, t)
    meta = metadata.load(settings, job["id"], "reel.mp4") or {}
    # Account permissions are read live, not from the day's snapshot: an account you allow later in the day is used,
    # and one you remove (or take out of autonomous publishing) stops getting posts at once.
    live = config(settings)
    cfg = cfg.model_copy(update={"account_ids": live.account_ids, "auto_publish_account_ids": live.auto_publish_account_ids, "mode": live.mode})
    fc = _task_output(settings, run["id"], t["key"].split(":")[0] + ":factcheck")
    # a check that could not run proves nothing: such a video is never approved automatically
    weak_facts = fc.get("available") is False or (fc.get("support") is not None and fc["support"] < cfg.min_fact_support)
    unread_khmer = it["lang"] == "km" and (it.get("storyboard") or {}).get("source") == "ollama"  # small local models write nonsense Khmer
    accs = [a for a in accounts.for_language(accounts.list_accounts(settings), it["lang"])
            if a["id"] in cfg.account_ids and a["status"] == "connected" and a["platform"] in it["platforms"]
            and (not a.get("langs") or it["lang"] in a.get("langs", []))]
    if not accs:
        _item_status(settings, it["id"], "ready")
        notify(settings, f"ready-manual:{it['id']}", "info", "Video ready (no allowed account)",
               f"'{it['topic']}' is ready. Allow an account for the agent or download the posting kit.", "#/assistant")
        decide(settings, "publishing", "no_account", f"'{it['topic']}' ready; no allowed connected account for {it['lang']}/{it['platforms']}",
               run_id=run["id"], item_id=it["id"])
        from . import approvals

        req = approvals.open_request(settings, job["id"], "reel.mp4", [], source="agent", plan_item_id=it["id"], actor="agent")
        approvals.announce(settings, req["id"])  # Telegram: video + metadata for posting by hand
        return {"posts": []}
    slot = datetime.strptime(f"{it['day']} {it['time'] or cfg.times[0]}", "%Y-%m-%d %H:%M")
    from .scheduler import tz

    when = max(slot.replace(tzinfo=tz(settings)).timestamp(), time.time() + 120)
    posts, notes = [], []
    for a in accs:
        auto = (cfg.mode == "autonomous" and a["id"] in cfg.auto_publish_account_ids and settings.auto_publish_enabled
                and not settings.require_publish_approval and a["platform"] != "tiktok" and not weak_facts and not unread_khmer)
        desc = (meta.get("descriptions") or {}).get(a["platform"], "")
        opts: dict = {"ai_generated": True}
        if a["platform"] == "tiktok":
            opts["tiktok_mode"] = "inbox"  # draft to the TikTok inbox: you finish the post in TikTok (per-post consent)
        try:
            pj, created = service.create(settings, video_job_id=job["id"], account_id=a["id"], title=meta.get("title") or it["topic"],
                                         description=desc, hashtags=meta.get("hashtags", ""),
                                         privacy=approvals.default_privacy(a["platform"], cfg.privacy), options=opts, scheduled_at=when,
                                         approve=auto, require_approval=not auto, actor="policy:agent" if auto else "agent",
                                         source="agent", plan_item_id=it["id"])
            posts.append({"id": pj["id"], "platform": a["platform"], "status": pj["status"], "created": created})
        except PublishError as e:
            notes.append(f"{a['platform']}: {str(e)[:200]}")
    waiting = [p for p in posts if p["status"] == "awaiting_approval"]
    _item_status(settings, it["id"], "queued" if posts else "ready")
    if waiting:
        notify(settings, f"approve:{it['id']}", "info", "Posts waiting for your approval",
               f"'{it['topic']}': {len(waiting)} post(s) in Auto Publisher.", "#/publisher")
    decide(settings, "publishing", "queue", f"'{it['topic']}': {len(posts)} post(s) prepared ({len(waiting)} waiting for approval)"
           + (f"; problems: {' | '.join(notes)}" if notes else ""), {"posts": posts, "notes": notes, "weak_facts": weak_facts},
           run_id=run["id"], item_id=it["id"])
    if notes and not posts:
        raise RuntimeError("; ".join(notes))
    return {"posts": posts, "notes": notes}


def _report(settings: Settings, run: dict, cfg: MasterConfig, t: dict) -> dict:
    rep = build_daily_report(settings, run["day"])
    notify(settings, f"report:{run['day']}", "info", f"Daily report {run['day']}",
           f"{rep['videos']['generated']} video(s) made, {rep['posts']['published']} published, "
           f"{rep['posts']['awaiting_approval']} waiting for approval.", "#/reports")
    return {"report_day": run["day"]}


HANDLERS = {"analyze": _analyze, "research": _research, "plan": _plan, "script": _script, "factcheck": _factcheck,
            "render": _render, "review": _review, "metadata": _metadata, "queue": _queue, "report": _report}


# ------------------------------------------------------------------ user actions
def release(settings: Settings, task_id: str) -> dict:
    """You reviewed a held video: continue with metadata + posts (posts still follow the approval rules)."""
    t = _task_row(settings, task_id)
    if not t or t["kind"] != "review" or t["status"] != "waiting":
        raise MasterError("Only a held review can be released")
    with session(settings) as c:
        c.execute("UPDATE agent_tasks SET output=?, next_at=0, updated_at=? WHERE id=?", (json.dumps({"released": True}), time.time(), task_id))
    decide(settings, "quality", "release", "Released by you after review", run_id=t["run_id"], item_id=t["item_id"])
    return _task_row(settings, task_id)


def skip_task(settings: Settings, task_id: str) -> dict:
    t = _task_row(settings, task_id)
    if not t or t["status"] not in ("pending", "waiting"):
        raise MasterError("Only pending or waiting tasks can be skipped")
    _finish(settings, t, "skipped", error="Skipped by you")
    decide(settings, "system", "skip", f"You skipped {t['kind']}", run_id=t["run_id"], item_id=t["item_id"])
    _item_status(settings, t["item_id"], "skipped")
    return _task_row(settings, task_id)


def retry_task(settings: Settings, task_id: str) -> dict:
    """Run a failed task again, or continue a skipped one (e.g. after you rewrote the script or pressed Make reel).
    The tasks after it that were skipped because of it run again too."""
    t = _task_row(settings, task_id)
    if not t or t["status"] not in ("failed", "skipped"):
        raise MasterError("Only failed or skipped tasks can be run again")
    with session(settings) as c:
        c.execute("UPDATE agent_tasks SET status='pending', attempts=0, next_at=0, error='', updated_at=? WHERE id=?", (time.time(), task_id))
        c.execute("UPDATE agent_tasks SET status='pending', error='', updated_at=? WHERE run_id=? AND item_id=? AND status='skipped' "
                  "AND error LIKE 'Skipped: %'", (time.time(), t["run_id"], t["item_id"]))
        c.execute("UPDATE agent_runs SET status='running', updated_at=? WHERE id=?", (time.time(), t["run_id"]))
        # the skip also marked the plan item; left like that, the retried task would be skipped again at once
        c.execute("UPDATE plan_items SET status=CASE WHEN script<>'' THEN 'scripted' ELSE 'planned' END, updated_at=? WHERE id=? AND status='skipped'",
                  (time.time(), t["item_id"]))
    decide(settings, "system", "retry", f"You retried {t['kind']}", run_id=t["run_id"], item_id=t["item_id"])
    return _task_row(settings, task_id)


def on_emergency_stop(settings: Settings) -> dict:
    """Emergency stop: cancel the agent's unfinished renders and pending tasks. Nothing is deleted."""
    from .repository import JobRepo

    repo = JobRepo(settings)
    cancelled = 0
    with session(settings) as c:
        rows = c.execute("SELECT * FROM agent_tasks WHERE status IN ('pending','running','waiting')").fetchall()
    for t in rows:
        jid = json.loads(t["output"] or "{}").get("job_id")
        if t["kind"] == "render" and jid:
            job = repo.get(jid)
            if job and job["status"] in ("queued", "running"):
                repo.request_cancel(jid)
                cancelled += 1
        _finish(settings, dict(t), "cancelled", error="Emergency stop")
    with session(settings) as c:
        c.execute("UPDATE agent_runs SET status='stopped', message='Emergency stop', updated_at=? WHERE status='running'", (time.time(),))
    decide(settings, "system", "emergency_stop", f"Emergency stop: {len(rows)} task(s) cancelled, {cancelled} render(s) cancelled")
    return {"tasks_cancelled": len(rows), "agent_renders_cancelled": cancelled}


def enable(settings: Settings, on: bool) -> dict:
    cfg = config(settings)
    if on:
        r = readiness(settings)
        if not r["ok"]:
            raise MasterError("Cannot start: " + "; ".join(c["detail"] for c in r["checks"] if c["status"] == "fail"))
    cfg.enabled = on
    save_config(settings, cfg, "started" if on else "agent turned off")
    if on:
        from .telegram import outbox

        outbox.safe_notify(settings, f"agent-start:{int(time.time() // 60)}", "agent", f"🤖 AI Master Agent started ({cfg.mode} mode)")
    return config(settings).model_dump()


# ------------------------------------------------------------------ status + reports
def status(settings: Settings) -> dict:
    from . import agent

    cfg = config(settings)
    with session(settings) as c:
        cur = c.execute("SELECT * FROM agent_tasks WHERE status='running' ORDER BY updated_at DESC LIMIT 1").fetchone()
        last = c.execute("SELECT * FROM agent_runs ORDER BY day DESC LIMIT 1").fetchone()
        held = [dict(r) for r in c.execute("SELECT t.*, p.topic FROM agent_tasks t LEFT JOIN plan_items p ON p.id=t.item_id "
                                           "WHERE t.kind='review' AND t.status='waiting' ORDER BY t.updated_at DESC LIMIT 20")]
        failed = [dict(r) for r in c.execute("SELECT t.*, p.topic FROM agent_tasks t LEFT JOIN plan_items p ON p.id=t.item_id "
                                             "WHERE t.status='failed' AND t.updated_at>? ORDER BY t.updated_at DESC LIMIT 20",
                                             (time.time() - 7 * 86400,))]
        unread = c.execute("SELECT COUNT(*) FROM notifications WHERE read_at IS NULL").fetchone()[0]
    run = get_run(settings, last["id"]) if last else None
    items = []
    if run and run.get("plan_id"):
        from .assistant import planner

        p = planner.get(settings, run["plan_id"])
        for it in (p or {}).get("items", []):
            steps = [x for x in run["tasks"] if x["item_id"] == it["id"]]
            items.append({"id": it["id"], "topic": it["topic"], "lang": it["lang"], "time": it["time"], "status": it["status"],
                          "job_id": it.get("job_id"), "steps": [{"id": s["id"], "kind": s["kind"], "agent": s["agent"], "status": s["status"],
                                                                 "error": s["error"], "output": s["output"]} for s in steps]})
    return {"config": cfg.model_dump(), "agent_state": agent.state(settings), "running": cfg.enabled and agent.state(settings)["mode"] == "running",
            "current": dict(cur) if cur else None, "run": {k: v for k, v in (run or {}).items() if k != "tasks"} | (
                {"tasks": [{k: x[k] for k in ("id", "key", "kind", "agent", "status", "error", "attempts")} for x in run["tasks"] if not x["item_id"]]}
                if run else {}), "items": items, "held": held, "failed": failed, "unread": unread,
            "agents": list(AGENTS), "system": system_health(settings)}


def system_health(settings: Settings) -> dict:
    """System agent: disk, worker heartbeat, failed renders (24 h), heavy-model lock. Notifies on problems."""
    from .heavy import holder

    usage = shutil.disk_usage(settings.data_dir)
    free = round(usage.free / 1024**3, 1)
    alive = settings.data_dir / "worker.alive"
    age = None
    try:
        age = round(time.time() - float(alive.read_text().split("\n", 1)[0]), 1) if alive.exists() else None
    except (ValueError, OSError):
        pass
    with session(settings) as c:
        failed = c.execute("SELECT COUNT(*) FROM jobs WHERE status='failed' AND updated_at>?", (time.time() - 86400,)).fetchone()[0]
        reconnect = [dict(r) for r in c.execute("SELECT id, platform, name FROM social_accounts WHERE status='reconnect'")]
    day = _local_now(settings).date().isoformat()
    if free < 5:
        notify(settings, f"disk:{day}", "error" if free < 2 else "warn", "Low disk space", f"{free} GB free on the data drive.", "#/system")
    for a in reconnect:
        notify(settings, f"reconnect:{a['id']}:{day}", "warn", f"Reconnect {a['platform']}", f"{a['name']}: the login expired.", "#/accounts")
    return {"disk_free_gb": free, "worker_last_seen_s": age, "worker_alive": age is not None and age < 60,
            "failed_jobs_24h": failed, "heavy_model": holder(settings) or None, "accounts_to_reconnect": reconnect}


def _day_bounds(settings: Settings, day: str) -> tuple[float, float]:
    from .scheduler import tz

    d = date.fromisoformat(day)
    s = datetime(d.year, d.month, d.day, tzinfo=tz(settings)).timestamp()
    return s, s + 86400


def build_daily_report(settings: Settings, day: str | None = None) -> dict:
    """Facts from the database only: missing data is reported as missing, never as zero."""
    from .assistant import money

    day = day or _local_now(settings).date().isoformat()
    a, b = _day_bounds(settings, day)
    with session(settings) as c:
        made = c.execute("SELECT COUNT(*) FROM jobs WHERE status='done' AND finished_at>=? AND finished_at<?", (a, b)).fetchone()[0]
        failed = c.execute("SELECT COUNT(*) FROM jobs WHERE status='failed' AND updated_at>=? AND updated_at<?", (a, b)).fetchone()[0]
        pub = c.execute("SELECT COUNT(*) FROM publish_jobs WHERE status='published' AND updated_at>=? AND updated_at<?", (a, b)).fetchone()[0]
        pfail = c.execute("SELECT COUNT(*) FROM publish_jobs WHERE status='failed' AND updated_at>=? AND updated_at<?", (a, b)).fetchone()[0]
        waiting = c.execute("SELECT COUNT(*) FROM publish_jobs WHERE status='awaiting_approval'").fetchone()[0]
        held = c.execute("SELECT COUNT(*) FROM agent_tasks WHERE kind='review' AND status='waiting'").fetchone()[0]
        snaps = c.execute("SELECT a.publish_job_id, a.metrics, a.fetched_at, p.title, p.platform FROM analytics a JOIN publish_jobs p "
                          "ON p.id=a.publish_job_id WHERE a.fetched_at<? ORDER BY a.fetched_at", (b,)).fetchall()
        payouts_rows = c.execute("SELECT * FROM payouts WHERE updated_at>=? AND updated_at<?", (a, b)).fetchall()
    latest: dict = {}
    before: dict = {}
    for s in snaps:
        m = json.loads(s["metrics"] or "{}")
        if s["fetched_at"] < a:
            before[s["publish_job_id"]] = m
        latest[s["publish_job_id"]] = (s, m)
    totals: dict = {}
    gains: dict = {}
    best = []
    for pid, (s, m) in latest.items():
        for k in ("views", "likes", "comments", "shares"):
            v = m.get(k)
            if isinstance(v, (int, float)):
                totals[k] = totals.get(k, 0) + v
                if pid in before and isinstance(before[pid].get(k), (int, float)):
                    gains[k] = gains.get(k, 0) + v - before[pid][k]
        if isinstance(m.get("views"), (int, float)):
            best.append({"title": s["title"], "platform": s["platform"], "views": m["views"]})
    best.sort(key=lambda x: -x["views"])
    rev = {c: v["totals"] for c, v in money.summary(settings, money.Filter(start=day, end=day))["currencies"].items()}
    month = {c: v["totals"] for c, v in money.summary(settings, money.Filter(start=day[:8] + "01", end=day))["currencies"].items()}
    nxt = []
    try:
        from .assistant import growth

        nxt = [p["topic"] for p in growth.strategy(settings, (config(settings).categories or ["cambodian_history"])[0],
                                                     config(settings).langs[0], days=1, per_day=6, use_llm=False)["plan"]]
        with session(settings) as c:
            planned = {r[0] for r in c.execute("SELECT topic FROM plan_items")}
        nxt = [x for x in nxt if x not in planned][:3]  # not what is already planned
    except Exception:  # noqa: BLE001 - recommendations are optional
        pass
    rep = {"day": day, "generated_at": time.time(),
           "videos": {"generated": made, "failed": failed, "held_for_review": held},
           "posts": {"published": pub, "failed": pfail, "awaiting_approval": waiting},
           "audience": {"totals_latest": totals or None, "gain_today": gains or None,
                        "note": "Official metrics of your published posts (latest snapshot). Missing = not measured, not zero."},
           "best_videos": best[:5], "revenue_today": rev, "revenue_month": month,
           "payout_updates": [dict(r) for r in payouts_rows],
           "next_topics": nxt, "system": system_health(settings),
           "costs": {"ai_usd": 0.0, "note": "Free-only operation: no paid AI was called by the studio. Other costs = your 'cost' ledger entries."}}
    with session(settings) as c:
        c.execute("INSERT INTO daily_reports (day, data, created_at) VALUES (?,?,?) ON CONFLICT(day) DO UPDATE SET data=excluded.data, "
                  "created_at=excluded.created_at", (day, json.dumps(rep, ensure_ascii=False, default=str), time.time()))
    return rep


def reports(settings: Settings, limit: int = 30) -> list[dict]:
    with session(settings) as c:
        return [json.loads(r["data"]) for r in c.execute("SELECT data FROM daily_reports ORDER BY day DESC LIMIT ?", (limit,))]
