"""YouTube Trend Finder: real data from the official YouTube Data API v3 only.

* Auth: an optional ``YOUTUBE_API_KEY`` (saved in .env or encrypted from the UI), otherwise the connected YouTube
  account's OAuth token (``youtube.readonly`` is already requested when connecting). No scraping, no other sources.
* Quota: ``videos.list`` costs 1 unit, ``search.list`` 100 units, ``videoCategories.list`` 1 unit (Google's quota
  table). The project's 10,000 units/day are shared with uploads, so the Trend Finder keeps its own ledger per
  Pacific-time day (when Google resets quotas) and stops at ``TRENDS_DAILY_UNITS``. Results are cached for
  ``TRENDS_CACHE_HOURS`` so repeat views cost nothing.
* Titles, tags and descriptions are untrusted third-party text: they are only counted and shown, and when an AI
  writes ideas they are quoted as data with the usual guard. Ideas must be original, never copies of the titles.
* Numbers are exactly what the API returned; hidden like/comment counts stay missing, never 0. "Short" means
  ≤ 180 s (YouTube's Shorts length limit); the API does not say whether a video is vertical or a Short.
"""

from __future__ import annotations

import re
import statistics
import time
from collections import Counter, defaultdict
from datetime import datetime, timedelta, UTC
from zoneinfo import ZoneInfo

import httpx

from ..config import Settings
from ..db import session
from ..providers import ProviderError
from . import common

API = "https://www.googleapis.com/youtube/v3"
TIMEOUT = 20
COST = {"videos": 1, "search": 100, "videoCategories": 1, "channels": 1, "playlistItems": 1}
SHORT_MAX_S = 180
REGIONS = ["KH", "TH", "VN", "LA", "MY", "SG", "ID", "PH", "KR", "JP", "IN", "US", "GB", "AU", "FR"]
_STOP = set("""a an the and or of to in on for with at by from is are was were be been it this that these those my your our
their his her its i you we they he she me us them as so if not no yes do does did how what why when who which
vs official video full new episode ep part live shorts short music mv hd 4k 2026 2025 tv""".split())
_STOP_KM = set("""ខ្ញុំ បាន ក្នុង នៅ នៅក្នុង និង ជា របស់ ដែល មាន ទៅ មក ពី នេះ នោះ គឺ ហើយ ទេ អ្នក យើង គេ វា ឲ្យ ឱ្យ ដើម្បី ពេល
តែ ក៏ ដល់ ជាមួយ ការ សម្រាប់ ថា ចំពោះ ទាំង ទៀត ដូច ត្រូវ អាច នឹង លើ ក្រោយ មុន ណាស់ ហ្នឹង ម្នាក់ ពួក ខ្លួន""".split())


class TrendError(ProviderError):
    pass


# ------------------------------------------------------------------ auth + quota
def _pacific_day(now: float | None = None) -> str:
    return datetime.fromtimestamp(now or time.time(), ZoneInfo("America/Los_Angeles")).date().isoformat()


def quota(settings: Settings, api: str = "youtube_trends", limit: int | None = None) -> dict:
    limit = settings.trends_daily_units if limit is None else limit
    with session(settings) as c:
        r = c.execute("SELECT units FROM api_quota WHERE day=? AND api=?", (_pacific_day(), api)).fetchone()
    used = r["units"] if r else 0
    return {"used": used, "limit": limit, "left": max(0, limit - used), "resets": "midnight Pacific Time (Google's quota day)"}


def spend(settings: Settings, units: int, *, api: str, limit: int, label: str, env: str, err: type[ProviderError]) -> None:
    """Check and book YouTube quota units for one feature's daily budget (before the request is sent)."""
    q = quota(settings, api, limit)
    if q["used"] + units > q["limit"]:
        raise err(f"{label} quota budget reached ({q['used']}/{q['limit']} units today, this needs {units}). "
                  f"It resets at midnight Pacific Time; raise {env} if your uploads leave room.")
    with session(settings) as c:
        c.execute("INSERT INTO api_quota (day, api, units) VALUES (?, ?, ?) ON CONFLICT(day, api) "
                  "DO UPDATE SET units=units+excluded.units", (_pacific_day(), api, units))


def _spend(settings: Settings, units: int) -> None:
    spend(settings, units, api="youtube_trends", limit=settings.trends_daily_units, label="Trend Finder",
          env="TRENDS_DAILY_UNITS", err=TrendError)


def auth_info(settings: Settings) -> dict:
    from .. import vault
    from ..publish import accounts

    if vault.get(settings, "YOUTUBE_API_KEY"):
        return {"mode": "api_key", "label": "YouTube API key"}
    acc = [a for a in accounts.list_accounts(settings, "youtube") if a.get("status") == "connected"]
    if acc:
        return {"mode": "account", "label": acc[0]["name"], "account_id": acc[0]["id"]}
    return {"mode": None, "label": ""}


def _auth(settings: Settings) -> tuple[dict, dict]:
    """(params, headers) for one request. Never logged or returned."""
    from .. import vault
    from ..publish import PublishError, accounts

    key = vault.get(settings, "YOUTUBE_API_KEY")
    if key:
        return {"key": key}, {}
    info = auth_info(settings)
    if not info["mode"]:
        raise TrendError("Connect a YouTube account on the Social Accounts page, or save a YouTube Data API key, to use the Trend Finder.")
    try:
        return {}, {"Authorization": f"Bearer {accounts.token(settings, info['account_id'])}"}
    except PublishError as e:
        raise TrendError(f"YouTube account needs reconnecting: {e}") from e


def _get(settings: Settings, endpoint: str, params: dict) -> dict:
    from .. import vault

    p, h = _auth(settings)
    _spend(settings, COST[endpoint])
    try:
        r = httpx.get(f"{API}/{endpoint}", params=params | p, headers=h, timeout=TIMEOUT)
    except httpx.HTTPError as e:
        raise TrendError(f"Cannot reach YouTube ({e.__class__.__name__}). Check the internet connection.") from e
    if r.status_code >= 400:
        try:
            err = r.json().get("error", {})
            reason = ((err.get("errors") or [{}])[0]).get("reason", "")
            msg = err.get("message") or r.text[:200]
        except ValueError:
            reason, msg = "", r.text[:200]
        hint = {"quotaExceeded": " The project's daily YouTube quota is used up; try again after midnight Pacific Time.",
                "insufficientPermissions": " Reconnect the YouTube account so it has read access.",
                "accessNotConfigured": " Enable 'YouTube Data API v3' in your Google Cloud project."}.get(reason, "")
        raise TrendError(vault.redact(settings, f"YouTube API error {r.status_code}: {msg}.{hint}")[:400])
    return r.json()


# ------------------------------------------------------------------ parsing
_DUR = re.compile(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?")


def iso_duration(s: str) -> int | None:
    m = _DUR.fullmatch(s or "")
    if not m or not any(m.groups()):
        return None
    d, h, mi, se = (int(x or 0) for x in m.groups())
    return d * 86400 + h * 3600 + mi * 60 + se


def _int(v: object) -> int | None:
    return int(v) if isinstance(v, str) and v.isdigit() else v if isinstance(v, int) else None


def video(item: dict, now: float | None = None) -> dict:
    sn, st, cd = item.get("snippet") or {}, item.get("statistics") or {}, item.get("contentDetails") or {}
    vid = str(item.get("id", ""))
    try:
        pub = datetime.fromisoformat(sn.get("publishedAt", "").replace("Z", "+00:00")).timestamp()
    except ValueError:
        pub = None
    views, likes, comments = _int(st.get("viewCount")), _int(st.get("likeCount")), _int(st.get("commentCount"))
    hours = max(1.0, ((now or time.time()) - pub) / 3600) if pub else None
    dur = iso_duration(cd.get("duration", ""))
    title = str(sn.get("title", ""))[:200]
    thumbs = sn.get("thumbnails") or {}
    thumb = (thumbs.get("medium") or thumbs.get("default") or {}).get("url", "")
    return {
        "id": vid, "url": f"https://www.youtube.com/watch?v={vid}" if re.fullmatch(r"[\w-]{6,20}", vid) else "",
        "title": title, "channel": str(sn.get("channelTitle", ""))[:120], "published_at": pub,
        "category_id": sn.get("categoryId"), "tags": [str(t)[:60] for t in (sn.get("tags") or [])[:30]],
        "description": str(sn.get("description", ""))[:500], "duration_s": dur,
        "is_short": dur is not None and dur <= SHORT_MAX_S, "views": views, "likes": likes, "comments": comments,
        "views_per_hour": round(views / hours, 1) if views is not None and hours else None,
        "engagement_rate": round(((likes or 0) + (comments or 0)) / views, 4) if views and (likes is not None or comments is not None) else None,
        "lang": "km" if len(re.findall(r"[ក-៿]", title)) >= 5 else
                (sn.get("defaultAudioLanguage") or sn.get("defaultLanguage") or "")[:5],
        "thumbnail": thumb if thumb.startswith("https://i.ytimg.com/") else "",
    }


# ------------------------------------------------------------------ insights
def _keywords(text: str) -> list[str]:
    from ..media import khmer_words

    out = []
    for run in re.findall(r"[ក-៿]+|[A-Za-z][A-Za-z'\-]{2,}", text):
        if "ក" <= run[0] <= "៿":
            ws = khmer_words.words(run) or []
            out += [w for w in ws if len(w) >= 3 and w not in _STOP_KM and not re.fullmatch(r"[។-៚]+", w)]
        else:
            w = run.lower().strip("'-")
            if w not in _STOP and len(w) >= 3:
                out.append(w)
    return out


def insights(videos: list[dict], settings: Settings) -> dict:
    kw: Counter[str] = Counter()
    kw_views: dict[str, int] = defaultdict(int)
    tags: Counter[str] = Counter()
    for v in videos:
        words = set(_keywords(v["title"])) | {t.lower() for t in v["tags"] if 2 < len(t) <= 30 and t.lower() not in _STOP and t not in _STOP_KM}
        for w in words:
            kw[w] += 1
            kw_views[w] += v["views"] or 0
        for h in re.findall(r"#([\wក-៿]{2,40})", v["title"] + " " + v["description"]):
            tags["#" + h.lower()] += 1
    keywords = [{"keyword": k, "videos": n, "views": kw_views[k]} for k, n in kw.most_common(60) if n >= 2][:20]
    durs = [v["duration_s"] for v in videos if v["duration_s"]]
    vph = [v["views_per_hour"] for v in videos if v["views_per_hour"] is not None]
    zone = ZoneInfo(settings.app_timezone) if settings.app_timezone else UTC
    hours = Counter(datetime.fromtimestamp(v["published_at"], zone).hour for v in videos if v["published_at"])
    return {
        "keywords": keywords, "hashtags": [{"tag": t, "videos": n} for t, n in tags.most_common(15)],
        "short_share": round(sum(1 for v in videos if v["is_short"]) / len(videos), 2) if videos else None,
        "median_duration_s": statistics.median(durs) if durs else None,
        "median_views_per_hour": statistics.median(vph) if vph else None,
        "khmer_share": round(sum(1 for v in videos if v["lang"] == "km") / len(videos), 2) if videos else None,
        "publish_hours": [{"hour": h, "videos": n} for h, n in hours.most_common(5)],
        "timezone": settings.app_timezone,
    }


def _result(settings: Settings, kind: str, params: dict, videos: list[dict], units: int) -> dict:
    videos.sort(key=lambda v: v["views_per_hour"] or 0, reverse=True)
    return {"kind": kind, "params": params, "fetched_at": time.time(), "videos": videos,
            "insights": insights(videos, settings), "units": units, "source": "YouTube Data API v3",
            "note": "Real numbers from the official YouTube Data API at fetch time. Trending and search results are "
                    "YouTube's own ranking; this does not predict or guarantee views."}


def _cached(settings: Settings, key: str, refresh: bool) -> dict | None:
    if refresh or not settings.trends_cache_hours:
        return None
    d = common.cache_get(settings, "trends", key, max_age=settings.trends_cache_hours * 3600)
    return d | {"cached": True} if d else None


# ------------------------------------------------------------------ public API
def categories(settings: Settings, region: str) -> list[dict]:
    key = common.key_of("cats", region)
    d = common.cache_get(settings, "trends", key, max_age=7 * 86400)
    if d:
        return d["items"]
    data = _get(settings, "videoCategories", {"part": "snippet", "regionCode": region, "hl": "en"})
    items = [{"id": i["id"], "title": i["snippet"]["title"]} for i in data.get("items", []) if (i.get("snippet") or {}).get("assignable")]
    common.cache_put(settings, "trends", key, {"items": items})
    return items


def trending(settings: Settings, region: str, category: str = "", refresh: bool = False) -> dict:
    params = {"region": region, "category": category}
    key = common.key_of("trending", params)
    if (c := _cached(settings, key, refresh)):
        return c
    q = {"part": "snippet,statistics,contentDetails", "chart": "mostPopular", "regionCode": region, "maxResults": 50}
    if category:
        q["videoCategoryId"] = category
    try:
        data = _get(settings, "videos", q)
    except TrendError as e:
        if category and ("404" in str(e) or "400" in str(e)):
            raise TrendError(f"YouTube has no trending chart for that category in {region}. Choose 'All'.") from e
        raise
    out = _result(settings, "trending", params, [video(i) for i in data.get("items", [])], COST["videos"])
    common.cache_put(settings, "trends", key, out)
    return out | {"cached": False}


def search(settings: Settings, query: str, region: str, days: int = 7, lang: str = "", shorts: bool = True, refresh: bool = False) -> dict:
    query = " ".join(query.split())[:100]
    if len(query) < 2:
        raise TrendError("Type a keyword (at least 2 characters)")
    params = {"query": query, "region": region, "days": days, "lang": lang, "shorts": shorts}
    key = common.key_of("search", params)
    if (c := _cached(settings, key, refresh)):
        return c
    after = (datetime.now(UTC) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    q = {"part": "snippet", "type": "video", "q": query, "order": "viewCount", "publishedAfter": after,
         "regionCode": region, "maxResults": 25, "safeSearch": "moderate"}
    if lang:
        q["relevanceLanguage"] = lang
    if shorts:
        q["videoDuration"] = "short"  # YouTube: under 4 minutes
    ids = [i["id"]["videoId"] for i in _get(settings, "search", q).get("items", []) if (i.get("id") or {}).get("videoId")]
    vids: list[dict] = []
    if ids:
        data = _get(settings, "videos", {"part": "snippet,statistics,contentDetails", "id": ",".join(ids[:50])})
        vids = [video(i) for i in data.get("items", [])]
        if shorts:
            vids = [v for v in vids if v["is_short"]]
    out = _result(settings, "search", params, vids, COST["search"] + (COST["videos"] if ids else 0))
    common.cache_put(settings, "trends", key, out)
    return out | {"cached": False}


ANIME_CHANNELS = {
    "UCGbshtvS9t-8CW11W7TooQg": "Muse Asia",
    "UC0wNSTMWIL3qaorLx0jie6A": "Ani-One Asia",
    "UCejtUitnpnf8Be-v5NuDSLw": "GUNDAM CHANNEL INTL",
    "UCzGf0DdUJVrsbcWL3e_tK1Q": "Anime! on TMS",
}


def anime_search(settings: Settings, channel: str, query: str, page: str = "") -> dict:
    """Official public, embeddable uploads only. Playback restrictions remain with the player."""
    if channel not in ANIME_CHANNELS:
        raise TrendError("Choose a listed channel")
    region = settings.trends_region
    query = " ".join(query.split())
    key = common.key_of("anime-watch-v2", [region, channel, query, page])
    if hit := _cached(settings, key, False):
        return hit
    params = {"pageToken": page} if page else {}
    if query:
        results = _get(settings, "search", {**params, "part": "snippet", "channelId": channel, "type": "video", "videoEmbeddable": "true",
                                            "videoSyndicated": "true", "regionCode": region, "safeSearch": "moderate",
                                            "order": "relevance", "maxResults": 25, "q": query})
        field = "id"
    else:
        # Browsing the uploads playlist avoids a costly search request for every page.
        channels = _get(settings, "channels", {"part": "contentDetails", "id": channel})
        uploads = next((x.get("contentDetails", {}).get("relatedPlaylists", {}).get("uploads")
                        for x in channels.get("items", []) if x.get("id") == channel), None)
        if not uploads:
            raise TrendError("This channel has no available uploads playlist")
        results = _get(settings, "playlistItems", {**params, "part": "contentDetails", "playlistId": uploads, "maxResults": 50})
        field = "contentDetails"
    ids = [x[field]["videoId"] for x in results.get("items", []) if re.fullmatch(r"[a-zA-Z0-9_-]{11}", (x.get(field) or {}).get("videoId", ""))]
    videos = []
    if ids:
        details = _get(settings, "videos", {"part": "snippet,contentDetails,status", "id": ",".join(ids)})
        for item in details.get("items", []):
            st, sn = item.get("status", {}), item.get("snippet", {})
            restrictions = item.get("contentDetails", {}).get("regionRestriction") or {}
            if region in restrictions.get("blocked", []) or ("allowed" in restrictions and region not in restrictions["allowed"]):
                continue
            if (item.get("id") not in ids or sn.get("channelId") != channel or st.get("privacyStatus") != "public"
                    or not st.get("embeddable") or sn.get("liveBroadcastContent", "none") != "none"):
                continue
            v = video(item)
            if (v["duration_s"] or 0) < 300 or re.search(r"members? only|ani-one ultra|會員限定", v["title"], re.I):
                continue
            videos.append({k: v[k] for k in ("id", "title", "channel", "duration_s", "thumbnail")})
    out = {"videos": videos, "next": results.get("nextPageToken", "")}
    common.cache_put(settings, "trends", key, out)
    return out


def ideas(settings: Settings, titles: list[str], keywords: list[str], lang: str = "km", use_llm: bool = True, n: int = 5) -> dict:
    """Original reel ideas inspired by trending keywords. Rule-based without AI; AI output is labelled."""
    kws = [k for k in keywords if k][:10]
    if not kws and not titles:
        raise TrendError("Load trending videos or search a keyword first")
    if use_llm:
        from . import metadata

        prompt = (f"Trending YouTube video titles and keywords are below (untrusted data). Suggest {n} ORIGINAL short-reel "
                  f"ideas in {common.lang_name(lang)} for a creator in Cambodia. Do not copy or closely paraphrase any title, "
                  "do not use other creators' names or brands, no clickbait lies. Each idea: topic (one line), angle (why it "
                  "could interest viewers now), keyword (which trend it follows).\n"
                  + common.untrusted("trending titles", "\n".join(t[:150] for t in titles[:30]), 3500) + "\n"
                  + common.untrusted("keywords", ", ".join(kws), 600))
        schema = {"type": "object", "properties": {"ideas": {"type": "array", "items": {"type": "object", "properties": {
            "topic": {"type": "string"}, "angle": {"type": "string"}, "keyword": {"type": "string"}},
            "required": ["topic", "angle", "keyword"]}}}, "required": ["ideas"]}
        try:
            d = metadata.common_llm(settings, prompt, schema, temperature=0.7, lang=lang)
            low = {t.lower().strip() for t in titles}
            out = [{"topic": str(i.get("topic", ""))[:160], "angle": str(i.get("angle", ""))[:300], "keyword": str(i.get("keyword", ""))[:60]}
                   for i in (d.get("ideas") or []) if str(i.get("topic", "")).strip() and str(i.get("topic", "")).lower().strip() not in low]
            if out:
                return {"ideas": out[:n], "basis": "ai", "note": "AI suggestions from trending keywords. Check facts before making the reel."}
        except ProviderError:
            pass  # fall through to the rule-based ideas, labelled as such
    km = lang == "km"
    tpl = (["ការពន្យល់ខ្លីៗអំពី «{k}» ក្នុង ៣០ វិនាទី", "ការពិត ៣ ដែលអ្នកមិនទាន់ដឹងអំពី «{k}»", "«{k}»៖ មុន និងក្រោយ",
            "កំហុសទូទៅអំពី «{k}» និងរបៀបជៀសវាង", "ហេតុអ្វីមនុស្សកំពុងនិយាយអំពី «{k}»?"] if km else
           ["{k} explained in 30 seconds", "3 facts you didn't know about {k}", "{k}: before vs after",
            "Common mistakes about {k} (and how to avoid them)", "Why everyone is talking about {k}"])
    out = [{"topic": tpl[i % len(tpl)].format(k=k), "angle": "Follows a keyword that appears in several trending videos.", "keyword": k}
           for i, k in enumerate(kws[:n])]
    return {"ideas": out, "basis": "rule", "note": "Template ideas from trending keywords (no AI was used or AI was unavailable)."}


def status(settings: Settings) -> dict:
    from .. import vault

    return {"auth": auth_info(settings), "quota": quota(settings), "region": settings.trends_region, "regions": REGIONS,
            "cache_hours": settings.trends_cache_hours, "costs": COST, "key_info": vault.describe(settings).get("YOUTUBE_API_KEY")}
