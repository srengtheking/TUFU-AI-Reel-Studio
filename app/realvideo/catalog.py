"""Video model catalogue: what each candidate model does, what its model card states, and what it means on the
hardware this studio actually runs on.

Every number below is quoted from the official model card / README read on 2026-12-07 (``source``); "not stated"
means the card does not give it. Nothing here is a measurement on this PC unless ``verified_here`` says so. No model
is downloaded by this module; installing weights needs the owner's approval (size and licence shown first).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

from ..config import Settings


@dataclass(frozen=True)
class VideoModel:
    id: str
    name: str
    tasks: tuple[str, ...]  # t2v, i2v, talking_head, lip_sync, character_animation
    licence: str
    commercial: str  # what the card says about commercial use
    vram_stated: str  # as stated on the card
    vram_min_gb: float | None  # stated minimum for local inference, None = not stated
    native: str  # native resolution / fps / length as stated
    size: str
    source: str
    route: str = ""  # how the studio can run it today: hfspace:<preset> | comfyui:<template> | "" (not integrated)
    verified_here: str = ""  # live evidence in this project, if any
    notes: tuple[str, ...] = field(default_factory=tuple)


MODELS: tuple[VideoModel, ...] = (
    VideoModel(
        "ltx-video-2b", "LTX-Video 0.9.x 2B distilled (Lightricks)", ("t2v", "i2v"),
        "LTX-Video open weights (OpenRail-M from v0.9.5; LTX-2.x community licence for newer weights)",
        "v0.9.5 news: 'New license for commercial use' — read the licence of the exact checkpoint before commercial use",
        "no official number; 2B distilled 'light VRAM usage'; community LTX-VideoQ8 (not official): 720x480x121 in under a "
        "minute on RTX 4060 8 GB", None,
        "works best under 720x1280; default 1216x704 at 30 fps (v0.9.6); fewer than 257 frames recommended", "not stated",
        "https://github.com/Lightricks/LTX-Video", route="hfspace:ltx-fast / comfyui:ltxv-2b",
        verified_here="2026-12-06: real text-to-video through the free Hugging Face Space (832x480, 5.1 s, 153 frames); "
                      "motion check: generative_motion",
        notes=("Repository marked legacy: LTX-2.5 is recommended upstream.",)),
    VideoModel(
        "ltx-2", "LTX-2 19B (Lightricks)", ("t2v", "i2v", "audio_video"),
        "LTX-2 community licence agreement", "not stated on the model page (separate licence file)",
        "not stated (tested env: CUDA > 12.7, PyTorch ~2.7)", None,
        "examples 768x512, 24 fps, 121 frames; sizes divisible by 32, frames 8k+1", "19B parameters (fp8 / fp4 variants)",
        "https://huggingface.co/Lightricks/LTX-2", route="",
        notes=("Generates synchronised audio and video.", "Its Hugging Face Space was in RUNTIME_ERROR on 2026-12-06.",
               "A newer version (LTX-2.3) is listed upstream.")),
    VideoModel(
        "wan21-t2v-1.3b", "Wan 2.1 T2V 1.3B", ("t2v",), "Apache-2.0", "Apache-2.0 (no separate commercial note)",
        "'requires only 8.19 GB VRAM'; 5 s 480p in about 4 min on an RTX 4090", 8.19,
        "480p (720p 'less stable'); examples 81 frames, 16 fps", "not stated", "https://github.com/Wan-Video/Wan2.1",
        route="comfyui:wan21-1.3b",
        notes=("ComfyUI offloads weights and the text encoder to RAM, so it can run below the stated 8.19 GB; "
               "see VIDEO_GENERATION_BENCHMARK.md for what was measured on this PC.",)),
    VideoModel(
        "wan21-vace-1.3b", "Wan 2.1 VACE 1.3B", ("reference",), "Apache-2.0", "Apache-2.0 (no separate commercial note)",
        "not stated for 1.3B", 8.19, "480p; examples 81 frames, 16 fps", "not stated", "https://huggingface.co/Wan-AI/Wan2.1-VACE-1.3B",
        route="comfyui:wan21-vace-1.3b",
        verified_here="2026-12-17: RTX 2050 4 GB through ComfyUI, 480x832, 2 s clips in 501 to 541 s, 5 s clips in 1341 to 2027 s, 3.9 GB peak; "
                      "clothes, hair and age closer to the reference picture, the face still differs between shots",
        notes=("Takes a picture of one person as reference; the picture is not a frame of the clip.",)),
    VideoModel(
        "wan22-ti2v-5b", "Wan 2.2 TI2V 5B", ("t2v", "i2v"), "Apache-2.0", "Apache-2.0 + content-use terms",
        "'at least 24GB VRAM (e.g. RTX 4090)'; 5 s 720p in under 9 min on one consumer GPU", 24.0,
        "720p (1280x704 / 704x1280) at 24 fps", "5B dense", "https://github.com/Wan-Video/Wan2.2",
        route="comfyui:wan22-5b"),
    VideoModel(
        "wan22-i2v-a14b", "Wan 2.2 I2V A14B (MoE)", ("i2v",), "Apache-2.0", "Apache-2.0 + content-use terms",
        "'at least 80GB VRAM' for local inference", 80.0, "480p and 720p", "27B total / 14B active parameters",
        "https://github.com/Wan-Video/Wan2.2", route="hfspace:wan22-fast",
        verified_here="2026-12-06: real image-to-video through the free Hugging Face Space (480x832, 3.06 s, 16 fps, "
                      "44.8 s); motion check: generative_motion",
        notes=("Only usable remotely (community Space, its terms not verified).",)),
    VideoModel(
        "cogvideox-2b", "CogVideoX 2B", ("t2v",), "Apache-2.0", "Apache-2.0",
        "diffusers FP16 'starting from 4GB*', INT8 'starting from 3.6GB*' (*not tested on devices other than A100/H100)",
        4.0, "720x480 only, 8 fps, 6 s (49 frames); English prompts, 226 tokens", "2B parameters",
        "https://huggingface.co/THUDM/CogVideoX-2b",
        notes=("The only text-to-video card here that states a 4 GB-class figure: first benchmark candidate for an "
               "RTX 2050 4 GB.",)),
    VideoModel(
        "svd-xt", "Stable Video Diffusion img2vid-xt", ("i2v",), "Stable Video Diffusion community licence",
        "'non-commercial and commercial usage' under stability.ai/license terms", "not stated (about 180 s on an A100 80GB)",
        None, "576x1024, 25 frames, '<= 4sec'; cannot be controlled by text", "2B parameters",
        "https://huggingface.co/stabilityai/stable-video-diffusion-img2vid-xt"),
    VideoModel(
        "animatediff", "AnimateDiff (SD 1.5 motion modules)", ("t2v", "i2v"), "Apache-2.0 (repository)",
        "README disclaimer: 'released for academic use' — commercial use unclear", "SDXL beta ~13 GB; SD 1.5 not stated",
        None, "16 frames (SDXL beta 1024x1024)", "motion module 1.7 GB (mm_sd_v15_v2)",
        "https://github.com/guoyww/AnimateDiff"),
    VideoModel(
        "liveportrait", "LivePortrait", ("talking_head",), "not stated in the README (check the licence file and the face "
        "detector's licence)", "not verified", "not stated", None,
        "portrait animated by a driving video (expressions, head pose); 1:1 crops recommended", "not stated",
        "https://github.com/KwaiVGI/LivePortrait",
        notes=("Transfers motion from a driving video; it does not create lip sync from audio by itself.",)),
    VideoModel(
        "musetalk", "MuseTalk", ("lip_sync",), "code MIT; weights 'any purpose' with an HDTF dataset commercialisation note",
        "ask the HDTF owners about commercial use of the weights; third-party parts keep their licences",
        "inference tested on an 'RTX 3050 Ti Laptop GPU with 4GB VRAM' (8 s video in about 5 min, fp16)", 4.0,
        "face region 256x256, 25 fps input", "not stated", "https://github.com/TMElyralab/MuseTalk",
        notes=("Audio-driven lip sync on an existing video: the first lip-sync candidate for a 4 GB GPU.",)),
    VideoModel(
        "sadtalker", "SadTalker", ("talking_head", "lip_sync"), "Apache-2.0 ('removed the non-commercial restriction')",
        "Apache-2.0", "not stated", None, "256 / 512 face models; one portrait + audio", "not stated",
        "https://github.com/OpenTalker/SadTalker",
        notes=("Talking portrait (head and face), not full-body video.",)),
)

MOTIONS = {
    # what general text/image-to-video models can be asked for; nothing here is guaranteed
    "walking": "prompt-driven (T2V/I2V); usually works for one character; check with the motion check and by eye",
    "running": "prompt-driven; legs often blur or distort at small model sizes",
    "standing": "works", "sitting": "prompt-driven; the act of sitting down is unreliable",
    "turning": "prompt-driven; identity may drift while turning",
    "talking": "mouth moves without sync in T2V/I2V; real lip sync needs MuseTalk/SadTalker (not installed)",
    "fighting": "unreliable: limbs and contact often distort; keep shots short",
    "dancing": "unreliable at this model size", "crying": "facial expression by prompt only; unreliable",
    "laughing": "facial expression by prompt only; unreliable", "hand gestures": "hands frequently distort",
    "eye movement": "not controllable", "facial expressions": "prompt-driven, unreliable",
    "character interaction": "two people in one shot often merge or swap details",
    "object interaction": "unreliable (hands and objects)",
    "environment (wind, water, rain, fire, smoke, clouds)": "the strongest point of these models (seen in the live clips)",
}

VOICE_ABILITIES = {
    "Khmer male / female": "Edge TTS km-KH Piseth (male) and Sreymom (female) — online, unofficial service",
    "English male / female": "Edge TTS en-US voices; Piper (offline) English voices",
    "emotional speech, whisper, shout, laugh, cry": "not supported natively by these voices: only speed and pitch change",
}


def gpu_info(comfy_stats: dict | None = None, settings: Settings | None = None) -> dict:
    """The GPU that would run a local video model. Local video runs inside ComfyUI, so a reachable ComfyUI server's own
    CUDA device counts (on this PC: native Windows ComfyUI while the Docker container itself sees no GPU)."""
    from .. import hardware

    for d in (comfy_stats or {}).get("devices") or []:
        if str(d.get("type", "")).lower() == "cuda" and d.get("vram_total"):
            name = str(d.get("name", "")).split(" : ")[0].removeprefix("cuda:0 ").strip()
            return {"present": True, "vram_gb": round(float(d["vram_total"]) / 1024**3, 1), "name": name, "where": "comfyui",
                    "reason": "", "free_gb": round(float(d.get("vram_free") or 0) / 1024**3, 1)}
    g = hardware.nvidia()
    vram = max((x["vram_total_gb"] for x in g.get("gpus") or []), default=0.0)
    out = {"present": bool(g.get("present")), "vram_gb": float(vram), "name": (g.get("gpus") or [{}])[0].get("name", ""),
           "reason": g.get("reason", ""), "where": "here" if g.get("present") else ""}
    if not out["present"] and settings is not None:  # name the Windows GPU the container cannot see
        host = hardware.host_snapshot(settings)
        nv = (host.get("nvidia") or [{}])[0] if host.get("available") else {}
        if nv.get("name"):
            out["host_gpu"] = f"{nv['name']} {round(int(nv.get('vram_total_mb') or 0) / 1024)} GB"
    return out


def measured_runs(settings: Settings) -> dict[str, dict]:
    """Latest successful local video benchmark per ComfyUI template on this PC (scripts/bench_local_video.py)."""
    import platform

    from .. import hardware

    # this machine: the process's own name, or (inside Docker) the Windows PC whose ComfyUI ran the benchmark
    host = hardware.host_snapshot(settings)
    names = {platform.node()} | ({host["computer"]} if host.get("available") and host.get("computer") else set())
    out: dict[str, dict] = {}
    for row in hardware.benchmarks(settings, limit=500):
        task = str(row.get("task", ""))
        if task.startswith("video_") and row.get("host") in names:
            out[task.removeprefix("video_")] = row
    return out


def _measured_line(row: dict) -> str:
    vram = f", peak VRAM {row['vram_peak_mb'] / 1024:.1f} GB" if row.get("vram_peak_mb") else ""
    return (f"measured on this PC: {row.get('clip_seconds')} s {row.get('width')}x{row.get('height')} clip in "
            f"{float(row.get('seconds') or 0) / 60:.1f} min at {row.get('steps')} steps{vram}; motion check: {row.get('motion')}")


def verdict(m: VideoModel, profile: str, gpu: dict, providers: dict[str, bool], measured: dict[str, dict] | None = None) -> dict:
    """Can this model be used here, now? Remote routes are separate from local inference. A run measured on this PC
    (``measured``: template id -> benchmark row) outranks the model card's VRAM figure."""
    remote = [r for r in m.route.split(" / ") if r.startswith("hfspace:")]
    local = [r for r in m.route.split(" / ") if r.startswith("comfyui:")]
    out: dict = {"local": "", "remote": ""}
    # "comfyui:<template>" keys (set by report() from the live server) say whether that template's files are installed;
    # without them, a configured ComfyUI provider counts as ready (older callers)
    ready_local = any(providers.get(r, providers.get("comfyui", False)) for r in local)
    run = next(((measured or {}).get(r.split(":", 1)[1]) for r in local if (measured or {}).get(r.split(":", 1)[1])), None)
    if remote:
        out["remote"] = ("ready: free Hugging Face Space (ZeroGPU quota applies)" if providers.get("hfspace")
                         else "available after turning on Hugging Face Spaces (AI Providers page)")
    if not gpu["present"]:  # gpu = the device that runs the model (ComfyUI's own GPU when it is reachable)
        out["local"] = ("needs an NVIDIA GPU: " + (f"this container cannot see your {gpu['host_gpu']}; start ComfyUI on Windows "
                        "(scripts\\start-local-ai.ps1 -Services comfyui)" if gpu.get("host_gpu")
                        else "none is visible here (" + (gpu.get("reason") or profile) + ")"))
    elif run:
        out["local"] = _measured_line(run) + (" — ComfyUI server ready" if ready_local
                                             else " — start ComfyUI (scripts\\start-local-ai.ps1) to use it")
    elif m.vram_min_gb is not None and gpu["vram_gb"] + 0.01 < m.vram_min_gb:
        out["local"] = f"card states {m.vram_min_gb:g} GB; this GPU has {gpu['vram_gb']:g} GB — not expected to fit"
    elif local and ready_local:
        out["local"] = "ComfyUI server ready: run a benchmark clip first"
    elif local and providers.get("comfyui"):
        out["local"] = ("ComfyUI is reachable, but this template's model files are not installed there "
                        "(owner approval of the download first)")
    else:
        out["local"] = ("may fit (card gives no number): benchmark a short clip first" if m.vram_min_gb is None
                        else f"fits the stated {m.vram_min_gb:g} GB: install (owner approval) and benchmark first")
    out["usable_now"] = out["remote"].startswith("ready") or out["local"].startswith("ComfyUI server ready") or (
        bool(run) and ready_local)
    out["usable_local"] = bool(gpu["present"] and ready_local and (run or out["local"].startswith("ComfyUI server ready")))
    out["usable_remote"] = out["remote"].startswith("ready")
    return out


def report(settings: Settings) -> dict:
    from .. import hardware, videogen

    prof = hardware.profile(settings)
    provs = {p["name"]: bool(p.get("ready")) for p in videogen.status(settings)}
    stats: dict | None = None
    if provs.get("comfyui"):
        from ..videogen.comfyui_video import ComfyUIVideo

        probs = ComfyUIVideo(settings).template_problems()
        provs["comfyui"] = probs is not None  # reachable, not just configured
        for tid, pr in (probs or {}).items():
            provs[f"comfyui:{tid}"] = not pr
        if probs is not None:
            stats = _comfy_stats(settings)
    gpu = gpu_info(stats, settings)
    runs = measured_runs(settings)
    models = [asdict(m) | {"verdict": verdict(m, prof["name"], gpu, provs, runs)} for m in MODELS]
    return {"profile": prof["name"], "profile_reason": prof["reason"], "gpu": gpu, "providers": provs, "models": models,
            "motions": MOTIONS, "voices": VOICE_ABILITIES,
            "usable_now": [m["id"] for m in models if m["verdict"]["usable_now"]],
            "usable_local": [m["id"] for m in models if m["verdict"].get("usable_local")],
            "usable_remote": [m["id"] for m in models if m["verdict"].get("usable_remote")]}


def _comfy_stats(settings: Settings) -> dict | None:
    import httpx

    try:
        return httpx.get(settings.comfyui_url + "/system_stats", timeout=4).json()
    except (httpx.HTTPError, ValueError):
        return None
