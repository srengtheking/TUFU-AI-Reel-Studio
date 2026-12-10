"""Optional stock media providers: Pexels, Pixabay (free user API keys), Openverse (keyless, CC images)
and Wikimedia Commons (keyless, freely licensed video clips).

Search results are normalised to :class:`StockItem` and cached on disk for 24 h (Pixabay's API terms
ask for result caching). Selected items are downloaded once, validated like uploads and stored in the
asset library with author, source page and licence metadata; ``origin`` (e.g. ``pexels:photo:123``)
prevents downloading the same item twice.
"""

from __future__ import annotations

import hashlib
import ipaddress
import re
import json
import socket
import time
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable
from urllib.parse import urlparse

import httpx

from ..config import Settings
from . import ProviderError

UA = "TUFU-AI-Reel-Studio/0.4 (local desktop app)"
CACHE_TTL = 24 * 3600
PROVIDERS = ("pexels", "pixabay", "openverse", "wikimedia")
LICENSES = {
    "pexels": ("Pexels License", "https://www.pexels.com/license/"),
    "pixabay": (
        "Pixabay Content License",
        "https://pixabay.com/service/license-summary/",
    ),
}


@dataclass
class StockItem:
    provider: str
    id: str
    kind: str  # image | video
    title: str
    preview_url: str
    download_url: str
    width: int
    height: int
    duration: float
    author: str
    author_url: str
    page_url: str
    license: str
    license_url: str
    keywords: str = ""  # provider tags / alt text, used for relevance ranking

    @property
    def origin(self) -> str:
        return f"{self.provider}:{self.kind}:{self.id}"

    @property
    def attribution(self) -> str:
        who = self.author or "unknown author"
        name = f'"{self.title}" ' if self.title else ""
        return f"{name}by {who} via {self.provider.capitalize()} ({self.license}) {self.page_url}".strip()

    def to_dict(self) -> dict:
        return {**asdict(self), "origin": self.origin, "attribution": self.attribution}


def status(settings: Settings) -> list[dict]:
    return [
        {
            "name": "pexels",
            "enabled": bool(settings.pexels_api_key),
            "kinds": ["image", "video"],
            "needs_key": True,
            "license": LICENSES["pexels"][0],
            "reason": (
                "" if settings.pexels_api_key else "Set PEXELS_API_KEY (free) in .env"
            ),
        },
        {
            "name": "pixabay",
            "enabled": bool(settings.pixabay_api_key),
            "kinds": ["image", "video"],
            "needs_key": True,
            "license": LICENSES["pixabay"][0],
            "reason": (
                "" if settings.pixabay_api_key else "Set PIXABAY_API_KEY (free) in .env"
            ),
        },
        {
            "name": "openverse",
            "enabled": settings.openverse_enabled,
            "kinds": ["image"],
            "needs_key": False,
            "license": "Creative Commons (per item; attribution required for BY licences)",
            "reason": "" if settings.openverse_enabled else "OPENVERSE_ENABLED=false",
        },
        {
            "name": "wikimedia",
            "enabled": settings.wikimedia_enabled,
            "kinds": ["video"],
            "needs_key": False,
            "license": "Free licences per file (CC0, public domain, CC BY, CC BY-SA); attribution kept",
            "reason": "" if settings.wikimedia_enabled else "WIKIMEDIA_ENABLED=false",
        },
    ]


def enabled(settings: Settings, kind: str = "image") -> list[str]:
    return [p["name"] for p in status(settings) if p["enabled"] and kind in p["kinds"]]


# ------------------------------------------------------------------ search
def _cache_path(settings: Settings, key: str) -> Path:
    d = settings.cache_dir / "stock"
    d.mkdir(parents=True, exist_ok=True)
    return d / (hashlib.sha256(key.encode()).hexdigest()[:32] + ".json")


def _get_json(url: str, params: dict, headers: dict | None = None) -> dict:
    try:
        r = httpx.get(
            url,
            params=params,
            headers={"User-Agent": UA, **(headers or {})},
            timeout=20,
        )
    except httpx.HTTPError as e:
        raise ProviderError(
            f"Stock search failed (network): {e.__class__.__name__}"
        ) from e
    if r.status_code in (401, 403):
        raise ProviderError("Stock search was refused: check the API key")
    if r.status_code == 429:
        raise ProviderError("Stock search rate limit reached; try again later")
    if r.status_code >= 400:
        raise ProviderError(f"Stock search failed: HTTP {r.status_code}")
    try:
        return r.json()
    except ValueError as e:
        raise ProviderError("Stock provider returned invalid JSON") from e


def search(
    settings: Settings,
    provider: str,
    query: str,
    kind: str = "image",
    orientation: str = "portrait",
    per_page: int = 15,
) -> list[StockItem]:
    query = " ".join(query.split())[:100]
    if not query:
        return []
    if provider not in PROVIDERS:
        raise ProviderError(f"Unknown stock provider '{provider}'")
    if provider not in enabled(settings, kind):
        st = next(p for p in status(settings) if p["name"] == provider)
        raise ProviderError(st["reason"] or f"{provider} does not provide {kind}s")
    if settings.stock_safe_search and EXPLICIT.search(query):
        raise ProviderError("Search blocked by the safe-search filter (STOCK_SAFE_SEARCH)")
    key = json.dumps([provider, kind, query.lower(), orientation, per_page])
    if provider == "pexels" and kind == "video":
        key += ":slug-title"
    cp = _cache_path(settings, key)
    if cp.exists() and time.time() - cp.stat().st_mtime < CACHE_TTL:
        try:
            return _safe(settings, [StockItem(**x) for x in json.loads(cp.read_text(encoding="utf-8"))])
        except (ValueError, TypeError):
            pass
    fn = {"pexels": _pexels, "pixabay": _pixabay, "openverse": _openverse, "wikimedia": _wikimedia}[provider]
    items = fn(settings, query, kind, orientation, per_page)
    cp.write_text(
        json.dumps([asdict(i) for i in items], ensure_ascii=False), encoding="utf-8"
    )
    return _safe(settings, items)


# Local explicit-content filter (on top of provider safe-search, which Openverse/Wikimedia tags miss):
# sexual/pornographic terms, slurs and graphic violence, matched as whole words in title, tags,
# categories and description. Deliberately conservative: a false positive only hides one result.
EXPLICIT = re.compile(
    r"\b(?:porn\w*|xxx|nsfw|nud(?:e|es|ity|ist\w*)|naked|topless|nipples?|genital\w*|penis\w*|vagina\w*|"
    r"vulva|erotic\w*|sex|sexual\w*|sexy|intercourse|masturbat\w*|orgasm\w*|anal|anus|fetish\w*|bdsm|"
    r"bondage|hentai|strip(?:per|pers|tease)|prostitut\w*|hookers?|lingerie|onlyfans|"
    r"fag(?:s|got\w*)?|nigg\w*|kikes?|spics?|chinks?|trann(?:y|ies)|retards?|whores?|sluts?|cunts?|rap(?:e|ed|ist)|"
    r"beheading\w*|decapitat\w*|gore|corpses?)\b",
    re.I,
)


def is_explicit(item: StockItem) -> bool:
    return bool(EXPLICIT.search(f"{item.title} {item.keywords}"))


def _safe(settings: Settings, items: list[StockItem]) -> list[StockItem]:
    return [i for i in items if not is_explicit(i)] if settings.stock_safe_search else items


def _pexels(
    settings: Settings, q: str, kind: str, orientation: str, n: int
) -> list[StockItem]:
    lic, lic_url = LICENSES["pexels"]
    hdr = {"Authorization": settings.pexels_api_key}
    params = {"query": q, "orientation": orientation, "per_page": n}
    out: list[StockItem] = []
    if kind == "image":
        data = _get_json("https://api.pexels.com/v1/search", params, hdr)
        for p in data.get("photos", []):
            src = p.get("src") or {}
            out.append(
                StockItem(
                    "pexels",
                    str(p.get("id")),
                    "image",
                    (p.get("alt") or "")[:200],
                    src.get("medium") or src.get("small") or "",
                    src.get("large2x") or src.get("original") or "",
                    int(p.get("width") or 0),
                    int(p.get("height") or 0),
                    0.0,
                    p.get("photographer") or "",
                    p.get("photographer_url") or "",
                    p.get("url") or "",
                    lic,
                    lic_url,
                )
            )
    else:
        data = _get_json("https://api.pexels.com/videos/search", params, hdr)
        for v in data.get("videos", []):
            files = [
                f
                for f in v.get("video_files", [])
                if (f.get("file_type") or "").endswith("mp4") and f.get("link")
            ]
            best = _pick_video_file(
                files, lambda f: (int(f.get("width") or 0), int(f.get("height") or 0))
            )
            if not best:
                continue
            user = v.get("user") or {}
            page = v.get("url") or ""
            match = re.fullmatch(r"/video/([^/]+)/?", urlparse(page).path)
            slug = match[1] if match else ""
            title = re.sub(r"(?:^|-)\d+$", "", slug).replace("-", " ").strip()
            out.append(
                StockItem(
                    "pexels",
                    str(v.get("id")),
                    "video",
                    title[:200],
                    v.get("image") or "",
                    best["link"],
                    int(best.get("width") or 0),
                    int(best.get("height") or 0),
                    float(v.get("duration") or 0),
                    user.get("name") or "",
                    user.get("url") or "",
                    page,
                    lic,
                    lic_url,
                )
            )
    return out


def _pixabay(
    settings: Settings, q: str, kind: str, orientation: str, n: int
) -> list[StockItem]:
    lic, lic_url = LICENSES["pixabay"]
    params: dict = {
        "key": settings.pixabay_api_key,
        "q": q,
        "safesearch": "true" if settings.stock_safe_search else "false",
        "per_page": max(3, n),
    }
    out: list[StockItem] = []
    if kind == "image":
        params.update(
            image_type="photo",
            orientation="vertical" if orientation == "portrait" else "all",
        )
        data = _get_json("https://pixabay.com/api/", params)
        for h in data.get("hits", []):
            out.append(
                StockItem(
                    "pixabay",
                    str(h.get("id")),
                    "image",
                    (h.get("tags") or "")[:200],
                    h.get("webformatURL") or "",
                    h.get("largeImageURL") or h.get("webformatURL") or "",
                    int(h.get("imageWidth") or 0),
                    int(h.get("imageHeight") or 0),
                    0.0,
                    h.get("user") or "",
                    f"https://pixabay.com/users/{h.get('user')}-{h.get('user_id')}/",
                    h.get("pageURL") or "",
                    lic,
                    lic_url,
                )
            )
    else:
        data = _get_json("https://pixabay.com/api/videos/", params)
        for h in data.get("hits", []):
            vids = [
                dict(v, name=k)
                for k, v in (h.get("videos") or {}).items()
                if isinstance(v, dict) and v.get("url")
            ]
            best = _pick_video_file(
                vids, lambda f: (int(f.get("width") or 0), int(f.get("height") or 0))
            )
            if not best:
                continue
            out.append(
                StockItem(
                    "pixabay",
                    str(h.get("id")),
                    "video",
                    (h.get("tags") or "")[:200],
                    best.get("thumbnail") or "",
                    best["url"],
                    int(best.get("width") or 0),
                    int(best.get("height") or 0),
                    float(h.get("duration") or 0),
                    h.get("user") or "",
                    f"https://pixabay.com/users/{h.get('user')}-{h.get('user_id')}/",
                    h.get("pageURL") or "",
                    lic,
                    lic_url,
                )
            )
    return out


def _openverse(
    settings: Settings, q: str, kind: str, orientation: str, n: int
) -> list[StockItem]:
    params = {
        "q": q,
        "license_type": "commercial,modification",
        "page_size": n,
        "mature": "false" if settings.stock_safe_search else "true",
    }
    if orientation == "portrait":
        params["aspect_ratio"] = "tall"
    data = _get_json("https://api.openverse.org/v1/images/", params)
    out: list[StockItem] = []
    for r in data.get("results", []):
        if settings.stock_safe_search and r.get("mature"):
            continue
        lic = f"CC {str(r.get('license') or '').upper()} {r.get('license_version') or ''}".strip()
        if (r.get("license") or "").lower() in ("pdm", "cc0"):
            lic = (r.get("license") or "").upper()
        out.append(
            StockItem(
                "openverse",
                str(r.get("id")),
                "image",
                (r.get("title") or "")[:200],
                r.get("thumbnail") or r.get("url") or "",
                r.get("url") or "",
                int(r.get("width") or 0),
                int(r.get("height") or 0),
                0.0,
                r.get("creator") or "",
                r.get("creator_url") or "",
                r.get("foreign_landing_url") or "",
                lic,
                r.get("license_url") or "",
                " ".join(str(t.get("name", "")) for t in (r.get("tags") or []) if isinstance(t, dict))[:400],
            )
        )
    return out


WIKI_API = "https://commons.wikimedia.org/w/api.php"
# Licences accepted from Commons (all allow commercial use + modification; BY/BY-SA need attribution,
# BY-SA also requires sharing adaptations under the same licence: recorded with the asset).
_WIKI_OK = re.compile(r"^(cc0|public domain|pd\b|pd-|cc by(-sa)? \d)", re.I)
_TAG = re.compile(r"<[^>]+>")


def _plain(html: str) -> str:
    return " ".join(_TAG.sub(" ", html or "").replace("&amp;", "&").replace("&quot;", '"').split())


_wiki_last = [0.0]
WIKI_MIN_INTERVAL = 1.0  # seconds between Commons API calls (anonymous API rate limits)


def _wiki_ua(settings: Settings) -> str:
    """User-Agent with the user's contact (Wikimedia robot policy), for API calls and file downloads."""
    c = settings.wikimedia_contact
    return f"{UA[:-1]}; {c})" if c else UA


def _wiki_get(settings: Settings, params: dict) -> dict:
    """Commons API call with a policy-compliant User-Agent, pacing and actionable refusals."""
    wait = _wiki_last[0] + WIKI_MIN_INTERVAL - time.time()
    if wait > 0:
        time.sleep(wait)
    contact = settings.wikimedia_contact
    ua = _wiki_ua(settings)
    try:
        r = httpx.get(WIKI_API, params=params, headers={"User-Agent": ua}, timeout=20)
    except httpx.HTTPError as e:
        raise ProviderError(f"Wikimedia search failed (network): {e.__class__.__name__}") from e
    finally:
        _wiki_last[0] = time.time()
    if r.status_code == 403:
        raise ProviderError(
            "Wikimedia refused the request (robot policy). Add your email or website as WIKIMEDIA_CONTACT "
            "in .env: Wikimedia asks API clients for contact details"
            + ("" if not contact else "; if it is set, try again later")
        )
    if r.status_code == 429:
        raise ProviderError("Wikimedia rate limit reached; try again in a few minutes")
    if r.status_code >= 400:
        raise ProviderError(f"Wikimedia search failed: HTTP {r.status_code}")
    try:
        return r.json()
    except ValueError as e:
        raise ProviderError("Wikimedia returned invalid JSON") from e


def _wikimedia(settings: Settings, q: str, kind: str, orientation: str, n: int) -> list[StockItem]:
    if kind != "video":
        return []
    params = {
        "action": "query", "format": "json", "generator": "search", "gsrnamespace": 6,
        "gsrsearch": f"filetype:video {q}", "gsrlimit": min(max(n, 1), 20),
        "prop": "imageinfo|videoinfo", "iiprop": "url|size|mime|extmetadata", "iiurlwidth": 320, "viprop": "derivatives",
        "iiextmetadatafilter": "LicenseShortName|LicenseUrl|Artist|ImageDescription|Categories|ObjectName",
    }
    data = _wiki_get(settings, params)
    pages = sorted((data.get("query") or {}).get("pages", {}).values(), key=lambda p: p.get("index", 0))
    out: list[StockItem] = []
    for pg in pages:
        ii = (pg.get("imageinfo") or [{}])[0]
        meta = ii.get("extmetadata") or {}
        lic = _plain((meta.get("LicenseShortName") or {}).get("value", ""))
        if not _WIKI_OK.match(lic):
            continue  # unknown / GFDL-only / non-free: skip
        dur = float(ii.get("duration") or 0)
        if dur < 2:
            continue
        derivs = [d for d in (pg.get("videoinfo") or [{}])[0].get("derivatives", [])
                  if "webm" in str(d.get("type", "")) and d.get("width") and d.get("height")]
        f = _pick_video_file(derivs, lambda d: (int(d["width"]), int(d["height"])))
        if not f:
            continue
        name = re.sub(r"^File:|\.[A-Za-z0-9]+$", "", pg.get("title", "")).replace("_", " ")
        cats = _plain((meta.get("Categories") or {}).get("value", "")).replace("|", " ")
        desc = _plain((meta.get("ImageDescription") or {}).get("value", ""))
        out.append(
            StockItem(
                "wikimedia", str(pg.get("pageid")), "video", name[:200],
                ii.get("thumburl") or "", f["src"], int(f["width"]), int(f["height"]), dur,
                _plain((meta.get("Artist") or {}).get("value", ""))[:120], "",
                ii.get("descriptionurl") or "", lic,
                _plain((meta.get("LicenseUrl") or {}).get("value", "")),
                f"{cats} {desc}"[:400],
            )
        )
    return out


def _pick_video_file(
    files: list[dict], dims: Callable[[dict], tuple[int, int]]
) -> dict | None:
    """Prefer the smallest file that still covers 1080 px on the short side (keeps downloads small)."""
    ok = [f for f in files if min(dims(f)) > 0]
    if not ok:
        return None
    big = sorted(
        [f for f in ok if min(dims(f)) >= 1080], key=lambda f: dims(f)[0] * dims(f)[1]
    )
    if big:
        return big[0]
    return max(ok, key=lambda f: dims(f)[0] * dims(f)[1])


def _stem(w: str) -> str:
    w = w.lower()
    for suf in ("ies", "es", "s"):
        if len(w) > 4 and w.endswith(suf):
            return w[: -len(suf)] + ("y" if suf == "ies" else "")
    return w


def query_terms(query: str) -> set[str]:
    return {_stem(w) for w in query.split() if len(w) >= 3}


def relevance(item: StockItem, query: str) -> float:
    """How well the item's own title/tags match the query (title matches count more).

    Returns -1 when the item has no descriptive metadata at all (unknown relevance)."""
    words = query_terms(query)
    if not words:
        return 0.0
    title = {_stem(w) for w in re.findall(r"[A-Za-z]{3,}", item.title)}
    tags = {_stem(w) for w in re.findall(r"[A-Za-z]{3,}", item.keywords)}
    if not title and not tags:
        return -1.0
    return 2.0 * len(words & title) + 1.0 * len(words & (tags - title))


def evidence(item: StockItem, terms: set[str]) -> int | None:
    """Count stemmed query terms in the item's title/tags, or return None for unknown relevance."""
    have = {_stem(w) for w in re.findall(r"[A-Za-z]{3,}", f"{item.title} {item.keywords}")}
    return len(terms & have) if have else None


def coverage(item: StockItem, query: str) -> float:
    """Share of the query's words found in the item's title/tags (0..1); -1 = item has no metadata."""
    terms = query_terms(query)
    if not terms:
        return 0.0
    hits = evidence(item, terms)
    return -1.0 if hits is None else hits / len(terms)


def title_match(item: StockItem, query: str) -> bool:
    """True when a descriptive title shares a query word (tags alone can be far off); untitled -> True."""
    title = {_stem(w) for w in re.findall(r"[A-Za-z]{3,}", item.title)}
    if len(title) < 2:
        return True
    return bool(title & query_terms(query))


def crop_quality(width: int, height: int, target: tuple[int, int]) -> float:
    """0..1: how much of the output resolution survives a centre crop ("cover") to the target frame.
    A 1920x1080 clip in a 1080x1920 reel keeps 1080/1920 of the needed height (0.56); 854x480 keeps 0.25."""
    if not width or not height:
        return 0.5
    tw, th = target
    return min(1.0, 1.0 / max(tw / width, th / height))


def rank(
    items: list[StockItem],
    target: tuple[int, int],
    seconds: float = 0,
    used: set[str] | None = None,
    query: str = "",
) -> list[StockItem]:
    """Order candidates: relevant to the query, matching orientation, enough resolution,
    long enough (video), not reused."""
    tw, th = target
    portrait = th > tw
    used = used or set()

    def score(it: StockItem) -> float:
        s = 0.0
        if query:
            s += 2.0 * max(0.0, relevance(it, query))
        if it.width and it.height:
            s += 3 if (it.height > it.width) == portrait else 0
            s += crop_quality(it.width, it.height, target) * 3
        if it.kind == "video" and seconds:
            s += 1.5 if it.duration >= seconds else it.duration / seconds
        if it.origin in used:
            s -= 10
        return s

    return sorted(items, key=score, reverse=True)


# ------------------------------------------------------------------ download
def _check_public_url(url: str) -> None:
    p = urlparse(url)
    if p.scheme != "https" or not p.hostname:
        raise ProviderError("Stock media URL must be https")
    try:
        infos = socket.getaddrinfo(p.hostname, 443)
    except OSError as e:
        raise ProviderError(f"Cannot resolve {p.hostname}") from e
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_reserved
            or ip.is_multicast
        ):
            raise ProviderError("Refusing to download from a private network address")


# A stalled host must not hold a scene for minutes: give up after 10 s to connect or 30 s without data,
# then the next candidate / Openverse's cached copy is tried.
FETCH_TIMEOUT = httpx.Timeout(30.0, connect=10.0)
# ... and a host that trickles data must not either (a Commons clip once took 3+ min before failing):
FETCH_DEADLINE = {"image": 60.0, "video": 120.0}
FETCH_PROJECT_AFTER = 8.0  # seconds of transfer before the rate is trusted to predict the finish


def _fetch(url: str, dest: Path, limit: int, check: Callable[[], None] | None, ua: str = UA,
           deadline: float = 120.0) -> None:
    """Stream ``url`` to ``dest``; every redirect hop is checked against private addresses."""
    size = 0
    t_end = time.monotonic() + deadline
    for _ in range(5):
        _check_public_url(url)
        try:
            with httpx.stream("GET", url, headers={"User-Agent": ua}, timeout=FETCH_TIMEOUT, follow_redirects=False) as r:
                if r.status_code in (301, 302, 303, 307, 308) and r.headers.get("location"):
                    url = str(httpx.URL(url).join(r.headers["location"]))
                    continue
                if r.status_code >= 400:
                    raise ProviderError(f"Download failed: HTTP {r.status_code}")
                total = int(r.headers.get("content-length") or 0)
                if total > limit:
                    raise ProviderError(f"Stock file is larger than {limit // (1024 * 1024)} MB ({total / 1e6:.0f} MB)")
                t0 = time.monotonic()
                with dest.open("wb") as f:
                    for chunk in r.iter_bytes(1 << 16):
                        size += len(chunk)
                        if size > limit:
                            raise ProviderError(f"Stock file is larger than {limit // (1024 * 1024)} MB")
                        f.write(chunk)
                        if check:
                            check()
                        now = time.monotonic()
                        if now > t_end:
                            raise ProviderError(
                                f"Download too slow (gave up after {deadline:.0f} s, {size / 1e6:.1f} MB received)"
                            )
                        # known size: give up early when this transfer rate cannot finish before the deadline
                        if total and now - t0 >= FETCH_PROJECT_AFTER and size < total:
                            eta = (total - size) / (size / (now - t0))
                            if now + eta > t_end:
                                raise ProviderError(
                                    f"Download too slow ({size / (now - t0) / 1e6:.2f} MB/s, "
                                    f"{total / 1e6:.0f} MB would take {now - t0 + eta:.0f} s)"
                                )
                return
        except httpx.HTTPError as e:
            raise ProviderError(f"Download failed (network): {e.__class__.__name__}") from e
    raise ProviderError("Too many redirects")


def download(
    settings: Settings,
    item: StockItem,
    tags: str = "",
    check: Callable[[], None] | None = None,
) -> dict:
    """Download (or reuse) a stock item and return the asset record."""
    from ..assets import check_quota, ingest_file
    from ..repository import AssetRepo

    existing = AssetRepo(settings).find_by_origin(item.origin)
    if existing:
        return existing
    limit = settings.stock_max_download_mb * 1024 * 1024
    check_quota(settings, 0)
    settings.tmp_dir.mkdir(parents=True, exist_ok=True)
    tmp = settings.tmp_dir / f"stock-{uuid.uuid4().hex}"
    urls = [item.download_url]
    if item.provider == "openverse" and item.preview_url.startswith("https://api.openverse.org/"):
        # Openverse proxies a cached copy (about 1024 px tall) when the original host is down or gone
        urls.append(item.preview_url + ("&" if "?" in item.preview_url else "?") + "full_size=true")
    errors: list[str] = []
    for url in urls:
        try:
            # Wikimedia's robot policy applies to its file host too (Openverse lists many Commons files)
            host = (urlparse(url).hostname or "").lower()
            ua = _wiki_ua(settings) if host == "wikimedia.org" or host.endswith(".wikimedia.org") else UA
            _fetch(url, tmp, limit, check, ua, FETCH_DEADLINE.get(item.kind, 120.0))
            break
        except ProviderError as e:
            tmp.unlink(missing_ok=True)
            errors.append(str(e))
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
    else:
        raise ProviderError("; ".join(errors))
    ext = Path(urlparse(item.download_url).path).suffix.lower()[:5] or (
        ".mp4" if item.kind == "video" else ".jpg"
    )
    try:
        return ingest_file(
            tmp,
            settings,
            original_name=f"{item.provider}-{item.id}{ext}",
            source=f"{item.provider.capitalize()}: {item.page_url}"[:300],
            license=f"{item.license} {item.license_url}".strip(),
            origin=item.origin,
            attribution=item.attribution,
            tags=tags or item.title,
            expect={item.kind},
        )
    except ValueError as e:  # UploadError
        raise ProviderError(f"Downloaded {item.provider} file was rejected: {e}") from e


def find_listed(settings: Settings, provider: str, item_id: str, kind: str) -> StockItem | None:
    """The item as returned by a recent (cached) search, or None. Import only trusts this copy."""
    d = settings.cache_dir / "stock"
    if not d.exists():
        return None
    for f in sorted(d.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)[:500]:
        if time.time() - f.stat().st_mtime > CACHE_TTL:
            continue
        try:
            rows = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for r in rows:
            if r.get("provider") == provider and str(r.get("id")) == item_id and r.get("kind") == kind:
                try:
                    return StockItem(**r)
                except TypeError:
                    return None
    return None
