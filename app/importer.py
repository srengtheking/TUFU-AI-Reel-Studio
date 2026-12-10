"""Import a video from a link (direct file, public Google Drive share, or a supported platform via yt-dlp).

Safety rules (see docs/features/URL_IMPORT.md):
* http/https only, ports 80/443, no credentials in the URL; every hop (redirects included) must resolve to a public
  address, and the address actually connected to is checked again (DNS-rebinding protection) for direct downloads.
* Platform links go through yt-dlp restricted to a small allow-list of extractors (no generic extractor, so no
  arbitrary hosts), without cookies, accounts, netrc or login. Private, members-only, age-gated, paywalled, live and
  DRM-protected videos are refused with an actionable message (upload an authorized copy instead).
* Size, duration and wall-clock limits; downloads stream to a job work folder and are removed on failure.
* URLs never appear in log/job messages: ``display_url`` strips the query string and anything after the path.
* The user must confirm they own the video or have permission to reuse it; the confirmation is stored with the asset.
"""

from __future__ import annotations

import dataclasses
import hashlib
import html
import ipaddress
import json
import re
import socket
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urljoin, urlparse

import httpx

from .config import Settings
from .db import immediate, session
from .media.ffmpeg import Cancelled
from .providers import ProviderError

UA = "TUFU-AI-Reel-Studio/0.6 (local desktop app; user-initiated import)"
TIMEOUT = httpx.Timeout(30.0, connect=10.0)
VIDEO_EXT = (".mp4", ".mov", ".m4v", ".webm", ".mkv")
VIDEO_CT = ("video/", "application/octet-stream", "binary/octet-stream", "application/x-matroska")

# platform -> host suffixes. Only these hosts are handed to yt-dlp.
PLATFORM_HOSTS: dict[str, tuple[str, ...]] = {
    "youtube": ("youtube.com", "youtu.be", "youtube-nocookie.com"),
    "facebook": ("facebook.com", "fb.watch", "fb.com"),
    "tiktok": ("tiktok.com",),
    "vimeo": ("vimeo.com",),
    "drive": ("drive.google.com", "drive.usercontent.google.com", "docs.google.com"),
}
PLATFORM_LABELS = {"youtube": "YouTube", "facebook": "Facebook", "tiktok": "TikTok", "vimeo": "Vimeo",
                   "drive": "Google Drive", "direct": "Direct video link"}
# yt-dlp extractor-name regexes per platform (anchored by yt-dlp's re.match); never the generic extractor.
EXTRACTORS: dict[str, list[str]] = {
    "youtube": [r"youtube$", r"youtube:shorts"],
    "facebook": [r"facebook$", r"facebook:reel", r"fb\.watch"],
    "tiktok": [r"tiktok$", r"vm\.tiktok"],
    "vimeo": [r"vimeo$"],
}
_TRACKING = re.compile(r"^(utm_\w+|fbclid|gclid|si|feature|igshid|is_from_webapp|sender_device|mibextid|rdid|share_\w+)$")


_contact = ""  # set from settings (WIKIMEDIA_CONTACT): sites such as Wikimedia require contact info in the User-Agent


def _ua() -> str:
    return f"{UA[:-1]}; {_contact})" if _contact else UA


def _client() -> httpx.Client:  # patched in tests (httpx.MockTransport)
    return httpx.Client(timeout=TIMEOUT)


class ImportError_(ProviderError):  # noqa: N801 - avoid shadowing the builtin ImportError
    """Actionable import failure (message is shown to the user and never contains the URL)."""


@dataclasses.dataclass
class Source:
    url: str  # normalized URL (used for the download; never logged)
    platform: str
    key: str  # sha256 of the normalized URL (duplicate detection)
    display: str  # redacted form for UI/logs
    media_id: str = ""  # platform video id / Drive file id


# ------------------------------------------------------------------ URL parsing and normalization
def _host_matches(host: str, suffixes: tuple[str, ...]) -> bool:
    return any(host == s or host.endswith("." + s) for s in suffixes)


def detect_platform(url: str) -> str:
    host = (urlparse(url).hostname or "").lower().rstrip(".")
    for name, suffixes in PLATFORM_HOSTS.items():
        if _host_matches(host, suffixes):
            return name
    return "direct"


def display_url(url: str) -> str:
    """Scheme, host and path only (query strings may carry signatures or private tokens)."""
    p = urlparse(url)
    path = p.path if len(p.path) <= 80 else p.path[:77] + "..."
    return f"{p.scheme}://{(p.hostname or '').lower()}{path}" + ("?…" if p.query else "")


def _youtube_id(p) -> str:  # type: ignore[no-untyped-def]
    host = (p.hostname or "").lower()
    if host.endswith("youtu.be"):
        return p.path.strip("/").split("/")[0]
    q = parse_qs(p.query)
    if q.get("v"):
        return q["v"][0]
    m = re.match(r"^/(?:shorts|live|embed|v)/([\w-]{6,20})", p.path)
    return m.group(1) if m else ""


def _drive_id(p) -> str:  # type: ignore[no-untyped-def]
    m = re.search(r"/(?:file/)?d/([\w-]{10,})", p.path)
    if m:
        return m.group(1)
    q = parse_qs(p.query)
    return (q.get("id") or [""])[0]


def parse(url: str) -> Source:
    """Validate the shape of a user-supplied link and normalize it (no network access)."""
    url = (url or "").strip()
    if not url or len(url) > 2000:
        raise ImportError_("Paste a full video link (https://…)")
    if not re.match(r"^https?://", url, re.I):
        url = "https://" + url if re.match(r"^[\w.-]+\.[a-z]{2,}/", url, re.I) else url
    p = urlparse(url)
    if p.scheme.lower() not in ("http", "https") or not p.hostname:
        raise ImportError_("Only http:// and https:// video links can be imported")
    if p.username or p.password:
        raise ImportError_("Links with a user name or password are not accepted")
    try:
        port = p.port
    except ValueError as e:
        raise ImportError_("The link has an invalid port") from e
    if port not in (None, 80, 443):
        raise ImportError_("Only standard web ports (80/443) are allowed for imports")
    host = p.hostname.lower().rstrip(".")
    try:  # literal IPs must be public too (checked again after DNS resolution)
        ip = ipaddress.ip_address(host.strip("[]"))
        if not ip.is_global:
            raise ImportError_("Links to private, local or reserved network addresses are blocked")
    except ValueError:
        if host == "localhost" or host.endswith((".localhost", ".local", ".internal", ".lan", ".home.arpa")) or "." not in host:
            raise ImportError_("Links to local network names are blocked") from None
    platform = detect_platform(url)
    media_id = ""
    if platform == "youtube":
        media_id = _youtube_id(p)
        if not re.fullmatch(r"[\w-]{6,20}", media_id or ""):
            if "list=" in p.query or p.path.startswith(("/playlist", "/@", "/channel", "/c/", "/user")):
                raise ImportError_("Playlists and channels are not imported. Paste the link of a single video.")
            raise ImportError_("This YouTube link does not point to a single video")
        norm = f"https://www.youtube.com/watch?v={media_id}"
    elif platform == "drive":
        if "/folders/" in p.path:
            raise ImportError_("Google Drive folders are not imported. Share and paste the link of one video file.")
        media_id = _drive_id(p)
        if not re.fullmatch(r"[\w-]{10,}", media_id or ""):
            raise ImportError_("Use a Google Drive file link (…/file/d/<id>/view) shared as 'Anyone with the link'")
        norm = f"https://drive.google.com/file/d/{media_id}"
    else:
        q = [(k, v) for k, vs in parse_qs(p.query, keep_blank_values=True).items() for v in vs if not _TRACKING.match(k)]
        if platform in ("tiktok", "vimeo"):
            q = []
        elif platform == "facebook":
            q = [(k, v) for k, v in q if k in ("v", "story_fbid", "id")]
        norm = f"{p.scheme.lower()}://{host}{p.path or '/'}" + (f"?{urlencode(sorted(q))}" if q else "")
        if platform == "tiktok":
            m = re.search(r"/video/(\d+)", p.path)
            media_id = m.group(1) if m else ""
    return Source(url=norm, platform=platform, key=hashlib.sha256(norm.encode()).hexdigest(), display=display_url(norm),
                  media_id=media_id)


# ------------------------------------------------------------------ SSRF protection
def _check_ip(ip: str) -> None:
    addr = ipaddress.ip_address(ip.split("%")[0])
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped:
        addr = addr.ipv4_mapped
    if not addr.is_global or addr.is_multicast:
        raise ImportError_("The link resolves to a private, local or reserved network address and was blocked")


def check_host(url: str) -> None:
    p = urlparse(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        raise ImportError_("Redirected to an unsupported link type")
    try:
        infos = socket.getaddrinfo(p.hostname, p.port or (443 if p.scheme == "https" else 80), proto=socket.IPPROTO_TCP)
    except OSError as e:
        raise ImportError_(f"Cannot resolve the host {p.hostname}") from e
    if not infos:
        raise ImportError_(f"Cannot resolve the host {p.hostname}")
    for info in infos:
        _check_ip(str(info[4][0]))


def _check_peer(r: httpx.Response) -> None:
    """Re-check the address actually connected to (defeats DNS rebinding between check_host and connect)."""
    ns = r.extensions.get("network_stream")
    addr = ns.get_extra_info("server_addr") if ns is not None else None
    if addr:
        _check_ip(str(addr[0]))


def _open(client: httpx.Client, url: str, *, max_redirects: int = 6, headers: dict | None = None) -> tuple[httpx.Response, str]:
    """GET with manual redirects (each hop re-validated). Caller must close the response."""
    for _ in range(max_redirects + 1):
        parse(url) if detect_platform(url) == "direct" else None  # shape checks (ports, credentials, local names)
        check_host(url)
        req = client.build_request("GET", url, headers={"User-Agent": _ua(), **(headers or {})})
        r = client.send(req, stream=True, follow_redirects=False)
        try:
            _check_peer(r)
        except BaseException:
            r.close()
            raise
        if r.status_code in (301, 302, 303, 307, 308) and r.headers.get("location"):
            nxt = urljoin(url, r.headers["location"])
            r.close()
            if urlparse(nxt).scheme not in ("http", "https"):
                raise ImportError_("The link redirected to an unsupported address")
            url = nxt
            continue
        return r, url
    raise ImportError_("Too many redirects")


def _filename(r: httpx.Response, url: str) -> str:
    cd = r.headers.get("content-disposition", "")
    m = re.search(r"filename\*=UTF-8''([^;]+)", cd) or re.search(r'filename="?([^";]+)"?', cd)
    name = m.group(1) if m else Path(urlparse(url).path).name
    from urllib.parse import unquote

    name = re.sub(r"[^\w.\- ()\[\]]+", "_", unquote(name)).strip(" ._")[:120]
    return name or "video"


# ------------------------------------------------------------------ direct links and Google Drive
def _drive_urls(file_id: str) -> str:
    return f"https://drive.google.com/uc?export=download&id={file_id}"


def _drive_confirm(body: str, base: str) -> str | None:
    """Google Drive shows a 'can't scan this file for viruses — Download anyway' form for large public files.
    Return the form target (equivalent to the user pressing Download anyway) or None."""
    m = re.search(r'<form[^>]+id="download-form"[^>]+action="([^"]+)"[^>]*>(.*?)</form>', body, re.S)
    if not m:
        return None
    action = html.unescape(m.group(1))
    fields = dict(re.findall(r'<input[^>]+type="hidden"[^>]+name="([^"]+)"[^>]+value="([^"]*)"', m.group(2)))
    if detect_platform(urljoin(base, action)) != "drive":
        return None
    return urljoin(base, action) + "?" + urlencode({k: html.unescape(v) for k, v in fields.items()})


def _http_source(client: httpx.Client, src: Source) -> tuple[httpx.Response, str]:
    """Open the media response for a direct or Drive link (status 2xx, a video content type)."""
    if src.platform == "drive":
        r, final = _open(client, _drive_urls(src.media_id))
        ct = r.headers.get("content-type", "")
        if r.status_code in (401, 403, 404) or ("accounts.google.com" in final):
            r.close()
            raise ImportError_("This Google Drive file is private or does not exist. Share it as 'Anyone with the link' "
                               "(only if you own it or have permission), or download it and upload the file here.")
        if ct.startswith("text/html"):
            raw = b""
            for chunk in r.iter_bytes(1 << 16):
                raw += chunk
                if len(raw) > 400_000:
                    break
            body = raw.decode("utf-8", "replace")
            r.close()
            nxt = _drive_confirm(body, final)
            if not nxt:
                if "quota" in body.lower() and "exceeded" in body.lower():
                    raise ImportError_("Google Drive says the download quota for this file is exceeded. Try later, or download "
                                       "it in your browser and upload it here.")
                raise ImportError_("Google Drive did not offer a download for this file (it may be private, a folder or "
                                   "not a video). Download it in your browser and upload it here.")
            r, final = _open(client, nxt)
    else:
        r, final = _open(client, src.url)
    if r.status_code in (401, 403, 429):
        r.close()
        why = ("is rate-limiting downloads; wait a few minutes and retry" if r.status_code == 429 else
               "refused the download: the video may be private or login-protected, or the site blocks automated downloads")
        hint = " For Wikimedia, set WIKIMEDIA_CONTACT (their robot policy)." if "wikimedia.org" in final else ""
        raise ImportError_(f"The server {why} (HTTP {r.status_code}).{hint} You can also download your authorized copy in "
                           "the browser and upload it here.")
    if r.status_code >= 400:
        r.close()
        raise ImportError_(f"The link returned HTTP {r.status_code}")
    ct = r.headers.get("content-type", "").split(";")[0].strip().lower()
    name = _filename(r, final)
    if not (ct.startswith(VIDEO_CT) or name.lower().endswith(VIDEO_EXT)):
        r.close()
        if ct.startswith("text/html"):
            raise ImportError_("This link opens a web page, not a video file. Paste a direct video link (MP4/MOV/WEBM), a "
                               "supported platform link, or upload the file.")
        raise ImportError_(f"The link is not a video file (content type '{ct or 'unknown'}')")
    return r, name


def _stream_to(r: httpx.Response, dest: Path, limit: int, deadline: float, progress: Callable[[float, str], None] | None,
               check: Callable[[], None] | None) -> int:
    total = int(r.headers.get("content-length") or 0)
    if total > limit:
        raise ImportError_(f"The video is larger than the import limit ({limit // (1024 * 1024)} MB)")
    size, last = 0, 0.0
    with dest.open("wb") as f:
        for chunk in r.iter_bytes(1 << 16):
            size += len(chunk)
            if size > limit:
                raise ImportError_(f"The video is larger than the import limit ({limit // (1024 * 1024)} MB)")
            f.write(chunk)
            now = time.monotonic()
            if now > deadline:
                raise ImportError_("The download took too long and was stopped (IMPORT_TIMEOUT_S)")
            if now - last > 0.5:
                last = now
                if check:
                    check()
                if progress:
                    mb = size / 1048576
                    progress(size / total if total else 0.0, f"Downloading {mb:.0f} MB" + (f" of {total / 1048576:.0f} MB" if total else ""))
    if size == 0:
        raise ImportError_("The link returned an empty file")
    return size


# ------------------------------------------------------------------ yt-dlp (platform links)
def ytdlp_available() -> bool:
    try:
        import yt_dlp  # type: ignore[import-not-found]  # noqa: F401
    except ImportError:
        return False
    return True


class _QuietLog:
    def debug(self, msg: str) -> None:  # noqa: D102
        pass

    info = warning = debug

    def error(self, msg: str) -> None:  # noqa: D102
        pass


_YT_ERRORS: list[tuple[str, str]] = [
    (r"private video|this video is private|video is private", "This video is private. Only public videos (or your own file "
     "uploaded here) can be used."),
    (r"not a bot|confirm you.re not a bot|sign in to confirm", "The platform asked for a sign-in to confirm you're not a bot. "
     "The studio never uses your account or cookies for imports. Download your own/authorized copy (e.g. YouTube Studio → "
     "Download) and upload it here."),
    (r"age|inappropriate for some users", "This video is age-restricted and needs a login. Upload an authorized copy instead."),
    (r"members.only|join this channel|premium|paywall|purchase|rental|subscriber", "This video is members-only or paid. Upload "
     "an authorized copy instead."),
    (r"drm", "This video is DRM-protected and cannot be imported."),
    (r"log ?in|login required|cookies|authentication|requires? (an )?account", "This video needs a login. The studio does not "
     "use accounts for imports; upload an authorized copy instead."),
    (r"geo|not available in your country", "This video is not available in your region."),
    (r"unavailable|removed|does not exist|not found|404", "The video is unavailable (removed, private or wrong link)."),
    (r"unsupported url|no suitable extractor|not in allowed", "This link type is not supported. Paste a single public video "
     "link, or upload the file."),
    (r"live event|is live|premieres? in|upcoming", "Live streams and premieres cannot be imported until they have ended."),
    (r"requested format is not available|no video formats", "No downloadable video format was offered for this link. "
     "Upload the file instead."),
    (r"max.?filesize|larger than", "The video is larger than the import limit."),
    (r"timed out|timeout|connection|network|resolve", "Network error while contacting the platform. Check the internet "
     "connection and retry."),
]


def _ytdlp_error(e: Exception) -> ImportError_:
    msg = re.sub(r"https?://\S+", "<link>", str(e))
    low = msg.lower()
    for pat, text in _YT_ERRORS:
        if re.search(pat, low):
            return ImportError_(text)
    return ImportError_("The platform refused the import: " + re.sub(r"\x1b\[[0-9;]*m", "", msg).replace("ERROR: ", "")[:200])


def _ytdlp_opts(settings: Settings, platform: str, **extra) -> dict:  # type: ignore[no-untyped-def]
    return {
        "quiet": True, "no_warnings": True, "noprogress": True, "logger": _QuietLog(),
        "noplaylist": True, "playlist_items": "1", "allowed_extractors": EXTRACTORS[platform],
        "cookiefile": None, "usenetrc": False, "cachedir": False, "socket_timeout": 30, "retries": 3,
        "extractor_retries": 1, "check_formats": False, "writethumbnail": False, "writesubtitles": False,
        "allow_unplayable_formats": False, "ignore_no_formats_error": False, "color": "no_color",
        **extra,
    }


def _check_info(settings: Settings, info: dict) -> None:
    avail = info.get("availability") or ""
    if avail in ("private", "premium_only", "subscriber_only", "needs_auth"):
        raise _ytdlp_error(Exception({"private": "private video", "needs_auth": "login required"}.get(avail, "premium")))
    if info.get("is_live") or info.get("live_status") in ("is_live", "is_upcoming", "post_live"):
        raise _ytdlp_error(Exception("is live"))
    if info.get("_type") in ("playlist", "multi_video"):
        raise ImportError_("Playlists are not imported. Paste the link of a single video.")
    dur = float(info.get("duration") or 0)
    if dur and dur > settings.import_max_seconds:
        raise ImportError_(f"The video is {dur / 60:.0f} min long; the import limit is {settings.import_max_seconds / 60:.0f} "
                           "min (IMPORT_MAX_SECONDS)")
    fmts = info.get("formats") or []
    if fmts and all(f.get("has_drm") for f in fmts):
        raise _ytdlp_error(Exception("drm"))


def _fmt(settings: Settings) -> str:
    h = settings.import_max_height
    return (f"bv*[height<={h}][ext=mp4]+ba[ext=m4a]/b[height<={h}][ext=mp4]/bv*[height<={h}]+ba/b[height<={h}]/"
            f"bv*[height<={h * 2}]+ba/b")


def _info_meta(src: Source, info: dict) -> dict:
    return {
        "platform": src.platform, "platform_label": PLATFORM_LABELS[src.platform], "title": str(info.get("title") or "")[:200],
        "duration": float(info.get("duration") or 0) or None, "thumbnail": str(info.get("thumbnail") or "")[:1000],
        "uploader": str(info.get("uploader") or info.get("channel") or "")[:120],
        "license": str(info.get("license") or "")[:200], "width": info.get("width"), "height": info.get("height"),
        "media_id": str(info.get("id") or src.media_id)[:64], "display_url": src.display,
    }


# ------------------------------------------------------------------ public API
def probe(settings: Settings, url: str) -> dict:
    """Validate a link and read its metadata without downloading the video."""
    global _contact
    _contact = settings.wikimedia_contact
    src = parse(url)
    if src.platform in EXTRACTORS:
        if not ytdlp_available():
            raise ImportError_(f"{PLATFORM_LABELS[src.platform]} links need the optional yt-dlp package. Upload the file instead.")
        check_host(src.url)
        import yt_dlp  # type: ignore[import-not-found]

        try:
            with yt_dlp.YoutubeDL(_ytdlp_opts(settings, src.platform, format=_fmt(settings))) as y:  # type: ignore[arg-type]
                info = y.extract_info(src.url, download=False)
        except Exception as e:  # noqa: BLE001 - yt-dlp raises many types
            raise _ytdlp_error(e) from e
        info = info or {}
        _check_info(settings, info)
        return _info_meta(src, info) | {"downloadable": True, "key": src.key, "method": "yt-dlp"}
    with _client() as client:
        r, name = _http_source(client, src)
        size = int(r.headers.get("content-length") or 0)
        r.close()
    if size > settings.import_max_mb * 1048576:
        raise ImportError_(f"The video is {size / 1048576:.0f} MB; the import limit is {settings.import_max_mb} MB (IMPORT_MAX_MB)")
    return {"platform": src.platform, "platform_label": PLATFORM_LABELS[src.platform], "title": Path(name).stem[:200],
            "duration": None, "thumbnail": "", "uploader": "", "license": "", "size": size or None, "media_id": src.media_id,
            "display_url": src.display, "downloadable": True, "key": src.key, "method": "http"}


def download(settings: Settings, url: str, work: Path, *, progress: Callable[[float, str], None] | None = None,
             check: Callable[[], None] | None = None) -> tuple[Path, dict]:
    """Download the video into ``work`` (a job folder). Returns (path, metadata). Partial files are removed on error."""
    global _contact
    _contact = settings.wikimedia_contact
    src = parse(url)
    work.mkdir(parents=True, exist_ok=True)
    limit = settings.import_max_mb * 1048576
    deadline = time.monotonic() + settings.import_timeout_s
    if src.platform in EXTRACTORS:
        if not ytdlp_available():
            raise ImportError_(f"{PLATFORM_LABELS[src.platform]} links need the optional yt-dlp package. Upload the file instead.")
        check_host(src.url)
        import yt_dlp  # type: ignore[import-not-found]

        dl_dir = work / f"dl-{uuid.uuid4().hex[:8]}"
        dl_dir.mkdir()

        def hook(d: dict) -> None:
            if check:
                check()
            if time.monotonic() > deadline:
                raise ImportError_("The download took too long and was stopped (IMPORT_TIMEOUT_S)")
            if d.get("status") == "downloading" and progress:
                got = float(d.get("downloaded_bytes") or 0)
                tot = float(d.get("total_bytes") or d.get("total_bytes_estimate") or 0)
                if got > limit:
                    raise ImportError_(f"The video is larger than the import limit ({settings.import_max_mb} MB)")
                progress(got / tot if tot else 0.0, f"Downloading {got / 1048576:.0f} MB" + (f" of {tot / 1048576:.0f} MB" if tot else ""))

        opts = _ytdlp_opts(settings, src.platform, format=_fmt(settings), merge_output_format="mp4",
                           outtmpl={"default": str(dl_dir / "source.%(ext)s")}, restrictfilenames=True,
                           max_filesize=limit, progress_hooks=[hook], overwrites=True, updatetime=False)
        try:
            with yt_dlp.YoutubeDL(opts) as y:  # type: ignore[arg-type]
                info = y.extract_info(src.url, download=False) or {}
                _check_info(settings, info)
                if check:
                    check()
                info = y.process_ie_result(info, download=True) or info
        except BaseException as e:
            _rmtree(dl_dir)
            inner = _root(e)
            if isinstance(inner, (ImportError_, Cancelled)):
                raise inner from None
            if not isinstance(e, Exception):
                raise
            raise _ytdlp_error(e) from e
        files = [p for p in dl_dir.iterdir() if p.is_file() and p.suffix.lower() in VIDEO_EXT]
        if not files:
            _rmtree(dl_dir)
            raise ImportError_("The platform download produced no video file")
        path = max(files, key=lambda p: p.stat().st_size)
        if path.stat().st_size > limit:
            _rmtree(dl_dir)
            raise ImportError_(f"The video is larger than the import limit ({settings.import_max_mb} MB)")
        return path, _info_meta(src, info) | {"method": "yt-dlp", "key": src.key}
    dest = work / f"import-{uuid.uuid4().hex[:8]}.bin"
    try:
        with _client() as client:
            r, name = _http_source(client, src)
            try:
                size = _stream_to(r, dest, limit, deadline, progress, check)
            finally:
                r.close()
    except httpx.HTTPError as e:
        dest.unlink(missing_ok=True)
        raise ImportError_(f"Download failed (network: {e.__class__.__name__}). Check the link and retry.") from e
    except BaseException:
        dest.unlink(missing_ok=True)
        raise
    ext = Path(name).suffix.lower() if Path(name).suffix.lower() in VIDEO_EXT else ".mp4"
    final = dest.with_name(f"source-{uuid.uuid4().hex[:8]}{ext}")
    dest.rename(final)
    return final, {"platform": src.platform, "platform_label": PLATFORM_LABELS[src.platform], "title": Path(name).stem[:200],
                   "duration": None, "thumbnail": "", "uploader": "", "license": "", "size": size, "media_id": src.media_id,
                   "display_url": src.display, "method": "http", "key": src.key}


def _root(e: BaseException) -> BaseException:
    """yt-dlp wraps exceptions raised in progress hooks; find our own (cancel/limit) errors inside."""
    seen: set[int] = set()
    cur: BaseException | None = e
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        if isinstance(cur, (ImportError_, Cancelled)):
            return cur
        exc_info = getattr(cur, "exc_info", None)
        nxt = exc_info[1] if isinstance(exc_info, tuple) and len(exc_info) > 1 else None
        cur = nxt or cur.__cause__ or cur.__context__
    return e


def _rmtree(p: Path) -> None:
    import shutil

    shutil.rmtree(p, ignore_errors=True)


# ------------------------------------------------------------------ import history (duplicate detection)
def history_get(settings: Settings, key: str) -> dict | None:
    with session(settings) as c:
        row = c.execute("SELECT * FROM imports WHERE url_key=?", (key,)).fetchone()
    return _row(row)


def _row(row) -> dict | None:  # type: ignore[no-untyped-def]
    if not row:
        return None
    d = dict(row)
    d["meta"] = json.loads(d.get("meta") or "{}")
    return d


def history_put(settings: Settings, key: str, **fields) -> dict:  # type: ignore[no-untyped-def]
    now = time.time()
    if "meta" in fields:
        fields["meta"] = json.dumps(fields["meta"], ensure_ascii=False)
    with session(settings) as c, immediate(c):
        row = c.execute("SELECT id FROM imports WHERE url_key=?", (key,)).fetchone()
        if row:
            sets = ", ".join(f"{k}=?" for k in fields)
            c.execute(f"UPDATE imports SET {sets}{', ' if sets else ''}updated_at=? WHERE url_key=?",  # noqa: S608 - fixed column names
                      (*fields.values(), now, key))
        else:
            cols = ["id", "url_key", "created_at", "updated_at", *fields]
            c.execute(f"INSERT INTO imports ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",  # noqa: S608
                      (uuid.uuid4().hex, key, now, now, *fields.values()))
    return history_get(settings, key)  # type: ignore[return-value]


def history(settings: Settings, limit: int = 200) -> list[dict]:
    with session(settings) as c:
        rows = c.execute("SELECT * FROM imports ORDER BY updated_at DESC LIMIT ?", (limit,)).fetchall()
    return [_row(r) for r in rows]  # type: ignore[misc]


def import_settings(settings: Settings) -> Settings:
    """Settings used to ingest an imported file (the import size limit may exceed the upload limit)."""
    return dataclasses.replace(settings, max_upload_mb=max(settings.max_upload_mb, settings.import_max_mb),
                               max_video_seconds=max(settings.max_video_seconds, settings.import_max_seconds))
