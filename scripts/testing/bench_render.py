"""Benchmark the story renderer (no network, no AI): where does render time go?

    python scripts/testing/bench_render.py OUT_DIR [--quality final|preview] [--repeat 1]
    docker compose exec worker python scripts/testing/bench_render.py /tmp/bench-render

Uses an isolated DATA_DIR inside OUT_DIR with generated media (two stills, one video clip, templates),
6 scenes, transitions, word-highlight captions, colour grade and progress bar, voice "none" (silent narration
track is still mixed). Prints the ffmpeg step timings reported by the job and the total wall time.
Respects FFMPEG_THREADS / RENDER_PARALLEL from the environment.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))


def ff(*args: str) -> None:
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", *args], check=True)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("out", type=Path)
    ap.add_argument("--quality", default="final", choices=["final", "preview"])
    ap.add_argument("--repeat", type=int, default=1)
    ap.add_argument("--keep-work", action="store_true", help="keep the job work folders (intermediate clips)")
    a = ap.parse_args()
    out = a.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    os.environ["DATA_DIR"] = str(out / "data")
    os.environ["WORKER_MODE"] = "off"
    from fastapi.testclient import TestClient

    from app.config import get_settings
    from app.main import create_app
    from app.worker import Worker

    media = out / "media"
    media.mkdir(exist_ok=True)
    if not (media / "clip.mp4").exists():
        ff("-f", "lavfi", "-i", "testsrc2=s=1920x1080:r=30:d=12", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(media / "clip.mp4"))
        ff("-f", "lavfi", "-i", "mandelbrot=s=2400x1600", "-frames:v", "1", str(media / "a.jpg"))
        ff("-f", "lavfi", "-i", "testsrc2=s=3000x4000", "-frames:v", "1", str(media / "b.jpg"))
    s = get_settings()
    from app.media import ffmpeg as ffm

    _orig = ffm.run

    def _rec(args, **kw):  # keep the exact commands, so steps can be re-run and tuned in isolation
        rec = {"cwd": str(kw.get("cwd") or ""), "threads": kw.get("threads"), "args": [str(x) for x in args]}
        with (out / "commands.jsonl").open("a", encoding="utf-8") as f:
            print(json.dumps(rec), file=f)
        return _orig(args, **kw)

    ffm.run = _rec
    if a.keep_work:
        import shutil

        shutil.rmtree = lambda *args, **kw: None  # benchmark only: keep intermediate clips for analysis
    print(f"FFMPEG_THREADS={s.ffmpeg_threads} RENDER_PARALLEL={getattr(s, 'render_parallel', '-')} cpus={os.cpu_count()}")
    with TestClient(create_app()) as c:
        ids = {}
        for name in ("a.jpg", "b.jpg", "clip.mp4"):
            with (media / name).open("rb") as f:
                ids[name] = c.post("/api/assets", files={"file": (name, f)}).json()["id"]
        text = "Here is a short sentence for this scene of the benchmark reel."
        scenes = [
            {"asset_id": ids["a.jpg"], "duration": 4, "narration": text, "motion": "zoom_in"},
            {"asset_id": ids["clip.mp4"], "duration": 4, "narration": text, "transition": "slideleft"},
            {"asset_id": ids["b.jpg"], "duration": 4, "narration": text, "motion": "ken_burns", "transition": "dissolve"},
            {"duration": 4, "narration": text, "template": "aurora", "transition": "fade"},
            {"asset_id": ids["a.jpg"], "duration": 4, "narration": text, "motion": "pan_left", "transition": "wipeleft"},
            {"duration": 4, "narration": text, "template": "sunset", "transition": "fade"},
        ]
        body = {"mode": "text", "storyboard": {"lang": "en", "scenes": scenes},
                "options": {"quality": a.quality, "voice": {"provider": "none"},
                            "effects": {"grade": "warm", "progress_bar": True},
                            "captions": {"animation": "word_highlight"}}}
        w = Worker(get_settings(), "bench")
        for rep in range(a.repeat):
            jid = c.post("/api/render/story", json=body).json()["id"]
            t = time.monotonic()
            while w.run_once():
                pass
            wall = time.monotonic() - t
            j = c.get(f"/api/jobs/{jid}").json()
            if j["status"] != "done":
                print("FAILED", j["error"][:500])
                return 1
            r = j["result"]
            steps = r.get("timings", [])
            v = r["verify"]
            print(json.dumps({"run": rep, "quality": a.quality, "wall_s": round(wall, 1),
                              "clips_s": round(sum(x["seconds"] for x in steps if x["step"].startswith("clip")), 1),
                              "final_s": round(sum(x["seconds"] for x in steps if x["step"].startswith("reel")), 1),
                              "video": [v["width"], v["height"], v["duration"]], "steps": steps}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
