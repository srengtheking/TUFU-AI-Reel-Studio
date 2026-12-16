"""AI Content Planner: daily/weekly plans whose items carry everything needed to make an original reel.

Each item: topic, category, target audience, language, platforms, publish day/time, suggested duration, opening hook,
script, storyboard, visual requirements and research sources (Wikipedia summary with retrieval time). Topics come
from the existing topic engine (offline evergreen lists or the text AI), never repeat used topics, and are checked
for near-duplicates against your posts, topic history and other plans. Scripts/storyboards are made on request per
item (text AI or the offline template) so planning stays fast; "Make reel" turns an item into a one-click job that
uses the item's (editable) script. Nothing is published from here — finished reels go through the usual approval.
"""

from __future__ import annotations

import json
import time
import uuid
from datetime import date, datetime, timedelta

from pydantic import BaseModel, Field

from .. import languages
from ..config import Settings
from ..db import session
from ..providers import ProviderError
from . import common, growth, research

PLATFORMS = ("youtube", "facebook", "tiktok")
FICTION = ("original_story",)  # invented stories: no source text, no fact check


class PlanIn(BaseModel):
    name: str = Field(default="", max_length=120)
    start: str = Field(default="", max_length=10)  # YYYY-MM-DD, default tomorrow
    days: int = Field(default=7, ge=1, le=31)
    per_day: int = Field(default=3, ge=1, le=6)
    categories: list[str] = Field(default_factory=lambda: ["cambodian_history"], min_length=1, max_length=10)
    custom_topics: list[str] = Field(default_factory=list, max_length=200)
    langs: list[str] = Field(default_factory=lambda: ["km"], min_length=1, max_length=2)
    platforms: list[str] = Field(default_factory=lambda: ["youtube", "facebook", "tiktok"], min_length=1, max_length=3)
    audience: str = Field(default="", max_length=200)
    seconds: int = Field(default=30, ge=10, le=180)
    use_llm: bool = True
    research: bool = True  # look up a Wikipedia source per topic (free; needs internet)


class PlannerError(common.AssistantError):
    pass


AUDIENCE = {"km": "Khmer-speaking viewers in Cambodia, 16–35, on mobile", "en": "English-speaking viewers who like short educational videos"}
HOOKS = {"km": "តើអ្នកដឹងទេអំពី {t}?", "en": "Here is what most people never learn about {t}."}
_QUESTION = ("who ", "what ", "why ", "how ", "when ", "where ", "which ", "is ", "are ", "can ", "do ", "does ", "តើ")


def hook_for(topic: str, lang: str) -> str:
    """Opening line: a question topic is already a hook; otherwise a neutral curiosity line (no clickbait promises)."""
    t = topic.strip().rstrip("?.!។")
    if t.lower().startswith(_QUESTION) or topic.strip().endswith("?"):
        return t + "?"
    return HOOKS["km" if lang == "km" else "en"].format(t=t[0].lower() + t[1:] if lang != "km" and t.split(" ")[0] in ("The", "A", "An") else t)


def _decode(r) -> dict:  # type: ignore[no-untyped-def]
    d = dict(r)
    for k in ("platforms", "visuals", "sources"):
        d[k] = json.loads(d[k] or "[]")
    for k in ("storyboard", "quality"):
        d[k] = json.loads(d[k] or "{}")
    return d


def _source(settings: Settings, b: PlanIn, topic: str, lang: str, notes: list[str]) -> list[dict]:
    """The Wikipedia page of a topic (its language first, then English), or []."""
    if not b.research:
        return []
    try:
        hits = research.search(settings, topic, lang, n=1) or (research.search(settings, topic, "en", n=1) if lang != "en" else [])
        sm = research.summary(settings, hits[0]["title"], "km" if "km.wikipedia" in hits[0]["url"] else "en") if hits else None
    except ProviderError as e:
        notes.append(f"research skipped: {e}")
        b.research = False  # offline: do not retry for every item
        return []
    return [{"name": f"Wikipedia: {sm['title']}", "url": sm["url"], "retrieved_at": time.time(), "evidence": sm["extract"][:1500]}] if sm else []


def create(settings: Settings, b: PlanIn) -> dict:
    from .. import topics

    try:
        start = date.fromisoformat(b.start) if b.start else (datetime.now(growth_tz(settings)).date() + timedelta(days=1))
    except ValueError as e:
        raise PlannerError("start must be YYYY-MM-DD") from e
    cats = [c for c in b.categories if c in topics.CATEGORIES] or ["cambodian_history"]
    if bad := [x for x in b.langs if languages.is_disabled(x)]:
        raise PlannerError(f"{bad[0]}: Thai is not supported by TUFU AI Studio; choose Khmer and/or English")
    langs = [languages.normalize(x) for x in b.langs if languages.normalize(x) in ("en", "km")] or ["km"]
    plats = [p for p in b.platforms if p in PLATFORMS] or ["youtube"]
    t = growth.posting_times(settings)
    times = (t["times"] + [x for x in growth.DEFAULT_TIMES if x not in t["times"]] + ["09:00", "15:00", "21:00"])[:b.per_day]
    total = b.days * b.per_day
    # topics per (category, language), asked once each, never reusing used topics
    pool: dict[tuple[str, str], list[str]] = {}
    sources_of: dict[str, str] = {}
    need = {}
    for i in range(total):
        key = (cats[i % len(cats)], langs[(i // len(cats)) % len(langs)])
        need[key] = need.get(key, 0) + 1
    notes = []
    for (cat, lg), n in need.items():
        s = topics.suggest(settings, cat, lg, custom=b.custom_topics if cat == "custom" else None, n=n + 2, use_llm=b.use_llm,
                           planned=[t for ts in pool.values() for t in ts])
        pool[(cat, lg)] = list(s["topics"])
        for tp in s["topics"]:
            sources_of[tp] = s["source"]
        if s.get("note"):
            notes.append(f"{cat}/{lg}: {s['note']}")
    pid = uuid.uuid4().hex
    now = time.time()
    rows, seen = [], []
    pages: dict[str, str] = {}  # Wikipedia pages of this plan: the Khmer and the English topic can be the same subject in other words
    for i in range(total):
        cat, lg = cats[i % len(cats)], langs[(i // len(cats)) % len(langs)]
        if not pool[(cat, lg)]:
            continue
        topic = pool[(cat, lg)].pop(0)
        srcs = _source(settings, b, topic, lg, notes) if cat not in FICTION else []
        passed_over = []
        while srcs and srcs[0]["url"] in pages and pool[(cat, lg)]:
            passed_over.append(topic)
            topic = pool[(cat, lg)].pop(0)
            srcs = _source(settings, b, topic, lg, notes)
        pool[(cat, lg)] += passed_over  # better a flagged repeat later than an empty slot
        same = pages.get(srcs[0]["url"], "") if srcs else ""
        pages |= {x["url"]: topic for x in srcs if not same}
        dup = research.duplicates(settings, topic)
        in_plan = [s for s in seen if s.lower() == topic.lower()]
        seen.append(topic)
        day = start + timedelta(days=i // b.per_day)
        rows.append((uuid.uuid4().hex, pid, day.isoformat(), times[i % b.per_day], json.dumps(plats), cat, topic,
                     b.audience or AUDIENCE[lg], lg, b.seconds, hook_for(topic, lg), json.dumps(srcs, ensure_ascii=False),
                     sources_of.get(topic, ""), (dup["duplicates"][0]["topic"] if dup["is_duplicate"] else (in_plan[0] if in_plan else same)),
                     now, now))
    if not rows:
        raise PlannerError("No unused topics left for these categories. Add custom topics or choose other categories.")
    with session(settings) as c:
        c.execute("INSERT INTO content_plans (id, name, config, created_at) VALUES (?,?,?,?)",
                  (pid, b.name or f"Plan from {start.isoformat()}", json.dumps(b.model_dump() | {"notes": notes}, ensure_ascii=False), now))
        c.executemany("INSERT INTO plan_items (id, plan_id, day, time, platforms, category, topic, audience, lang, seconds, hook, sources, "
                      "topic_source, duplicate_of, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)
    return get(settings, pid)  # type: ignore[return-value]


def growth_tz(settings: Settings):  # type: ignore[no-untyped-def]
    from ..scheduler import tz

    return tz(settings)


def plans(settings: Settings) -> list[dict]:
    with session(settings) as c:
        rows = c.execute("SELECT p.*, (SELECT COUNT(*) FROM plan_items i WHERE i.plan_id=p.id) AS items, "
                         "(SELECT COUNT(*) FROM plan_items i WHERE i.plan_id=p.id AND i.status!='planned') AS started "
                         "FROM content_plans p ORDER BY created_at DESC").fetchall()
    return [dict(r) | {"config": json.loads(r["config"])} for r in rows]


def get(settings: Settings, pid: str) -> dict | None:
    from ..repository import JobRepo

    with session(settings) as c:
        p = c.execute("SELECT * FROM content_plans WHERE id=?", (pid,)).fetchone()
        if not p:
            return None
        items = [_decode(r) for r in c.execute("SELECT * FROM plan_items WHERE plan_id=? ORDER BY day, time", (pid,))]
    repo = JobRepo(settings)
    for it in items:
        if it["job_id"]:
            j = repo.get(it["job_id"]) or {}
            it["job_status"] = j.get("status")
    return dict(p) | {"config": json.loads(p["config"]), "items": items}


def item(settings: Settings, iid: str) -> dict | None:
    with session(settings) as c:
        r = c.execute("SELECT * FROM plan_items WHERE id=?", (iid,)).fetchone()
    return _decode(r) if r else None


def _update(settings: Settings, iid: str, **f) -> dict:
    f["updated_at"] = time.time()
    for k in ("storyboard", "quality", "visuals", "sources", "platforms"):
        if k in f and not isinstance(f[k], str):
            f[k] = json.dumps(f[k], ensure_ascii=False)
    with session(settings) as c:
        c.execute(f"UPDATE plan_items SET {', '.join(f'{k}=?' for k in f)} WHERE id=?", (*f.values(), iid))
    return item(settings, iid)  # type: ignore[return-value]


def prepare(settings: Settings, iid: str, use_llm: bool = True, wait: bool = False) -> dict:
    """Write the script + storyboard for one item (text AI when available, else the offline template). Khmer goes through the quality
    director, which may correct it once. ``wait``: raise when the text AI cannot answer now, instead of using the offline text."""
    from ..providers import script as sp
    from ..schemas import StoryboardRequest

    it = item(settings, iid)
    if not it:
        raise PlannerError("Unknown plan item")
    fiction = it["category"] in FICTION
    facts = "" if fiction else "\n".join(x["evidence"] for x in it.get("sources") or [] if x.get("evidence"))
    req = StoryboardRequest(topic=it["topic"], lang=it["lang"], seconds=it["seconds"], provider="ollama" if use_llm else "template",
                            facts=facts[:6000], category=it["category"], fiction=fiction)
    sb = None
    if use_llm:
        try:
            sb = sp.generate(settings, req)
        except ProviderError as e:
            if wait:
                raise
            fallback_note = f"Text AI unavailable ({str(e)[:120]}); "
        else:
            fallback_note = ""
    else:
        fallback_note = ""
    if sb is None:  # offline: facts from the item's own source first, generic template only as a last resort
        facts = sourced_script(it)
        if facts:
            sb = sp.generate(settings, req.model_copy(update={"provider": "manual", "topic": facts}))
            sb.warnings.append(fallback_note + "Offline script built from the Wikipedia source text; rewrite it in your own words before publishing.")
        else:
            try:
                sb = sp.generate(settings, req.model_copy(update={"provider": "template"}))
            except ProviderError as e:
                raise PlannerError(str(e)) from e
            sb.warnings.append(fallback_note + "Offline template: generic wording with no facts. Write your own script or use text AI before making the reel.")
    narr = [s.narration.strip() for s in sb.scenes if s.narration.strip()]
    script = "\n".join(narr)
    first = narr[0] if narr else it["hook"]
    hook = first.split("។")[0].split(". ")[0][:200]
    visuals = [s.visual_prompt or s.keywords or s.narration.strip()[:90] for s in sb.scenes]
    quality: dict = {}
    if it["lang"] == "km" and sb.source in ("gemini", "ollama"):
        from .. import khmer_quality

        quality = khmer_quality.improve(settings, script, it["topic"])
        new = quality["text"].split("\n")
        if len(new) == len(narr):  # scenes keep their pictures and get the corrected words
            for sc, line in zip([s for s in sb.scenes if s.narration.strip()], new, strict=True):
                sc.narration = line
            script, hook = quality["text"], new[0].split("។")[0][:200]
    return _update(settings, iid, script=script, ai_script=script, quality=quality, hook=hook, storyboard=sb.model_dump(), visuals=visuals,
                   status="scripted" if it["status"] == "planned" else it["status"])


def rewrite(settings: Settings, iid: str, text: str) -> dict:
    """New words for an AI script, line by line: the scenes keep their pictures. The caller checked the text."""
    it = item(settings, iid) or {}
    sb, new = dict(it["storyboard"] or {}), text.split("\n")
    spoken = [s for s in sb.get("scenes") or [] if s["narration"].strip()]
    for sc, line in zip(spoken, new, strict=True) if len(spoken) == len(new) else ():
        sc["narration"] = line
    return _update(settings, iid, script=text, ai_script=text, storyboard=sb)


def _sentences(text: str) -> list[str]:
    import re

    out = [x.strip() for x in re.split(r"(?<=[.!?])\s+|(?<=[។៕])\s*", text) if x.strip()]
    if out and not re.search(r"[.!?។៕]$", out[-1]):
        out = out[:-1]  # stored evidence may be cut mid-sentence
    return out


def sourced_script(it: dict) -> str:
    """Offline script from the item's same-language Wikipedia summary: a hook, whole sentences that fit the duration, credit."""
    src = next((x for x in it.get("sources") or [] if f"{it['lang']}.wikipedia.org" in (x.get("url") or "") and x.get("evidence")), None)
    if not src:
        return ""
    km = it["lang"] == "km"
    budget = it["seconds"] * (9 if km else 2.4)  # rough speaking rate: Khmer chars/s, English words/s
    size = (lambda t: len(t)) if km else (lambda t: len(t.split()))
    hook = (it.get("hook") or "").strip()
    used, out = size(hook), [hook] if hook else []
    for sent in _sentences(src["evidence"]):
        if out[1:] and used + size(sent) > budget:
            break
        out.append(sent)
        used += size(sent)
    if len(out) <= (1 if hook else 0):
        return ""
    out.append("ប្រភព៖ វិគីភីឌា។" if km else "Source: Wikipedia.")
    return ("" if km else " ").join(out)


class ItemPatch(BaseModel):
    topic: str | None = Field(default=None, min_length=2, max_length=300)
    hook: str | None = Field(default=None, max_length=300)
    script: str | None = Field(default=None, max_length=10000)
    day: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    time: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    platforms: list[str] | None = Field(default=None, max_length=3)
    audience: str | None = Field(default=None, max_length=200)
    seconds: int | None = Field(default=None, ge=10, le=180)
    status: str | None = Field(default=None, pattern=r"^(planned|scripted|skipped)$")
    reason: str = Field(default="", max_length=500)  # why you corrected the script (kept in the text library)
    approve_text: bool = False  # the script is good: use it as an example for later scripts


def patch(settings: Settings, iid: str, p: ItemPatch) -> dict:
    if not item(settings, iid):
        raise PlannerError("Unknown plan item")
    f = {k: v for k, v in p.model_dump(exclude={"reason", "approve_text"}).items() if v is not None}
    if "platforms" in f:
        f["platforms"] = [x for x in f["platforms"] if x in PLATFORMS]
    if "topic" in f:
        dup = research.duplicates(settings, f["topic"])
        f["duplicate_of"] = dup["duplicates"][0]["topic"] if dup["is_duplicate"] else ""
    old = item(settings, iid) or {}
    script = f.get("script", old["script"])
    changed = "script" in f and f["script"] != old["script"]
    if changed:
        f["quality"] = {}  # the old findings belong to the old words
        if old["status"] == "needs_script" and "status" not in f:
            f["status"] = "scripted"
    if script.strip() and (p.approve_text or (changed and old["ai_script"])):
        from .. import textlibrary

        textlibrary.add(settings, textlibrary.EntryIn(lang=old["lang"], category=old["category"], topic=f.get("topic", old["topic"])[:300],
                                                      original=old["ai_script"], final=script, reason=p.reason, ref=f"plan:{iid}", approved=p.approve_text))
    return _update(settings, iid, **f) if f else item(settings, iid)  # type: ignore[return-value]


def make_reel(settings: Settings, iid: str, overrides: dict | None = None) -> dict:
    """Queue a one-click render that uses the item's script (an original reel); marks the topic as used."""
    from .. import topics
    from ..repository import JobRepo
    from ..schemas import AutoReelRequest

    it = item(settings, iid)
    if not it:
        raise PlannerError("Unknown plan item")
    if it["job_id"] and it["status"] == "rendering":
        raise PlannerError("A reel for this item is already being made")
    srcs = "; ".join(s["url"] for s in it["sources"] if s.get("url"))
    body = {"topic": it["topic"], "lang": it["lang"], "seconds": it["seconds"], "script": it["script"], "title": it["topic"][:200],
            "scheduled_for": f"{it['day']}T{it['time']}" if it["time"] else it["day"],
            "notes": (f"From content plan. Hook: {it['hook']}. Sources: {srcs}")[:2000]} | (overrides or {})
    if it["category"] in FICTION and "visuals" not in body:  # stock photos cannot show an invented story
        from ..providers import aiimage

        if aiimage.status(settings).get("ready"):
            body["visuals"] = {"source": "ai"}
    req = AutoReelRequest.model_validate(body)
    job = JobRepo(settings).create("auto", req.model_dump(), title=req.title or it["topic"][:80], scheduled_for=req.scheduled_for, notes=req.notes)
    topics.record(settings, it["topic"], category=it["category"], lang=it["lang"], source="plan", job_id=job["id"])
    return _update(settings, iid, status="rendering", job_id=job["id"])


def delete(settings: Settings, pid: str) -> bool:
    with session(settings) as c:
        c.execute("DELETE FROM plan_items WHERE plan_id=?", (pid,))
        return c.execute("DELETE FROM content_plans WHERE id=?", (pid,)).rowcount > 0
