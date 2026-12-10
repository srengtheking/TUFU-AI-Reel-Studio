"""Benchmark VoxCPM2 through the running service: load time, speed (RTF), RAM, and Khmer/English intelligibility.

    docker compose --profile voxcpm up -d
    docker compose exec worker python scripts/testing/bench_voxcpm.py [--steps 10] [--out data/bench/voxcpm]

* Speed: real-time factor (RTF) = generation seconds / audio seconds, per sentence (first call includes model load).
* RAM: the service's resident memory after each sentence (X-RSS-MB) plus the container limit.
* Pronunciation: if Whisper is installed (INSTALL_ML image), each clip is transcribed back and the character
  error rate (CER) against the input text is reported. CER is only a proxy for pronunciation: listen to the WAVs
  (written to --out) before drawing conclusions. Khmer uses WHISPER_MODEL_KM when configured.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))

import httpx  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.providers import voxcpm  # noqa: E402

SAMPLES = [
    ("en", "", "Welcome to TUFU AI Reel Studio. Today we share three quick tips for better sleep."),
    ("en", "cheerful", "Drink a glass of water as soon as you wake up!"),
    ("km", "", "សួស្តី! សូមស្វាគមន៍មកកាន់ទូហ្វូ អេអាយ រីល ស្ទូឌីយោ។"),
    ("km", "warm", "ថ្ងៃនេះ យើងនឹងចែករំលែកគន្លឹះបីយ៉ាង ដើម្បីគេងលក់ស្រួល។"),
    ("km", "", "ផឹកទឹកមួយកែវ ភ្លាមៗបន្ទាប់ពីភ្ញាក់ពីគេង។"),
]


def transcribe_cer(path: Path, lang: str, text: str) -> float | None:
    try:
        from scripts.bench_khmer_asr import cer
        from app.providers.transcribe import transcribe

        from app.media.ffmpeg import run

        wav16 = path.with_name(path.stem + "-16k.wav")  # Whisper input: 16 kHz mono PCM
        run(["-i", str(path), "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(wav16)], timeout=120)
        res = transcribe(get_settings(), wav16, lang)
        hyp = " ".join(s["text"] for s in res.get("segments", []))
        return round(cer(text, hyp), 3)
    except Exception as e:  # noqa: BLE001 - Whisper is optional
        print(f"   (CER skipped: {type(e).__name__}: {str(e)[:80]})")
        return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--steps", type=int, default=None)
    ap.add_argument("--cfg", type=float, default=None)
    ap.add_argument("--out", default="/data/bench/voxcpm")
    ap.add_argument("--no-cer", action="store_true")
    a = ap.parse_args()
    s = get_settings()
    st = voxcpm.wait_ready(s, 30)
    print("service:", json.dumps({k: st.get(k) for k in ("reachable", "ready", "loaded", "torch", "voxcpm", "threads", "xpu", "reason")}))
    if not st.get("ready"):
        return 1
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    for i, (lang, emo, text) in enumerate(SAMPLES):
        body = {"text": voxcpm.control_text("", emo) + text, "cfg_value": a.cfg or s.voxcpm_cfg,
                "inference_timesteps": a.steps or s.voxcpm_steps, "seed": 1234}
        t = time.time()
        r = httpx.post(s.voxcpm_url + "/synthesize", json=body, timeout=s.voxcpm_timeout)
        wall = time.time() - t
        if r.status_code != 200:
            print(f"{i} {lang} FAILED HTTP {r.status_code}: {r.text[:200]}")
            continue
        wav = out / f"{i:02d}-{lang}{'-' + emo if emo else ''}.wav"
        wav.write_bytes(r.content)
        h = r.headers
        row = {"lang": lang, "emotion": emo or "-", "chars": len(text), "wall_s": round(wall, 1),
               "gen_s": float(h.get("x-gen-seconds", 0)), "audio_s": float(h.get("x-audio-seconds", 0)),
               "rtf": float(h.get("x-rtf", 0)), "rss_mb": float(h.get("x-rss-mb", 0)),
               "load_s": float(h.get("x-load-seconds", 0)), "file": wav.name}
        row["cer"] = None if a.no_cer else transcribe_cer(wav, lang, text)
        rows.append(row)
        print(json.dumps(row, ensure_ascii=False))
    (out / "results.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    if rows:
        warm = [r for r in rows if not r["load_s"]] or rows
        print(f"\nmean RTF (warm): {sum(r['rtf'] for r in warm) / len(warm):.2f}  peak RSS: {max(r['rss_mb'] for r in rows):.0f} MB"
              f"  load: {max(r['load_s'] for r in rows):.0f} s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
