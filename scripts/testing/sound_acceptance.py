"""Live acceptance test of the AI Sound Director (run inside the worker container).

A Khmer two-character storm scene: Vannda (the owner's own cloned VoxCPM2 voice, consent recorded) and Sreypov (an
original VoxCPM2-designed voice, no reference recording). Real VoxCPM2 speech, synthesised rain/wind/thunder/footsteps/
door/score, automatic ducking, QC + repair. Exports every stem, the mix, a loudness-normalised master and a report.

    docker compose cp scripts/testing/sound_acceptance.py worker:/tmp/sound_acceptance.py
    docker compose exec worker python /tmp/sound_acceptance.py <vannda_preset_id> <designed_preset_id>
"""

from __future__ import annotations

import json
import resource
import subprocess
import sys
import threading
import time
from pathlib import Path

from app.config import get_settings
from app.sound import director, mixer

VANNDA, SREYPOV = sys.argv[1], sys.argv[2]

SCENE = {
    "seq": 1,
    "title": "Storm at the wooden house",
    "location": "ផ្ទះឈើចាស់ក្បែរវាលស្រែ ពេលយប់",
    "visual": "ភ្លៀងធ្លាក់ខ្លាំង ខ្យល់បក់ខ្លាំង ផ្គររន្ទះ — heavy rain, strong wind and thunder at night",
    "action": "Vannda runs through the rain to the old wooden house and knocks; Sreypov opens the door",
    "mood": "suspense, then relief",
    "dialogue": [
        {"character": "Vannda", "line": "ស្រីពៅ! បើកទ្វារឲ្យបងផង! ភ្លៀងខ្លាំងណាស់ បងខ្លាច!", "line_en": "Sreypov! Open the door! The rain is so strong, I'm scared!"},
        {"character": "Sreypov", "line": "បងវណ្ណដា! ចូលមកលឿនៗ បងទទឹកជោកអស់ហើយ។", "line_en": "Vannda! Come in quickly, you're soaked."},
        {"character": "Vannda", "line": "បងរកអូនពេញមួយយប់... បងគិតថាបាត់អូនហើយ។ សោកស្តាយណាស់។", "line_en": "I searched for you all night... I thought I had lost you. I'm so sorry."},
        {"character": "Sreypov", "line": "កុំបារម្ភអី អូននៅទីនេះ។ យើងមានសុវត្ថិភាពហើយ ស្ងប់ចិត្តចុះ។", "line_en": "Don't worry, I'm here. We are safe now, be calm."},
    ],
}
CAST = {
    "vannda": {"name": "Vannda", "kind": "character", "voice": {"preset_id": VANNDA}},
    "sreypov": {"name": "Sreypov", "kind": "character", "voice": {"preset_id": SREYPOV}},
}


def docker_mem() -> dict:
    """Peak memory of this process (and children) so far, in MB."""
    me = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
    kids = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss / 1024
    return {"worker_python_peak_mb": round(me, 1), "child_process_peak_mb": round(kids, 1)}


def _stereo(path: Path):
    import numpy as np

    if not path.is_file():
        return None
    import subprocess as sp

    raw = sp.run(["ffmpeg", "-v", "error", "-i", str(path), "-ac", "2", "-ar", str(mixer.SR), "-f", "f32le", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, dtype=np.float32).reshape(-1, 2).copy()


def spectrogram(src: Path, out: Path) -> None:
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(src), "-lavfi", "showspectrumpic=s=900x300:legend=1", str(out)],
                   check=True, timeout=120)


def main() -> None:
    s = get_settings()
    out = s.data_dir / "sound-acceptance" / time.strftime("%Y%m%d-%H%M%S")
    out.mkdir(parents=True, exist_ok=True)
    stamps: list[tuple[float, int]] = []
    t0 = time.time()

    def progress(attempt: int) -> None:
        stamps.append((round(time.time() - t0, 1), attempt))
        print(f"[{time.time() - t0:7.1f}s] QC round {attempt} done", flush=True)

    load = []
    stop = threading.Event()

    def sample() -> None:  # system load while the scene is made
        while not stop.is_set():
            try:
                load.append(float(Path("/proc/loadavg").read_text().split()[0]))
            except OSError:
                pass
            stop.wait(5)

    th = threading.Thread(target=sample, daemon=True)
    th.start()
    plan, res = director.design_scene(s, SCENE, CAST, "km", "drama", out, check_identity=True, seed_base="acceptance", progress=progress)
    stop.set()
    elapsed = round(time.time() - t0, 1)
    master = out / "master-16lufs.wav"
    mixer.loudnorm(out / "mix.wav", master, -16.0, -1.5)
    loud = {"mix": mixer.loudness(out / "mix.wav"), "master": mixer.loudness(master)}
    for name in ("dialogue", "music", "ambience", "sfx", "foley", "mix"):
        spectrogram(out / f"{name}.wav", out / f"{name}-spectrum.png")
    mix = mixer.load(out / "mix.wav")
    # what the listener hears: the voices alone and everything else alone, both after gains, ducking and the limiter
    voice_only = json.loads(json.dumps(plan))
    voice_only["tracks"] = {k: v | {"solo": k in ("dialogue", "narration")} for k, v in plan["tracks"].items()}
    bed_only = json.loads(json.dumps(plan))
    bed_only["tracks"] = {k: v | {"mute": v.get("mute") or k in ("dialogue", "narration")} for k, v in plan["tracks"].items()}
    st = {k: _stereo(out / f"{k}.wav") for k in ("dialogue", "narration", "music", "ambience", "sfx", "foley")}
    voice, _ = mixer.mix(st, voice_only)
    bed, _ = mixer.mix(st, bed_only)
    lines = []
    for d in plan["dialogue"]:
        a, b = d["start"], d["end"]
        v, g = mixer.rms_db(voice, a, b), mixer.rms_db(bed, a, b)
        lines.append({"line": d["i"] + 1, "who": d["who"], "emotion": d["emotion"], "delivery": d["delivery"], "start": a, "end": b,
                      "voice_db": v, "background_db": g, "voice_over_background_db": round(v - g, 1)})
    report = {"scene": SCENE, "elapsed_s": elapsed, "qc_rounds": stamps, "plan": plan, "result": res, "lines": lines,
              "master": {"file": master.name, **loud}, "mix_measure": mixer.measure(mix), "memory": docker_mem(),
              "load_avg_max": max(load) if load else None, "load_avg_mean": round(sum(load) / len(load), 2) if load else None}
    (out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    print(json.dumps({"out": str(out), "elapsed_s": elapsed, "status": res["status"], "issues": res["issues"],
                      "attempts": [{"attempt": a["attempt"], "issues": [i["type"] for i in a["issues"]], "repairs": a.get("repairs")} for a in res["attempts"]],
                      "identity": res["identity"], "master": loud, "memory": report["memory"], "load": [report["load_avg_max"], report["load_avg_mean"]],
                      "events": [(e["kind"], e["start"], e["why"]) for e in plan["events"]], "ambience": plan["ambience"], "music": plan["music"],
                      "lines": lines}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
