"""ComfyUI video templates (from the official examples): graph shape, server checks, submit. HTTP is mocked."""
from __future__ import annotations

import json

import httpx
import pytest

NODES = ["UNETLoader", "CLIPLoader", "VAELoader", "ModelSamplingSD3", "CLIPTextEncode", "Wan22ImageToVideoLatent", "KSampler",
         "VAEDecode", "SaveWEBM", "LoadImage", "CheckpointLoaderSimple", "KSamplerSelect", "LTXVPreprocess", "LTXVImgToVideo",
         "EmptyLTXVLatentVideo", "LTXVConditioning", "LTXVScheduler", "SamplerCustom", "EmptyHunyuanLatentVideo"]


def object_info(missing_file: bool = False, extra_required: bool = False) -> dict:
    info = {n: {"input": {"required": {}}} for n in NODES}
    info["UNETLoader"]["input"]["required"]["unet_name"] = [[] if missing_file else ["wan2.2_ti2v_5B_fp16.safetensors"]]
    info["CheckpointLoaderSimple"]["input"]["required"]["ckpt_name"] = ["COMBO", {"options": ["ltx-video-2b-v0.9.5.safetensors"]}]
    if extra_required:
        info["LTXVImgToVideo"]["input"]["required"]["strength"] = ["FLOAT", {"default": 1.0}]
    return info


def test_graphs_follow_official_examples():
    from app.videogen import comfy_templates as ct

    g = ct.build("wan22-5b", prompt="p", negative="", seed=5, aspect="9:16", seconds=4, image="start.png")
    assert g["55"]["class_type"] == "Wan22ImageToVideoLatent" and g["55"]["inputs"]["start_image"] == ["57", 0]
    assert (g["55"]["inputs"]["width"], g["55"]["inputs"]["height"]) == (704, 1280)
    assert (g["55"]["inputs"]["length"] - 1) % 4 == 0 and g["3"]["inputs"]["seed"] == 5
    t = ct.build("ltxv-2b", prompt="p", negative="", seed=5, aspect="16:9", seconds=4)
    assert t["70"]["class_type"] == "EmptyLTXVLatentVideo" and (t["70"]["inputs"]["length"] - 1) % 8 == 0
    i = ct.build("ltxv-2b", prompt="p", negative="", seed=5, aspect="16:9", seconds=4, image="x.png")
    assert i["72"]["inputs"]["latent_image"] == ["95", 2] and "70" not in i
    # every link points at a node in the graph
    for graph in (g, t, i):
        for node in graph.values():
            for v in node["inputs"].values():
                if isinstance(v, list) and len(v) == 2 and isinstance(v[0], str):
                    assert v[0] in graph


def test_wan21_low_vram_template_follows_official_example():
    from app.videogen import comfy_templates as ct

    g = ct.build("wan21-1.3b", prompt="p", negative="", seed=7, aspect="9:16", seconds=3)
    lat = g["40"]["inputs"]
    assert g["40"]["class_type"] == "EmptyHunyuanLatentVideo" and (lat["width"], lat["height"]) == (480, 832)
    assert lat["length"] == 49 and (lat["length"] - 1) % 4 == 0  # 3 s at 16 fps
    assert g["47"]["inputs"]["fps"] == 16 and g["3"]["inputs"]["steps"] == 30 and g["3"]["inputs"]["cfg"] == 6.0
    assert g["37"]["inputs"]["unet_name"] == "wan2.1_t2v_1.3B_fp16.safetensors" and g["7"]["inputs"]["text"] == ct.WAN_NEG
    assert ct.build("wan21-1.3b", prompt="p", negative="n", seed=1, aspect="16:9", seconds=2, steps=12)["3"]["inputs"]["steps"] == 12
    assert ct.build("wan22-5b", prompt="p", negative="", seed=1, aspect="9:16", seconds=2)["47"]["inputs"]["fps"] == 24
    for node in g.values():
        for v in node["inputs"].values():
            if isinstance(v, list) and len(v) == 2 and isinstance(v[0], str):
                assert v[0] in g
    with pytest.raises(ValueError, match="text-to-video only"):
        ct.build("wan21-1.3b", prompt="p", negative="", seed=1, aspect="9:16", seconds=2, image="a.png")


def test_templates_ordered_by_local_vram():
    from app.videogen import comfy_templates as ct

    assert [t.id for t in ct.ordered(0)] == ["wan22-5b", "ltxv-2b", "wan21-1.3b", "wan21-vace-1.3b"]  # no local GPU info: unchanged
    assert [t.id for t in ct.ordered(4.0)] == ["wan21-1.3b", "wan21-vace-1.3b", "wan22-5b", "ltxv-2b"]  # RTX 2050 class
    assert [t.id for t in ct.ordered(12.0)] == ["ltxv-2b", "wan21-1.3b", "wan21-vace-1.3b", "wan22-5b"]
    assert [t.id for t in ct.ordered(24.0)] == ["wan22-5b", "ltxv-2b", "wan21-1.3b", "wan21-vace-1.3b"]


def test_server_check_reports_missing_models_and_fills_new_inputs():
    from app.videogen import comfy_templates as ct

    g = ct.build("wan22-5b", prompt="p", negative="", seed=1, aspect="9:16", seconds=2)
    assert ct.check_against_server(g, object_info()) == []
    probs = ct.check_against_server(ct.build("wan22-5b", prompt="p", negative="", seed=1, aspect="9:16", seconds=2),
                                    object_info(missing_file=True))
    assert any("wan2.2_ti2v_5B_fp16" in p for p in probs)
    i = ct.build("ltxv-2b", prompt="p", negative="", seed=1, aspect="9:16", seconds=2, image="a.png")
    assert ct.check_against_server(i, object_info(extra_required=True)) == [] and i["95"]["inputs"]["strength"] == 1.0
    info = object_info()
    del info["Wan22ImageToVideoLatent"]
    assert any("not installed" in p for p in ct.check_against_server(g, info))


@pytest.fixture()
def comfy(settings, monkeypatch):
    from app import config
    from app.videogen import comfyui_video

    monkeypatch.setenv("COMFYUI_URL", "http://192.168.1.50:8188")
    monkeypatch.setenv("COMFYUI_VIDEO_COST", "free")
    monkeypatch.setattr(comfyui_video, "local_vram_gb", lambda s: 0.0)
    config.get_settings.cache_clear()
    ctl = {"posted": None, "info": object_info()}

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/object_info":
            return httpx.Response(200, json=ctl["info"])
        if req.url.path == "/upload/image":
            return httpx.Response(200, json={"name": "tufu-up.png"})
        if req.url.path == "/prompt":
            ctl["posted"] = json.loads(req.content)
            return httpx.Response(200, json={"prompt_id": "pid-1"})
        return httpx.Response(404)

    monkeypatch.setattr(comfyui_video.ComfyUIVideo, "_client",
                        lambda self, timeout=30: httpx.Client(base_url=self.s.comfyui_url, transport=httpx.MockTransport(handler)))
    ctl["settings"] = config.get_settings()
    return ctl


def test_templates_listed_and_free_only_when_declared(comfy):
    from app import videogen
    from app.videogen.base import VideoRequest

    cands = videogen.choose(comfy["settings"], VideoRequest(mode="text", prompt="x"), "comfyui")
    assert [m.id for _, m in cands] == ["wan22-5b", "ltxv-2b", "wan21-1.3b"]
    img = videogen.choose(comfy["settings"], VideoRequest(mode="image", prompt="x", image_path=None), "comfyui")
    assert "wan21-1.3b" not in [m.id for _, m in img]  # text-to-video only


def test_template_submit_checks_server_then_posts(comfy, media_dir):
    from app import videogen
    from app.providers import ProviderError
    from app.videogen.base import VideoRequest

    p = videogen.provider(comfy["settings"], "comfyui")
    pid = p.submit(VideoRequest(mode="image", prompt="x", model="wan22-5b", image_path=media_dir / "portrait.png", seed=3))
    assert pid == "pid-1" and comfy["posted"]["prompt"]["57"]["inputs"]["image"] == "tufu-up.png"
    comfy["info"] = object_info(missing_file=True)
    comfy["posted"] = None
    with pytest.raises(ProviderError, match="not ready"):
        p.submit(VideoRequest(mode="text", prompt="x", model="wan22-5b"))
    assert comfy["posted"] is None  # nothing sent when the server lacks the model


def test_unreachable_server_does_not_use_up_the_daily_limit(comfy, monkeypatch, tmp_path):
    from app import videogen
    from app.videogen import comfyui_video
    from app.videogen.base import VideoRequest

    calls = []

    def refuse(req: httpx.Request) -> httpx.Response:
        calls.append(req.url.path)
        raise httpx.ConnectError("refused", request=req)

    monkeypatch.setattr(comfyui_video.ComfyUIVideo, "_client",
                        lambda self, timeout=30: httpx.Client(base_url=self.s.comfyui_url, transport=httpx.MockTransport(refuse)))
    s = comfy["settings"]
    for name in ("comfyui", "auto"):
        calls.clear()
        with pytest.raises(videogen.PolicyError, match="not running or cannot be reached"):
            videogen.generate(s, VideoRequest(mode="text", prompt="x"), tmp_path, provider_name=name, poll_interval=0)
        assert calls == ["/object_info"]  # the other models of a server that is down are not tried
        assert videogen.usage(s, "comfyui")["requests"] == 0


def test_missing_model_files_fall_through_to_the_installed_model(comfy, monkeypatch, tmp_path):
    from app import videogen
    from app.providers import ProviderError
    from app.videogen.base import VideoRequest

    s = comfy["settings"]
    comfy["info"]["UNETLoader"]["input"]["required"]["unet_name"] = [["wan2.1_t2v_1.3B_fp16.safetensors"]]
    comfy["info"]["CheckpointLoaderSimple"]["input"]["required"]["ckpt_name"] = [["other.safetensors"]]
    monkeypatch.setattr(videogen, "_wait_and_store", lambda settings, p, row, *a: ({"id": "a1"}, {"model": row["model"]}))
    _, info = videogen.generate(s, VideoRequest(mode="text", prompt="x"), tmp_path, provider_name="comfyui", poll_interval=0)
    assert info["model"] == "wan21-1.3b" and comfy["posted"]
    assert videogen.usage(s, "comfyui")["requests"] == 1  # only the request that was really sent
    with pytest.raises(ProviderError, match="not ready"):  # a model chosen by hand is never swapped for another one
        videogen.generate(s, VideoRequest(mode="text", prompt="y"), tmp_path, provider_name="comfyui", model="wan22-5b", poll_interval=0)
    assert videogen.usage(s, "comfyui")["requests"] == 1


def test_local_clips_may_take_50_minutes_online_ones_30(comfy, monkeypatch, tmp_path):
    from app import config, videogen
    from app.videogen.base import VideoRequest

    s = comfy["settings"]
    assert videogen.provider(s, "hfspace").timeout_s() == 1800
    comfy["info"]["UNETLoader"]["input"]["required"]["unet_name"] = [["wan2.1_t2v_1.3B_fp16.safetensors"]]
    used = []
    monkeypatch.setattr(videogen, "_wait_and_store", lambda st, p, row, w, prog, chk, poll, limit, a: (used.append(limit), {})[1:] * 2)
    req = {"mode": "text", "prompt": "x", "model": "wan21-1.3b"}
    videogen.generate(s, VideoRequest(**req), tmp_path, provider_name="comfyui", model="wan21-1.3b")
    monkeypatch.setenv("COMFYUI_VIDEO_TIMEOUT", "1200")
    config.get_settings.cache_clear()
    videogen.generate(config.get_settings(), VideoRequest(**req), tmp_path, provider_name="comfyui", model="wan21-1.3b")
    assert used == [3000, 1200] and 3000 < s.job_timeout_s


def test_quality_profiles_change_only_what_they_say():
    from app.videogen import comfy_templates as ct
    from app.videogen import quality as q

    t = ct.TEMPLATES["wan21-1.3b"]
    plain = ct.build(t.id, prompt="x", negative="", seed=1, aspect="9:16", seconds=2)
    high = q.plan(t, "high", "9:16", 2)
    assert ct.build(t.id, prompt="x", negative="", seed=1, aspect="9:16", seconds=2, steps=high.steps, cache=high.cache,
                    size=(high.width, high.height)) == plain
    assert q.plan(t, "", "9:16", 2).steps == t.steps  # no profile asked for: the official setting
    fast, bal = q.plan(t, "fast", "9:16", 2), q.plan(t, "balanced", "9:16", 2)
    assert (fast.width, fast.height) < (bal.width, bal.height) == t.sizes["9:16"] and fast.width % 16 == 0 == fast.height % 16
    assert q.plan(t, "auto", "9:16", 2).quality == "high" and q.plan(t, "auto", "9:16", 5).quality == "balanced"
    c = q.plan(t, "custom", "9:16", 2, steps=12, cache=0.2, scale=0.5)
    assert (c.steps, c.cache, c.width, c.height) == (12, 0.2, 240, 416)
    g = ct.build(t.id, prompt="x", negative="", seed=1, aspect="9:16", seconds=2, cache=0.1)
    assert g["3"]["inputs"]["model"] == ["90", 0] and g["90"]["inputs"]["model"] == ["48", 0]


def test_quality_estimate_needs_a_measurement(settings, monkeypatch):
    from app import hardware
    from app.videogen import comfy_templates as ct
    from app.videogen import quality as q

    monkeypatch.setattr(hardware, "ai_gpu", lambda s: {"present": True, "source": "windows", "gpus": [{"name": "Card", "vram_total_gb": 4}]})
    t = ct.TEMPLATES["wan21-1.3b"]
    high = q.plan(t, "high", "9:16", 2)
    assert q.estimate(settings, t, high, 2)["seconds"] is None
    row = {"gpu": "Card", "took_s": 470, "fixed_s": 60, "width": 480, "height": 832, "frames": 33, "steps": 30, "cache": 0, "vram_peak_mb": 3889}
    hardware.record_benchmark(settings, "video_wan21-1.3b", 470, **row)
    hardware.record_benchmark(settings, "video_wan21-1.3b", 5, **row | {"gpu": "Other card", "took_s": 5})
    e = q.estimate(settings, t, high, 2)
    assert e == {"seconds": 470, "vram_mb": 3889, "exact": True}
    half = q.estimate(settings, t, q.plan(t, "custom", "9:16", 2, steps=15), 2)
    assert half["seconds"] == 265 and not half["exact"]
    longer = q.estimate(settings, t, high, 4)["seconds"]
    assert longer > e["seconds"] * 65 / 33 * 1.1  # a longer clip takes more than its share of extra time
    assert q.estimate(settings, t, q.plan(t, "balanced", "9:16", 2), 2)["seconds"] is None  # never timed with the cache


def test_old_requests_keep_their_cache_key():
    from app.videogen.base import VideoRequest

    assert "quality" not in VideoRequest(mode="text", prompt="x").cache_dict()
    assert VideoRequest(mode="text", prompt="x", quality="fast").cache_dict()["quality"] == "fast"


def test_vace_graph_uses_the_character_picture_and_cuts_its_frame_off():
    from app.videogen import comfy_templates as ct

    g = ct.build("wan21-vace-1.3b", prompt="p", negative="", seed=7, aspect="9:16", seconds=5, image="ven.png", cache=0.1)
    v = g["49"]["inputs"]
    assert g["49"]["class_type"] == "WanVaceToVideo" and v["reference_image"] == ["57", 0] and g["57"]["inputs"]["image"] == "ven.png"
    assert (v["width"], v["height"], v["length"]) == (480, 832, 81) and "40" not in g
    assert g["3"]["inputs"]["latent_image"] == ["49", 2] and g["3"]["inputs"]["model"] == ["90", 0]
    assert g["8"]["inputs"]["samples"] == ["58", 0] and g["58"]["inputs"]["trim_amount"] == ["49", 3]
    for node in g.values():
        for x in node["inputs"].values():
            if isinstance(x, list) and len(x) == 2 and isinstance(x[0], str):
                assert x[0] in g
    assert ct.TEMPLATES["wan21-vace-1.3b"].modes == ("reference",)  # never chosen for a plain text or first-frame request


def test_only_the_reference_model_takes_a_character_picture(settings):
    import dataclasses

    from app import videogen
    from app.videogen.base import VideoRequest

    s = dataclasses.replace(settings, comfyui_url="http://127.0.0.1:1", comfyui_video_cost="free", video_generation_enabled=True)
    ids = {mode: [m.id for _, m in videogen.choose(s, VideoRequest(mode=mode, prompt="p"), "comfyui")] for mode in ("text", "reference")}
    assert ids["reference"] == ["wan21-vace-1.3b"] and "wan21-vace-1.3b" not in ids["text"]
