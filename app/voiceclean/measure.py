"""Audio quality measurements for voice references (numpy only, so they work without the cleaner service).

Every number here is measured from the samples; nothing is a "quality score". Labels that are estimates say so.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np

SR = 16000
FRAME = 480  # 30 ms at 16 kHz


def load(path: Path, sr: int = SR) -> np.ndarray:
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-vn", "-ac", "1", "-ar", str(sr), "-f", "f32le", "-"],
                         capture_output=True, check=True, timeout=900).stdout
    return np.frombuffer(raw, dtype=np.float32).copy()


def db(x: np.ndarray) -> float:
    if not x.size:
        return -120.0
    r = float(np.sqrt(np.mean(np.square(x, dtype=np.float64))))
    return round(20 * np.log10(r), 1) if r > 1e-9 else -120.0


def frames_db(x: np.ndarray) -> np.ndarray:
    n = len(x) // FRAME
    if n == 0:
        return np.array([-120.0])
    f = x[: n * FRAME].reshape(n, FRAME).astype(np.float64)
    r = np.sqrt(np.mean(f * f, axis=1))
    return 20 * np.log10(np.maximum(r, 1e-6))


def energy_vad(x: np.ndarray, min_speech: float = 0.25, min_gap: float = 0.3) -> list[dict]:
    """Fallback speech detection (no model): frames 12 dB above the noise floor, merged. Less reliable in noise."""
    e = frames_db(x)
    floor = float(np.percentile(e, 10))
    on = e > max(floor + 12, -55)
    segs: list[list[float]] = []
    t = FRAME / SR
    for i, v in enumerate(on):
        if v:
            if segs and i * t - segs[-1][1] <= min_gap:
                segs[-1][1] = (i + 1) * t
            else:
                segs.append([i * t, (i + 1) * t])
    return [{"start": round(a, 3), "end": round(b, 3)} for a, b in segs if b - a >= min_speech]


def _mask(n: int, segs: list[dict]) -> np.ndarray:
    m = np.zeros(n, dtype=bool)
    for s in segs:
        m[int(s["start"] * SR): int(s["end"] * SR)] = True
    return m


def flatness(x: np.ndarray) -> float:
    """Spectral flatness of the signal (0 = tonal like music/hum, 1 = noise-like). Mean over 64 ms frames."""
    n = 1024
    if len(x) < n:
        return 1.0
    k = (len(x) // n) * n
    f = x[:k].reshape(-1, n) * np.hanning(n)
    p = np.abs(np.fft.rfft(f, axis=1)) ** 2 + 1e-12
    loud = 10 * np.log10(p.mean(axis=1)) > -70
    if not loud.any():
        return 1.0
    p = p[loud]
    return round(float(np.mean(np.exp(np.mean(np.log(p), axis=1)) / np.mean(p, axis=1))), 3)


def echo_decay_ms(x: np.ndarray, segs: list[dict]) -> float | None:
    """Approximate: median time for the level to fall 20 dB after speech ends (long decay suggests room echo)."""
    e = frames_db(x)
    t = FRAME / SR
    out = []
    for s in segs:
        i = int(s["end"] / t)
        if i < 3 or i + 3 >= len(e):
            continue
        ref = float(np.max(e[i - 3: i]))
        tail = e[i: i + int(0.8 / t)]
        below = np.nonzero(tail < ref - 20)[0]
        if len(below):
            out.append(below[0] * t * 1000)
    return round(float(np.median(out)), 0) if out else None


def inspect(path: Path, segs: list[dict] | None = None) -> dict:
    """Measured facts about a recording. ``segs`` = speech segments (from Silero VAD when available)."""
    x = load(path)
    dur = len(x) / SR
    vad = "silero" if segs is not None else "energy (no model)"
    segs = segs if segs is not None else energy_vad(x)
    m = _mask(len(x), segs)
    speech, pause = x[m], x[~m]
    clip = np.abs(x) >= 0.999
    runs = int(np.sum(clip[1:] & clip[:-1]))
    speech_s = float(m.sum()) / SR
    sp_db = db(speech)
    # background level = median level of 30 ms frames that lie fully in pauses (robust to speech edges the VAD missed)
    n = len(x) // FRAME
    pf = ~m[: n * FRAME].reshape(n, FRAME).any(axis=1) if n else np.zeros(0, dtype=bool)
    pa_db = round(float(np.median(frames_db(x)[pf])), 1) if pf.sum() >= 8 else db(pause)
    levels = [db(x[int(s["start"] * SR): int(s["end"] * SR)]) for s in segs if s["end"] - s["start"] >= 1]
    pause_flat = flatness(pause) if len(pause) > SR // 2 else None
    out = {
        "duration": round(dur, 2), "speech_seconds": round(speech_s, 2), "speech_segments": len(segs), "vad": vad,
        "silence_seconds": round(dur - speech_s, 2), "peak_db": db(np.array([np.max(np.abs(x))])) if len(x) else -120.0,
        "speech_db": sp_db, "pause_db": pa_db, "snr_db": round(sp_db - pa_db, 1) if len(pause) > SR // 4 else None,
        "clipped_samples": int(clip.sum()), "clipped_runs": runs,
        "pause_flatness": pause_flat,
        "echo_decay_ms": echo_decay_ms(x, segs),
        "speech_level_spread_db": round(float(np.std(levels)), 1) if len(levels) >= 2 else None,
        "segments": segs,
    }
    out["warnings"] = warnings(out)
    return out


def warnings(m: dict) -> list[str]:
    w = []
    if m["speech_seconds"] < 5:
        w.append(f"only {m['speech_seconds']} s of speech: record at least 10-30 s")
    if m["snr_db"] is not None and m["snr_db"] < 20:
        w.append(f"background is loud: speech only {m['snr_db']} dB above the pauses")
    if m["pause_flatness"] is not None and m["pause_flatness"] < 0.15 and m["pause_db"] > -55:
        w.append("tonal sound in the pauses (likely background music or hum)")
    if m["clipped_runs"] > 10:
        w.append(f"clipping: {m['clipped_runs']} clipped sample pairs (distorted peaks)")
    if m["echo_decay_ms"] and m["echo_decay_ms"] > 250:
        w.append(f"possible room echo: the level takes ~{m['echo_decay_ms']:.0f} ms to fall 20 dB after speech")
    if m["speech_level_spread_db"] and m["speech_level_spread_db"] > 8:
        w.append(f"speech level varies a lot between segments ({m['speech_level_spread_db']} dB)")
    return w


def interference(m: dict) -> dict:
    """What the measurements suggest (used by the automatic mode)."""
    noisy = (m["snr_db"] is not None and m["snr_db"] < 25) or m["pause_db"] > -50
    tonal = m["pause_flatness"] is not None and m["pause_flatness"] < 0.15 and m["pause_db"] > -60
    return {"noise": bool(noisy), "music_suspected": bool(tonal or (noisy and m["pause_db"] > -45)),
            "clean": bool(not noisy and not tonal and m["clipped_runs"] <= 10)}
