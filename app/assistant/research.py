"""AI Content Research: topic discovery, keyword research, niche/competitor/gap analysis, duplicate detection and
fact checks, using only official or openly licensed public sources.

Sources (all free, no paid key):
* Wikimedia REST API — top articles per day and per-article daily pageviews (public interest evidence),
  https://wikimedia.org/api/rest_v1/ ; Wikipedia search / page summaries for related topics and fact checks
  (MediaWiki Action API and REST ``page/summary``). User-Agent carries WIKIMEDIA_CONTACT when set (Wikimedia policy).
* YouTube Data API v3 through the Trend Finder (its quota budget and cache), optional per request.

Every result is stored in ``research_items`` with each source's name, URL, retrieval time and the evidence used.
Nothing here invents a trend: lists are exactly what the sources returned; with no data the answer says so.
Fact checks only report whether a public source contains matching wording/numbers — never that a claim is true.
"""

from __future__ import annotations

import json
import re
import time
import uuid
from collections import Counter
from datetime import UTC, datetime, timedelta
from urllib.parse import quote, unquote

import httpx

from ..config import Settings
from ..db import session
from ..providers import ProviderError
from . import trends

REST = "https://wikimedia.org/api/rest_v1/metrics/pageviews"
TIMEOUT = 20
_SKIP = re.compile(r"^(Main_Page|Special:|Wikipedia:|File:|Portal:|Help:|Category:|Template:|Talk:|User:|-$|Search$|ទំព័រដើម)", re.I)


class ResearchError(ProviderError):
    pass


def _ua(settings: Settings) -> str:
    c = settings.wikimedia_contact
    return f"TUFU-AI-Reel-Studio/0.6 (local desktop app; research{'; ' + c if c else ''})"


def _get(settings: Settings, url: str, params: dict | None = None) -> dict:
    for attempt in range(3):
        try:
            r = httpx.get(url, params=params, headers={"User-Agent": _ua(settings)}, timeout=TIMEOUT)
        except httpx.HTTPError as e:
            raise ResearchError(f"Cannot reach Wikimedia ({e.__class__.__name__}). Check the internet connection.") from e
        if r.status_code not in (403, 429) or attempt == 2:  # 403 was seen to pass by itself, like a rate limit
            break
        try:  # rate limited: wait as asked (capped), then retry
            wait = min(float(getattr(r, "headers", {}).get("retry-after", 0) or 0), 5.0) or 1.5 * (attempt + 1)
        except ValueError:
            wait = 1.5 * (attempt + 1)
        time.sleep(wait)
    if r.status_code == 429:
        raise ResearchError("Wikimedia is rate-limiting requests right now (HTTP 429). Wait a minute and try again"
                            + ("" if settings.wikimedia_contact else "; setting WIKIMEDIA_CONTACT (email or website) helps"))
    if r.status_code == 404:
        return {}
    if r.status_code >= 400:
        raise ResearchError(f"Wikimedia returned HTTP {r.status_code}" + ("; set WIKIMEDIA_CONTACT (email or website)" if r.status_code == 403 else ""))
    return r.json()


def _src(name: str, url: str, evidence: str) -> dict:
    return {"name": name, "url": url, "retrieved_at": time.time(), "evidence": evidence[:500]}


def _wiki(lang: str) -> str:
    return "km" if lang == "km" else "en"


def _store(settings: Settings, kind: str, query: str, lang: str, data: dict, sources: list[dict]) -> dict:
    rid = uuid.uuid4().hex
    with session(settings) as c:
        c.execute("INSERT INTO research_items (id, kind, query, lang, data, sources, created_at) VALUES (?,?,?,?,?,?,?)",
                  (rid, kind, query[:300], lang, json.dumps(data, ensure_ascii=False), json.dumps(sources, ensure_ascii=False), time.time()))
    return {"id": rid, "kind": kind, "query": query, "lang": lang, "data": data, "sources": sources, "created_at": time.time()}


def history(settings: Settings, kind: str = "", limit: int = 50) -> list[dict]:
    q, a = "SELECT * FROM research_items" + (" WHERE kind=?" if kind else ""), ((kind,) if kind else ())
    with session(settings) as c:
        rows = c.execute(q + " ORDER BY created_at DESC LIMIT ?", (*a, limit)).fetchall()
    return [dict(r) | {"data": json.loads(r["data"]), "sources": json.loads(r["sources"])} for r in rows]


# ------------------------------------------------------------------ Wikimedia helpers
def top_articles(settings: Settings, lang: str, day: datetime | None = None, n: int = 25) -> tuple[list[dict], dict]:
    day = day or (datetime.now(UTC) - timedelta(days=1))
    proj = f"{_wiki(lang)}.wikipedia"
    url = f"{REST}/top/{proj}/all-access/{day:%Y/%m/%d}"
    d = _get(settings, url)
    arts = ((d.get("items") or [{}])[0].get("articles") or []) if d else []
    out = [{"title": a["article"].replace("_", " "), "views": a.get("views"), "rank": a.get("rank"),
            "url": f"https://{_wiki(lang)}.wikipedia.org/wiki/{quote(a['article'])}"}
           for a in arts if not _SKIP.search(a.get("article", ""))][:n]
    return out, _src(f"Wikimedia pageviews: top {proj} articles {day:%Y-%m-%d}", url, f"{len(out)} articles, top: "
                     + ", ".join(f"{a['title']} ({a['views']:,})" for a in out[:5]))


def pageviews(settings: Settings, title: str, lang: str, days: int = 30) -> dict:
    end = datetime.now(UTC) - timedelta(days=1)
    start = end - timedelta(days=days - 1)
    art = quote(title.replace(" ", "_"), safe="")
    url = f"{REST}/per-article/{_wiki(lang)}.wikipedia/all-access/user/{art}/daily/{start:%Y%m%d}/{end:%Y%m%d}"
    items = (_get(settings, url) or {}).get("items") or []
    series = [int(i.get("views", 0)) for i in items]
    last7, prev7 = sum(series[-7:]), sum(series[-14:-7])
    return {"title": title, "total": sum(series), "last7": last7, "prev7": prev7, "days": len(series),
            "change_pct": round((last7 - prev7) / prev7 * 100, 1) if prev7 else None, "url": url}


def search(settings: Settings, query: str, lang: str, n: int = 8, morelike: bool = False) -> list[dict]:
    base = f"https://{_wiki(lang)}.wikipedia.org/w/api.php"
    d = _get(settings, base, {"action": "query", "list": "search", "srsearch": (f"morelike:{query}" if morelike else query),
                              "srlimit": n, "format": "json", "utf8": 1})
    return [{"title": s["title"], "snippet": re.sub(r"<[^>]+>", "", s.get("snippet", "")),
             "url": f"https://{_wiki(lang)}.wikipedia.org/wiki/{quote(s['title'].replace(' ', '_'))}"}
            for s in ((d.get("query") or {}).get("search") or [])]


def summary(settings: Settings, title: str, lang: str) -> dict | None:
    d = _get(settings, f"https://{_wiki(lang)}.wikipedia.org/api/rest_v1/page/summary/{quote(title.replace(' ', '_'), safe='')}")
    if not d or d.get("type") == "disambiguation":
        return None
    return {"title": d.get("title", title), "extract": d.get("extract", "")[:3000],
            "url": ((d.get("content_urls") or {}).get("desktop") or {}).get("page", "")}


# ------------------------------------------------------------------ features
def discover(settings: Settings, lang: str = "en", include_youtube: bool = False, region: str = "KH") -> dict:
    """What people are actually looking at now: yesterday's top Wikipedia articles (+ optional YouTube trending)."""
    arts, src = top_articles(settings, lang)
    sources = [src]
    data: dict = {"wikipedia_top": arts}
    if lang == "km":  # Khmer Wikipedia is small; English top list adds context
        en, src_en = top_articles(settings, "en", n=15)
        data["wikipedia_top_en"] = en
        sources.append(src_en)
    if include_youtube:
        t = trends.trending(settings, region)
        data["youtube_keywords"] = t["insights"]["keywords"][:15]
        sources.append(_src(f"YouTube Data API v3 mostPopular {region}", "https://www.googleapis.com/youtube/v3/videos?chart=mostPopular",
                            f"{len(t['videos'])} trending videos; keywords: " + ", ".join(k["keyword"] for k in t["insights"]["keywords"][:8])))
    data["note"] = ("Real page-view rankings from Wikimedia for yesterday (UTC) — interest, not a prediction. "
                    "News and sports often dominate; pick topics that fit your channel and can be made original.")
    return _store(settings, "discover", "top", lang, data, sources)


def keyword(settings: Settings, query: str, lang: str = "en", include_youtube: bool = False, region: str = "KH") -> dict:
    query = " ".join(query.split())[:100]
    if len(query) < 2:
        raise ResearchError("Type a keyword (at least 2 characters)")
    found = search(settings, query, lang)
    sources = [_src(f"{_wiki(lang)}.wikipedia search", f"https://{_wiki(lang)}.wikipedia.org/w/index.php?search={quote(query)}",
                    f"{len(found)} articles: " + ", ".join(f['title'] for f in found[:6]))]
    interest = []
    for f in found[:5]:
        try:
            pv = pageviews(settings, f["title"], lang)
        except ResearchError as e:  # unavailable is not zero
            pv = {"title": f["title"], "total": None, "last7": None, "prev7": None, "days": 0, "change_pct": None, "url": "", "error": str(e)}
        interest.append(pv | {"article_url": f["url"]})
    measured = [p for p in interest if p["last7"] is not None]
    if measured:
        interest = measured + [p for p in interest if p["last7"] is None]
    if measured:
        sources.append(_src("Wikimedia pageviews (30 days, user traffic)", interest[0]["url"],
                            "; ".join(f"{p['title']}: {p['last7']:,} views last 7 days ({'' if p['change_pct'] is None else ('+' if p['change_pct'] >= 0 else '') + str(p['change_pct']) + '%'})" for p in measured[:3])))
    related = search(settings, found[0]["title"], lang, n=8, morelike=True) if found else []
    data: dict = {"articles": found, "interest": interest, "related": [r["title"] for r in related]}
    if include_youtube:
        y = trends.search(settings, query, region, days=7, lang=lang if lang in ("km", "en") else "")
        data["youtube"] = {"videos": len(y["videos"]), "median_views_per_hour": y["insights"]["median_views_per_hour"],
                           "keywords": y["insights"]["keywords"][:12], "top": [{"title": v["title"], "views": v["views"], "url": v["url"]} for v in y["videos"][:5]]}
        sources.append(_src("YouTube Data API v3 search (last 7 days, by views)", "https://www.googleapis.com/youtube/v3/search",
                            f"{len(y['videos'])} short videos; median {y['insights']['median_views_per_hour']} views/hour"))
    data["note"] = "Interest = real Wikipedia page views (people reading about it); change compares the last 7 days with the 7 before."
    return _store(settings, "keyword", query, lang, data, sources)


def competitor(settings: Settings, channel: str) -> dict:
    """Public channel analysis via the official API: recent uploads, cadence, median views, keywords (3 units)."""
    ch = channel.strip()
    m = re.search(r"(?:youtube\.com/)?(@[\w.\-]{3,40})|(UC[\w-]{20,24})", ch)
    if not m:
        raise ResearchError("Enter a YouTube channel handle (@name), channel URL or channel ID (UC…)")
    params = {"part": "snippet,statistics,contentDetails"} | ({"forHandle": m.group(1)} if m.group(1) else {"id": m.group(2)})
    d = trends._get(settings, "channels", params)
    items = d.get("items") or []
    if not items:
        raise ResearchError("YouTube found no public channel with that handle or ID")
    c = items[0]
    uploads = ((c.get("contentDetails") or {}).get("relatedPlaylists") or {}).get("uploads")
    pl = trends._get(settings, "playlistItems", {"part": "contentDetails", "playlistId": uploads, "maxResults": 25}) if uploads else {}
    ids = [i["contentDetails"]["videoId"] for i in pl.get("items", []) if (i.get("contentDetails") or {}).get("videoId")]
    vids = [trends.video(i) for i in trends._get(settings, "videos", {"part": "snippet,statistics,contentDetails", "id": ",".join(ids)}).get("items", [])] if ids else []
    pubs = sorted(v["published_at"] for v in vids if v["published_at"])
    per_week = round(len(pubs) / max(1.0, (pubs[-1] - pubs[0]) / (7 * 86400)), 1) if len(pubs) >= 2 else None
    st = c.get("statistics") or {}
    data = {"channel": {"title": c["snippet"].get("title", ""), "id": c.get("id"), "url": f"https://www.youtube.com/channel/{c.get('id')}",
                        "subscribers": None if st.get("hiddenSubscriberCount") else trends._int(st.get("subscriberCount")),
                        "videos": trends._int(st.get("videoCount")), "views": trends._int(st.get("viewCount"))},
            "recent": vids, "uploads_per_week": per_week, "insights": trends.insights(vids, settings),
            "note": "Public data from the official YouTube API. Learn from topics and formats; never copy titles, footage or scripts."}
    src = _src("YouTube Data API v3 channels + playlistItems + videos", data["channel"]["url"],
               f"{len(vids)} recent uploads, ~{per_week} per week, subscribers {data['channel']['subscribers']}")
    return _store(settings, "competitor", data["channel"]["title"], "", data, [src])


def own_topics(settings: Settings) -> list[str]:
    from .. import topics

    with session(settings) as c:
        titles = [r[0] for r in c.execute("SELECT title FROM publish_jobs WHERE title != ''")]
        titles += [r[0] for r in c.execute("SELECT topic FROM plan_items")]
    return [*titles, *[h["topic"] for h in topics.history(settings, 500)]]


def gaps(settings: Settings, lang: str = "en", limit_items: int = 10) -> dict:
    """Keywords seen in your recent research evidence that none of your topics/posts cover yet."""
    mine = " ".join(own_topics(settings)).lower()
    counts: Counter[str] = Counter()
    seen_in: dict[str, set[str]] = {}
    for it in history(settings, limit=limit_items):
        d = it["data"]
        words = [k["keyword"] for k in (d.get("insights") or {}).get("keywords", [])]
        words += [k["keyword"] for k in d.get("youtube_keywords", [])] + [k["keyword"] for k in (d.get("youtube") or {}).get("keywords", [])]
        words += d.get("related", []) + [a["title"] for a in d.get("wikipedia_top", [])[:10]]
        for w in {w.strip() for w in words if w and len(w) > 2}:
            counts[w] += 1
            seen_in.setdefault(w, set()).add(f"{it['kind']}: {it['query']}")
    out = [{"keyword": w, "seen": n, "evidence": sorted(seen_in[w])[:3]} for w, n in counts.most_common(80) if w.lower() not in mine][:25]
    return {"gaps": out, "based_on": min(limit_items, len(history(settings, limit=limit_items))),
            "note": "Keywords from your saved research that your posts and planned topics do not mention yet. Run research first; "
                    "this only compares words, it does not judge quality."}


def duplicates(settings: Settings, topic: str) -> dict:
    from .. import topics

    t = topics.norm(topic)
    hits = [{"topic": o, "same": topics.norm(o) == t} for o in dict.fromkeys(own_topics(settings)) if o and topics._similar(topic, o)]
    return {"topic": topic, "duplicates": hits[:10], "is_duplicate": bool(hits)}


def audience(settings: Settings) -> dict:
    """Interests visible in your own official analytics and comments (no guessing when there is no data)."""
    from . import growth

    s = growth.summary(settings)
    with session(settings) as c:
        kinds = {r["kind"]: r["n"] for r in c.execute("SELECT kind, COUNT(*) AS n FROM comments GROUP BY kind")}
        qs = [r["text"] for r in c.execute("SELECT text FROM comments WHERE kind='question' ORDER BY published_at DESC LIMIT 20")]
    top_words = Counter(w for p in s["top_by_views"] for w in set(trends._keywords(p["title"] or ""))).most_common(12)
    return {"posts_measured": s["with_metrics"], "by_language": s["by_language"], "by_duration": s["by_duration"], "by_hour": s["by_hour"],
            "top_keywords": [{"keyword": k, "posts": n} for k, n in top_words], "comment_kinds": kinds, "recent_questions": qs,
            "enough_data": s["enough_data"],
            "note": "From your own published posts' official metrics and your comments." if s["with_metrics"] else
                    "No measured posts yet, so audience interests are unknown. Publish and fetch metrics first."}


# ------------------------------------------------------------------ fact checking
_NUM = re.compile(r"\d[\d,.]*")
_NAME = re.compile(r"(?<![.!?]\s)(?<!^)\b[A-Z][A-Za-z\-]{2,}")  # capitalised names, not the first word of a sentence


def _content_words(text: str) -> set[str]:
    return set(trends._keywords(text))


CLAIM_KINDS = ("fact", "opinion", "fiction")
VERDICTS = ("supported", "contradicted", "not_found")
_CLAIMS = {"type": "object", "properties": {"claims": {"type": "array", "items": {"type": "object", "properties": {
    "claim": {"type": "string"}, "kind": {"type": "string", "enum": list(CLAIM_KINDS)}, "query": {"type": "string"}},
    "required": ["claim", "kind", "query"]}}}, "required": ["claims"]}
_VERDICT = {"type": "object", "properties": {"results": {"type": "array", "items": {"type": "object", "properties": {
    "n": {"type": "integer"}, "verdict": {"type": "string", "enum": list(VERDICTS)}, "source": {"type": "integer"}, "quote": {"type": "string"},
    "note": {"type": "string"}}, "required": ["n", "verdict", "source", "quote", "note"]}}}, "required": ["results"]}


def article(settings: Settings, title: str, lang: str, chars: int = 12000) -> str:
    """Plain text of a Wikipedia article (more than the summary: most facts are further down)."""
    d = _get(settings, f"https://{_wiki(lang)}.wikipedia.org/w/api.php",
             {"action": "query", "prop": "extracts", "explaintext": 1, "titles": title, "redirects": 1, "format": "json", "utf8": 1})
    return next((str(p.get("extract") or "") for p in ((d.get("query") or {}).get("pages") or {}).values()), "")[:chars]


def _plain(s: str) -> str:
    return re.sub(r"[\W_]+", " ", s.lower()).strip()


def _patient(fn, *a, **k):  # type: ignore[no-untyped-def]
    """Anonymous calls are limited (seen 2026-12-17 after a few checks in a row). A fact check runs in the background: wait it out, twice."""
    for wait in (20, 40):
        try:
            return fn(*a, **k)
        except ResearchError as e:
            if "429" not in str(e):
                raise
            time.sleep(wait)
    return fn(*a, **k)


def check_claims(settings: Settings, text: str, lang: str = "en", sources: list[dict] | None = None, topic: str = "") -> dict:
    """Every statement of ``text`` against Wikipedia. The text AI lists the claims and compares them with the article text; a verdict counts
    only when the sentence it quotes really stands in that article. Anything else is "not_found", which means unverified, not false."""
    from ..providers import llm
    from . import common

    d = llm.generate_json(settings, "List every separate statement in this script, in order. claim = the statement in English, complete on its own. "
                          "kind = fact (can be checked), opinion (taste, advice, greeting, question, call to action) or fiction (part of an invented story). "
                          "A question that contains a statement ('Did you know that X is the largest...?') is a fact: write the statement itself. "
                          "query = 2-5 English words to find it in an encyclopedia.\n" + (f"Topic: {topic[:200]}\n" if topic else "")
                          + common.untrusted("SCRIPT", text, 5000), _CLAIMS, system=common.GUARD, temperature=0.0)
    claims = [{"claim": str(c.get("claim") or "")[:400], "kind": c.get("kind") if c.get("kind") in CLAIM_KINDS else "fact",
               "query": str(c.get("query") or "")[:80]} for c in (d.get("claims") or [])[:14] if str(c.get("claim") or "").strip()]
    facts = [c for c in claims if c["kind"] == "fact"]
    docs: dict[str, dict] = {}
    if facts:
        wanted = [(s["url"].rsplit("/", 1)[-1], "km" if "km.wikipedia" in s["url"] else "en") for s in sources or [] if "wikipedia.org/wiki/" in s.get("url", "")]
        for q in list(dict.fromkeys([topic if lang == "en" and topic else "", *[c["query"] for c in facts]])):
            if q and len(docs) + len(wanted) < 5:
                wanted += [(h["title"], "en") for h in _patient(search, settings, q, "en", n=1)]
        for title, lg in dict.fromkeys((unquote(a).replace("_", " "), b) for a, b in wanted):
            if len(docs) < 5 and (body := _patient(article, settings, title, lg)):
                docs[title] = {"title": title, "lang": lg, "text": body, "url": f"https://{lg}.wikipedia.org/wiki/{quote(title.replace(' ', '_'))}"}
    results: dict[int, dict] = {}
    pages = list(docs.values())
    if facts and pages:
        v = llm.generate_json(settings, "Compare each numbered claim with the sources. supported = a source says the same, including numbers, dates and names. "
                              "contradicted = a source says something different about exactly this point. not_found = the sources do not settle it. "
                              "quote = the sentence of that source, copied exactly (empty for not_found). source = its number. note = one short English sentence. "
                              "Use only the sources, not your memory.\n"
                              + "\n".join(f"{i + 1}. {c['claim']}" for i, c in enumerate(facts)) + "\n"
                              + "\n".join(common.untrusted(f"SOURCE {i + 1}: {p['title']}", p["text"], 12000) for i, p in enumerate(pages)),
                              _VERDICT, system=common.GUARD, temperature=0.0)
        results = {int(r["n"]) - 1: r for r in v.get("results") or [] if str(r.get("n", "")).isdigit()}
    out, used, now = [], [], time.time()
    for c in claims:
        row = {"claim": c["claim"], "kind": c["kind"], "status": c["kind"], "match": None, "note": "", "checked_at": now}
        if c["kind"] == "fact":
            r = results.get(facts.index(c), {})
            n = int(r.get("source") or 0) - 1
            page = pages[n] if 0 <= n < len(pages) else None
            q = _plain(str(r.get("quote") or ""))
            real = bool(page and len(q) > 15 and q in _plain(page["text"]))
            row["status"] = r["verdict"] if real and r.get("verdict") in ("supported", "contradicted") else "not_found"
            row["note"] = str(r.get("note") or "")[:300] if real or r.get("verdict") == "not_found" else "No source sentence found for this claim"
            if real and page:
                row["match"] = {"source": page["title"], "url": page["url"], "lang": page["lang"], "evidence": str(r["quote"])[:400]}
                used.append(_src(f"Wikipedia ({page['lang']}): {page['title']}", page["url"], str(r["quote"])[:300]))
        out.append(row)
    data = {"claims": out, "method": "sources", "model": str(d.get("_llm", "")),
            "note": "supported = a Wikipedia sentence says the same. not_found = unverified, not false. Wikipedia can be wrong: the decision is yours."}
    return _store(settings, "verify", text[:120], lang, data, used)


_FIXED = {"type": "object", "properties": {"lines": {"type": "array", "items": {"type": "string"}}}, "required": ["lines"]}


def without_unproven(settings: Settings, text: str, lang: str, claims: list[dict]) -> str:
    """The script with only its contradicted or unverified statements corrected or taken out; "" when the AI changed the number of lines."""
    from ..providers import llm, ollama
    from . import common

    bad = [c for c in claims if c["status"] in ("contradicted", "not_found")]
    lines = [x for x in text.split("\n") if x.strip()]
    if not bad or not lines:
        return ""
    s = ollama.km_settings(settings) if lang == "km" else settings
    d = llm.generate_json(s, f"This narration has {len(lines)} lines. Return the same {len(lines)} lines in {'Khmer' if lang == 'km' else 'English'}, unchanged, except "
                          "for the statements listed below: correct a statement when its source is given, otherwise remove it and let the line say "
                          "something that needs no proof (a question, or a detail the other lines already state). Add no new facts, numbers or names. "
                          "Every line stays a complete natural sentence.\n"
                          + "\n".join(f"- {c['claim']}" + (f" (source says: {c['match']['evidence'][:300]})" if c.get("match") else "") for c in bad) + "\n"
                          + common.untrusted("NARRATION", "\n".join(lines), 5000), _FIXED, system=common.GUARD, temperature=0.2)
    new = [" ".join(str(x).split()) for x in d.get("lines") or []]
    return "\n".join(new) if len(new) == len(lines) and all(new) else ""


def verify(settings: Settings, text: str, lang: str = "en") -> dict:
    """Word matching without AI (used when no text AI can compare). For each claim sentence: does a Wikipedia summary contain its key words and numbers? Evidence, not proof."""
    sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+|(?<=[។៕])\s*", text) if len(s.strip()) > 12][:10]
    if not sents:
        raise ResearchError("Paste the script or the claims to check (full sentences)")
    results, sources = [], []
    for s in sents:
        best = None
        for lg in dict.fromkeys([_wiki(lang), "en"]):
            for hit in search(settings, s[:200], lg, n=2):
                sm = summary(settings, hit["title"], lg)
                if not sm:
                    continue
                words, src_words = _content_words(s), _content_words(sm["extract"])
                nums = {n.strip(".,") for n in _NUM.findall(s)}
                num_ok = [n for n in nums if n in sm["extract"]]
                cover = round(len(words & src_words) / len(words), 2) if words else 0.0
                low = sm["extract"].lower()
                missing = sorted({n for n in _NAME.findall(s) if n.lower() not in low})
                score = cover + (0.2 if nums and len(num_ok) == len(nums) else 0) - 0.1 * len(missing)
                if not best or score > best["score"]:
                    best = {"score": round(score, 2), "cover": cover, "source": sm["title"], "url": sm["url"], "lang": lg,
                            "evidence": sm["extract"][:400], "numbers_found": num_ok, "numbers": sorted(nums), "missing_names": missing}
            if best and best["cover"] >= 0.6:
                break
        # wording decides whether the source is about this claim; numbers must also appear to count as supported
        status = "not_found" if not best or best["cover"] < 0.35 else "supported" if best["cover"] >= 0.6 else "partial"
        if status == "supported" and best["missing_names"]:  # a name the source never mentions (e.g. the wrong province)
            status = "partial"
        if status != "not_found" and best and len(best["numbers_found"]) < len(best["numbers"]):
            status = "check_numbers"
        results.append({"claim": s, "status": status, "match": best})
        if best:
            sources.append(_src(f"Wikipedia ({best['lang']}): {best['source']}", best["url"], best["evidence"][:300]))
    data = {"claims": results, "note": "Rule-based match against Wikipedia summaries. 'supported' means similar wording/numbers "
                                       "were found in that source, not that the claim is proven; check 'partial', "
                                       "'check_numbers' and 'not_found' claims yourself before publishing."}
    return _store(settings, "verify", text[:120], lang, data, sources)
