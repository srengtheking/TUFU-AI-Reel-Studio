"""Generation script for free cloud notebooks (Kaggle via its official CLI, Google Colab by hand).

The model runs on the notebook's GPU, never on this PC. The code follows the diffusers LTX-Video documentation
(https://huggingface.co/docs/diffusers/main/en/api/pipelines/ltx_video, read 2026-12-06): ``LTXPipeline`` /
``LTXImageToVideoPipeline`` with ``Lightricks/LTX-Video``, width/height divisible by 32, ``export_to_video``.
The frame count is kept at 8k+1 (the VAE compresses time by 8). Not yet run on Kaggle/Colab by the studio's
developers: it is marked experimental in the UI.
"""

from __future__ import annotations

import base64
import io
import json
from pathlib import Path

MODEL_REPO = "Lightricks/LTX-Video"
MODEL_LICENSE = "LTX-Video open-weights licence (see https://huggingface.co/Lightricks/LTX-Video); check before commercial use"
SIZES = {"9:16": (480, 832), "16:9": (832, 480), "1:1": (512, 512), "4:5": (512, 640)}
FPS = 24
NEGATIVE = "worst quality, inconsistent motion, blurry, jittery, distorted, watermark, text"


def frames_for(seconds: float) -> int:
    n = max(9, int(round(seconds * FPS)))
    return (n - 1 + 4) // 8 * 8 + 1  # nearest 8k+1


def image_b64(path: Path, max_side: int = 832) -> str:
    """Small JPEG of the start image, embedded in the script (no dataset upload needed)."""
    from PIL import Image

    with Image.open(path) as im:
        im = im.convert("RGB")
        im.thumbnail((max_side, max_side))
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=90)
    return base64.b64encode(buf.getvalue()).decode()


def script(prompt: str, *, mode: str = "text", aspect: str = "9:16", seconds: float = 4, seed: int | None = None,
           negative: str = "", steps: int = 30, image_b64_data: str = "", out: str = "video.mp4") -> str:
    """Plain Python (no shell magics) so it runs as a Kaggle script or a Colab cell."""
    w, h = SIZES.get(aspect, SIZES["9:16"])
    cfg = {"prompt": prompt, "negative": negative or NEGATIVE, "mode": mode, "width": w, "height": h,
           "frames": frames_for(seconds), "steps": int(steps), "seed": 42 if seed is None else int(seed), "out": out,
           "model": MODEL_REPO, "fps": FPS}
    return f'''# TUFU AI Reel Studio - LTX-Video generation for a free notebook GPU (experimental)
# Runs on the notebook's GPU (Kaggle / Colab), never on your PC. Model licence: {MODEL_LICENSE}
import base64, io, json, subprocess, sys
subprocess.run([sys.executable, "-m", "pip", "install", "-q", "diffusers>=0.33", "transformers", "accelerate",
                "sentencepiece", "imageio", "imageio-ffmpeg"], check=True)
import torch
from diffusers import LTXImageToVideoPipeline, LTXPipeline
from diffusers.utils import export_to_video
from PIL import Image

CFG = json.loads({json.dumps(json.dumps(cfg, ensure_ascii=False))})
IMAGE_B64 = "{image_b64_data}"
assert torch.cuda.is_available(), "No GPU: enable a GPU accelerator for this notebook"
dtype = torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float16
cls = LTXImageToVideoPipeline if CFG["mode"] == "image" else LTXPipeline
pipe = cls.from_pretrained(CFG["model"], torch_dtype=dtype)
pipe.enable_model_cpu_offload()
pipe.vae.enable_tiling()
kw = dict(prompt=CFG["prompt"], negative_prompt=CFG["negative"], width=CFG["width"], height=CFG["height"],
          num_frames=CFG["frames"], num_inference_steps=CFG["steps"],
          generator=torch.Generator("cuda").manual_seed(CFG["seed"]))
if CFG["mode"] == "image":
    kw["image"] = Image.open(io.BytesIO(base64.b64decode(IMAGE_B64))).convert("RGB")
video = pipe(**kw).frames[0]
export_to_video(video, CFG["out"], fps=CFG["fps"])
json.dump({{k: CFG[k] for k in ("prompt", "mode", "width", "height", "frames", "steps", "seed", "model")}},
          open(CFG["out"] + ".json", "w"), ensure_ascii=False)
print("saved", CFG["out"])
'''


def colab_notebook(prompt: str, **kw) -> dict:  # type: ignore[no-untyped-def]
    """An .ipynb for manual use in Google Colab (free tier allows interactive notebooks; the user runs it)."""
    code = script(prompt, **kw)
    md = ("# TUFU AI Reel Studio: AI video on a free Colab GPU (manual)\n\n"
          "1. **Runtime > Change runtime type > T4 GPU** (free tier, if available to your account).\n"
          "2. Run the cells. The model (~10 GB) downloads inside Colab, not on your PC.\n"
          "3. Download `video.mp4` (last cell) and import it in the studio: **Media library > Upload**, "
          "source `Google Colab (LTX-Video)`, licence as in the model card.\n\n"
          "Colab's free tier is for interactive use: run it yourself, do not automate it. "
          f"Model licence: {MODEL_LICENSE}.")
    def cell(kind: str, src: str) -> dict:
        c = {"cell_type": kind, "metadata": {}, "source": src.splitlines(keepends=True)}
        if kind == "code":
            c |= {"execution_count": None, "outputs": []}
        return c
    return {"nbformat": 4, "nbformat_minor": 5,
            "metadata": {"accelerator": "GPU", "colab": {"provenance": []}, "kernelspec": {"name": "python3", "display_name": "Python 3"}},
            "cells": [cell("markdown", md), cell("code", code),
                      cell("code", 'from google.colab import files\nfiles.download("video.mp4")\n')]}
