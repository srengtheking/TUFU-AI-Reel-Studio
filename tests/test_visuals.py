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
            "alt": "hot soup",  # the relevance filter needs 2 of the query's content words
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


@pytest.mark.parametrize(("page", "title"), [
    ("https://www.pexels.com/video/a-man-drinking-water-1234567/?ref=test", "a man drinking water"),
    ("https://www.pexels.com/video/1234567/", ""),
    ("https://www.pexels.com/video/", ""),
    ("", ""),
])
def test_pexels_video_title_from_page(stock_settings, monkeypatch, page, title):
    from app.providers import stock

    payload = {"videos": [{**PEXELS_VIDEOS["videos"][0], "url": page}]}
    monkeypatch.setattr(stock, "_get_json", lambda *args: payload)
    item, = stock._pexels(stock_settings, "drinking water", "video", "portrait", 12)
    assert item.title == title
    assert item.page_url == page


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
        headers: dict = {}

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
    # one-click defaults to speech-fitted pacing; the storyboard keeps the rendered lengths
    assert res["options"]["pacing"] == "fit_voice"
    lengths = [t["duration"] for t in res["timeline"]]
    assert [round(x["duration"], 2) for x in res["storyboard"]["scenes"]] == [round(x, 2) for x in lengths]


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


# ------------------------------------------------------------------ Wikimedia Commons video + selection rules
def _wiki_page(pid, title, lic, dur, derivs, cats="", idx=1):
    return {
        "pageid": pid, "index": idx, "title": f"File:{title}.webm",
        "imageinfo": [{
            "duration": dur, "descriptionurl": f"https://commons.wikimedia.org/wiki/File:{pid}", "thumburl": "t.jpg",
            "extmetadata": {
                "LicenseShortName": {"value": lic}, "LicenseUrl": {"value": "https://lic"},
                "Artist": {"value": '<a href="//x">Jane <b>Doe</b></a>'}, "Categories": {"value": cats},
                "ImageDescription": {"value": "<p>Waves &amp; sand</p>"},
            },
        }],
        "videoinfo": [{"derivatives": [
            {"type": 'video/webm; codecs="vp9, opus"', "width": w, "height": h, "src": f"https://upload.wikimedia.org/{pid}/{h}p.webm"}
            for w, h in derivs
        ] + [{"type": "video/quicktime", "width": 640, "height": 360, "src": "https://upload.wikimedia.org/x.mov"}]}],
    }


WIKI = {"query": {"pages": {
    "1": _wiki_page(1, "Ocean_waves_at_sunset", "CC BY-SA 4.0", 20.5, [(854, 480), (1280, 720), (1920, 1080)], "Ocean|Waves", 1),
    "2": _wiki_page(2, "Ocean waves GFDL", "GFDL", 12, [(1920, 1080)], idx=2),  # non-free licence: skipped
    "3": _wiki_page(3, "Ocean waves short", "CC0", 1.0, [(1920, 1080)], idx=3),  # too short: skipped
    "4": _wiki_page(4, "Ocean waves tiny", "Public domain", 9, [(426, 240)], idx=4),
}}}


def test_wikimedia_video_search_parsing(settings, monkeypatch):
    from app.providers import stock

    s = reload_settings(monkeypatch, WIKIMEDIA_ENABLED="true")
    calls = []

    def fake_get(url, params=None, headers=None, timeout=None):
        calls.append(params)
        return FakeResp(WIKI)

    monkeypatch.setattr(stock.httpx, "get", fake_get)
    assert "wikimedia" in stock.enabled(s, "video") and "wikimedia" not in stock.enabled(s, "image")
    items = stock.search(s, "wikimedia", "ocean waves", "video", "portrait")
    assert calls[0]["gsrsearch"] == "filetype:video ocean waves" and "User-Agent" not in str(calls[0])
    assert [i.id for i in items] == ["1", "4"]
    it = items[0]
    assert (it.width, it.height) == (1920, 1080) and it.download_url.endswith("/1080p.webm")
    assert it.title == "Ocean waves at sunset" and it.author == "Jane Doe" and it.license == "CC BY-SA 4.0"
    assert it.duration == 20.5 and "Waves & sand" in it.keywords and it.origin == "wikimedia:video:1"
    assert "CC BY-SA 4.0" in it.attribution and "Jane Doe" in it.attribution
    with pytest.raises(stock.ProviderError, match="does not provide images"):
        stock.search(s, "wikimedia", "ocean waves", "image", "portrait")
    stock.search(s, "wikimedia", "ocean waves", "video", "portrait")
    assert len(calls) == 1  # cached


def test_selection_rules_coverage_title_crop_and_trim():
    from app import visuals
    from app.providers import stock

    def item(title, kw="", w=1920, h=1080):
        return stock.StockItem("wikimedia", title, "video", title, "", "u", w, h, 30, "", "", "", "CC0", "", kw)

    q = "drinking water glass"
    assert stock.coverage(item("Glass blowing forming the body"), q) == pytest.approx(1 / 3)
    assert not stock.title_match(item("Alcohol - Do's and don'ts", "drinking glass party"), q)
    assert stock.title_match(item("Birds drinking water"), q) and stock.title_match(item("", "water"), q)
    assert stock.coverage(item("", ""), q) == -1
    assert stock.crop_quality(1920, 1080, (1080, 1920)) == pytest.approx(1080 / 1920)
    assert stock.crop_quality(854, 480, (1080, 1920)) == pytest.approx(0.25)
    assert stock.crop_quality(1080, 1920, (1080, 1920)) == 1.0
    ranked = stock.rank([item("ocean small", w=854, h=480), item("ocean big")], (1080, 1920), 5, set(), "ocean")
    assert ranked[0].title == "ocean big"
    assert visuals.query_variants("a b c d") == ["a b c d", "a b c", "a b", "c d"]
    assert visuals.query_variants("ocean") == ["ocean"]
    # broadening keeps the content word: "doing quick" (only generic words) is never searched
    assert visuals.query_variants("doing quick stretch") == ["doing quick stretch", "stretch"]
    assert visuals.query_variants("beautiful view") == []  # only generic words: no stock search
    assert visuals.query_variants("running together park") == ["running together park", "running park"]
    assert visuals.clip_start(5, 5) == 0.0 and visuals.clip_start(20, 5) == 4.5 and visuals.clip_start(300, 5) == 8.0


def test_auto_visuals_broadens_query_and_skips_unrelated_clips(stock_settings, monkeypatch, media_dir):
    from app import visuals
    from app.providers import stock
    from app.schemas import AutoVisualsOptions, Storyboard

    s = reload_settings(monkeypatch, WIKIMEDIA_ENABLED="true", PEXELS_API_KEY="", PIXABAY_API_KEY="", OPENVERSE_ENABLED="false")
    seen = []

    def fake_search(st, prov, q, kind, orientation="portrait", per_page=15):
        seen.append((prov, kind, q))
        if q == "drinking water glass":
            return [stock.StockItem(prov, "glass", kind, "Glass blowing forming the body", "", "u", 1920, 1080, 90, "A", "", "p", "CC BY 3.0", "", "glass")]
        if q == "drinking water":
            return [stock.StockItem(prov, "drink", kind, "People drinking water outdoors", "", "u", 1920, 1080, 40, "A", "", "p", "CC0", "", "")]
        return []

    def fake_download(st, it, tags="", check=None):
        import shutil

        from app.assets import ingest_file

        tmp = st.tmp_dir / "clip.mp4"
        shutil.copy(media_dir / "long.mp4", tmp)
        return ingest_file(tmp, st, original_name="c.mp4", source="Wikimedia", license=it.license, origin=it.origin,
                           attribution=it.attribution, expect={"video"})

    monkeypatch.setattr(stock, "search", fake_search)
    monkeypatch.setattr(stock, "download", fake_download)
    sb = Storyboard(title="Water", lang="en", scenes=[{"narration": "Drink water.", "visual_prompt": "drinking water glass", "duration": 4}])
    sb2, rep = visuals.auto_visuals(s, sb, AutoVisualsOptions(media="video"))
    assert rep[0]["source"] == "stock:wikimedia", rep
    assert any("skipped unrelated" in n for n in rep[0]["notes"]) and any("broadened search to 'drinking water'" in n for n in rep[0]["notes"])
    assert ("wikimedia", "video", "drinking water glass") in seen
    assert sb2.scenes[0].trim_start == pytest.approx(2.4)  # 12 s clip, 4 s scene -> start 30 % into the spare 8 s


@pytest.mark.parametrize(("case", "expected"), [
    ("broadened", "angkor"),
    ("rank-six", "angkor"),
    ("mixed-metadata", "angkor"),
    ("unknown-only", "unknown"),
    ("hit-order", "angkor"),
])
def test_auto_stock_selects_using_original_query(stock_settings, monkeypatch, case, expected):
    from app import visuals
    from app.providers import stock

    query = "siem reap temple"
    size = (1080, 1920)
    provider = "pexels"

    def item(item_id, title, width=1080, height=1920, tags=""):
        return stock.StockItem(provider, item_id, "video", title, "", "u", width, height, 10, "", "", "p", "L", "", tags)

    relevant = item("angkor", "Angkor temple at Siem Reap")
    unrelated = item("thailand", "Buddhist temple in Thailand")
    unknown = item("unknown", "")
    batches = {query: [unknown, relevant]}
    if case == "broadened":
        relevant = item("angkor", relevant.title, 1920, 1080)
        assert stock.rank([unrelated, relevant], size, 4, query="reap temple")[0] == unrelated
        batches = {"reap temple": [unrelated, relevant]}
    elif case == "rank-six":
        relevant = item("angkor", "Angkor temple", 1920, 1080, "Siem Reap")
        batch = [item(str(i), unrelated.title) for i in range(5)] + [relevant]
        assert stock.rank(batch, size, 4, query=query)[5] == relevant
        batches = {query: batch}
    elif case == "unknown-only":
        batches = {query: [unknown, unrelated]}
    elif case == "hit-order":
        partial = item("partial", "Siem Reap market")
        relevant = item("angkor", "Angkor temple view", 1920, 1080, "Siem Reap")
        assert stock.rank([relevant, partial], size, 4, query=query)[0] == partial
        batches = {query: [partial, relevant]}

    downloaded = []

    def fake_download(settings, candidate, tags="", check=None):
        downloaded.append(candidate.id)
        return {"id": candidate.id}

    monkeypatch.setattr(stock, "search", lambda settings, prov, q, kind, orientation, per_page: batches.get(q, []))
    monkeypatch.setattr(stock, "download", fake_download)
    notes = []
    result = visuals._try_stock(stock_settings, [provider], query, "video", size, 4, set(), "", None, notes)
    assert result is not None and result[1].id == expected
    assert downloaded == [expected]
    if case == "broadened":
        assert any("skipped unrelated" in note and query in note for note in notes)
        assert "broadened search to 'reap temple'" in notes


def test_wikimedia_user_agent_contact_and_refusals(settings, monkeypatch):
    from app.providers import stock

    s = reload_settings(monkeypatch, WIKIMEDIA_ENABLED="true", WIKIMEDIA_CONTACT="https://example.org/me")
    monkeypatch.setattr(stock, "WIKI_MIN_INTERVAL", 0)
    seen = []

    def fake_get(url, params=None, headers=None, timeout=None):
        seen.append(headers["User-Agent"])
        return FakeResp({"error": "x"}, 403)

    monkeypatch.setattr(stock.httpx, "get", fake_get)
    with pytest.raises(stock.ProviderError, match="robot policy.*try again later"):
        stock.search(s, "wikimedia", "river", "video")
    assert seen[0].endswith("; https://example.org/me)") and seen[0].startswith("TUFU-AI-Reel-Studio/")
    s = reload_settings(monkeypatch, WIKIMEDIA_CONTACT="")
    monkeypatch.setattr(stock.httpx, "get", lambda *a, **k: FakeResp({}, 429))
    with pytest.raises(stock.ProviderError, match="rate limit"):
        stock.search(s, "wikimedia", "river", "video")


def test_wikimedia_download_sends_contact_user_agent(settings, monkeypatch):
    from app.providers import stock

    s = reload_settings(monkeypatch, WIKIMEDIA_ENABLED="true", WIKIMEDIA_CONTACT="me@example.org")
    seen = {}

    def fake_fetch(url, dest, limit, check, ua=stock.UA, deadline=120.0):
        seen[url] = ua
        raise stock.ProviderError("stop here")

    monkeypatch.setattr(stock, "_fetch", fake_fetch)
    wiki = stock.StockItem("wikimedia", "9", "video", "River", "", "https://upload.wikimedia.org/r.webm",
                           1920, 1080, 20, "A", "", "p", "CC0", "")
    other = stock.StockItem("pexels", "9", "video", "River", "", "https://videos.pexels.com/r.mp4",
                            1080, 1920, 20, "A", "", "p", "Pexels License", "")
    for it in (wiki, other):
        with pytest.raises(stock.ProviderError):
            stock.download(s, it)
    assert seen["https://upload.wikimedia.org/r.webm"].endswith("; me@example.org)")
    assert "example.org" not in seen["https://videos.pexels.com/r.mp4"]  # contact goes to Wikimedia only


def test_visual_label_for_every_stock_provider():
    from app.media.render import visual_label
    from app.providers.stock import PROVIDERS

    for prov in PROVIDERS:
        v = visual_label({"origin": f"{prov}:video:1", "kind": "video", "license": "CC0"}, "zoom_in")
        assert v.startswith("stock video clip from") and "uploaded" not in v, v
    assert visual_label({"origin": "", "kind": "video"}, "zoom_in") == "uploaded video clip"


# ------------------------------------------------------------------ local imagegen service
class FakeImagegen(BaseHTTPRequestHandler):
    png = b""
    log: list = []
    present = True

    def log_message(self, *a):  # noqa: D401 - silence
        pass

    def _json(self, obj, code=200):
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):  # noqa: N802
        if self.path == "/health":
            return self._json({"ok": True, "model": "SimianLuo/LCM_Dreamshaper_v7", "model_present": self.present,
                               "ready": self.present, "loaded": False})
        return self._json({}, 404)

    def do_POST(self):  # noqa: N802
        n = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(n) or b"{}")
        FakeImagegen.log.append((self.path, body))
        if self.path == "/generate":
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("X-Gen-Seconds", "12.5")
            self.send_header("X-Steps", "4")
            self.send_header("Content-Length", str(len(FakeImagegen.png)))
            self.end_headers()
            self.wfile.write(FakeImagegen.png)
            return None
        return self._json({})


@pytest.fixture()
def imagegen_srv(settings, monkeypatch, media_dir):
    FakeImagegen.png = (media_dir / "portrait.png").read_bytes()
    FakeImagegen.log, FakeImagegen.present = [], True
    srv = ThreadingHTTPServer(("127.0.0.1", 0), FakeImagegen)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    s = reload_settings(monkeypatch, IMAGEGEN_URL=f"http://127.0.0.1:{srv.server_address[1]}")
    from app.providers import ollama, voxcpm

    FakeImagegen.unloaded = []
    monkeypatch.setattr(ollama, "unload_models", lambda st: FakeImagegen.unloaded.append("ollama") or [])
    monkeypatch.setattr(voxcpm, "unload", lambda st: FakeImagegen.unloaded.append("voxcpm") or True)
    yield s
    srv.shutdown()


def test_local_imagegen_generate_cache_and_frees_memory(imagegen_srv, tmp_path):
    from app.providers import aiimage

    st = aiimage.status(imagegen_srv)
    assert st["ready"] and st["backend"] == "local"
    p, info = aiimage.generate(imagegen_srv, "a bowl of soup", tmp_path, aspect="9:16", seed=5, st=st)
    assert p.exists() and not info["cached"] and info["steps"] == 4 and info["gen_seconds"] == 12.5
    assert info["origin"].startswith("imagegen:") and "MIT" in info["license"]
    assert info["source"].startswith("AI-generated locally (SimianLuo/LCM_Dreamshaper_v7, seed 5)")
    body = FakeImagegen.log[-1][1]
    assert (body["width"], body["height"], body["seed"], body["steps"], body["guidance"]) == (512, 896, 5, 0, -1.0)
    assert "ollama" in FakeImagegen.unloaded  # other models unloaded before generating
    _, info2 = aiimage.generate(imagegen_srv, "a bowl of soup", tmp_path, aspect="9:16", seed=5)
    assert info2["cached"] and len([x for x in FakeImagegen.log if x[0] == "/generate"]) == 1


def test_local_imagegen_model_missing_is_actionable(imagegen_srv, client):
    from app.providers import ProviderError, aiimage

    FakeImagegen.present = False
    st = aiimage.status(imagegen_srv)
    assert not st["ready"] and "server.py download" in st["reason"]
    with pytest.raises(ProviderError, match="not downloaded"):
        aiimage.generate(imagegen_srv, "x", imagegen_srv.tmp_dir)
    r = client.post("/api/ai/image", json={"prompt": "a cat on a roof"})
    assert r.status_code == 503 and "download" in r.json()["detail"]
    assert client.get("/api/capabilities").json()["ai_image"]["backend"] is None


def test_local_ai_image_job_and_label(imagegen_srv, client, run_jobs):
    jid = client.post("/api/ai/image", json={"prompt": "a bowl of soup", "seed": 3}).json()["id"]
    run_jobs()
    j = wait_done(client, jid)
    assert j["status"] == "done", j
    a = j["result"]["asset"]
    assert a["origin"].startswith("imagegen:") and a["source"].startswith("AI-generated locally")
    from app.media.render import visual_label

    assert visual_label(a, "zoom_in").startswith("AI-generated image via local model")


def test_stock_safe_search_filters_explicit_results(stock_settings, monkeypatch, settings):
    import copy

    from app.providers import stock

    ov = copy.deepcopy(OPENVERSE)
    base = ov["results"][0]
    ov["results"] = [
        dict(base, id="ok", title="Morning water glass", tags=[{"name": "drink"}]),
        dict(base, id="bad1", title="Bad word title Faggot."),
        dict(base, id="bad2", title="Beach", tags=[{"name": "nude"}]),
        dict(base, id="bad3", title="Glass", mature=True),
        dict(base, id="ok2", title="Analysis of Essex grapes"),  # whole words only: no false positive
    ]
    sent = []

    def fake_get(url, params=None, headers=None, timeout=None):
        sent.append(params)
        return FakeResp(PIXABAY if "pixabay" in url else ov)

    monkeypatch.setattr(stock.httpx, "get", fake_get)
    s = stock_settings
    assert [i.id for i in stock.search(s, "openverse", "water glass", "image")] == ["ok", "ok2"]
    assert sent[-1]["mature"] == "false"
    # served from the cache: still filtered
    assert [i.id for i in stock.search(s, "openverse", "water glass", "image")] == ["ok", "ok2"]
    stock.search(s, "pixabay", "water", "image")
    assert sent[-1]["safesearch"] == "true"
    with pytest.raises(stock.ProviderError, match="safe-search"):
        stock.search(s, "openverse", "sexy beach", "image")
    item = stock.StockItem("wikimedia", "1", "video", "Clip", "", "u", 1, 1, 3, "", "", "", "CC0", "",
                           "Category:Anal sex Videos")
    assert stock.is_explicit(item)
    # opt-out restores the provider defaults (explicit content allowed by the user's choice)
    off = reload_settings(monkeypatch, STOCK_SAFE_SEARCH="false")
    ids = [i.id for i in stock.search(off, "openverse", "water glass 2", "image")]
    assert sent[-1]["mature"] == "true" and "bad1" in ids and "bad3" in ids


def test_stock_download_deadline_and_wikimedia_user_agent(stock_settings, monkeypatch):
    from app.providers import stock

    s = reload_settings(monkeypatch, PEXELS_API_KEY="k", WIKIMEDIA_CONTACT="me@example.org")
    seen = []

    class Trickle:
        status_code = 200
        headers: dict = {}

        def iter_bytes(self, n):
            while True:
                yield b"x" * 10

    @contextlib.contextmanager
    def stream(method, url, headers=None, **k):
        seen.append((url, headers["User-Agent"]))
        yield Trickle()

    clock = [0.0]

    def mono():
        clock[0] += 1.0
        return clock[0]

    monkeypatch.setattr(stock, "_check_public_url", lambda url: None)
    monkeypatch.setattr(stock.httpx, "stream", stream)
    monkeypatch.setattr(stock.time, "monotonic", mono)
    item = stock.StockItem("openverse", "w1", "image", "Lake", "https://example.org/t.jpg",
                           "https://upload.wikimedia.org/a/lake.jpg", 700, 1000, 0, "", "", "", "CC0", "")
    with pytest.raises(stock.ProviderError, match="too slow"):
        stock.download(s, item)
    assert "me@example.org" in seen[0][1]  # Commons file host gets the contact User-Agent, whoever listed it
    other = stock.StockItem("openverse", "f1", "image", "Lake", "https://example.org/t.jpg",
                            "https://live.staticflickr.com/x.jpg", 700, 1000, 0, "", "", "", "CC0", "")
    with pytest.raises(stock.ProviderError, match="60 s"):
        stock.download(s, other)
    assert "me@example.org" not in seen[-1][1]
    assert not list(s.tmp_dir.glob("stock-*"))  # partial file removed


def test_stock_search_api_rejects_explicit_query(client):
    r = client.post("/api/stock/search", json={"provider": "openverse", "query": "nude beach"})
    assert r.status_code == 400 and "safe-search" in r.json()["detail"]


def test_stock_download_gives_up_early_when_projected_too_slow(stock_settings, monkeypatch):
    from app.providers import stock

    class Slow:
        status_code = 200
        headers = {"content-length": str(50_000_000)}

        def iter_bytes(self, n):
            while True:
                yield b"x" * 1000

    @contextlib.contextmanager
    def stream(method, url, **k):
        yield Slow()

    clock = [0.0]

    def mono():
        clock[0] += 1.0
        return clock[0]

    monkeypatch.setattr(stock, "_check_public_url", lambda url: None)
    monkeypatch.setattr(stock.httpx, "stream", stream)
    monkeypatch.setattr(stock.time, "monotonic", mono)
    item = stock.StockItem("wikimedia", "v1", "video", "Park", "", "https://upload.wikimedia.org/p.webm",
                           1920, 1080, 20, "", "", "", "CC0", "")
    with pytest.raises(stock.ProviderError, match="MB/s"):
        stock.download(stock_settings, item)
    assert clock[0] < 20  # gave up after ~8 s of transfer, not at the 120 s deadline


def test_stock_download_rejects_oversized_file_from_content_length(stock_settings, monkeypatch):
    from app.providers import stock

    read = []

    class Big:
        status_code = 200
        headers = {"content-length": str(500 * 1024 * 1024)}

        def iter_bytes(self, n):
            read.append(n)
            yield b"x"

    @contextlib.contextmanager
    def stream(method, url, **k):
        yield Big()

    monkeypatch.setattr(stock, "_check_public_url", lambda url: None)
    monkeypatch.setattr(stock.httpx, "stream", stream)
    item = stock.StockItem("wikimedia", "v2", "video", "Park", "", "https://upload.wikimedia.org/b.webm",
                           1920, 1080, 20, "", "", "", "CC0", "")
    with pytest.raises(stock.ProviderError, match="larger than 80 MB"):
        stock.download(stock_settings, item)
    assert read == []  # nothing downloaded


def test_a_picture_that_does_not_fit_the_sentence_is_not_used(settings, monkeypatch):
    from app import visuals
    from app.providers import stock

    monkeypatch.setattr(stock, "status", lambda s: [{"name": "pexels", "kinds": ["image"]}])
    items = [stock.StockItem("pexels", str(i), "image", "Angkor temple", "", f"u{i}", 1080, 1920, 0, "", "", "p", "L", f"o{i}", "") for i in range(6)]
    monkeypatch.setattr(stock, "search", lambda *a, **k: items)
    monkeypatch.setattr(stock, "download", lambda s, item, tags="", check=None: {"id": item.id})
    notes: list[str] = []

    def run(fits):
        return visuals._try_stock(settings, ["pexels"], "angkor temple", "image", (1080, 1920), 4, set(), "", None, notes, fits)

    got = run(lambda a: {"fit": "yes" if a["id"] == "2" else "no", "why": "a temple in Thailand"})
    assert got and got[1].id == "2" and sum("rejected" in n for n in notes) == 2
    assert run(lambda a: {"fit": "no", "why": "x"}) is None
    looked = []
    assert run(lambda a: looked.append(a) or {"fit": "stop", "why": ""}) is None and len(looked) == 1
    partly: list = []
    got = visuals._try_stock(settings, ["pexels"], "angkor temple", "image", (1080, 1920), 4, set(), "", None, notes,
                             lambda a: {"fit": "partly", "why": "similar"}, partly)
    assert got is None and len(partly) == 4  # second choices; the caller takes the first when nothing fits
    assert run(lambda a: {"fit": "unchecked", "why": "busy"})[1].id == "0"  # a busy checker does not stop production


def test_planned_searches_keep_the_subject_and_wrong_places_are_refused(settings, monkeypatch, tmp_path):
    import cv2
    import numpy as np

    from app.providers import gemini, keywords, llm
    from app.realvideo import visualqc

    monkeypatch.setattr(llm, "order", lambda s: ["gemini"])
    answer = {"subject": "Angkor Wat temple", "scenes": [{"queries": ["Angkor Wat aerial!", "Angkor Wat towers"], "picture": "The towers at dawn."}]}
    monkeypatch.setattr(llm, "generate_json", lambda *a, **k: answer)
    assert keywords.plan(settings, "Angkor", [{"narration": "Did you know?"}])["scenes"][0]["queries"] == ["Angkor Wat aerial", "Angkor Wat towers"]
    assert keywords.plan(settings, "Angkor", [{"narration": "a"}, {"narration": "b"}]) == {}  # wrong count: the old way is used
    pic = tmp_path / "a.jpg"
    cv2.imwrite(str(pic), np.full((64, 64, 3), 120, np.uint8))
    for extra, fit in (({}, "partly"), ({"other_place": True}, "no"), ({"screen_or_chart": True}, "no"), ({"harsh": True}, "no"), ({"impossible": True}, "no"), ({"portrait": True}, "no")):
        monkeypatch.setattr(gemini, "generate_json", lambda *a, extra=extra, **k: {"seen": "a temple", "fit": "partly", "why": "w"} | extra)
        assert visualqc.fits(settings, pic, "image", "Angkor Wat is old.", "Angkor")["fit"] == fit
    asked: list[str] = []  # a map of Hanoi was shown as Angkor: the model is told what the picture says about itself
    monkeypatch.setattr(gemini, "generate_json", lambda s, prompt, *a, **k: asked.append(prompt) or {"seen": "a city", "fit": "yes", "why": "w"})
    visualqc.fits(settings, pic, "image", "Canals around Angkor.", "Angkor", own_title='"Hanoi Satellite Map" by X')
    assert "Hanoi Satellite Map" in asked[0]


def test_a_reel_with_empty_backgrounds_is_held():
    from app import agent

    job = {"params": {"visuals": {"source": "auto"}}, "result": {"auto": {"visuals": [{"source": "stock:openverse"}, {"source": "template"}]}}}
    assert "scene 2 of 2" in agent.empty_backgrounds(job)[0]
    assert agent.empty_backgrounds(job | {"params": {"visuals": {"source": "template"}}}) == []
    made = {"result": {"auto": {"visuals": [{"source": "stock:openverse"}, {"source": "ai:local"}]}}}
    assert "AI pictures in scene 2" in agent.empty_backgrounds(made)[0]  # a person looks at them first


def test_ai_pictures_are_looked_at_and_made_again(settings, monkeypatch):
    from app import visuals
    from app.providers import aiimage, keywords
    from app.realvideo import visualqc
    from app.schemas import Scene, Storyboard

    monkeypatch.setattr(aiimage, "status", lambda s: {"ready": True, "backend": "local"})
    monkeypatch.setattr(keywords, "plan", lambda *a, **k: {})
    monkeypatch.setattr(visuals, "_stock_order", lambda *a: [])
    seeds: list[int] = []
    monkeypatch.setattr(visuals, "_try_ai", lambda *a, seed, **k: seeds.append(seed) or {"id": str(seed), "filename": "a.png", "kind": "image"})

    def run(fits):
        seeds.clear()
        monkeypatch.setattr(visualqc, "fits", lambda s, f, *a, **k: {"fit": fits(f.parent.name), "seen": "", "why": "bananas worn as a hat"})
        sb = Storyboard(title="Story", lang="en", scenes=[Scene(id="s1", narration="A vendor sells bananas", visual_prompt="banana vendor", duration=4)])
        return visuals.auto_visuals(settings, sb, visuals.AutoVisualsOptions(source="ai"))[1][0]

    r = run(lambda i: "yes" if i == "1100" else "no")
    assert seeds == [1000, 1100] and r["asset_id"] == "1100" and "rejected" in r["notes"][0]
    assert run(lambda i: "partly" if i == "1100" else "no")["asset_id"] == "1100" and len(seeds) == 3
    assert run(lambda i: "no")["source"] == "template"  # never an absurd picture; the agent holds such a reel


def test_a_confirmed_picture_is_repeated_rather_than_another_place(settings, monkeypatch):
    from app import visuals
    from app.providers import keywords, stock
    from app.schemas import Scene, Storyboard

    monkeypatch.setattr(stock, "status", lambda s: [{"name": "openverse", "kinds": ["image"]}])
    monkeypatch.setattr(visuals, "_stock_order", lambda *a: ["openverse"])
    monkeypatch.setattr(keywords, "plan", lambda *a, **k: {"subject": "Preah Vihear Temple", "scenes": [{"queries": ["Preah Vihear Temple"], "picture": ""}] * 2})
    item = stock.StockItem("openverse", "1", "image", "Preah Vihear", "", "u", 1080, 1920, 0, "", "", "p", "L", "o1", "by X")
    answers = iter([({"id": "right", "kind": "image", "origin": "o1"}, item), None])

    def found(*a, **k):
        got = next(answers, None)
        (a[11] if got is None else []).append(({"id": "ruins", "kind": "image"}, item, {"fit": "partly"}))
        return got

    monkeypatch.setattr(visuals, "_try_stock", lambda *a, **k: (a[10]({"id": "right", "filename": "x", "kind": "image"}), found(*a, **k))[1])
    from app.realvideo import visualqc

    monkeypatch.setattr(visualqc, "fits", lambda *a, **k: {"fit": "yes", "seen": "", "why": ""})
    sb = Storyboard(title="T", lang="en", scenes=[Scene(id=f"s{i}", narration="x", duration=4) for i in range(2)])
    rep = visuals.auto_visuals(settings, sb, visuals.AutoVisualsOptions(media="image"))[1]
    assert [r["asset_id"] for r in rep] == ["right", "right"] and rep[1]["attribution"] == rep[0]["attribution"]
