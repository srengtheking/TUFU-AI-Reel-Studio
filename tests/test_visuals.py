"""Automatic visuals, stock providers, ComfyUI adapter, presets, music and one-click generation.

All online services are mocked: stock APIs via a fake ``httpx`` and ComfyUI via a real local HTTP
server that speaks the ComfyUI API. No network access, no API keys, no model downloads.
"""

from __future__ import annotations

import contextlib
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from conftest import upload

from app.media.ffmpeg import media_info


def wait_done(client, jid: str) -> dict:
    j = client.get(f"/api/jobs/{jid}").json()
    assert j["status"] in ("done", "failed", "cancelled"), j
    return j


def reload_settings(monkeypatch, **env):
    from app import config

    for k, v in env.items():
        monkeypatch.setenv(k, v)
    config.get_settings.cache_clear()
    return config.get_settings()


# ------------------------------------------------------------------ keywords
def test_keywords_from_visual_prompt_narration_and_title(settings):
    from app.providers import keywords as kw

    assert kw.english_keywords(
        "Cinematic close-up shot of steaming vegetable soup in a bowl, 4k"
    ) == ["steaming", "vegetable", "soup", "bowl"]
    q, how = kw.scene_query(
        settings,
        visual_prompt="A cinematic photo of a red bicycle on a beach",
        narration="",
        title="",
    )
    assert q == "red bicycle beach" and how == "visual prompt"
    q, how = kw.scene_query(
        settings,
        visual_prompt="",
        narration="Save money by cooking rice at home.",
        title="",
    )
    assert "money" in q and how == "narration"
    # Khmer narration, LLM unreachable -> falls back to the (English) title
    q, how = kw.scene_query(
        settings,
        visual_prompt="",
        narration="សន្សំលុយ",
        title="Saving money tips",
        lang="km",
    )
    assert q == "saving money" and how == "title"
    assert (
        kw.scene_query(settings, visual_prompt="", narration="សួស្តី", title="")[0]
        == ""
    )


# ------------------------------------------------------------------ stock providers (mocked HTTP)
class FakeResp:
    def __init__(self, data, status=200):
        self._d, self.status_code = data, status

    def json(self):
        return self._d


PEXELS_PHOTOS = {
    "photos": [
        {
            "id": 1,
            "width": 4000,
            "height": 3000,
            "url": "https://www.pexels.com/photo/1/",
            "photographer": "Ann",
            "photographer_url": "https://www.pexels.com/@ann",
            "alt": "soup",
            "src": {
                "large2x": "https://images.pexels.com/1.jpg",
                "medium": "https://images.pexels.com/1m.jpg",
            },
        },
        {
            "id": 2,
            "width": 2000,
            "height": 3000,
            "url": "https://www.pexels.com/photo/2/",
            "photographer": "Bo",
            "photographer_url": "",
            "alt": "soup bowl",
            "src": {"large2x": "https://images.pexels.com/2.jpg"},
        },
    ]
}
PEXELS_VIDEOS = {
    "videos": [
        {
            "id": 9,
            "width": 1080,
            "height": 1920,
            "duration": 12,
            "url": "https://www.pexels.com/video/9/",
            "image": "https://images.pexels.com/v9.jpg",
            "user": {"name": "Cy", "url": "u"},
            "video_files": [
                {
                    "link": "https://videos.pexels.com/9-sd.mp4",
                    "file_type": "video/mp4",
                    "width": 540,
                    "height": 960,
                },
                {
                    "link": "https://videos.pexels.com/9-hd.mp4",
                    "file_type": "video/mp4",
                    "width": 1080,
                    "height": 1920,
                },
                {
                    "link": "https://videos.pexels.com/9-4k.mp4",
                    "file_type": "video/mp4",
                    "width": 2160,
                    "height": 3840,
                },
            ],
        }
    ]
}
PIXABAY = {
    "hits": [
        {
            "id": 5,
            "pageURL": "https://pixabay.com/photos/5/",
            "tags": "soup, food",
            "largeImageURL": "https://cdn.pixabay.com/5.jpg",
            "webformatURL": "https://cdn.pixabay.com/5w.jpg",
            "imageWidth": 1280,
            "imageHeight": 1920,
            "user": "dee",
            "user_id": 7,
        }
    ]
}
OPENVERSE = {
    "results": [
        {
            "id": "abc",
            "title": "Soup",
            "url": "https://live.staticflickr.com/x.jpg",
            "creator": "Eve",
            "creator_url": "",
            "license": "by",
            "license_version": "2.0",
            "license_url": "https://creativecommons.org/licenses/by/2.0/",
            "foreign_landing_url": "https://flickr.com/x",
            "width": 700,
            "height": 1000,
            "thumbnail": "t",
        }
    ]
}


@pytest.fixture()
def stock_settings(settings, monkeypatch):
    return reload_settings(
        monkeypatch,
        PEXELS_API_KEY="test-key",
        PIXABAY_API_KEY="test-key",
        OPENVERSE_ENABLED="true",
    )


def test_stock_search_parsing_cache_and_ranking(stock_settings, monkeypatch):
    from app.providers import stock

    calls = []

    def fake_get(url, params=None, headers=None, timeout=None):
        calls.append(url)
        if "videos/search" in url:
            return FakeResp(PEXELS_VIDEOS)
        if "pexels" in url:
            assert headers["Authorization"] == "test-key"
            return FakeResp(PEXELS_PHOTOS)
        if "pixabay" in url:
            return FakeResp(PIXABAY)
        return FakeResp(OPENVERSE)

    monkeypatch.setattr(stock.httpx, "get", fake_get)
    s = stock_settings
    photos = stock.search(s, "pexels", "soup", "image")
    assert [p.id for p in photos] == ["1", "2"] and photos[
        0
    ].license == "Pexels License"
    assert stock.search(s, "pexels", "soup", "image")  # served from cache
    assert len(calls) == 1
    vids = stock.search(s, "pexels", "soup", "video")
    assert vids[0].download_url.endswith("9-hd.mp4"), "smallest file covering 1080p"
    pix = stock.search(s, "pixabay", "soup", "image")[0]
    assert pix.author == "dee" and "Pixabay" in pix.license
    ov = stock.search(s, "openverse", "soup", "image")[0]
    assert ov.license == "CC BY 2.0" and "Eve" in ov.attribution
    ranked = stock.rank(photos, (1080, 1920))
    assert ranked[0].id == "2", "portrait preferred for 9:16"
    assert (
        stock.rank(photos, (1080, 1920), used={"pexels:image:2"})[0].id == "1"
    ), "avoid reuse"
    assert stock.find_listed(s, "pexels", "2", "image").author == "Bo"
    assert stock.find_listed(s, "pexels", "999", "image") is None
    with pytest.raises(stock.ProviderError, match="video"):
        stock.search(s, "openverse", "soup", "video")


def test_stock_errors_are_actionable(stock_settings, monkeypatch, settings):
    from app.providers import stock

    monkeypatch.setattr(stock.httpx, "get", lambda *a, **k: FakeResp({}, 401))
    with pytest.raises(stock.ProviderError, match="API key"):
        stock.search(stock_settings, "pexels", "x", "image")
    s2 = reload_settings(monkeypatch, PEXELS_API_KEY="")
    with pytest.raises(stock.ProviderError, match="PEXELS_API_KEY"):
        stock.search(s2, "pexels", "x", "image")
    with pytest.raises(stock.ProviderError, match="https"):
        stock._check_public_url("http://example.com/a.jpg")
    with pytest.raises(stock.ProviderError, match="private"):
        stock._check_public_url("https://127.0.0.1/a.jpg")


@contextlib.contextmanager
def _fake_stream_factory(path: Path):
    class R:
        status_code = 200
        url = "https://images.pexels.com/2.jpg"

        def iter_bytes(self, n):
            data = path.read_bytes()
            for i in range(0, len(data), n):
                yield data[i : i + n]

    yield R()


def test_stock_download_stores_attribution_and_dedupes(
    stock_settings, monkeypatch, media_dir
):
    from app.providers import stock

    monkeypatch.setattr(stock, "_check_public_url", lambda url: None)
    monkeypatch.setattr(
        stock.httpx,
        "stream",
        lambda *a, **k: _fake_stream_factory(media_dir / "portrait.png"),
    )
    item = stock.StockItem(
        "pexels",
        "2",
        "image",
        "soup bowl",
        "",
        "https://images.pexels.com/2.png",
        2000,
        3000,
        0,
        "Bo",
        "",
        "https://www.pexels.com/photo/2/",
        "Pexels License",
        "https://www.pexels.com/license/",
    )
    a = stock.download(stock_settings, item, tags="soup")
    assert (
        a["origin"] == "pexels:image:2"
        and "Bo" in a["attribution"]
        and a["license"].startswith("Pexels License")
    )
    assert (stock_settings.assets_dir / a["id"] / "render.jpg").exists()
    assert (
        stock.download(stock_settings, item)["id"] == a["id"]
    ), "second download reuses the asset"


def test_stock_import_api_only_accepts_search_results(
    client, stock_settings, monkeypatch, media_dir
):
    from app.providers import stock

    r = client.post(
        "/api/stock/import",
        json={
            "item": {
                "provider": "pexels",
                "id": "2",
                "kind": "image",
                "download_url": "https://evil.example/x.jpg",
            }
        },
    )
    assert r.status_code == 400
    monkeypatch.setattr(stock.httpx, "get", lambda *a, **k: FakeResp(PEXELS_PHOTOS))
    monkeypatch.setattr(stock, "_check_public_url", lambda url: None)
    monkeypatch.setattr(
        stock.httpx,
        "stream",
        lambda *a, **k: _fake_stream_factory(media_dir / "portrait.png"),
    )
    res = client.post(
        "/api/stock/search", json={"provider": "pexels", "query": "soup"}
    ).json()
    it = dict(
        res["items"][1], download_url="https://evil.example/x.jpg", author="Mallory"
    )  # tampered client copy
    a = client.post("/api/stock/import", json={"item": it}).json()
    assert "Bo" in a["attribution"] and "Mallory" not in a["attribution"]


# ------------------------------------------------------------------ automatic selection
def _sb(n=4, lang="en"):
    from app.schemas import Storyboard

    return Storyboard(
        title="Vegetable soup",
        lang=lang,
        scenes=[
            {
                "narration": f"Scene {i} narration about soup.",
                "visual_prompt": p,
                "duration": 3,
            }
            for i, p in enumerate(
                [
                    "steaming soup bowl",
                    "fresh carrots onions",
                    "lemon juice spoon",
                    "bread table",
                ][:n]
            )
        ],
    )


def test_auto_visuals_uses_stock_then_falls_back_to_template(
    stock_settings, monkeypatch, media_dir
):
    from app import visuals
    from app.providers import stock
    from app.schemas import AutoVisualsOptions

    downloaded = []

    def fake_search(s, prov, q, kind, orientation="portrait", per_page=15):
        if "bread" in q:
            return []  # nothing found -> template
        return [
            stock.StockItem(
                prov,
                f"{q}-{kind}",
                kind,
                q,
                "",
                "https://x/a",
                1080,
                1920,
                10,
                "A",
                "",
                "p",
                "L",
                "",
            )
        ]

    def fake_download(s, item, tags="", check=None):
        downloaded.append(item.origin)
        from app.assets import ingest_file
        import shutil

        tmp = s.tmp_dir / f"{len(downloaded)}.png"
        shutil.copy(media_dir / "portrait.png", tmp)
        return ingest_file(
            tmp,
            s,
            original_name="x.png",
            source="Pexels",
            license="Pexels License",
            origin=item.origin,
            attribution=item.attribution,
            expect={"image"},
        )

    monkeypatch.setattr(stock, "search", fake_search)
    monkeypatch.setattr(stock, "download", fake_download)
    sb, report = visuals.auto_visuals(
        stock_settings, _sb(), AutoVisualsOptions(media="image")
    )
    srcs = [r["source"] for r in report]
    assert srcs[:3] == ["stock:pexels"] * 3 and srcs[3] == "template"
    assert sb.scenes[3].asset_id is None and sb.scenes[3].template
    assert len({sc.asset_id for sc in sb.scenes[:3]}) == 3
    assert [sc.motion for sc in sb.scenes][:3] == ["zoom_in", "pan_right", "ken_burns"]
    assert (
        sb.scenes[0].keywords == "steaming soup bowl"
        and sb.scenes[0].visual_source == "stock:pexels"
    )
    # kept visuals are not replaced unless asked
    sb2, rep2 = visuals.auto_visuals(
        stock_settings, sb, AutoVisualsOptions(media="image")
    )
    assert (
        rep2[0]["source"] == "kept" and sb2.scenes[0].asset_id == sb.scenes[0].asset_id
    )


def test_auto_visuals_without_providers_uses_library_then_templates(
    settings, client, media_dir
):
    from app import visuals
    from app.repository import AssetRepo
    from app.schemas import AutoVisualsOptions

    a = upload(client, media_dir / "portrait.png")
    AssetRepo(settings).update_tags(a["id"], "carrots onions vegetables")
    sb, report = visuals.auto_visuals(settings, _sb(), AutoVisualsOptions())
    assert [r["source"] for r in report] == [
        "template",
        "library",
        "template",
        "template",
    ]
    assert sb.scenes[1].asset_id == a["id"]
    assert any("No stock provider" in n for n in report[0]["notes"])


# ------------------------------------------------------------------ ComfyUI (local fake server)
class FakeComfy(BaseHTTPRequestHandler):
    png = b""
    prompts: dict = {}
    delay = 0.0
    log: list = []

    def log_message(self, *a):
        pass

    def _json(self, data, code=200):
        body = json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):  # noqa: N802
        p = self.path
        FakeComfy.log.append(("GET", p))
        if p == "/system_stats":
            return self._json({"devices": [{"type": "cpu"}]})
        if p.startswith("/object_info/CheckpointLoaderSimple"):
            return self._json(
                {
                    "CheckpointLoaderSimple": {
                        "input": {"required": {"ckpt_name": [["sd_turbo.safetensors"]]}}
                    }
                }
            )
        if p.startswith("/history/"):
            pid = p.split("/")[-1]
            started = FakeComfy.prompts.get(pid)
            if started is None or time.time() - started < FakeComfy.delay:
                return self._json({})
            return self._json(
                {
                    pid: {
                        "status": {"status_str": "success", "completed": True},
                        "outputs": {
                            "9": {
                                "images": [
                                    {
                                        "filename": "tufu_0001.png",
                                        "subfolder": "",
                                        "type": "output",
                                    }
                                ]
                            }
                        },
                    }
                }
            )
        if p.startswith("/queue"):
            return self._json(
                {
                    "queue_running": [[0, pid, {}] for pid in FakeComfy.prompts],
                    "queue_pending": [],
                }
            )
        if p.startswith("/view"):
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Content-Length", str(len(FakeComfy.png)))
            self.end_headers()
            self.wfile.write(FakeComfy.png)
            return None
        return self._json({}, 404)

    def do_POST(self):  # noqa: N802
        n = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(n) or b"{}")
        FakeComfy.log.append(("POST", self.path, body))
        if self.path == "/prompt":
            wf = body["prompt"]
            assert wf["4"]["inputs"]["ckpt_name"] == "sd_turbo.safetensors"
            assert isinstance(wf["5"]["inputs"]["width"], int)
            pid = f"p{len(FakeComfy.prompts) + 1}"
            FakeComfy.prompts[pid] = time.time()
            return self._json({"prompt_id": pid})
        return self._json({})


@pytest.fixture()
def comfy(settings, monkeypatch, media_dir):
    FakeComfy.png = (media_dir / "portrait.png").read_bytes()
    FakeComfy.prompts, FakeComfy.log, FakeComfy.delay = {}, [], 0.0
    srv = ThreadingHTTPServer(("127.0.0.1", 0), FakeComfy)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    s = reload_settings(
        monkeypatch,
        COMFYUI_URL=f"http://127.0.0.1:{srv.server_address[1]}",
        COMFYUI_TIMEOUT="20",
    )
    yield s
    srv.shutdown()


def test_comfyui_status_generate_and_cache(comfy, tmp_path):
    from app.providers import comfyui

    st = comfyui.status(comfy)
    assert st["ready"] and st["checkpoints"] == ["sd_turbo.safetensors"]
    seen = []
    p, info = comfyui.generate(
        comfy, "a bowl of soup", tmp_path, seed=7, progress=seen.append
    )
    assert (
        p.exists()
        and not info["cached"]
        and info["width"] % 64 == 0
        and seen[-1] == 1.0
    )
    p2, info2 = comfyui.generate(comfy, "a bowl of soup", tmp_path, seed=7)
    assert (
        info2["cached"]
        and len([x for x in FakeComfy.log if x[:2] == ("POST", "/prompt")]) == 1
    )


def test_comfyui_cancel_removes_prompt(comfy, tmp_path):
    from app.media.ffmpeg import Cancelled
    from app.providers import comfyui

    FakeComfy.delay = 30
    t0 = time.time()

    def check():
        if time.time() - t0 > 1.5:
            raise Cancelled("Cancelled by user")

    with pytest.raises(Cancelled):
        comfyui.generate(comfy, "slow", tmp_path, seed=1, check=check)
    posts = [x[1] for x in FakeComfy.log if x[0] == "POST"]
    assert "/queue" in posts and "/interrupt" in posts


def test_comfyui_unavailable_is_clear(settings, client):
    from app.providers import ProviderError, comfyui

    with pytest.raises(ProviderError, match="COMFYUI_URL"):
        comfyui.generate(settings, "x", settings.tmp_dir)
    r = client.post("/api/ai/image", json={"prompt": "a cat on a roof"})
    assert r.status_code == 503 and "COMFYUI_URL" in r.json()["detail"]


def test_ai_image_job_and_ai_visual_label(comfy, client, run_jobs):
    jid = client.post(
        "/api/ai/image", json={"prompt": "a bowl of soup", "seed": 3}
    ).json()["id"]
    run_jobs()
    j = wait_done(client, jid)
    assert j["status"] == "done", j
    a = j["result"]["asset"]
    assert a["origin"].startswith("comfyui:") and a["source"].startswith("AI-generated")
    from app.media.render import visual_label

    assert visual_label(a, "zoom_in").startswith("AI-generated image via ComfyUI")
    assert "not AI-generated" in visual_label(None, "zoom_in", "aurora")
    assert visual_label(
        {"kind": "image", "origin": "pexels:image:1", "license": "Pexels License"},
        "pan_left",
    ).startswith("stock photo")


# ------------------------------------------------------------------ captions, presets, music
def test_caption_animation_tags_and_khmer_karaoke():
    from app.media import captions as cap

    ass = cap.to_ass(
        [cap.Cue(0, 2, "Hello world")],
        (1080, 1920),
        font="Noto Sans Khmer",
        font_size=60,
        animation="pop",
    )
    assert r"\fscx70" in ass
    k = cap.animate(
        cap.Cue(0, 2, "ស្ត្រីខ្មែរនិងការអប់រំគឺជាគន្លឹះ"), "karaoke", (540, 1650), 60
    )
    pieces = [p.split("}", 1)[1] for p in k.split("{")[1:]]
    for (
        piece
    ) in (
        pieces
    ):  # every karaoke unit starts on a base character, never on a COENG/vowel sign
        assert piece and piece[0] not in (cap.COENG,) and not ("ា" <= piece[0] <= "៓")
    assert "".join(pieces) == "ស្ត្រីខ្មែរនិងការអប់រំគឺជាគន្លឹះ"


def test_presets_apply(settings):
    from app import presets
    from app.schemas import RenderOptions

    sb, opts, mood = presets.apply("cinematic", _sb(3), RenderOptions())
    assert (
        opts.effects.grade == "cinematic"
        and opts.effects.letterbox
        and mood == "cinematic"
    )
    assert [s.transition for s in sb.scenes[1:]] == [
        "fadeblack",
        "fadeblack",
    ] and sb.scenes[0].motion == "ken_burns"
    assert presets.apply("nope", sb, opts)[2] is None


def test_builtin_music_generated_once(settings):
    from app import music

    a = music.ensure_track(settings, "calm")
    assert (
        a["kind"] == "audio"
        and 31 <= a["duration"] <= 33
        and a["license"].startswith("CC0")
    )
    assert music.ensure_track(settings, "calm")["id"] == a["id"]
    assert music.track_for_mood("Easy soup recipe") == "lofi"


# ------------------------------------------------------------------ rendering + one-click
def test_render_with_effects_new_transitions_and_animation(
    client, settings, run_jobs, fake_tts
):
    sb = {
        "lang": "en",
        "scenes": [
            {
                "narration": "First scene with a hook.",
                "duration": 2,
                "template": "aurora",
                "motion": "ken_burns",
            },
            {
                "narration": "Second scene.",
                "duration": 2,
                "template": "sunset",
                "motion": "pan_up",
                "transition": "zoomin",
            },
            {
                "narration": "Third scene.",
                "duration": 2,
                "template": "ocean",
                "motion": "pan_down",
                "transition": "fadeblack",
            },
        ],
    }
    opts = {
        "quality": "preview",
        "export": "small",
        "voice": {"provider": "edge"},
        "effects": {
            "grade": "cinematic",
            "vignette": True,
            "grain": True,
            "letterbox": True,
        },
        "captions": {"animation": "karaoke", "style": "bold"},
    }
    jid = client.post(
        "/api/render/story", json={"storyboard": sb, "options": opts}
    ).json()["id"]
    run_jobs()
    j = wait_done(client, jid)
    assert j["status"] == "done", j
    v = j["result"]["verify"]
    assert (v["width"], v["height"]) == (720, 1280) and v["acodec"] == "aac"


def test_one_click_generate_offline(client, settings, run_jobs, fake_tts):
    """Topic -> template script -> template visuals -> (mock) voice -> captions -> built-in music -> MP4."""
    body = {
        "topic": "Easy vegetable soup",
        "lang": "km",
        "seconds": 12,
        "template": "energetic",
        "options": {"quality": "preview"},
    }
    r = client.post("/api/generate", json=body)
    assert r.status_code == 202, r.text
    run_jobs()
    j = wait_done(client, r.json()["id"])
    assert j["status"] == "done", j
    res = j["result"]
    assert res["auto"]["script_source"] == "template"
    assert any("Ollama not available" in n for n in res["auto"]["notes"])
    assert all(v["source"] == "template" for v in res["auto"]["visuals"])
    assert (
        res["options"]["captions"]["animation"] == "pop"
        and res["options"]["music"]["asset_id"]
    )
    out = settings.jobs_dir / j["id"] / "out" / "reel.mp4"
    info = media_info(out)
    assert (
        (info.width, info.height) == (720, 1280)
        and info.vcodec == "h264"
        and info.acodec == "aac"
    )
    assert "auto-report.json" in j["files"]
    assert any("procedural template" in x for x in res["metadata"]["visuals"])


def test_one_click_with_stock_writes_credits(
    client, stock_settings, run_jobs, fake_tts, monkeypatch, media_dir
):
    from app.providers import stock

    monkeypatch.setattr(stock.httpx, "get", lambda *a, **k: FakeResp(PEXELS_PHOTOS))
    monkeypatch.setattr(stock, "_check_public_url", lambda url: None)
    monkeypatch.setattr(
        stock.httpx,
        "stream",
        lambda *a, **k: _fake_stream_factory(media_dir / "portrait.png"),
    )
    body = {
        "topic": "soup",
        "script": "Hot soup warms you up. Add lemon at the end.",
        "seconds": 10,
        "visuals": {"source": "pexels", "media": "image"},
        "music": "none",
        "options": {"quality": "preview"},
    }
    jid = client.post("/api/generate", json=body).json()["id"]
    run_jobs()
    j = wait_done(client, jid)
    assert j["status"] == "done", j
    assert "CREDITS.txt" in j["files"], (
        j["files"],
        j["result"]["auto"],
        j["result"]["metadata"]["assets"],
    )
    credits = (stock_settings.jobs_dir / jid / "out" / "CREDITS.txt").read_text(
        encoding="utf-8"
    )
    assert "Pexels" in credits
    labels = j["result"]["metadata"]["visuals"]
    assert "stock photo" in labels[0]  # "soup" matches the mocked photos' alt text
    assert "procedural template" in labels[1]  # "lemon" matches nothing -> unrelated photos are skipped
    assert any("skipped unrelated" in n for n in j["result"]["auto"]["visuals"][1]["notes"])


def test_generate_validation(client):
    assert client.post("/api/generate", json={"topic": "x"}).status_code == 422
    assert (
        client.post(
            "/api/generate", json={"topic": "ok topic", "music": "../etc"}
        ).status_code
        == 422
    )
    r = client.post(
        "/api/generate",
        json={"topic": "ok topic", "options": {"voice": {"provider": "upload"}}},
    )
    assert r.status_code == 400
    caps = client.get("/api/capabilities").json()
    assert (
        "zoomin" in caps["transitions"]
        and caps["presets"]
        and caps["stock"][2]["name"] == "openverse"
    )


def test_openverse_download_falls_back_to_proxy_copy(stock_settings, monkeypatch, media_dir):
    from app.providers import stock

    calls = []

    @contextlib.contextmanager
    def stream(method, url, **k):
        calls.append(url)
        if "staticflickr" in url:
            class Dead:
                status_code = 502
                headers: dict = {}
            yield Dead()
        else:
            with _fake_stream_factory(media_dir / "portrait.png") as r:
                yield r

    monkeypatch.setattr(stock, "_check_public_url", lambda url: None)
    monkeypatch.setattr(stock.httpx, "stream", stream)
    item = stock.StockItem("openverse", "abc", "image", "Soup", "https://api.openverse.org/v1/images/abc/thumb/",
                           "https://live.staticflickr.com/x_b.jpg", 700, 1000, 0, "Eve", "", "https://flickr.com/x",
                           "CC BY 2.0", "https://creativecommons.org/licenses/by/2.0/")
    a = stock.download(stock_settings, item)
    assert calls == [item.download_url, "https://api.openverse.org/v1/images/abc/thumb/?full_size=true"]
    assert a["origin"] == "openverse:image:abc" and "Eve" in a["attribution"]
