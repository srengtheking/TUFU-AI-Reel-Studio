"""Optional stock media providers: Pexels, Pixabay (free user API keys) and Openverse (keyless, CC).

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

UA = "TUFU-AI-Reel-Studio/0.3 (local desktop app)"
CACHE_TTL = 24 * 3600
PROVIDERS = ("pexels", "pixabay", "openverse")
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
    key = json.dumps([provider, kind, query.lower(), orientation, per_page])
    cp = _cache_path(settings, key)
    if cp.exists() and time.time() - cp.stat().st_mtime < CACHE_TTL:
        try:
            return [StockItem(**x) for x in json.loads(cp.read_text(encoding="utf-8"))]
        except (ValueError, TypeError):
            pass
    fn = {"pexels": _pexels, "pixabay": _pixabay, "openverse": _openverse}[provider]
    items = fn(settings, query, kind, orientation, per_page)
    cp.write_text(
        json.dumps([asdict(i) for i in items], ensure_ascii=False), encoding="utf-8"
    )
    return items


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
            out.append(
                StockItem(
                    "pexels",
                    str(v.get("id")),
                    "video",
                    "",
                    v.get("image") or "",
                    best["link"],
                    int(best.get("width") or 0),
                    int(best.get("height") or 0),
                    float(v.get("duration") or 0),
                    user.get("name") or "",
                    user.get("url") or "",
                    v.get("url") or "",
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
        "safesearch": "true",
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
        "mature": "false",
    }
    if orientation == "portrait":
        params["aspect_ratio"] = "tall"
    data = _get_json("https://api.openverse.org/v1/images/", params)
    out: list[StockItem] = []
    for r in data.get("results", []):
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


def relevance(item: StockItem, query: str) -> float:
    """How well the item's own title/tags match the query (title matches count more).

    Returns -1 when the item has no descriptive metadata at all (unknown relevance)."""
    words = {_stem(w) for w in query.split() if len(w) >= 3}
    if not words:
        return 0.0
    title = {_stem(w) for w in re.findall(r"[A-Za-z]{3,}", item.title)}
    tags = {_stem(w) for w in re.findall(r"[A-Za-z]{3,}", item.keywords)}
    if not title and not tags:
        return -1.0
    return 2.0 * len(words & title) + 1.0 * len(words & (tags - title))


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
            s += min(1.0, min(it.width, it.height) / min(tw, th)) * 2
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


def _fetch(url: str, dest: Path, limit: int, check: Callable[[], None] | None) -> None:
    """Stream ``url`` to ``dest``; every redirect hop is checked against private addresses."""
    size = 0
    for _ in range(5):
        _check_public_url(url)
        try:
            with httpx.stream("GET", url, headers={"User-Agent": UA}, timeout=60, follow_redirects=False) as r:
                if r.status_code in (301, 302, 303, 307, 308) and r.headers.get("location"):
                    url = str(httpx.URL(url).join(r.headers["location"]))
                    continue
                if r.status_code >= 400:
                    raise ProviderError(f"Download failed: HTTP {r.status_code}")
                with dest.open("wb") as f:
                    for chunk in r.iter_bytes(1 << 16):
                        size += len(chunk)
                        if size > limit:
                            raise ProviderError(f"Stock file is larger than {limit // (1024 * 1024)} MB")
                        f.write(chunk)
                        if check:
                            check()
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
            _fetch(url, tmp, limit, check)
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
