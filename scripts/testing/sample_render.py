"""Render sample reels end-to-end and extract preview frames for visual inspection.

Usage (from repo root):
    python scripts/testing/sample_render.py OUT_DIR [--tts edge|none] [--lang en|km|both]

Uses an isolated DATA_DIR inside OUT_DIR. Generates its own test image; no user media is touched.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

TEXT = {
    "en": "Welcome to TUFU AI Reel Studio. Create short videos on your own computer. Captions stay inside the safe area!",
    "km": "សូមស្វាគមន៍មកកាន់ TUFU AI Reel Studio។ បង្កើតវីដេអូខ្លីៗនៅលើកុំព្យូទ័ររបស់អ្នកផ្ទាល់។ ស្ត្រីខ្មែរ និងការអប់រំគឺជាគន្លឹះនៃអនាគត។",
}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("out", type=Path)
    ap.add_argument("--tts", default="none", choices=["edge", "none"])
    ap.add_argument("--lang", default="both", choices=["en", "km", "both"])
    args = ap.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    os.environ["DATA_DIR"] = str(out / "data")
    os.environ["WORKER_MODE"] = "off"
    from fastapi.testclient import TestClient

    from app.main import create_app
    from app.worker import Worker
    from app.config import get_settings

    img = out / "sample.jpg"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=1280x720", "-frames:v", "1", str(img)], check=True)
    langs = ["en", "km"] if args.lang == "both" else [args.lang]
    with TestClient(create_app()) as c:
        with img.open("rb") as f:
            asset = c.post("/api/assets", files={"file": ("sample.jpg", f)}).json()
        jobs = {}
        for lang in langs:
            sb = c.post("/api/storyboard", json={"topic": TEXT[lang], "lang": lang, "seconds": 12, "provider": "manual"}).json()
            sb["scenes"][0]["asset_id"] = asset["id"]
            sb["scenes"][0]["template"] = None
            sb["scenes"][0]["overlay_text"] = "TUFU" if lang == "en" else "ធូហ្វូ"
            body = {"mode": "text", "storyboard": sb, "options": {"voice": {"provider": args.tts}, "brand": {"watermark_text": "@tufu"}}}
            r = c.post("/api/render/story", json=body)
            r.raise_for_status()
            jobs[lang] = r.json()["id"]
        w = Worker(get_settings(), "sample")
        while w.run_once():
            pass
        for lang, jid in jobs.items():
            j = c.get(f"/api/jobs/{jid}").json()
            print(lang, j["status"], j["message"], j["result"].get("verify"))
            if j["status"] != "done":
                print(j["error"])
                continue
            mp4 = get_settings().jobs_dir / jid / "out" / "reel.mp4"
            for t in (1.0, 5.0, 9.0):
                frame = out / f"{lang}-{t:.0f}s.jpg"
                subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-ss", str(t), "-i", str(mp4), "-frames:v", "1", "-vf", "scale=540:-2", str(frame)], check=True)
            print("frames:", sorted(str(p) for p in out.glob(f"{lang}-*.jpg")))
    return 0


if __name__ == "__main__":
    t0 = time.time()
    rc = main()
    print(f"elapsed {time.time() - t0:.1f}s")
    raise SystemExit(rc)
