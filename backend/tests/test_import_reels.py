"""Video link import (SSRF, limits, Drive, yt-dlp adapter) and the long-video -> reels pipeline.

All network access is mocked (httpx.MockTransport, fake yt-dlp); the pipeline renders real MP4s with FFmpeg.
"""

from __future__ import annotations

import json
import shutil
import socket
import subprocess
import sys
import time
import types
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import pytest

from app import importer

PUBLIC_IP = "93.184.215.14"


def probe(path: Path) -> dict:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
                         capture_output=True, text=True, check=True).stdout
    return json.loads(out)


@pytest.fixture()
def dns(monkeypatch):
    """Resolve every host to a public address unless listed in ``table``."""
    table: dict[str, str] = {}

    def fake(host, port, *a, **kw):  # noqa: ANN001
        ip = table.get(host, PUBLIC_IP)
        fam = socket.AF_INET6 if ":" in ip else socket.AF_INET
        return [(fam, socket.SOCK_STREAM, 6, "", (ip, port))]

    monkeypatch.setattr(importer.socket, "getaddrinfo", fake)
    return table


class Web:
    """httpx.MockTransport router: URL substring -> handler(request) -> httpx.Response."""

    def __init__(self, monkeypatch):
        self.routes: list[tuple[str, object]] = []
        self.calls: list[str] = []
        monkeypatch.setattr(importer, "_client", lambda: httpx.Client(transport=httpx.MockTransport(self._handle)))

    def on(self, frag: str, handler) -> None:  # noqa: ANN001
        self.routes.insert(0, (frag, handler))

    def _handle(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        self.calls.append(url)
        for frag, h in self.routes:
            if frag in url:
                return h(request) if callable(h) else h
        return httpx.Response(404)

    def count(self, frag: str) -> int:
        return sum(1 for u in self.calls if frag in u)


@pytest.fixture()
def web(monkeypatch, dns):
    return Web(monkeypatch)


def video_response(path: Path, name: str = "talk.mp4", ctype: str = "video/mp4") -> httpx.Response:
    data = path.read_bytes()
    return httpx.Response(200, content=data, headers={"content-type": ctype, "content-length": str(len(data)),
                                                      "content-disposition": f'attachment; filename="{name}"'})


# ------------------------------------------------------------------ URL parsing / SSRF
@pytest.mark.parametrize("url", [
    "https://www.youtube.com/watch?v=dQw4w9WgXcQ&si=abc&feature=share",
    "https://youtu.be/dQw4w9WgXcQ?si=xyz",
    "https://m.youtube.com/shorts/dQw4w9WgXcQ",
    "youtube.com/watch?v=dQw4w9WgXcQ",
])
def test_youtube_links_normalize_to_one_key(url):
    s = importer.parse(url)
    assert s.platform == "youtube" and s.url == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
    assert s.key == importer.parse("https://www.youtube.com/watch?v=dQw4w9WgXcQ").key


def test_platform_detection_and_drive_ids():
    assert importer.parse("https://www.tiktok.com/@me/video/7312345678901234567?is_from_webapp=1").platform == "tiktok"
    assert importer.parse("https://www.facebook.com/watch/?v=123456&mibextid=x").url == "https://www.facebook.com/watch/?v=123456"
    assert importer.parse("https://fb.watch/abcDEF/").platform == "facebook"
    d = importer.parse("https://drive.google.com/file/d/1AbCdEfGhIjKlMnOp/view?usp=sharing")
    assert d.platform == "drive" and d.media_id == "1AbCdEfGhIjKlMnOp" and d.url.endswith("/file/d/1AbCdEfGhIjKlMnOp")
    assert importer.parse("https://drive.google.com/open?id=1AbCdEfGhIjKlMnOp").key == d.key
    direct = importer.parse("https://cdn.example.com/v/talk.mp4?sig=SECRET123&utm_source=x")
    assert direct.platform == "direct" and "utm_source" not in direct.url and "SECRET123" not in direct.display


@pytest.mark.parametrize("url,msg", [
    ("ftp://example.com/a.mp4", "http"),
    ("file:///etc/passwd", "http"),
    ("https://user:pw@example.com/a.mp4", "password"),
    ("https://example.com:8443/a.mp4", "ports"),
    ("http://localhost/a.mp4", "local"),
    ("http://127.0.0.1/a.mp4", "private"),
    ("http://10.1.2.3/a.mp4", "private"),
    ("http://169.254.169.254/latest/meta-data", "private"),
    ("http://[::1]/a.mp4", "private"),
    ("http://router.lan/a.mp4", "local"),
    ("https://www.youtube.com/playlist?list=PL123", "single video"),
    ("https://drive.google.com/drive/folders/1AbCdEfGhIjKlMnOp", "folder"),
])
def test_bad_links_refused(url, msg):
    with pytest.raises(importer.ImportError_) as e:
        importer.parse(url)
    assert msg in str(e.value).lower()


def test_dns_to_private_address_blocked(dns):
    dns["evil.example.com"] = "192.168.1.10"
    with pytest.raises(importer.ImportError_, match="private"):
        importer.check_host("https://evil.example.com/a.mp4")
    dns["mapped.example.com"] = "::ffff:127.0.0.1"
    with pytest.raises(importer.ImportError_, match="private"):
        importer.check_host("https://mapped.example.com/a.mp4")
    importer.check_host("https://ok.example.com/a.mp4")


def test_redirect_to_private_network_blocked(settings, web, dns, tmp_path):
    dns["internal.example.com"] = "10.0.0.5"
    web.on("cdn.example.com/start.mp4", httpx.Response(302, headers={"location": "https://internal.example.com/secret.mp4"}))
    web.on("internal.example.com", httpx.Response(200, content=b"x", headers={"content-type": "video/mp4"}))
    with pytest.raises(importer.ImportError_, match="private"):
        importer.download(settings, "https://cdn.example.com/start.mp4", tmp_path / "dl")
    assert web.count("internal.example.com") == 0 and not list((tmp_path / "dl").iterdir())
    web.on("cdn.example.com/loop", lambda r: httpx.Response(302, headers={"location": "/loop"}))
    with pytest.raises(importer.ImportError_, match="redirects"):
        importer.download(settings, "https://cdn.example.com/loop", tmp_path)


def test_connected_peer_rechecked():
    class NS:
        def get_extra_info(self, k):  # noqa: ANN001
            return ("127.0.0.1", 443)

    r = httpx.Response(200, extensions={"network_stream": NS()})
    with pytest.raises(importer.ImportError_, match="private"):
        importer._check_peer(r)


def test_html_page_size_limit_and_errors(settings, web, tmp_path, monkeypatch):
    tmp_path = tmp_path / "dl"
    web.on("site.example.com/page", httpx.Response(200, text="<html>hi</html>", headers={"content-type": "text/html"}))
    with pytest.raises(importer.ImportError_, match="web page"):
        importer.download(settings, "https://site.example.com/page", tmp_path)
    web.on("site.example.com/private.mp4", httpx.Response(403))
    with pytest.raises(importer.ImportError_, match="HTTP 403"):
        importer.download(settings, "https://site.example.com/private.mp4", tmp_path)
    from app import config

    monkeypatch.setenv("IMPORT_MAX_MB", "10")
    config.get_settings.cache_clear()
    small = config.get_settings()
    big = b"\0" * (11 * 1048576)
    web.on("site.example.com/big.mp4", httpx.Response(200, content=big, headers={"content-type": "video/mp4"}))  # no length header
    with pytest.raises(importer.ImportError_, match="larger than"):
        importer.download(small, "https://site.example.com/big.mp4", tmp_path)
    web.on("site.example.com/big2.mp4", httpx.Response(200, content=b"x", headers={"content-type": "video/mp4",
                                                                                     "content-length": str(50 * 1048576)}))
    with pytest.raises(importer.ImportError_, match="import limit is 10 MB"):
        importer.probe(small, "https://site.example.com/big2.mp4")
    assert not [p for p in tmp_path.iterdir()]  # partial downloads removed


def test_drive_public_confirm_form_and_private(settings, web, media_dir, tmp_path):
    fid = "1AbCdEfGhIjKlMnOp"
    form = ('<html><form id="download-form" action="https://drive.usercontent.google.com/download" method="get">'
            f'<input type="hidden" name="id" value="{fid}"><input type="hidden" name="export" value="download">'
            '<input type="hidden" name="confirm" value="t"><input type="hidden" name="uuid" value="u-1"></form></html>')
    web.on("drive.google.com/uc", httpx.Response(200, text=form, headers={"content-type": "text/html; charset=utf-8"}))
    web.on("drive.usercontent.google.com/download", video_response(media_dir / "long.mp4", "lecture.mp4", "application/octet-stream"))
    path, meta = importer.download(settings, f"https://drive.google.com/file/d/{fid}/view?usp=sharing", tmp_path)
    assert path.stat().st_size == (media_dir / "long.mp4").stat().st_size and meta["title"] == "lecture"
    assert meta["platform"] == "drive"
    web.on("drive.google.com/uc", httpx.Response(302, headers={"location": "https://accounts.google.com/ServiceLogin?continue=x"}))
    web.on("accounts.google.com", httpx.Response(200, text="<html>sign in</html>", headers={"content-type": "text/html"}))
    with pytest.raises(importer.ImportError_, match="private"):
        importer.download(settings, f"https://drive.google.com/file/d/{fid}/view", tmp_path)


# ------------------------------------------------------------------ yt-dlp adapter (fake module, no network)
class FakeYDL:
    info: dict = {}
    error: Exception | None = None
    last_opts: dict = {}
    source: Path | None = None

    def __init__(self, opts):  # noqa: ANN001
        FakeYDL.last_opts = opts
        self.opts = opts

    def __enter__(self):
        return self

    def __exit__(self, *a):  # noqa: ANN002
        return False

    def extract_info(self, url, download=False):  # noqa: ANN001
        if FakeYDL.error:
            raise FakeYDL.error
        return dict(FakeYDL.info)

    def process_ie_result(self, info, download=True):  # noqa: ANN001
        tmpl = self.opts["outtmpl"]["default"]
        for hook in self.opts["progress_hooks"]:
            hook({"status": "downloading", "downloaded_bytes": 10, "total_bytes": 100})
        dest = Path(tmpl.replace("%(ext)s", "mp4"))
        shutil.copyfile(FakeYDL.source, dest)  # type: ignore[arg-type]
        return info


@pytest.fixture()
def ytdlp(monkeypatch, dns, media_dir):
    mod = types.ModuleType("yt_dlp")
    mod.YoutubeDL = FakeYDL  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "yt_dlp", mod)
    FakeYDL.info = {"id": "dQw4w9WgXcQ", "title": "My lecture", "duration": 12, "thumbnail": "https://i.ytimg.com/x.jpg",
                    "uploader": "Me", "license": "Creative Commons Attribution license (reuse allowed)", "availability": "public"}
    FakeYDL.error = None
    FakeYDL.source = media_dir / "long.mp4"
    return FakeYDL


def test_ytdlp_probe_and_safe_options(settings, ytdlp):
    info = importer.probe(settings, "https://youtu.be/dQw4w9WgXcQ")
    assert info["title"] == "My lecture" and info["duration"] == 12 and info["platform_label"] == "YouTube"
    o = ytdlp.last_opts
    assert o["cookiefile"] is None and o["usenetrc"] is False and o["noplaylist"] is True
    assert o["allowed_extractors"] == importer.EXTRACTORS["youtube"] and o["allow_unplayable_formats"] is False
    assert "generic" not in json.dumps(o["allowed_extractors"])


@pytest.mark.parametrize("info,error,msg", [
    ({"availability": "private"}, None, "private"),
    ({"availability": "needs_auth"}, None, "login"),
    ({"availability": "subscriber_only"}, None, "members-only"),
    ({"is_live": True}, None, "live"),
    ({"duration": 99999}, None, "import limit"),
    ({"formats": [{"has_drm": True}]}, None, "drm"),
    ({}, Exception("ERROR: [youtube] x: Sign in to confirm you’re not a bot. https://www.youtube.com/watch?v=SECRETID"), "not a bot"),
    ({}, Exception("ERROR: [youtube] x: Private video. Sign in if you've been granted access"), "private"),
    ({}, Exception("ERROR: Unsupported URL: https://x"), "not supported"),
])
def test_ytdlp_refusals_are_actionable(settings, ytdlp, tmp_path, info, error, msg):
    ytdlp.info = {**ytdlp.info, **info}
    ytdlp.error = error
    with pytest.raises(importer.ImportError_) as e:
        importer.download(settings, "https://www.youtube.com/watch?v=dQw4w9WgXcQ", tmp_path)
    assert msg in str(e.value).lower() and "SECRETID" not in str(e.value) and "http" not in str(e.value)
    assert not list(tmp_path.glob("**/*.mp4"))


def test_ytdlp_download(settings, ytdlp, tmp_path):
    path, meta = importer.download(settings, "https://www.youtube.com/watch?v=dQw4w9WgXcQ", tmp_path)
    assert path.suffix == ".mp4" and path.stat().st_size > 1000 and meta["license"].startswith("Creative Commons")


# ------------------------------------------------------------------ API: detect / probe / import / duplicates
def test_import_api_requires_permission_and_detects(client, web):
    r = client.post("/api/import", json={"url": "https://cdn.example.com/a.mp4"})
    assert r.status_code == 400 and "permission" in r.json()["detail"]
    d = client.post("/api/import/detect", json={"url": "https://youtu.be/dQw4w9WgXcQ"}).json()
    assert d["platform"] == "youtube" and d["needs_ytdlp"] is True
    r = client.post("/api/import/detect", json={"url": "http://192.168.0.1/a.mp4"})
    assert r.status_code == 400
    r = client.post("/api/reels", json={"url": "https://cdn.example.com/a.mp4"})
    assert r.status_code == 422 and "permission" in r.text
    st = client.get("/api/import/status").json()
    assert st["enabled"] and st["max_mb"] == 2048 and {p["id"] for p in st["platforms"]} >= {"youtube", "drive", "direct"}


def test_direct_link_to_reels_end_to_end(client, web, run_jobs, media_dir, settings):
    url = "https://cdn.example.com/media/talk.mp4?sig=SECRET123"
    web.on("cdn.example.com/media/talk.mp4", lambda r: video_response(media_dir / "long.mp4"))
    info = client.post("/api/import/probe", json={"url": url}).json()
    assert info["platform"] == "direct" and info["title"] == "talk" and "SECRET123" not in json.dumps(info)
    job = client.post("/api/reels", json={"url": url, "permission_confirmed": True, "min_seconds": 5, "max_seconds": 6,
                                          "clip_count": 2, "use_llm": False, "options": {"quality": "preview"}}).json()
    assert client.post("/api/reels", json={"url": url, "permission_confirmed": True}).status_code == 409  # duplicate while queued
    run_jobs()
    j = client.get(f"/api/jobs/{job['id']}").json()
    assert j["status"] == "done", j["error"]
    reels = [f for f in j["files"] if f.endswith(".mp4")]
    assert 1 <= len(reels) <= 2 and "reels.json" in j["files"]  # a 12 s source has room for one or two highlights
    for name in reels:
        p = settings.jobs_dir / job["id"] / "out" / name
        info = probe(p)
        v = next(s for s in info["streams"] if s["codec_type"] == "video")
        a = [s for s in info["streams"] if s["codec_type"] == "audio"]
        assert (v["width"], v["height"], v["codec_name"], v["pix_fmt"]) == (720, 1280, "h264", "yuv420p")
        assert a and a[0]["codec_name"] == "aac" and 4.5 <= float(info["format"]["duration"]) <= 6.6
    rep = json.loads((settings.jobs_dir / job["id"] / "out" / "reels.json").read_text(encoding="utf-8"))
    assert rep["source"]["platform"] == "direct" and len(rep["clips"]) == len(reels) and rep["clips"][0]["title"]
    assert rep["clips"][0]["hashtags"].startswith("#")
    assert "SECRET123" not in j["message"] + j["error"] + json.dumps(rep)
    hist = client.get("/api/imports").json()
    assert hist[0]["status"] == "done" and "url" not in hist[0] and "SECRET123" not in json.dumps(hist)
    asset = client.get(f"/api/assets/{hist[0]['asset_id']}").json()
    assert asset["source"] == "url-import:direct" and "SECRET123" not in json.dumps(asset)
    # duplicate link: no second download, the library video is re-used
    n = web.count("talk.mp4")
    dup = client.post("/api/import", json={"url": url, "permission_confirmed": True}).json()
    assert dup["duplicate"] and dup["asset"]["id"] == hist[0]["asset_id"]
    job2 = client.post("/api/reels", json={"url": url + "&utm_source=x", "permission_confirmed": True, "min_seconds": 5,
                                           "max_seconds": 8, "clip_count": 1, "use_llm": False, "options": {"quality": "preview"}}).json()
    run_jobs()
    j2 = client.get(f"/api/jobs/{job2['id']}").json()
    assert j2["status"] == "done" and web.count("talk.mp4") == n
    assert any("already in the media library" in x for x in j2["result"]["notes"])


def test_library_video_to_reels_with_khmer_transcript(client, run_jobs, media_dir, settings, monkeypatch):
    from app.providers import transcribe

    a = client.post("/api/assets", files={"file": ("lesson.mp4", (media_dir / "long.mp4").read_bytes(), "video/mp4")}).json()
    km = [{"start": 0.2, "end": 3.0, "text": "សួស្តី ជំរាបសួរ"}, {"start": 3.0, "end": 5.8, "text": "ថ្ងៃនេះយើងរៀនភាសាខ្មែរ"},
          {"start": 6.2, "end": 9.0, "text": "អង្គរវត្តស្អាតណាស់"}, {"start": 9.0, "end": 11.8, "text": "សូមអរគុណ"}]
    calls = []
    monkeypatch.setattr(transcribe, "status", lambda s: {"ready": True})

    def fake_tr(s, wav, lang, progress=None, check=None):  # noqa: ANN001
        calls.append(lang)
        return {"segments": km, "language": "km", "notes": []}

    monkeypatch.setattr(transcribe, "transcribe", fake_tr)
    body = {"asset_id": a["id"], "min_seconds": 5, "max_seconds": 6, "clip_count": 2, "use_llm": False, "face_tracking": True}
    job = client.post("/api/reels", json=body).json()
    run_jobs()
    j = client.get(f"/api/jobs/{job['id']}").json()
    assert j["status"] == "done", j["error"]
    assert j["result"]["language"] == "km" and calls == [None]
    out = settings.jobs_dir / job["id"] / "out"
    srt = (out / "reel-1.srt").read_text(encoding="utf-8")
    assert any(ch in srt for ch in "សួស្តីថ្ងៃអង្គរ")
    v = next(s for s in probe(out / "reel-1.mp4")["streams"] if s["codec_type"] == "video")
    assert (v["width"], v["height"]) == (1080, 1920)
    # analysis cache: a second run re-uses the transcript (no second transcription)
    job2 = client.post("/api/reels", json=body).json()
    run_jobs()
    j2 = client.get(f"/api/jobs/{job2['id']}").json()
    assert j2["status"] == "done" and calls == [None] and "Analysis re-used from cache." in j2["result"]["notes"]


def test_batch_links_duplicates_and_pause_resume(client, web):
    r = client.post("/api/reels/batch", json={"urls": ["https://cdn.example.com/a.mp4", "https://cdn.example.com/a.mp4#x",
                                                       "http://127.0.0.1/x.mp4", "https://cdn.example.com/b.mp4"],
                                              "permission_confirmed": True, "settings": {"clip_count": 3}}).json()
    oks = [x for x in r["results"] if x["ok"]]
    assert r["queued"] == 2 and len(oks) == 2
    assert any(x.get("duplicate") for x in r["results"]) and any("private" in x.get("error", "") for x in r["results"])
    jid = oks[0]["job"]["id"]
    p = client.post(f"/api/jobs/{jid}/pause").json()
    assert p["paused"] and p["status"] == "queued"
    from app.repository import JobRepo
    from app.config import get_settings

    assert JobRepo(get_settings()).claim_next("w") ["id"] != jid
    assert client.post(f"/api/jobs/{jid}/resume").json()["paused"] is False
    assert client.post("/api/reels/batch", json={"urls": ["https://cdn.example.com/c.mp4"]}).status_code == 400


def test_restart_recovery_reuses_import(client, web, run_jobs, media_dir, settings):
    """A worker restart after the download: the re-queued job re-uses the imported video (no second download)."""
    from app.repository import JobRepo

    url = "https://cdn.example.com/media/talk2.mp4"
    web.on("talk2.mp4", lambda r: video_response(media_dir / "long.mp4", "talk2.mp4"))
    imp = client.post("/api/import", json={"url": url, "permission_confirmed": True}).json()
    run_jobs()
    assert client.get(f"/api/jobs/{imp['job']['id']}").json()["status"] == "done"
    job = client.post("/api/reels", json={"url": url, "permission_confirmed": True, "min_seconds": 5, "max_seconds": 6,
                                          "clip_count": 1, "use_llm": False, "options": {"quality": "preview"}}).json()
    repo = JobRepo(settings)
    assert repo.claim_next("old-worker")["id"] == job["id"]
    repo.requeue(job["id"])  # what restart recovery does with a job whose worker died
    run_jobs()
    assert client.get(f"/api/jobs/{job['id']}").json()["status"] == "done" and web.count("talk2.mp4") == 1


# ------------------------------------------------------------------ clip selection
def test_select_clips_fits_lengths_and_drops_duplicates():
    from app.reels import fit_window, select_clips
    from app.schemas import ReelsRequest

    segs = [{"start": i * 5.0, "end": i * 5.0 + 4.8, "text": f"sentence {i} about topic"} for i in range(60)]
    assert fit_window(10, 15, 300, 30, 60, segs)[1] - 10 >= 30
    s, e = fit_window(280, 299, 300, 30, 60, segs)
    assert 30 <= e - s <= 60 and e <= 300
    cands = [{"start": 0, "end": 45, "score": 90, "transcript": "alpha beta gamma delta"},
             {"start": 10, "end": 55, "score": 80, "transcript": "x"},  # overlaps the first
             {"start": 100, "end": 145, "score": 70, "transcript": "alpha beta gamma delta"},  # same speech
             {"start": 200, "end": 250, "score": 60, "transcript": "other words entirely here"}]
    req = ReelsRequest(asset_id="a" * 32, clip_count=10)
    picks = select_clips({"duration": 300, "transcript": [], "candidates": cands}, req)
    assert [p["start"] for p in picks] == [0, 200]
    assert all(30 <= p["end"] - p["start"] <= 60 for p in picks)


def test_plan_slots_phnom_penh():
    from app.api_reels import plan_slots

    tz = ZoneInfo("Asia/Phnom_Penh")
    now = datetime(2026, 12, 6, 11, 0, tzinfo=tz).timestamp()
    slots = plan_slots("Asia/Phnom_Penh", ["07:00", "12:00", "19:00"], 5, now=now)
    assert [s.strftime("%d %H:%M") for s in slots] == ["06 12:00", "06 19:00", "07 07:00", "07 12:00", "07 19:00"]


def test_schedule_reels_needs_approval(client, settings, media_dir, monkeypatch):
    from app.publish import accounts
    from app.publish.base import AccountInfo, Tokens
    from app.repository import JobRepo

    acc = accounts.save(settings, "youtube", AccountInfo("UC1", "My channel", Tokens("acc-SECRET", "r", time.time() + 3600, None, "x"),
                                                        "channel", "", {}))
    repo = JobRepo(settings)
    j = repo.create("reels", {"asset_id": "a" * 32}, title="Lecture reels")
    out = settings.jobs_dir / j["id"] / "out"
    out.mkdir(parents=True)
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=540x960:r=30:d=4",
                    "-f", "lavfi", "-i", "sine=d=4", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac",
                    "-shortest", str(out / "reel-1.mp4")], check=True)
    shutil.copyfile(out / "reel-1.mp4", out / "reel-2.mp4")
    repo.finish(j["id"], ["reel-1.mp4", "reel-2.mp4", "reels.json"], {})
    body = {"clips": [{"file": "reel-1.mp4", "title": "Part 1", "hashtags": "#a"}, {"file": "reel-2.mp4", "title": "Part 2"}],
            "targets": [{"account_id": acc["id"], "privacy": "private"}]}
    r = client.post(f"/api/reels/{j['id']}/schedule", json=body).json()
    assert all(x["ok"] for x in r["results"]), r
    assert {x["job"]["status"] for x in r["results"]} == {"awaiting_approval"}  # nothing is posted without approval
    hours = sorted(datetime.fromisoformat(x["scheduled_at"]).strftime("%H:%M") for x in r["results"])
    assert set(hours) <= {"07:00", "12:00", "19:00"} and r["timezone"] == settings.app_timezone
    again = client.post(f"/api/reels/{j['id']}/schedule", json=body).json()
    assert all(x["duplicate"] for x in again["results"])
    bad = client.post(f"/api/reels/{j['id']}/schedule", json={**body, "clips": [{"file": "../x.mp4"}]})
    assert bad.status_code == 422


def test_weak_highlights_and_messy_hashtags_dropped():
    from app.reels import clean_hashtags, select_clips
    from app.schemas import ReelsRequest

    cands = [{"start": 0, "end": 40, "score": 80, "transcript": "a"}, {"start": 100, "end": 140, "score": 50, "transcript": "b"},
             {"start": 200, "end": 240, "score": 22, "transcript": "credits"}]
    picks = select_clips({"duration": 300, "transcript": [], "candidates": cands}, ReelsRequest(asset_id="a" * 32))
    assert [p["start"] for p in picks] == [0, 100]
    assert clean_hashtags("#ElephantsDream体现Blender #Animation #animation #ElephantsDreamBlenderFoundationOpenMovieAnimation #អង្គរវត្ត")         == "#ElephantsDreamBlender #Animation #អង្គរវត្ត"
