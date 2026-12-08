"""Multitrack scene mixer: renders the independent stems of a sound plan (dialogue, narration, music, ambience, sfx,
foley; opening/ending at movie level) and mixes them with automatic balancing, dialogue ducking, equal-power stereo
positioning, fades at scene boundaries, a light dialogue clean-up (80 Hz high-pass) and a peak limiter (clipping
prevention). Loudness (EBU R128) is normalised once for the whole movie by the assembly, and for exports here.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np

from . import synth
from .plan import TRACKS

SR = synth.SR
CEILING_DB = -1.5
BED_FADE = 0.5
VOICE_THRESHOLD_DB = -45.0


def db(x: float) -> float:
    return float(20 * np.log10(max(x, 1e-9)))


def gain(d: float) -> float:
    return float(10 ** (d / 20))


def load(path: Path) -> np.ndarray:
    """Any audio file → 48 kHz mono float32."""
    p = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-i", str(path), "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"],
                       capture_output=True, check=True, timeout=300)
    return np.frombuffer(p.stdout, dtype=np.float32).copy()


def write(x: np.ndarray, out: Path) -> None:
    """Stereo (n, 2) or mono float → 48 kHz 16-bit WAV."""
    ch = 2 if x.ndim == 2 else 1
    tmp = out.with_suffix(".part.wav")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(SR), "-ac", str(ch), "-i", "-", "-c:a", "pcm_s16le", str(tmp)],
                   input=np.ascontiguousarray(x, dtype=np.float32).tobytes(), check=True, capture_output=True, timeout=300)
    tmp.replace(out)


def pan(x: np.ndarray, p: float) -> np.ndarray:
    """Equal-power pan of a mono signal (-1 left … +1 right)."""
    a = (np.clip(p, -1, 1) + 1) * np.pi / 4
    return np.stack([x * np.cos(a), x * np.sin(a)], axis=1).astype(np.float32)


def _add(buf: np.ndarray, x: np.ndarray, at: float) -> None:
    i = int(round(at * SR))
    if i >= len(buf):
        return
    seg = x[: len(buf) - i]
    buf[i: i + len(seg)] += seg


SPEECH_TARGET_DB = -20.0  # RMS of the spoken part of each line, so different voices (clones, designs, Edge) match
SPEECH_MAX_BOOST_DB = 15.0


def speech_rms_db(x: np.ndarray) -> float:
    """RMS of the louder (spoken) 10 ms frames only, so pauses inside a line do not lower the measure."""
    hop = SR // 100
    k = len(x) // hop
    if k < 5:
        return db(float(np.sqrt(np.mean(x**2))) if x.size else 0.0)
    fr = np.sqrt(np.mean(x[: k * hop].reshape(k, hop) ** 2, axis=1))
    loud = fr[fr >= np.percentile(fr, 50)]
    return db(float(np.sqrt(np.mean(loud**2))))


def level(x: np.ndarray, target_db: float = SPEECH_TARGET_DB) -> np.ndarray:
    """Dialogue levelling: bring a line to the target speech level (boost capped; peaks are handled by the limiter)."""
    if not x.size or float(np.abs(x).max()) < 1e-6:
        return x
    g = min(SPEECH_MAX_BOOST_DB, target_db - speech_rms_db(x))
    return (x * gain(g)).astype(np.float32)


def render_stems(plan: dict, speech: list[Path], seconds: float, cache: dict | None = None) -> dict[str, np.ndarray]:
    """One stereo array per track, all ``seconds`` long. ``speech``: the audio file of each dialogue entry, in order."""
    n = int(round(seconds * SR))
    stems = {t: np.zeros((n, 2), np.float32) for t in TRACKS}
    for d, f in zip(plan["dialogue"], speech, strict=True):
        x = level(synth.band(load(f), 80))  # light clean-up (rumble below 80 Hz) and one speech level for every voice
        _add(stems[d["track"]], pan(x, d.get("pan", 0.0)), d["start"])
    m = plan.get("music") or {}
    if m.get("mood") and m.get("mood") != "none":
        key = ("music", m["mood"], m["seed"], round(seconds, 3), m.get("intensity", 0.6))
        mus = (cache or {}).get(key)
        if mus is None:
            mus = synth.music(m["mood"], seconds, int(m["seed"]), float(m.get("intensity", 0.6)))
            if cache is not None:
                cache[key] = mus
        stems["music"][: len(mus)] += mus[:n]
    for k, layer in enumerate(plan.get("ambience") or []):
        if layer.get("mute"):
            continue
        a = synth.ambience(layer["kind"], seconds, int(plan.get("ambience_seed", 1)) + k)
        stems["ambience"][: len(a)] += a[:n] * gain(float(layer.get("gain_db", 0.0)))
    for e in plan.get("events") or []:
        if e.get("mute"):
            continue
        rng = synth._rng(int(e["seed"]))
        if e["kind"] in ("footsteps", "running"):
            surface = next((lay["kind"] for lay in plan.get("ambience") or [] if lay["kind"] in ("forest", "temple", "water", "city")), "ground")
            surface = {"forest": "leaves", "temple": "stone", "city": "stone"}.get(surface, surface)
            x = synth.footsteps(float(e.get("duration") or 2.0), rng, 0.3 if e["kind"] == "running" else 0.55, surface)
        else:
            x = synth.one_shot(e["kind"], int(e["seed"]))
            if e.get("duration"):
                x = x[: int(float(e["duration"]) * SR)]
        _add(stems[e["track"]], pan(x * gain(float(e.get("gain_db", 0.0))), float(e.get("pan", 0.0))), float(e["start"]))
    for t in ("music", "ambience"):
        stems[t] = synth.fade(stems[t], BED_FADE, BED_FADE)  # scene audio transitions
    return stems


def voice_activity(voice: np.ndarray, attack: float = 0.05, release: float = 0.5) -> np.ndarray:
    """0..1 per sample: how much someone is speaking (smoothed so beds do not pump)."""
    mono = voice.mean(axis=1) if voice.ndim == 2 else voice
    hop = SR // 100
    frames = len(mono) // hop + 1
    pad = np.zeros(frames * hop, np.float32)
    pad[: len(mono)] = mono
    rms = np.sqrt(np.mean(pad.reshape(frames, hop) ** 2, axis=1) + 1e-12)
    on = (20 * np.log10(rms) > VOICE_THRESHOLD_DB).astype(np.float32)
    a, r = np.exp(-1 / (attack * 100)), np.exp(-1 / (release * 100))
    sm = np.zeros(frames, np.float32)
    v = 0.0
    for i, x in enumerate(on):
        v = a * v + (1 - a) * x if x > v else r * v + (1 - r) * x
        sm[i] = v
    return np.repeat(sm, hop)[: len(mono)]


def limit(x: np.ndarray, ceiling_db: float = CEILING_DB, release: float = 0.08) -> tuple[np.ndarray, float]:
    """Peak limiter (1 ms blocks, 5 ms look-ahead, smooth release). Returns (limited, max gain reduction dB)."""
    c = gain(ceiling_db)
    peak = np.abs(x).max(axis=1) if x.ndim == 2 else np.abs(x)
    hop = SR // 1000
    frames = len(peak) // hop + 1
    pk = np.zeros(frames * hop, np.float32)
    pk[: len(peak)] = peak
    blk = pk.reshape(frames, hop).max(axis=1)
    blk = np.maximum.reduce([np.roll(blk, -k) for k in range(6)])  # look-ahead
    need = np.minimum(1.0, c / np.maximum(blk, 1e-9))
    r = np.exp(-1 / (release * 1000))
    g = np.ones(frames, np.float32)
    v = 1.0
    for i, t in enumerate(need):
        v = t if t < v else r * v + (1 - r) * t
        g[i] = v
    gs = np.repeat(g, hop)[: len(peak)]
    y = x * (gs[:, None] if x.ndim == 2 else gs)
    return np.clip(y, -c, c).astype(np.float32), round(db(float(g.min())), 2)


def mix(stems: dict[str, np.ndarray], plan: dict) -> tuple[np.ndarray, dict]:
    """Balance, duck and limit. Returns the stereo mix and what was applied."""
    tr = plan["tracks"]
    solo = [t for t, v in tr.items() if v.get("solo")]
    act = voice_activity(stems["dialogue"] + stems["narration"])
    out = np.zeros_like(stems["dialogue"])
    applied: dict = {"gains_db": {}, "ducked": {}}
    for t, x in stems.items():
        v = tr.get(t) or {}
        if v.get("mute") or (solo and t not in solo):
            continue
        g = gain(float(v.get("gain_db", 0.0)))
        d = float((plan.get("duck_db") or {}).get(t, 0.0))
        if d:
            out += x * g * (10 ** (d * act / 20))[:, None]
            applied["ducked"][t] = d
        else:
            out += x * g
        applied["gains_db"][t] = float(v.get("gain_db", 0.0))
    y, gr = limit(out)
    applied["limiter_gain_reduction_db"] = gr
    applied["solo"] = solo
    return y, applied


def measure(x: np.ndarray) -> dict:
    mono = x.mean(axis=1) if x.ndim == 2 else x
    return {"peak_db": round(db(float(np.abs(x).max()) if x.size else 0.0), 2), "rms_db": round(db(float(np.sqrt(np.mean(mono**2)))) if x.size else -180, 2),
            "clipped": int(np.sum(np.abs(x) >= 0.999))}


def rms_db(x: np.ndarray, a: float, b: float) -> float:
    seg = x[int(a * SR): int(b * SR)]
    if not seg.size:
        return -180.0
    mono = seg.mean(axis=1) if seg.ndim == 2 else seg
    return round(db(float(np.sqrt(np.mean(mono**2)))), 2)


def loudnorm(src: Path, out: Path, lufs: float = -16.0, tp: float = -1.5) -> None:
    """EBU R128 loudness normalisation of an exported mix (ffmpeg loudnorm, 48 kHz)."""
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(src), "-af", f"loudnorm=I={lufs}:TP={tp}:LRA=11", "-ar", str(SR),
                    "-c:a", "pcm_s16le", str(out)], check=True, capture_output=True, timeout=600)


def loudness(src: Path) -> dict:
    """Integrated loudness (LUFS), loudness range and true peak (dBTP) of a file (ffmpeg ebur128)."""
    import re

    p = subprocess.run(["ffmpeg", "-v", "info", "-nostdin", "-i", str(src), "-af", "ebur128=peak=true", "-f", "null", "-"],
                       capture_output=True, text=True, timeout=600)
    tail = p.stderr[p.stderr.rfind("Summary:"):]

    def num(key: str) -> float | None:
        m = re.search(key + r":\s+(-?[0-9.]+|-inf)", tail)
        return float(m.group(1)) if m and m.group(1) != "-inf" else None

    return {"lufs": num("I"), "lra": num("LRA"), "true_peak_db": num("Peak")}


def waveform(src: Path, out: Path, color: str = "0x6366f1") -> None:
    try:
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(src), "-filter_complex",
                        f"aformat=channel_layouts=mono,showwavespic=s=900x80:colors={color}", "-frames:v", "1", str(out)],
                       check=True, capture_output=True, timeout=120)
    except (subprocess.SubprocessError, OSError):
        pass
