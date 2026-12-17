"""Built-in ComfyUI video workflows (API format) for a remote ComfyUI server you run yourself.

Transcribed from the official ComfyUI examples (downloaded and read 2026-12-06):
* Wan 2.2 TI2V 5B: https://comfyanonymous.github.io/ComfyUI_examples/wan22/ (text_to_video_wan22_5B.json,
  image_to_video_wan22_5B.json). Files: diffusion_models/wan2.2_ti2v_5B_fp16.safetensors,
  text_encoders/umt5_xxl_fp8_e4m3fn_scaled.safetensors, vae/wan2.2_vae.safetensors. Optimal 1280x704, length 121.
* Wan 2.1 T2V 1.3B: https://comfyanonymous.github.io/ComfyUI_examples/wan/ (text_to_video_wan.json). Files:
  diffusion_models/wan2.1_t2v_1.3B_fp16.safetensors, text_encoders/umt5_xxl_fp8_e4m3fn_scaled.safetensors,
  vae/wan_2.1_vae.safetensors (Comfy-Org/Wan_2.1_ComfyUI_repackaged, Apache-2.0). 480p, 16 fps, text-to-video only.
  The only template meant for a 4 GB card (RTX 2050 class): ComfyUI offloads the text encoder and weights to RAM.
* Wan 2.1 VACE 1.3B: nodes WanVaceToVideo and TrimVideoLatent (comfy_extras/nodes_wan.py), weights
  diffusion_models/wan2.1_vace_1.3B_fp16.safetensors from the same repository, Apache-2.0. Text plus one reference picture of a person.
  Tested on an RTX 2050 (2026-12-17): clothes, hair and age stay closer to the picture;
  the face can still differ between shots.
* LTX-Video 2B 0.9.5: https://comfyanonymous.github.io/ComfyUI_examples/ltxv/ (ltxv_text_to_video_0.9.5.json,
  ltxv_image_to_video_simple.0.9.5.json). Files: checkpoints/ltx-video-2b-v0.9.5.safetensors,
  text_encoders/t5xxl_fp16.safetensors.

Before submitting, the adapter checks every node class against the server's ``/object_info`` and fills required
inputs that a newer ComfyUI added with the server's own defaults, so nothing is guessed silently.
"""

from __future__ import annotations

from dataclasses import dataclass

WAN_NEG = ("色调艳丽，过曝，静态，细节模糊不清，字幕，风格，作品，画作，画面，静止，整体发灰，最差质量，低质量，JPEG压缩残留，丑陋的，残缺的，"
           "多余的手指，画得不好的手部，画得不好的脸部，畸形的，毁容的，形态畸形的肢体，手指融合，静止不动的画面，杂乱的背景，三条腿，背景人很多，倒着走")
LTX_NEG = ("low quality, worst quality, deformed, distorted, disfigured, motion smear, motion artifacts, fused fingers, "
           "bad anatomy, weird hand, ugly")
FPS = 24


@dataclass(frozen=True)
class Template:
    id: str
    label: str
    sizes: dict[str, tuple[int, int]]
    files: dict[str, str]  # ComfyUI models folder -> file name
    frame_step: int  # length must be k*step + 1
    source: str
    license_note: str
    fps: int = FPS
    modes: tuple[str, ...] = ("text", "image")
    min_vram_gb: float = 8.0  # ordering hint only: templates above the local card's VRAM are tried last
    steps: int = 30


TEMPLATES = {
    "wan22-5b": Template(
        "wan22-5b", "Wan 2.2 TI2V 5B (ComfyUI template)", {"9:16": (704, 1280), "16:9": (1280, 704), "1:1": (960, 960)},
        {"diffusion_models": "wan2.2_ti2v_5B_fp16.safetensors", "text_encoders": "umt5_xxl_fp8_e4m3fn_scaled.safetensors",
         "vae": "wan2.2_vae.safetensors"}, 4, "https://comfyanonymous.github.io/ComfyUI_examples/wan22/",
        "Wan 2.2 weights: Apache-2.0 (Wan-AI model card)", min_vram_gb=24.0),
    "ltxv-2b": Template(
        "ltxv-2b", "LTX-Video 2B 0.9.5 (ComfyUI template)", {"9:16": (512, 768), "16:9": (768, 512), "1:1": (640, 640)},
        {"checkpoints": "ltx-video-2b-v0.9.5.safetensors", "text_encoders": "t5xxl_fp16.safetensors"}, 8,
        "https://comfyanonymous.github.io/ComfyUI_examples/ltxv/", "LTX-Video open-weights licence (Lightricks model card)"),
    "wan21-1.3b": Template(
        "wan21-1.3b", "Wan 2.1 T2V 1.3B (ComfyUI template, 4 GB GPUs)", {"9:16": (480, 832), "16:9": (832, 480), "1:1": (624, 624)},
        {"diffusion_models": "wan2.1_t2v_1.3B_fp16.safetensors", "text_encoders": "umt5_xxl_fp8_e4m3fn_scaled.safetensors",
         "vae": "wan_2.1_vae.safetensors"}, 4, "https://comfyanonymous.github.io/ComfyUI_examples/wan/",
        "Wan 2.1 weights: Apache-2.0 (Wan-AI model card)", fps=16, modes=("text",), min_vram_gb=4.0),
    "wan21-vace-1.3b": Template(
        "wan21-vace-1.3b", "Wan 2.1 VACE 1.3B (character reference, 4 GB GPUs)", {"9:16": (480, 832), "16:9": (832, 480), "1:1": (624, 624)},
        {"diffusion_models": "wan2.1_vace_1.3B_fp16.safetensors", "text_encoders": "umt5_xxl_fp8_e4m3fn_scaled.safetensors",
         "vae": "wan_2.1_vae.safetensors"}, 4, "https://huggingface.co/Wan-AI/Wan2.1-VACE-1.3B",
        "Wan 2.1 VACE weights: Apache-2.0 (Wan-AI model card)", fps=16, modes=("reference",), min_vram_gb=4.0),
}


def ordered(vram_gb: float) -> list[Template]:
    """Templates in try order: those whose VRAM hint exceeds the local card go last (stable otherwise)."""
    return sorted(TEMPLATES.values(), key=lambda t: vram_gb > 0 and t.min_vram_gb > vram_gb + 0.01)


def length_for(t: Template, seconds: float) -> int:
    n = max(t.frame_step + 1, int(round(seconds * t.fps)))
    return (n - 1 + t.frame_step // 2) // t.frame_step * t.frame_step + 1


def build(tid: str, *, prompt: str, negative: str, seed: int, aspect: str, seconds: float, image: str = "",
          steps: int = 0, cache: float = 0.0, size: tuple[int, int] | None = None) -> dict:
    """API-format prompt graph. ``image`` = file name returned by ComfyUI /upload/image (image-to-video).
    ``steps`` 0 = the template's default (official example value). ``cache`` > 0 adds ComfyUI's EasyCache node with that
    threshold (it skips sampling steps that would hardly change the result). ``size`` replaces the template's size."""
    t = TEMPLATES[tid]
    w, h = size or t.sizes.get(aspect, t.sizes["9:16"])
    length = length_for(t, seconds)
    steps = steps or t.steps
    save = {"class_type": "SaveWEBM", "inputs": {"filename_prefix": "tufu", "codec": "vp9", "fps": t.fps, "crf": 16, "images": ["8", 0]}}
    g: dict
    if tid in ("wan21-1.3b", "wan21-vace-1.3b"):
        if image and tid == "wan21-1.3b":
            raise ValueError("Wan 2.1 T2V 1.3B is text-to-video only")
        g = {
            "37": {"class_type": "UNETLoader", "inputs": {"unet_name": t.files["diffusion_models"], "weight_dtype": "default"}},
            "38": {"class_type": "CLIPLoader", "inputs": {"clip_name": t.files["text_encoders"], "type": "wan", "device": "default"}},
            "39": {"class_type": "VAELoader", "inputs": {"vae_name": t.files["vae"]}},
            "48": {"class_type": "ModelSamplingSD3", "inputs": {"shift": 8.0, "model": ["37", 0]}},
            "6": {"class_type": "CLIPTextEncode", "inputs": {"text": prompt, "clip": ["38", 0]}},
            "7": {"class_type": "CLIPTextEncode", "inputs": {"text": negative or WAN_NEG, "clip": ["38", 0]}},
            "40": {"class_type": "EmptyHunyuanLatentVideo", "inputs": {"width": w, "height": h, "length": length, "batch_size": 1}},
            "3": {"class_type": "KSampler", "inputs": {"seed": seed, "steps": steps, "cfg": 6.0, "sampler_name": "uni_pc",
                                                       "scheduler": "simple", "denoise": 1.0, "model": ["48", 0],
                                                       "positive": ["6", 0], "negative": ["7", 0], "latent_image": ["40", 0]}},
            "8": {"class_type": "VAEDecode", "inputs": {"samples": ["3", 0], "vae": ["39", 0]}},
            "47": save,
        }
        if tid == "wan21-vace-1.3b":  # the reference picture takes one extra latent frame, which is cut off again
            del g["40"]
            g["57"] = {"class_type": "LoadImage", "inputs": {"image": image}}
            g["49"] = {"class_type": "WanVaceToVideo", "inputs": {"positive": ["6", 0], "negative": ["7", 0], "vae": ["39", 0], "width": w, "height": h,
                                                                  "length": length, "batch_size": 1, "strength": 1.0, "reference_image": ["57", 0]}}
            g["3"]["inputs"] |= {"positive": ["49", 0], "negative": ["49", 1], "latent_image": ["49", 2]}
            g["58"] = {"class_type": "TrimVideoLatent", "inputs": {"samples": ["3", 0], "trim_amount": ["49", 3]}}
            g["8"]["inputs"]["samples"] = ["58", 0]
        return _with_cache(g, cache)
    if tid == "wan22-5b":
        g = {
            "37": {"class_type": "UNETLoader", "inputs": {"unet_name": t.files["diffusion_models"], "weight_dtype": "default"}},
            "38": {"class_type": "CLIPLoader", "inputs": {"clip_name": t.files["text_encoders"], "type": "wan", "device": "default"}},
            "39": {"class_type": "VAELoader", "inputs": {"vae_name": t.files["vae"]}},
            "48": {"class_type": "ModelSamplingSD3", "inputs": {"shift": 8.0, "model": ["37", 0]}},
            "6": {"class_type": "CLIPTextEncode", "inputs": {"text": prompt, "clip": ["38", 0]}},
            "7": {"class_type": "CLIPTextEncode", "inputs": {"text": negative or WAN_NEG, "clip": ["38", 0]}},
            "55": {"class_type": "Wan22ImageToVideoLatent", "inputs": {"width": w, "height": h, "length": length, "batch_size": 1,
                                                                       "vae": ["39", 0]}},
            "3": {"class_type": "KSampler", "inputs": {"seed": seed, "steps": steps, "cfg": 5.0, "sampler_name": "uni_pc",
                                                       "scheduler": "simple", "denoise": 1.0, "model": ["48", 0],
                                                       "positive": ["6", 0], "negative": ["7", 0], "latent_image": ["55", 0]}},
            "8": {"class_type": "VAEDecode", "inputs": {"samples": ["3", 0], "vae": ["39", 0]}},
            "47": save,
        }
        if image:
            g["57"] = {"class_type": "LoadImage", "inputs": {"image": image}}
            g["55"]["inputs"]["start_image"] = ["57", 0]
        return _with_cache(g, cache)
    g = {
        "44": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": t.files["checkpoints"]}},
        "38": {"class_type": "CLIPLoader", "inputs": {"clip_name": t.files["text_encoders"], "type": "ltxv", "device": "default"}},
        "6": {"class_type": "CLIPTextEncode", "inputs": {"text": prompt, "clip": ["38", 0]}},
        "7": {"class_type": "CLIPTextEncode", "inputs": {"text": negative or LTX_NEG, "clip": ["38", 0]}},
        "73": {"class_type": "KSamplerSelect", "inputs": {"sampler_name": "euler" if image else "res_multistep"}},
        "8": {"class_type": "VAEDecode", "inputs": {"samples": ["72", 0], "vae": ["44", 2]}},
        "77": save,
    }
    if image:
        g["78"] = {"class_type": "LoadImage", "inputs": {"image": image}}
        g["82"] = {"class_type": "LTXVPreprocess", "inputs": {"img_compression": 40, "image": ["78", 0]}}
        g["95"] = {"class_type": "LTXVImgToVideo", "inputs": {"width": w, "height": h, "length": length, "batch_size": 1,
                                                              "positive": ["6", 0], "negative": ["7", 0], "vae": ["44", 2],
                                                              "image": ["82", 0]}}
        pos, neg, latent = ["95", 0], ["95", 1], ["95", 2]
    else:
        g["70"] = {"class_type": "EmptyLTXVLatentVideo", "inputs": {"width": w, "height": h, "length": length, "batch_size": 1}}
        pos, neg, latent = ["6", 0], ["7", 0], ["70", 0]
    g["69"] = {"class_type": "LTXVConditioning", "inputs": {"frame_rate": float(FPS), "positive": pos, "negative": neg}}
    g["71"] = {"class_type": "LTXVScheduler", "inputs": {"steps": steps, "max_shift": 2.05, "base_shift": 0.95, "stretch": True,
                                                         "terminal": 0.1, "latent": latent}}
    g["72"] = {"class_type": "SamplerCustom", "inputs": {"add_noise": True, "noise_seed": seed, "cfg": 3.0, "model": ["44", 0],
                                                         "positive": ["69", 0], "negative": ["69", 1], "sampler": ["73", 0],
                                                         "sigmas": ["71", 0], "latent_image": latent}}
    return g


def _with_cache(g: dict, threshold: float) -> dict:
    """EasyCache between the model and the sampler (Wan graphs: node 3 samples)."""
    if threshold > 0:
        g["90"] = {"class_type": "EasyCache", "inputs": {"model": g["3"]["inputs"]["model"], "reuse_threshold": threshold,
                                                         "start_percent": 0.15, "end_percent": 0.95, "verbose": False}}
        g["3"]["inputs"]["model"] = ["90", 0]
    return g


def check_against_server(graph: dict, object_info: dict) -> list[str]:
    """Problems (missing node classes / model files). Also fills required inputs a newer ComfyUI added, using the
    server's defaults. Returns [] when the graph can run on this server."""
    problems = []
    for nid, node in graph.items():
        info = object_info.get(node["class_type"])
        if not info:
            problems.append(f"node {node['class_type']} is not installed on the ComfyUI server (update ComfyUI)")
            continue
        req = (info.get("input") or {}).get("required") or {}
        for name, spec in req.items():
            choices = spec[0] if isinstance(spec, list) and spec else None
            if choices == "COMBO":  # newer object_info format: ["COMBO", {"options": [...]}]
                choices = (spec[1] or {}).get("options", []) if len(spec) > 1 and isinstance(spec[1], dict) else []
            if name not in node["inputs"]:
                opts = spec[1] if isinstance(spec, list) and len(spec) > 1 and isinstance(spec[1], dict) else {}
                if "default" in opts:
                    node["inputs"][name] = opts["default"]
                elif isinstance(choices, list) and choices:
                    node["inputs"][name] = choices[0]
                elif not isinstance(choices, list):
                    problems.append(f"{node['class_type']} (node {nid}) needs input '{name}' that the template does not set")
            elif isinstance(choices, list) and isinstance(node["inputs"][name], str) and name.endswith("_name"):
                if node["inputs"][name] not in choices:
                    problems.append(f"model file {node['inputs'][name]} is missing on the ComfyUI server ({node['class_type']})")
    return problems
