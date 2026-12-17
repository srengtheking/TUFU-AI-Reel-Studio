"""Realistic AI video engine: motion check on synthetic clips, Cinematic Director, model verdicts, and productions
with a fake AI video provider (repair, owner review, hold when no provider, quota pause)."""

from pathlib import Path

import numpy as np
import pytest

from tests.conftest import upload
from tests.test_storyboard import fakes, writer  # noqa: F401 - pytest fixtures

W, H, FPS, N = 320, 240, 24, 48


def _texture(w: int, h: int, seed: int = 1) -> np.ndarray:
    import cv2

    rng = np.random.default_rng(seed)
    img = cv2.GaussianBlur(rng.integers(0, 255, (h, w)).astype(np.uint8), (0, 0), 2.0)
    return cv2.cvtColor(cv2.normalize(img, None, 0, 255, cv2.NORM_MINMAX), cv2.COLOR_GRAY2BGR)


def _write(path: Path, frames: list[np.ndarray]) -> Path:
    import cv2

    vw = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), FPS, (W, H))
    for f in frames:
        vw.write(f)
    vw.release()
    return path


def clip(kind: str, path: Path) -> Path:
    """still | pan | zoom (a still picture with camera motion) | generative (many parts moving independently)."""
    import cv2

    big = _texture(W * 2, H * 2)
    frames = []
    rng = np.random.default_rng(7)
    blobs = [(rng.uniform(20, W - 60), rng.uniform(20, H - 60), rng.uniform(-3, 3), rng.uniform(-3, 3)) for _ in range(30)]
    patch = _texture(36, 36, 3)
    for i in range(N):
        if kind == "still":
            f = big[:H, :W].copy()
        elif kind == "pan":
            f = big[40: 40 + H, 3 * i: 3 * i + W].copy()
        elif kind == "zoom":
            z = 1 + 0.01 * i
            cw, ch = int(W * 1.6 / z), int(H * 1.6 / z)
            x0, y0 = (W * 2 - cw) // 2, (H * 2 - ch) // 2
            f = cv2.resize(big[y0: y0 + ch, x0: x0 + cw], (W, H), interpolation=cv2.INTER_AREA)
        else:
            f = big[:H, :W].copy()
            for k, (x, y, dx, dy) in enumerate(blobs):
                a = np.sin(i / 6 + k)  # every part has its own path and speed
                xx, yy = int(np.clip(x + dx * i + 6 * a, 0, W - 36)), int(np.clip(y + dy * i - 6 * a, 0, H - 36))
                f[yy: yy + 36, xx: xx + 36] = patch
        frames.append(f)
    return _write(path, frames)


@pytest.mark.parametrize(("kind", "verdict"), [("still", "static"), ("pan", "camera_only"), ("zoom", "camera_only"),
                                               ("generative", "generative_motion")])
def test_motion_check_tells_generated_motion_from_camera_moves(tmp_path, kind, verdict):
    from app.realvideo import motionqc

    out = motionqc.analyze(clip(kind, tmp_path / f"{kind}.mp4"))
    assert out["verdict"] == verdict, out
    assert (out["verdict"] in motionqc.ACCEPTED) == (kind == "generative")


def test_motion_check_reports_unreadable_files(tmp_path):
    from app.realvideo import motionqc

    bad = tmp_path / "bad.mp4"
    bad.write_bytes(b"not a video")
    assert motionqc.analyze(bad)["verdict"] == "corrupt"


def test_director_plans_shots_and_only_speakers_talk():
    from app.realvideo import director

    cast = {"srey": {"name": "Srey", "data": {"look": "a ten-year-old Khmer girl in a long blue dress"}},
            "lao": {"name": "Lao", "data": {"look": "an old monk in saffron robes"}}}
    scene = {"seq": 2, "duration_s": 12, "location": "jungle temple", "lighting": "golden sunset light",
             "visual": "Srey walks through the jungle toward the temple, Lao sits on the steps", "narration": "",
             "dialogue": [{"character": "Lao", "line": "You came back, child.", "emotion": "gentle"}]}
    shots = director.plan_scene(scene, cast, "en", clip_seconds=5)
    assert len(shots) >= 3 and shots[0]["id"] == "s002-01" and shots[1]["start_frame"] == "previous_last_frame"
    acts = {s["character"]: s["action"] for sh in shots for s in sh["subjects"] if s["action"] != "talking"}
    assert acts.get("Srey") == "walking" and acts.get("Lao") == "sitting"
    talkers = [(sh["id"], s["character"]) for sh in shots for s in sh["subjects"] if "speaking" in s["motion"] or s["action"] == "talking"]
    assert talkers and all(c == "Lao" for _, c in talkers)  # only the character with a line talks
    assert all((sh["lip_sync"] == "needed") == bool(sh["dialogue_lines"]) for sh in shots)
    assert all("jungle" in sh["prompt"].lower() or "temple" in sh["prompt"].lower() for sh in shots)


def test_model_verdicts_follow_the_hardware():
    from app.realvideo import catalog

    by = {m.id: m for m in catalog.MODELS}
    none = {"present": False, "vram_gb": 0.0, "reason": "nvidia-smi not found"}
    small = {"present": True, "vram_gb": 4.0, "name": "RTX 2050"}
    v = catalog.verdict(by["cogvideox-2b"], "CPU_ONLY", none, {})
    assert v["local"].startswith("needs an NVIDIA GPU") and not v["usable_now"]
    assert catalog.verdict(by["cogvideox-2b"], "GPU_LOW_VRAM", small, {})["local"].startswith("fits the stated 4 GB")
    assert "not expected to fit" in catalog.verdict(by["wan22-ti2v-5b"], "GPU_LOW_VRAM", small, {})["local"]
    ltx = catalog.verdict(by["ltx-video-2b"], "CPU_ONLY", none, {"hfspace": True})
    assert ltx["usable_now"] and ltx["remote"].startswith("ready")
    # a run measured on this PC outranks the card's 8.19 GB figure
    wan = by["wan21-t2v-1.3b"]
    assert "not expected to fit" in catalog.verdict(wan, "GPU_LOW_VRAM", small, {"comfyui": True})["local"]
    run = {"wan21-1.3b": {"seconds": 600, "clip_seconds": 2, "width": 480, "height": 832, "steps": 30, "vram_peak_mb": 3900,
                          "motion": "generative_motion"}}
    v = catalog.verdict(wan, "GPU_LOW_VRAM", small, {"comfyui": True}, run)
    assert v["local"].startswith("measured on this PC: 2 s 480x832 clip in 10.0 min") and "3.8 GB" in v["local"] and v["usable_now"]
    v = catalog.verdict(wan, "GPU_LOW_VRAM", small, {}, run)
    assert "start ComfyUI" in v["local"] and not v["usable_now"]
    assert catalog.verdict(wan, "CPU_ONLY", none, {"comfyui": True}, run)["local"].startswith("needs an NVIDIA GPU")
    # the live server lacks this template's files: reachable is not "ready"
    files = {"comfyui": True, "comfyui:ltxv-2b": False, "comfyui:wan21-1.3b": True}
    ltx_local = catalog.verdict(by["ltx-video-2b"], "GPU_LOW_VRAM", small, files)
    assert "model files are not installed" in ltx_local["local"] and not ltx_local["usable_now"]
    assert catalog.verdict(wan, "GPU_LOW_VRAM", small, files, run)["usable_now"]


def test_hardware_profile_aliases():
    from app import hardware

    assert hardware.canonical("GPU_LOW_VRAM") == "NVIDIA_LOW_VRAM" and hardware.canonical("GPU_ADVANCED") == "GPU_ADVANCED"
    assert hardware.canonical("CPU_ONLY") == "CPU_ONLY"


def test_strict_mode_defaults(settings):
    from app.realvideo import production

    assert settings.default_movie_mode == "REALISTIC_VIDEO" and settings.require_generative_video
    assert not settings.allow_static_image_fallback and not settings.allow_slideshow_fallback
    assert production.strict(settings, "REALISTIC_VIDEO") and not production.strict(settings, "HYBRID_VIDEO")


# ------------------------------------------------------------------ productions with a fake AI video provider
@pytest.fixture()
def fake_video(client, monkeypatch, tmp_path):
    """videogen.generate returns uploaded clips in order: first a zoom over a still, then real-looking motion."""
    from app import videogen

    lib = {k: upload(client, clip(k, tmp_path / f"{k}.mp4"))["id"] for k in ("zoom", "generative")}
    calls: list = []
    script = {"sequence": ["zoom", "generative"]}

    def generate(settings, req, work, provider_name="auto", job_id=None, progress=None, check=None, **kw):  # noqa: ANN001
        calls.append(req)
        seq = script["sequence"]
        kind = seq[min(len(calls) - 1, len(seq) - 1)]
        from app.repository import AssetRepo

        return AssetRepo(settings).get(lib[kind]), {"provider": "fake", "model": "fake-t2v", "cached": False}

    monkeypatch.setattr(videogen, "choose", lambda *a, **k: [("fake", "fake-t2v")])
    monkeypatch.setattr(videogen, "generate", generate)
    # the synthetic clips contain no people: the person detector is scripted here and tested on its own below
    from app.realvideo import subjectqc

    script["people"] = [3]
    monkeypatch.setattr(subjectqc, "presence", lambda path, samples=20: {
        "detector": "fake", "frames": 20, "with_person": script["people"].pop(0) if len(script["people"]) > 1 else script["people"][0],
        "ratio": 0.1})
    return {"calls": calls, "script": script, "lib": lib}


def _create(client, **kw) -> dict:  # noqa: ANN001
    body = {"source": "prompt", "prompt": "A fictional young woman walks through a misty forest, leaves moving in the wind",
            "seconds": 8, "clip_seconds": 4, "aspect": "9:16"} | kw
    r = client.post("/api/realvideo/productions", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def test_production_repairs_camera_only_clips_and_cuts_the_accepted_shots(client, run_jobs, fake_video, settings):
    from app.media.ffmpeg import media_info

    pr = _create(client)
    assert pr["mode"] == "REALISTIC_VIDEO" and len(pr["shots"]) == 2 and pr["settings"]["strict"]
    assert client.post(f"/api/realvideo/productions/{pr['id']}/start", json={}).status_code == 202
    assert client.post(f"/api/realvideo/productions/{pr['id']}/start", json={}).status_code == 409  # one job at a time
    run_jobs()
    out = client.get(f"/api/realvideo/productions/{pr['id']}").json()
    assert out["status"] == "cut_ready", out["notes"]
    first, second = out["shots"]
    # shot 1: the zoom over a still was rejected, the second try (new seed, stronger motion words) accepted
    assert [a["qc"]["verdict"] for a in first["attempts"]] == ["camera_only", "generative_motion"]
    assert first["status"] == "accepted" and first["attempts"][0]["seed"] != first["attempts"][1]["seed"]
    assert fake_video["calls"][1].prompt != fake_video["calls"][0].prompt and fake_video["calls"][0].mode == "text"
    # shot 2 continues from the last frame of shot 1 (image-to-video)
    assert second["status"] == "accepted" and fake_video["calls"][2].mode == "image" and fake_video["calls"][2].image_sha
    cut = out["result"]["cut"]
    assert cut["upscaled"] and "not generated natively" in cut["scaling_note"] and "no lip sync" in cut["label"]
    path = settings.data_dir / "realvideo" / pr["id"] / cut["file"]
    info = media_info(path)
    assert (info.width, info.height) == (720, 1280) and info.has_audio and info.vcodec == "h264"
    assert client.get(f"/api/realvideo/productions/{pr['id']}/files/{cut['file']}").status_code == 200
    assert client.get(f"/api/realvideo/productions/{pr['id']}/files/..%2F..%2Fapp.db").status_code == 404


def test_text_only_local_model_generates_follow_up_shots_from_text(client, run_jobs, fake_video, monkeypatch):
    """Only a text-to-video model is permitted (local Wan 2.1 1.3B): shots that would start from a picture are
    generated from text with a note, instead of putting the whole production on hold."""
    from app import videogen

    def choose(settings, req, name="auto", *a, **k):  # noqa: ANN001
        if req.mode == "image":
            raise videogen.PolicyError("Wan 2.1 T2V 1.3B does not support image-to-video")
        return [("fake", "fake-t2v")]

    monkeypatch.setattr(videogen, "choose", choose)
    fake_video["script"]["sequence"] = ["generative"]
    pr = _create(client)
    client.post(f"/api/realvideo/productions/{pr['id']}/start", json={})
    run_jobs()
    out = client.get(f"/api/realvideo/productions/{pr['id']}").json()
    assert out["status"] == "cut_ready", out["notes"]
    assert [c.mode for c in fake_video["calls"]] == ["text", "text"]
    assert any("text-to-video only" in n and "continuity relies on the prompt" in n for n in out["notes"])


def test_shot_goes_to_owner_review_after_the_repair_budget(client, run_jobs, fake_video, monkeypatch):
    monkeypatch.setenv("VIDEO_REPAIR_ATTEMPTS", "2")
    from app import config

    config.get_settings.cache_clear()
    fake_video["script"]["sequence"] = ["zoom"]  # the provider only ever returns a still with a zoom
    pr = _create(client, seconds=4)
    client.post(f"/api/realvideo/productions/{pr['id']}/start", json={})
    run_jobs()
    out = client.get(f"/api/realvideo/productions/{pr['id']}").json()
    shot = out["shots"][0]
    assert out["status"] == "needs_review" and shot["status"] == "needs_owner_review" and len(shot["attempts"]) == 2
    assert "cut" not in out["result"]  # nothing was joined from rejected clips
    # the owner may accept an attempt anyway (labelled), which then allows a cut on the next run
    r = client.post(f"/api/realvideo/productions/{pr['id']}/shots/{shot['id']}/review", json={"action": "accept", "attempt": 1})
    assert r.status_code == 200 and r.json()["shots"][0]["status"] == "owner_accepted"
    client.post(f"/api/realvideo/productions/{pr['id']}/start", json={})
    run_jobs()
    assert client.get(f"/api/realvideo/productions/{pr['id']}").json()["status"] == "cut_ready"


def test_no_provider_holds_the_job_instead_of_making_a_slideshow(client, run_jobs, settings):
    from app.repository import JobRepo

    pr = _create(client)  # no AI video provider is configured in tests
    job = client.post(f"/api/realvideo/productions/{pr['id']}/start", json={}).json()
    run_jobs()
    j = JobRepo(settings).get(job["id"])
    assert j["status"] == "queued" and j["not_before"] >= JobRepo.HOLD_UNTIL and "owner decision" in j["message"]
    out = client.get(f"/api/realvideo/productions/{pr['id']}").json()
    assert out["status"] == "held" and out["result"]["hold"]["options"] and "slideshow" in out["result"]["hold"]["reason"]
    assert all(not s["attempts"] for s in out["shots"])  # nothing generated, nothing replaced by stills


def test_used_up_quota_pauses_until_reset(client, run_jobs, fake_video, monkeypatch, settings):
    import time

    from app import videogen
    from app.repository import JobRepo

    when = time.time() + 3600

    def out_of_quota(*a, **k):  # noqa: ANN002, ANN003
        raise videogen.QuotaPaused("free quota used up", when)

    monkeypatch.setattr(videogen, "generate", out_of_quota)
    pr = _create(client, seconds=4)
    job = client.post(f"/api/realvideo/productions/{pr['id']}/start", json={}).json()
    run_jobs()
    j = JobRepo(settings).get(job["id"])
    assert j["status"] == "queued" and abs(j["not_before"] - when) < 1
    assert client.get(f"/api/realvideo/productions/{pr['id']}").json()["status"] == "planned"


def test_old_movie_job_follows_the_strict_mode(settings):
    from app.movie import production_policy
    from app.schemas import MovieRequest

    req = MovieRequest(premise="A girl guards a jungle temple")
    strict_req, mode, strict = production_policy(settings, req, 6)
    assert mode == "REALISTIC_VIDEO" and strict and strict_req.ai_video == "only" and strict_req.on_quota_exhausted == "pause"
    img, mode, strict = production_policy(settings, req.model_copy(update={"production_mode": "IMAGE_MOTION"}), 6)
    assert mode == "IMAGE_MOTION" and not strict and img.ai_video == "off"
    hyb, _, strict = production_policy(settings, req.model_copy(update={"production_mode": "HYBRID_VIDEO"}), 6)
    assert not strict and hyb.ai_video == "prefer"


def test_status_and_models_endpoints(client):
    st = client.get("/api/realvideo/status").json()
    assert st["default_mode"] == "REALISTIC_VIDEO" and "lip sync" not in st["lip_sync"][:3]
    m = client.get("/api/realvideo/models").json()
    assert {x["id"] for x in m["models"]} >= {"ltx-video-2b", "cogvideox-2b", "musetalk"}


def test_movie_production_cuts_scenes_from_ai_shots_and_assembles_an_honest_movie(client, run_jobs, writer, fakes,  # noqa: F811
                                                                                   fake_video, monkeypatch, settings):
    from app.media.ffmpeg import media_info
    from app.moviestudio import storyboard
    from tests.test_storyboard import _storyboard

    p, sb = _storyboard(client, run_jobs, monkeypatch)
    storyboard.save(settings, p["id"], 1, frames=sb["frames"][:2])  # two scenes keep the test fast
    plan = client.post("/api/realvideo/plan", json={"project_id": p["id"], "version": 1}).json()
    assert plan["count"] >= 2 and plan["shots"][0]["start_frame"] == "storyboard"
    pr = _create(client, source="movie", project_id=p["id"], version=1, clip_seconds=5)
    pr["shots"] = [s for s in pr["shots"] if s["scene"] in (1, 2)]
    from app.realvideo import production

    production.save(settings, pr["id"], shots=pr["shots"])
    client.post(f"/api/realvideo/productions/{pr['id']}/start", json={})
    run_jobs()
    out = client.get(f"/api/realvideo/productions/{pr['id']}").json()
    assert out["status"] == "cut_ready", out["notes"]
    assert fake_video["calls"][0].mode == "image"  # the first shot starts from the approved storyboard frame
    assert set(out["result"]["scenes"]) == {"1", "2"}
    sbd = client.get(f"/api/movie-projects/{p['id']}/storyboards/1").json()
    r1 = sbd["frames"][0]["render"]["real-preview"]
    assert r1["picture_key"] and r1["models"] == ["fake-t2v"] and media_info(settings.data_dir / "scene_cache" / p["id"] / r1["file"]).has_audio
    clips = [s["accepted"]["duration"] for s in out["shots"] if s["scene"] == 1]
    assert r1["duration"] >= sum(clips) - 0.2  # generated video is not cut away when the lines are short
    assert "preview" not in sbd["frames"][0]["render"]  # the still render is separate and was not made
    r = client.post(f"/api/movie-projects/{p['id']}/storyboards/1/assemble", json={"source": "real", "titles": False})
    assert r.status_code == 202, r.text
    run_jobs()
    m = client.get(f"/api/movie-projects/{p['id']}/storyboards/1").json()["movie"]["real-preview"]
    assert m["source"] == "real" and "generated AI video" in m["label"] and "no lip sync" in m["label"]
    assert m["video_models"] == ["fake-t2v"] and m["file"] == "movie-sb1-real-preview.mp4"
    # the still-picture assembly is still refused until those scenes are rendered
    assert client.post(f"/api/movie-projects/{p['id']}/storyboards/1/assemble", json={}).status_code == 409


def test_subject_check_applies_to_full_body_action_of_a_person():
    from app.realvideo import subjectqc

    run = {"prompt": "A fictional young man runs fast along a rocky riverbank", "type": "wide", "style": "realistic"}
    assert subjectqc.expects_person(run)
    assert not subjectqc.expects_person(run | {"prompt": "A river flows past mossy rocks, leaves in the wind"})
    assert not subjectqc.expects_person(run | {"type": "close-up"}) and not subjectqc.expects_person(run | {"style": "anime"})
    planned = {"type": "medium", "style": "realistic", "prompt": "x", "subjects": [{"action": "walking"}]}
    assert subjectqc.expects_person(planned)
    assert not subjectqc.expects_person(planned | {"subjects": [{"action": "talking"}]})


def test_person_detector_finds_nobody_in_a_scene_without_people(tmp_path):
    from app.realvideo import subjectqc

    out = subjectqc.presence(clip("generative", tmp_path / "noperson.mp4"))
    assert out["frames"] >= 10 and out["with_person"] == 0


def test_motion_without_the_requested_person_is_rejected_and_repaired(client, run_jobs, fake_video):
    fake_video["script"]["sequence"] = ["generative"]
    fake_video["script"]["people"] = [0, 4]  # try 1: water and splashes only (live Test 3), try 2: the runner is there
    pr = _create(client, seconds=4, prompt="A fictional young man in a red jacket runs along a rocky riverbank")
    client.post(f"/api/realvideo/productions/{pr['id']}/start", json={})
    run_jobs()
    out = client.get(f"/api/realvideo/productions/{pr['id']}").json()
    a1, a2 = out["shots"][0]["attempts"]
    assert a1["qc"]["verdict"] == "generative_motion" and a1["rejected_for"] == "subject_missing" and not a1["subject"]["ok"]
    assert a2["subject"]["ok"] and out["shots"][0]["accepted"]["n"] == 2 and out["status"] == "cut_ready"
    assert "clearly visible in full body" in fake_video["calls"][1].prompt and "clearly visible" not in fake_video["calls"][0].prompt


def test_subject_check_can_be_turned_off(client, run_jobs, fake_video, monkeypatch):
    monkeypatch.setenv("VIDEO_SUBJECT_CHECK", "false")
    from app import config

    config.get_settings.cache_clear()
    fake_video["script"]["sequence"] = ["generative"]
    fake_video["script"]["people"] = [0]
    pr = _create(client, seconds=4, prompt="A fictional young man runs along a rocky riverbank")
    client.post(f"/api/realvideo/productions/{pr['id']}/start", json={})
    run_jobs()
    a = client.get(f"/api/realvideo/productions/{pr['id']}").json()["shots"][0]["attempts"]
    assert len(a) == 1 and "subject" not in a[0]


def test_local_video_uses_comfyuis_gpu_when_the_container_has_none(settings, monkeypatch):
    """2026-12-12: Docker (CPU_ONLY, no GPU inside) said 'no video model can run locally' although native ComfyUI on the
    same PC has the RTX 2050 and a measured Wan 2.1 run; the GPU that counts is the one ComfyUI runs on."""
    import json
    import time

    from app import hardware
    from app.realvideo import catalog

    monkeypatch.setattr(hardware, "nvidia", lambda ttl=5: {"present": False, "gpus": [], "reason": "nvidia-smi not found"})
    stats = {"devices": [{"name": "cuda:0 NVIDIA GeForce RTX 2050 : cudaMallocAsync", "type": "cuda",
                          "vram_total": 4 * 1024**3, "vram_free": 3.5 * 1024**3}]}
    g = catalog.gpu_info(stats, settings)
    assert g == {"present": True, "vram_gb": 4.0, "name": "NVIDIA GeForce RTX 2050", "where": "comfyui", "reason": "", "free_gb": 3.5}
    wan = next(m for m in catalog.MODELS if m.id == "wan21-t2v-1.3b")
    run = {"wan21-1.3b": {"seconds": 499, "clip_seconds": 2, "width": 480, "height": 832, "steps": 30, "motion": "generative_motion"}}
    v = catalog.verdict(wan, "CPU_ONLY", g, {"comfyui": True, "comfyui:wan21-1.3b": True}, run)
    assert v["local"].startswith("measured on this PC") and v["usable_local"] and v["usable_now"] and not v["usable_remote"]
    # ComfyUI not running: name the Windows GPU the container cannot see (from the host snapshot)
    snap = settings.data_dir / "hardware" / "host.json"
    snap.parent.mkdir(parents=True, exist_ok=True)
    snap.write_text(json.dumps({"taken_at": time.time(), "computer": "WIN-PC",
                                "nvidia": [{"name": "NVIDIA GeForce RTX 2050", "vram_total_mb": 4096}]}), encoding="utf-8")
    g2 = catalog.gpu_info(None, settings)
    assert not g2["present"] and g2["host_gpu"] == "NVIDIA GeForce RTX 2050 4 GB"
    v2 = catalog.verdict(wan, "CPU_ONLY", g2, {}, run)
    assert "cannot see your NVIDIA GeForce RTX 2050 4 GB" in v2["local"] and not v2["usable_local"]
    # a benchmark the Windows PC recorded counts inside the container (whose own host name differs)
    hardware.record_benchmark(settings, "video_wan21-1.3b", 499.0, clip_seconds=2, width=480, height=832, steps=30)
    rows = hardware.benchmarks(settings)
    rows[-1]["host"] = "WIN-PC"
    (settings.data_dir / "hardware" / "benchmarks.jsonl").write_text(json.dumps(rows[-1]) + "\n", encoding="utf-8")
    assert "wan21-1.3b" in catalog.measured_runs(settings)


def test_comfyui_url_auto(monkeypatch):
    import os

    from app import config

    assert config._auto_url("", 8188) == "" and config._auto_url("http://x:1/", 8188) == "http://x:1"
    assert config._auto_url("auto", 8188) == ("http://host.docker.internal:8188" if os.path.exists("/.dockerenv") else "http://127.0.0.1:8188")
    monkeypatch.setenv("COMFYUI_URL", "auto")
    monkeypatch.delenv("COMFYUI_VIDEO_COST", raising=False)
    config.get_settings.cache_clear()
    try:
        s = config.get_settings()
        assert s.comfyui_url.endswith(":8188") and s.comfyui_video_cost == "free"  # ComfyUI on this PC costs nothing
        monkeypatch.setenv("COMFYUI_VIDEO_COST", "paid")
        config.get_settings.cache_clear()
        assert config.get_settings().comfyui_video_cost == "paid"  # an explicit setting wins
    finally:
        config.get_settings.cache_clear()


def test_refused_requests_hold_the_production_after_one_try(client, run_jobs, fake_video, monkeypatch, settings):
    from app import videogen
    from app.repository import JobRepo

    calls = []

    def refuse(settings, req, *a, **k):  # noqa: ANN001, ANN002, ANN003
        calls.append(req.mode)
        raise videogen.PolicyError("Daily AI video limit reached for comfyui (20/20)")

    monkeypatch.setattr(videogen, "generate", refuse)
    pr = _create(client, seconds=12)
    job = client.post(f"/api/realvideo/productions/{pr['id']}/start", json={}).json()
    run_jobs()
    j = JobRepo(settings).get(job["id"])
    assert calls == ["text"] and j["not_before"] >= JobRepo.HOLD_UNTIL and "Daily AI video limit" in j["message"]
    out = client.get(f"/api/realvideo/productions/{pr['id']}").json()
    assert out["status"] == "held" and all(s["status"] == "planned" and not s["attempts"] for s in out["shots"])


def test_refused_image_to_video_continues_from_text(client, run_jobs, fake_video, monkeypatch):
    from app import videogen

    fake_video["script"]["sequence"] = ["generative"]
    real, modes = videogen.generate, []

    def text_only(settings, req, *a, **k):  # noqa: ANN001, ANN002, ANN003
        modes.append(req.mode)
        if req.mode == "image":
            raise videogen.PolicyError("model file wan2.2_ti2v_5B_fp16.safetensors is missing")
        return real(settings, req, *a, **k)

    monkeypatch.setattr(videogen, "generate", text_only)
    pr = _create(client)
    client.post(f"/api/realvideo/productions/{pr['id']}/start", json={})
    run_jobs()
    out = client.get(f"/api/realvideo/productions/{pr['id']}").json()
    assert modes == ["text", "image", "text"] and out["status"] == "cut_ready"


def test_every_shot_of_a_prompt_production_is_a_different_request(client, run_jobs, fake_video, monkeypatch):
    """Text-only model: shots without a start picture must still differ, or one clip is reused for all of them."""
    from app import videogen
    from app.realvideo import production

    def choose(settings, req, name="auto", *a, **k):  # noqa: ANN001, ANN002, ANN003
        if req.mode == "image":
            raise videogen.PolicyError("text-to-video only")
        return [("fake", "fake-t2v")]

    monkeypatch.setattr(videogen, "choose", choose)
    fake_video["script"]["sequence"] = ["generative"]
    for prompt in ("A boat on a wide lake at sunrise", "Close-up of a lotus flower in the wind"):
        fake_video["calls"].clear()
        pr = _create(client, seconds=16, prompt=prompt)
        client.post(f"/api/realvideo/productions/{pr['id']}/start", json={})
        run_jobs()
        calls = fake_video["calls"]
        assert len(calls) == 4 and len({c.seed for c in calls}) == 4
    texts = [s["prompt"] for s in production.prompt_shots("A boat on a wide lake at sunrise", 8, 2)]
    assert ["wide shot" in texts[0], "tracking shot" in texts[1], "medium shot" in texts[2], "wide shot" in texts[3]] == [True] * 4
    own = production.prompt_shots("Close-up of a lotus flower in the wind", 8, 2)
    assert not any("wide shot" in s["prompt"] or "tracking shot" in s["prompt"] for s in own)  # the owner's framing wins
    assert "wide shot" not in production.prompt_shots("A boat on a lake", 2, 2)[0]["prompt"]


def test_each_shot_can_have_its_own_subject(client):
    base = {"prompt": "A calm lake at sunrise, golden light", "seconds": 8, "clip_seconds": 2}
    shots = _create(client, **base, subjects=["A wooden boat drifts", "", "White birds fly low.", "Close-up of ripples"])["shots"]
    assert "A wooden boat drifts. Setting: A calm lake" in shots[0]["prompt"] and "Setting:" not in shots[1]["prompt"]
    assert [s["start_frame"] for s in shots] == ["text", "previous_last_frame", "text", "text"]  # a new subject starts fresh
    assert "medium shot" in shots[2]["prompt"] and "wide shot" not in shots[3]["prompt"]  # "close-up" is the owner's framing
    body = {"source": "prompt"} | base
    assert client.post("/api/realvideo/productions", json=body | {"subjects": ["a", "b", "c", "d", "e"]}).status_code == 422
    assert client.post("/api/realvideo/productions", json=body | {"subjects": ["x" * 301]}).status_code == 422


def test_lone_character_acts_as_described_even_when_not_named():
    from app.realvideo import director

    cast = {"sok": {"name": "Sok", "kind": "character", "data": {"look": "an old fisherman"}}}
    scene = {"seq": 1, "characters": ["Sok"], "visual": "an old fisherman in a straw hat rows a small boat across the river", "duration_s": 4}
    shot = director.plan_scene(scene, cast, "en", clip_seconds=5)[0]
    assert shot["subjects"][0]["action"] == "rowing" and "stands" not in shot["prompt"]
    assert "the boat glides on the water" in shot["prompt"] and "vehicle" not in shot["prompt"]


# ------------------------------------------------------------------ visual review (the vision model is mocked; measured live in docs)
def _look(faults=(), unmet=(), **kw) -> dict:  # noqa: ANN001
    return {"seen": "x", "requirements": [{"requirement": u, "met": "no", "seen": "other"} for u in unmet], "same_people": "yes", "people_note": "",
            "faults": [{"kind": k, "what": k, "frames": [0], "confidence": c} for k, c in faults], "_model": "fake"} | kw


def test_wrong_picture_is_generated_again_and_then_goes_to_the_owner(client, run_jobs, fake_video, monkeypatch):
    from app.providers import gemini
    from app.realvideo import visualqc

    asked = []
    answers = [_look([("wrong_action", "high")], ["the man sits in the boat"]), _look()]
    monkeypatch.setattr(visualqc, "available", lambda s: True)
    monkeypatch.setattr(gemini, "generate_json", lambda s, prompt, *a, **k: asked.append(k["images"]) or (answers.pop(0) if len(answers) > 1 else answers[0]))
    fake_video["script"]["sequence"] = ["generative"]
    pr = _create(client, seconds=4, prompt="An old man sits in a wooden boat")
    client.post(f"/api/realvideo/productions/{pr['id']}/start", json={})
    run_jobs()
    out = client.get(f"/api/realvideo/productions/{pr['id']}").json()
    a1, a2 = out["shots"][0]["attempts"]
    assert a1["rejected_for"] == "visual" and a2["visual"]["status"] == "pass" and out["status"] == "cut_ready"
    assert "Clearly visible: the man sits in the boat" in fake_video["calls"][1].prompt and len(asked[0]) == visualqc.FRAMES
    # it never agrees: the tries are limited, then you decide
    answers[:] = [_look([("wrong_action", "high")], ["x"])]
    n = len(fake_video["calls"])
    pr = _create(client, seconds=4, prompt="A woman raises a lantern")
    client.post(f"/api/realvideo/productions/{pr['id']}/start", json={})
    run_jobs()
    shot = client.get(f"/api/realvideo/productions/{pr['id']}").json()["shots"][0]
    assert shot["status"] == "needs_owner_review" and len(shot["attempts"]) == len(fake_video["calls"]) - n == pr["settings"].get("repair_attempts", 3)


def test_visual_review_blocks_only_backed_faults(settings, tmp_path, monkeypatch):
    from app.providers import ProviderError, gemini
    from app.realvideo import visualqc

    path = clip("generative", tmp_path / "v.mp4")
    assert visualqc.review(settings, {"prompt": "x"}, path)["status"] == "unchecked"  # no vision model: never a pass
    monkeypatch.setattr(visualqc, "available", lambda s: True)
    for answer, status in ((_look([("impossible_physics", "high")]), "pass"),  # reported live for a correct rowing shot
                           (_look([("wrong_action", "high")]), "pass"), (_look([("broken_body", "low")]), "pass"),
                           (_look([("broken_body", "high")]), "fail")):
        monkeypatch.setattr(gemini, "generate_json", lambda *a, _d=answer, **k: _d)
        r = visualqc.review(settings, {"prompt": "x"}, path)
        assert r["status"] == status and r["same_people"] == "not_asked"

    def down(*a, **k):  # noqa: ANN002, ANN003
        raise ProviderError("503")

    monkeypatch.setattr(gemini, "generate_json", down)
    assert visualqc.review(settings, {"prompt": "x"}, path)["status"] == "unchecked"


def test_contradictions_are_found_in_the_plan(client):
    from app.realvideo.director import contradictions

    assert contradictions("A man sits in a boat at dawn") == []
    assert contradictions("At midnight a man rows as the sunrise glows")[0].startswith("time: night and morning")
    assert contradictions("A woman is standing and sitting", 1) and not contradictions("A woman stands, a boy sits", 2)
    assert contradictions("x", 3)[0].startswith("people: 3")
    pr = _create(client, prompt="Heavy rain falls from a cloudless blue sky over a village")
    assert any("weather: rain and clear sky" in n for n in pr["notes"])


def test_plan_keeps_the_action_while_speaking_and_adds_no_strangers():
    from app.realvideo import director, moviedirector

    cast = {"dara": {"name": "Dara", "data": {"look": "a young man"}}}
    scene = {"seq": 1, "duration_s": 5, "location": "village path", "lighting": "warm light", "visual": "Dara walks along the path.", "title": "Home",
             "dialogue": [{"character": "Dara", "line": "I am home.", "line_en": "I am home."}]}
    shot = director.plan_scene(scene, cast, "en")[0]
    assert shot["subjects"][0]["action"] == "walking" and "speaking" in shot["subjects"][0]["motion"]
    assert shot["environment_motion"] == []  # no crowd because of "village", no flicker because of "light"
    first = dict(shot, scene=0, id="s000-01", location="market")
    assert "place market → village path" in moviedirector._relation(shot, first)
    assert moviedirector._objective(scene, shot, scene["dialogue"]) == "Home: Dara walking. Said: I am home."


# ------------------------------------------------------------------ "Keep the character's look"
def _look_film(client, run_jobs, monkeypatch, settings, keep=True, picture=True):  # noqa: ANN001, ANN202
    """A two-shot movie production: shot 1 shows one person, shot 2 shows two."""
    from app.moviestudio import characters
    from app.realvideo import production
    from app.repository import session
    from tests.test_storyboard import _storyboard

    p, _ = _storyboard(client, run_jobs, monkeypatch)
    pr = production.create(settings, source="movie", project_id=p["id"], version=1, keep_look=keep)
    names = [c["name"] for c in characters.list_characters(settings, p["universe"])][:2]
    shots = pr["shots"][:2]
    shots[0]["subjects"] = [{"character": names[0], "action": "walking"}]
    shots[1]["subjects"] = [{"character": n, "action": "walking"} for n in names]
    production.save(settings, pr["id"], shots=shots)
    with session(settings) as c:
        c.execute("UPDATE movie_characters SET reference=? WHERE universe=? AND name=?",
                  ('{"image": "look.png"}' if picture else "{}", p["universe"], names[0]))
    if picture:
        (characters.ref_dir(settings, p["universe"]) / "look.png").write_bytes(b"picture")
    client.post(f"/api/realvideo/productions/{pr['id']}/start", json={})
    run_jobs()
    return client.get(f"/api/realvideo/productions/{pr['id']}").json()


def test_keep_look_gives_the_model_the_picture_of_the_one_person(client, run_jobs, writer, fakes, fake_video, monkeypatch, settings):  # noqa: F811
    fake_video["script"]["sequence"] = ["generative"]
    out = _look_film(client, run_jobs, monkeypatch, settings)
    first = fake_video["calls"][0]
    assert first.mode == "reference" and first.image_path.name == "look.png" and first.image_sha
    assert out["shots"][0]["attempts"][0]["mode"] == "reference" and out["settings"]["keep_look"]
    # two people: the model was only tested with one, so the picture is not used and the production says so
    assert fake_video["calls"][1].mode != "reference" and any("2 people in one shot" in n for n in out["notes"])


def test_keep_look_says_when_a_picture_is_missing(client, run_jobs, writer, fakes, fake_video, monkeypatch, settings):  # noqa: F811
    fake_video["script"]["sequence"] = ["generative"]
    out = _look_film(client, run_jobs, monkeypatch, settings, picture=False)
    assert all(c.mode != "reference" for c in fake_video["calls"]) and any("no reference picture" in n for n in out["notes"])


def test_keep_look_off_never_uses_the_picture(client, run_jobs, writer, fakes, fake_video, monkeypatch, settings):  # noqa: F811
    fake_video["script"]["sequence"] = ["generative"]
    _look_film(client, run_jobs, monkeypatch, settings, keep=False)
    assert fake_video["calls"] and all(c.mode != "reference" for c in fake_video["calls"])


def test_keep_look_without_the_model_is_made_from_text_with_a_note(client, run_jobs, writer, fakes, fake_video, monkeypatch, settings):  # noqa: F811
    from app import videogen

    ok = videogen.generate

    def generate(settings, req, *a, **k):  # noqa: ANN001, ANN002
        if req.mode != "text":
            raise videogen.PolicyError("model file not installed")
        return ok(settings, req, *a, **k)

    monkeypatch.setattr(videogen, "generate", generate)
    fake_video["script"]["sequence"] = ["generative"]
    out = _look_film(client, run_jobs, monkeypatch, settings)
    assert out["shots"][0]["status"] == "accepted" and out["shots"][0]["attempts"][-1]["mode"] == "text"
    assert any("character picture cannot be used now" in n for n in out["notes"])
