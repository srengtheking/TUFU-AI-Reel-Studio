"""Benchmark local AI video through the studio's own ComfyUI provider (submit -> poll -> fetch), on this PC.

    set COMFYUI_URL=http://127.0.0.1:8188
    python scripts/bench_local_video.py OUT_DIR [--template wan21-1.3b] [--seconds 2 3] [--steps 30] [--aspect 9:16]
        [--prompt "..."] [--seed 7] [--record]
        [--image person.png]   (needed for wan21-vace-1.3b: picture of one person)

For every run it measures wall time, peak VRAM (nvidia-smi, sampled each second), lowest free RAM, and runs the
studio's motion check (generative motion vs camera move vs static) on the clip. ``--record`` appends the result to
``DATA_DIR/hardware/benchmarks.jsonl`` (task ``video_<template>``), which the Model Manager reads to show what was
*measured* here instead of the model card's VRAM claim. Nothing is downloaded; no cloud service is called.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

PROMPT = ("Cinematic film still in motion: an old Khmer fisherman in a faded blue shirt pulls a wet net from a misty river "
          "at sunrise, water dripping, small waves, reeds moving in the wind, shallow depth of field, natural light, "
          "photorealistic, 35mm film")


class Sampler(threading.Thread):
    """Peak GPU memory (nvidia-smi) and lowest available RAM while a clip is generated."""

    def __init__(self) -> None:
        super().__init__(daemon=True)
        self.stop = threading.Event()
        self.vram_peak_mb = 0
        self.ram_min_gb: float | None = None

    def run(self) -> None:
        from app import hardware

        while not self.stop.is_set():
            try:
                out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                                     capture_output=True, text=True, timeout=10).stdout
                self.vram_peak_mb = max(self.vram_peak_mb, int(out.split()[0]))
            except (OSError, ValueError, IndexError, subprocess.TimeoutExpired):
                pass
            avail = hardware.memory().get("available_gb")
            if avail is not None:
                self.ram_min_gb = avail if self.ram_min_gb is None else min(self.ram_min_gb, avail)
            self.stop.wait(1.0)


def run_one(prov, template: str, seconds: int, aspect: str, prompt: str, seed: int, out: Path, quality: str = "", image: Path | None = None) -> dict:  # type: ignore[no-untyped-def]
    from app.realvideo import motionqc
    from app.videogen.base import VideoRequest

    req = VideoRequest(mode="reference" if image else "text", prompt=prompt, model=template, duration=seconds, aspect=aspect, style="custom", seed=seed,
                       quality=quality, image_path=image)
    sampler = Sampler()
    sampler.start()
    t0 = time.monotonic()
    try:
        task = prov.submit(req)
        while True:
            st = prov.poll(task, template)
            if st.state in ("succeeded", "failed"):
                break
            time.sleep(2)
        took = time.monotonic() - t0
        if st.state == "failed":
            return {"ok": False, "error": st.error, "took_s": round(took, 1)}
        dest = out / f"{template}-{seconds}s-{aspect.replace(':', 'x')}-seed{seed}{"-" + quality if quality else ""}.webm"
        prov.fetch(st, dest)
    finally:
        sampler.stop.set()
        sampler.join(5)
    qc = motionqc.analyze(dest)
    return {"ok": True, "file": str(dest), "took_s": round(took, 1), "vram_peak_mb": sampler.vram_peak_mb,
            "ram_min_free_gb": sampler.ram_min_gb, "width": qc.get("width"), "height": qc.get("height"),
            "duration": qc.get("duration"), "fps": qc.get("fps"), "frames": qc.get("frames"), "motion": qc.get("verdict"),
            "outside_two_layers": qc.get("outside_two_layers")}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--template", default="wan21-1.3b")
    ap.add_argument("--seconds", type=int, nargs="+", default=[2])
    ap.add_argument("--steps", type=int, default=0, help="0 = template default (30)")
    ap.add_argument("--quality", default="", choices=["", "fast", "balanced", "high"], help="profile (app/videogen/quality.py)")
    ap.add_argument("--aspect", default="9:16")
    ap.add_argument("--prompt", default=PROMPT)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--image", default="", help="reference picture of one person (wan21-vace-1.3b)")
    ap.add_argument("--record", action="store_true")
    a = ap.parse_args()

    import dataclasses

    from app import config, hardware
    from app.videogen import comfy_templates, quality
    from app.videogen.comfyui_video import ComfyUIVideo

    s = config.get_settings()
    if not s.comfyui_url:
        print("Set COMFYUI_URL (e.g. http://127.0.0.1:8188)")
        return 2
    s = dataclasses.replace(s, comfyui_video_steps=a.steps)
    prov = ComfyUIVideo(s)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    t = comfy_templates.TEMPLATES[a.template]
    gpu = next((g["name"] for g in hardware.ai_gpu(s).get("gpus") or []), "")
    if ("reference" in t.modes) != bool(a.image):
        print(f"{t.label} " + ("needs --image" if "reference" in t.modes else "takes no --image"))
        return 2
    for sec in a.seconds:
        r = run_one(prov, a.template, sec, a.aspect, a.prompt, a.seed, out, a.quality, Path(a.image) if a.image else None)
        q = quality.plan(t, a.quality, a.aspect, sec, default_steps=a.steps)
        r |= {"template": a.template, "clip_seconds": sec, "steps": q.steps, "cache": q.cache, "quality": q.quality, "gpu": gpu, "aspect": a.aspect,
              "frames_requested": comfy_templates.length_for(t, sec)}
        print(json.dumps(r, ensure_ascii=False), flush=True)
        if a.record and r["ok"]:
            hardware.record_benchmark(s, f"video_{a.template}", r["took_s"], **{k: v for k, v in r.items() if k not in ("ok", "file")})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
