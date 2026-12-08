"""Original procedural audio for the AI Sound Director: ambience beds, sound effects, foley, character reactions and
music scores, synthesised with numpy (no samples, no downloads, no third-party recordings: every sound is generated
here, so it is original and free to use commercially).

Honesty: these are synthesised approximations (filtered noise, sine/harmonic models, simple physical envelopes). Rain,
wind, thunder, footsteps, fire, water and impacts are convincing at film-mix levels; animal calls, vehicles and city
sounds are simple and recognisable rather than realistic. Music is algorithmic (chord progressions, arpeggios, pads and
drums per mood), not a trained music model. Everything is deterministic for a given seed (cacheable, reproducible).
"""

from __future__ import annotations

import numpy as np

SR = 48000
Audio = np.ndarray  # float32, mono (n,) or stereo (n, 2), range about -1..1


# ------------------------------------------------------------------ DSP helpers
def _rng(seed: int) -> np.random.Generator:
    return np.random.default_rng(seed & 0xFFFFFFFF)


def band(x: np.ndarray, lo: float = 0.0, hi: float = SR / 2, slope: float = 2.0) -> np.ndarray:
    """Band-limit with smooth (Butterworth-like) edges in the frequency domain."""
    n = len(x)
    if n < 4:
        return x
    f = np.fft.rfftfreq(n, 1 / SR)
    g = np.ones_like(f)
    if lo > 0:
        g *= 1 / np.sqrt(1 + (lo / np.maximum(f, 1e-3)) ** (2 * slope))
    if hi < SR / 2:
        g *= 1 / np.sqrt(1 + (f / hi) ** (2 * slope))
    return np.fft.irfft(np.fft.rfft(x) * g, n).astype(np.float32)


def noise(n: int, rng: np.random.Generator, color: str = "white") -> np.ndarray:
    """White, pink (1/f) or brown (1/f²) noise, normalised to RMS 0.25."""
    w = rng.standard_normal(n).astype(np.float32)
    if color != "white" and n > 4:
        f = np.fft.rfftfreq(n, 1 / SR)
        p = {"pink": 0.5, "brown": 1.0}[color]
        s = np.fft.rfft(w) / np.maximum(f, 20.0) ** p
        w = np.fft.irfft(s, n).astype(np.float32)
    return (w / (np.sqrt(np.mean(w**2)) + 1e-9) * 0.25).astype(np.float32)


def env(n: int, attack: float, release: float, hold: float | None = None) -> np.ndarray:
    """Attack (linear) → hold → exponential release; times in seconds."""
    t = np.arange(n) / SR
    a = np.clip(t / max(attack, 1e-4), 0, 1)
    h = hold if hold is not None else attack
    r = np.where(t > h, np.exp(-(t - h) / max(release, 1e-4)), 1.0)
    return (a * r).astype(np.float32)


def fade(x: np.ndarray, fin: float = 0.05, fout: float = 0.05) -> np.ndarray:
    n = len(x)
    g = np.ones(n, np.float32)
    a, b = min(n, int(fin * SR)), min(n, int(fout * SR))
    if a:
        g[:a] = np.linspace(0, 1, a)
    if b:
        g[n - b:] *= np.linspace(1, 0, b)
    return x * (g[:, None] if x.ndim == 2 else g)


def lfo(n: int, rate: float, rng: np.random.Generator, depth: float = 0.5) -> np.ndarray:
    """Slow random-phase modulation in 1-depth..1."""
    t = np.arange(n) / SR
    m = sum(np.sin(2 * np.pi * rate * k * t + rng.uniform(0, 2 * np.pi)) / k for k in (1, 2.3, 3.7))
    m = (m - m.min()) / (np.ptp(m) + 1e-9)
    return (1 - depth + depth * m).astype(np.float32)


def place(buf: np.ndarray, x: np.ndarray, at: float, gain: float = 1.0) -> None:
    """Add ``x`` into ``buf`` starting at ``at`` seconds (clipped to the buffer)."""
    i = int(at * SR)
    if i >= len(buf) or i + len(x) <= 0:
        return
    j0 = max(0, -i)
    seg = x[j0: len(buf) - i] if i >= 0 else x[j0: j0 + len(buf)]
    buf[max(0, i): max(0, i) + len(seg)] += seg * gain


def stereo(left: np.ndarray, right: np.ndarray | None = None) -> np.ndarray:
    return np.stack([left, left if right is None else right], axis=1).astype(np.float32)


def norm(x: np.ndarray, peak: float = 0.9) -> np.ndarray:
    m = float(np.max(np.abs(x))) if x.size else 0.0
    return (x * (peak / m)).astype(np.float32) if m > 1e-9 else x.astype(np.float32)


def _sine(freq: float | np.ndarray, n: int, phase: float = 0.0) -> np.ndarray:
    if np.isscalar(freq):
        return np.sin(2 * np.pi * float(freq) * np.arange(n) / SR + phase).astype(np.float32)
    return np.sin(2 * np.pi * np.cumsum(freq) / SR + phase).astype(np.float32)


# ------------------------------------------------------------------ one-shot effects (mono)
def footstep(rng: np.random.Generator, surface: str = "ground", heavy: float = 1.0) -> np.ndarray:
    n = int(0.22 * SR)
    thump = _sine(70 + 25 * rng.random(), n) * env(n, 0.002, 0.035)
    scuff = band(noise(n, rng), 200, 1800) * env(n, 0.004, 0.05)
    x = 0.9 * thump + 0.7 * scuff
    if surface in ("gravel", "forest", "leaves"):
        x += band(noise(n, rng), 2000, 9000) * env(n, 0.006, 0.07) * (0.5 if surface == "gravel" else 0.35)
    if surface in ("stone", "temple", "room"):
        x += band(noise(n, rng), 1500, 5000) * env(n, 0.001, 0.012) * 0.6
    if surface == "water":
        x += band(noise(n, rng), 600, 3500) * env(n, 0.01, 0.12) * 0.8
    return norm(x * heavy, 0.8 * min(1.0, heavy))


def footsteps(seconds: float, rng: np.random.Generator, pace: float = 0.55, surface: str = "ground") -> np.ndarray:
    """A walk (pace ≈0.55 s) or run (≈0.3 s): alternating feet, slight timing and level variation."""
    buf = np.zeros(int(seconds * SR) + SR, np.float32)
    t, k = 0.05, 0
    while t < seconds - 0.1:
        place(buf, footstep(rng, surface, 1.15 if pace < 0.4 else 1.0), t, 0.85 + 0.15 * (k % 2) + 0.05 * rng.standard_normal())
        t += pace * (1 + 0.06 * rng.standard_normal())
        k += 1
    return buf[: int(seconds * SR)]


def thunder(rng: np.random.Generator, seconds: float = 5.0) -> np.ndarray:
    n = int(seconds * SR)
    crack = band(noise(n, rng), 1500, 7000) * env(n, 0.004, 0.12) * 0.9
    rumble = band(noise(n, rng, "brown"), 25, 160) * env(n, 0.25, seconds / 3.5, hold=0.4)
    rolls = np.ones(n, np.float32)
    for _ in range(4):  # irregular rolling bursts
        at = rng.uniform(0.3, seconds * 0.7)
        rolls += 0.8 * np.exp(-(((np.arange(n) / SR) - at) ** 2) / 0.08)
    return norm(crack + 2.2 * rumble * rolls, 0.95)


def door(rng: np.random.Generator, kind: str = "open") -> np.ndarray:
    n = int(1.3 * SR)
    t = np.arange(n) / SR
    f0 = 210 + 140 * np.sin(np.pi * np.clip(t / 0.9, 0, 1)) + 8 * rng.standard_normal(n).cumsum() / SR * 40
    creak = sum(_sine(f0 * h, n) / h for h in (1, 2, 3, 5)) * (0.6 + 0.4 * (rng.random(n) > 0.55)) * env(n, 0.05, 0.25, hold=0.8)
    creak = band(creak, 300, 4000)
    thud = np.zeros(n, np.float32)
    m = int(0.25 * SR)
    place(thud, _sine(60, m) * env(m, 0.002, 0.06) + band(noise(m, rng), 80, 900) * env(m, 0.002, 0.05), 1.0)
    return norm((0.5 * creak if kind != "knock" else 0) + thud, 0.85)


def knock(rng: np.random.Generator) -> np.ndarray:
    buf = np.zeros(int(1.2 * SR), np.float32)
    m = int(0.12 * SR)
    for i in range(3):
        hit = _sine(180, m) * env(m, 0.001, 0.02) + band(noise(m, rng), 300, 3000) * env(m, 0.001, 0.015)
        place(buf, hit, 0.05 + 0.22 * i, 1.0 - 0.1 * i)
    return norm(buf, 0.85)


def whoosh(rng: np.random.Generator, seconds: float = 0.6) -> np.ndarray:
    n = int(seconds * SR)
    x = noise(n, rng, "pink")
    lo = band(x, 200, 900)
    hi = band(x, 900, 5000)
    t = np.linspace(0, 1, n)
    return norm((lo * (1 - t) + hi * t) * np.sin(np.pi * t) ** 2, 0.8)


def impact(rng: np.random.Generator, metal: bool = False) -> np.ndarray:
    n = int(0.8 * SR)
    f = 90 * np.exp(-np.arange(n) / SR * 8) + 45
    x = _sine(f, n) * env(n, 0.001, 0.12) + band(noise(n, rng), 100, 3000) * env(n, 0.001, 0.04)
    if metal:  # sword clash: inharmonic partials ring
        x += sum(_sine(fr * (1 + 0.01 * rng.standard_normal()), n) * env(n, 0.001, d) for fr, d in
                 ((1730, 0.35), (2690, 0.25), (3810, 0.2), (5230, 0.12))) * 0.35
    return norm(x, 0.95)


def explosion(rng: np.random.Generator, seconds: float = 3.0) -> np.ndarray:
    n = int(seconds * SR)
    boom = _sine(40 * np.exp(-np.arange(n) / SR * 2) + 25, n) * env(n, 0.003, 0.5)
    body = band(noise(n, rng, "brown"), 20, 600) * env(n, 0.01, seconds / 3)
    debris = band(noise(n, rng), 2000, 8000) * env(n, 0.02, 0.6) * (rng.random(n) > 0.97)
    return norm(boom + 1.5 * body + 0.6 * debris, 0.98)


def bird(rng: np.random.Generator) -> np.ndarray:
    buf = np.zeros(int(1.0 * SR), np.float32)
    base = rng.uniform(2500, 4200)
    for i in range(int(rng.integers(2, 5))):
        m = int(rng.uniform(0.05, 0.11) * SR)
        sweep = base * (1 + 0.35 * np.linspace(0, 1, m) ** 0.5 * (1 if i % 2 == 0 else -0.6))
        place(buf, _sine(sweep, m) * np.sin(np.linspace(0, np.pi, m)) ** 2, 0.03 + i * rng.uniform(0.11, 0.17))
    return norm(buf, 0.6)


def bark(rng: np.random.Generator) -> np.ndarray:
    buf = np.zeros(int(0.9 * SR), np.float32)
    for i in range(2):
        m = int(0.16 * SR)
        f0 = 420 * (1 - 0.3 * np.linspace(0, 1, m))
        x = sum(_sine(f0 * h, m) / h for h in range(1, 8)) + 0.4 * band(noise(m, rng), 400, 3000)
        place(buf, band(x, 250, 3500) * env(m, 0.005, 0.05, hold=0.06), 0.05 + 0.35 * i)
    return norm(buf, 0.8)


def horse(rng: np.random.Generator, seconds: float = 2.0) -> np.ndarray:
    """Hoofbeats at a trot (two-beat rhythm on hard ground)."""
    buf = np.zeros(int(seconds * SR), np.float32)
    t = 0.05
    while t < seconds - 0.1:
        for d in (0.0, 0.09):
            m = int(0.08 * SR)
            place(buf, _sine(140, m) * env(m, 0.001, 0.02) + band(noise(m, rng), 500, 4000) * env(m, 0.001, 0.015), t + d)
        t += 0.38
    return norm(buf, 0.8)


def engine(rng: np.random.Generator, seconds: float = 4.0, passby: bool = True) -> np.ndarray:
    n = int(seconds * SR)
    t = np.arange(n) / SR
    f0 = 32 * (1 + 0.04 * np.sin(2 * np.pi * 0.7 * t)) * (1 + (0.12 * np.tanh((t - seconds / 2) * 2) if passby else 0))
    x = sum(_sine(f0 * h, n) / h**0.8 for h in range(1, 12)) + 0.5 * band(noise(n, rng, "pink"), 80, 1500)
    g = np.exp(-(((t - seconds / 2) / (seconds / 3.5)) ** 2)) if passby else np.ones(n)
    return norm(band(x, 30, 3000) * g, 0.85)


def horn(rng: np.random.Generator) -> np.ndarray:
    m = int(0.45 * SR)
    x = sum(np.sign(_sine(f, m)) * 0.3 for f in (392, 494))
    return norm(band(x, 300, 3000) * env(m, 0.01, 0.05, hold=0.38), 0.6)


def breath(rng: np.random.Generator, kind: str = "gasp") -> np.ndarray:
    """Character reaction: a gasp (fast inhale), sigh (slow exhale) or heavy breathing (run)."""
    if kind == "heavy":
        buf = np.zeros(int(2.4 * SR), np.float32)
        for i in range(4):
            m = int(0.32 * SR)
            place(buf, band(noise(m, rng), 500, 2500) * np.sin(np.linspace(0, np.pi, m)) ** 2, 0.05 + 0.58 * i, 0.8)
        return norm(buf, 0.45)
    secs = 0.35 if kind == "gasp" else 1.2
    m = int(secs * SR)
    shape = np.linspace(0, 1, m) ** (0.4 if kind == "gasp" else 2.0)
    shape = shape[::-1] if kind == "sigh" else shape
    x = band(noise(m, rng), 400 if kind == "gasp" else 250, 3000 if kind == "gasp" else 1800) * shape * np.sin(np.linspace(0, np.pi, m))
    return norm(x, 0.5)


def heartbeat(rng: np.random.Generator, seconds: float = 4.0, bpm: float = 70) -> np.ndarray:
    buf = np.zeros(int(seconds * SR), np.float32)
    t = 0.05
    while t < seconds - 0.3:
        for d, g in ((0.0, 1.0), (0.22, 0.7)):
            m = int(0.15 * SR)
            place(buf, _sine(48, m) * env(m, 0.004, 0.04), t + d, g)
        t += 60 / bpm
    return norm(band(buf, 20, 200), 0.9)


def sting(rng: np.random.Generator, seconds: float = 2.5) -> np.ndarray:
    """Horror sting: a dissonant cluster swelling fast, then cut."""
    n = int(seconds * SR)
    t = np.arange(n) / SR
    x = sum(_sine(f * (1 + 0.003 * np.sin(2 * np.pi * 5.5 * t)), n) for f in (233.1, 246.9, 349.2, 370.0, 493.9))
    x = x + 0.4 * band(noise(n, rng), 3000, 9000)
    g = np.clip(t / (seconds * 0.8), 0, 1) ** 2 * (t < seconds * 0.92)
    return norm(x * g, 0.8)


ONE_SHOTS = {
    "footstep": lambda r: footstep(r), "thunder": thunder, "door": door, "door_open": door, "knock": knock, "whoosh": whoosh,
    "impact": impact, "sword": lambda r: impact(r, metal=True), "explosion": explosion, "bird": bird, "dog": bark,
    "horse": horse, "vehicle": engine, "horn": horn, "gasp": lambda r: breath(r, "gasp"), "sigh": lambda r: breath(r, "sigh"),
    "breathing": lambda r: breath(r, "heavy"), "heartbeat": heartbeat, "sting": sting,
}


def one_shot(kind: str, seed: int) -> np.ndarray:
    if kind not in ONE_SHOTS:
        raise ValueError(f"unknown sound effect {kind!r}")
    return ONE_SHOTS[kind](_rng(seed))


# ------------------------------------------------------------------ ambience beds (stereo, loopable over any length)
def ambience(kind: str, seconds: float, seed: int) -> np.ndarray:
    """A stereo environmental bed. L and R use different noise for width."""
    n = max(1, int(seconds * SR))
    rl, rr = _rng(seed), _rng(seed + 7919)
    out = []
    for rng in (rl, rr):
        out.append(_bed(kind, n, rng))
    return norm(stereo(out[0], out[1]), 0.5)


def _bed(kind: str, n: int, rng: np.random.Generator) -> np.ndarray:
    if kind == "rain":
        hiss = band(noise(n, rng, "pink"), 700, 9000) * 0.8
        drops = band((rng.random(n) > 0.9985).astype(np.float32) * rng.uniform(0.3, 1.0, n).astype(np.float32), 2000, 9000) * 3
        roof = band(noise(n, rng, "brown"), 60, 400) * 0.35
        return hiss + drops + roof
    if kind == "wind":
        m = lfo(n, 0.07, rng, 0.75)
        lo = band(noise(n, rng, "brown"), 80, 600) * m
        whistle = band(noise(n, rng), 700, 1600) * lfo(n, 0.11, rng, 0.9) ** 3 * 0.25
        return lo * 1.3 + whistle
    if kind in ("forest", "jungle"):
        leaves = band(noise(n, rng, "pink"), 1500, 7000) * lfo(n, 0.15, rng, 0.6) * 0.35
        buf = leaves.copy()
        t = rng.uniform(0.2, 2.0)
        while t < n / SR - 1:
            place(buf, bird(rng), t, rng.uniform(0.25, 0.6))
            t += rng.uniform(1.2, 4.0)
        return buf
    if kind == "night":
        buf = band(noise(n, rng, "brown"), 40, 300) * 0.4
        tt = np.arange(n) / SR
        chirp = _sine(4400 + 200 * rng.random(), n) * (np.mod(tt * 16, 1) < 0.45) * (np.mod(tt + rng.random(), 1.3) < 0.6)
        return buf + 0.12 * chirp
    if kind in ("water", "river"):
        flow = band(noise(n, rng), 400, 3000) * lfo(n, 2.5, rng, 0.5) * 0.6
        return flow + band(noise(n, rng, "brown"), 50, 300) * 0.5
    if kind == "ocean":
        return band(noise(n, rng, "pink"), 100, 4000) * (0.25 + 0.75 * (0.5 + 0.5 * np.sin(2 * np.pi * np.arange(n) / SR / 7)) ** 2)
    if kind == "fire":
        roar = band(noise(n, rng, "brown"), 40, 400) * 0.6
        cr = (rng.random(n) > 0.9993).astype(np.float32) * rng.uniform(0.5, 1, n).astype(np.float32)
        return roar + band(cr, 1500, 8000) * 4
    if kind == "city":
        hum = band(noise(n, rng, "brown"), 40, 500) * 0.8
        buf = hum.copy()
        t = rng.uniform(2, 6)
        while t < n / SR - 1:
            place(buf, horn(rng), t, rng.uniform(0.1, 0.25))
            t += rng.uniform(5, 12)
        return buf
    if kind == "temple":
        hum = band(noise(n, rng, "brown"), 60, 350) * 0.5
        bell = _sine(523.25, n) * np.exp(-np.mod(np.arange(n) / SR, 9.0) * 0.7) * 0.15
        return hum + bell
    if kind == "cave":
        buf = band(noise(n, rng, "brown"), 30, 250) * 0.5
        t = rng.uniform(0.5, 2)
        while t < n / SR - 0.5:
            m = int(0.25 * SR)
            place(buf, _sine(1100 * (1 + 0.5 * np.linspace(0, 1, m)), m) * env(m, 0.001, 0.04), t, 0.3)
            t += rng.uniform(1.5, 3.5)
        return buf
    if kind == "horror":
        tt = np.arange(n) / SR
        drone = sum(_sine(f * (1 + 0.004 * np.sin(2 * np.pi * 0.13 * tt)), n) for f in (55, 58.3, 82.4)) * 0.25
        return drone + band(noise(n, rng, "brown"), 30, 200) * 0.4 * lfo(n, 0.05, rng)
    if kind == "magic":
        tt = np.arange(n) / SR
        sh = sum(_sine(f, n) * (0.5 + 0.5 * np.sin(2 * np.pi * r * tt + rng.uniform(0, 6))) for f, r in
                 ((880, 0.25), (1318.5, 0.17), (1760, 0.31))) * 0.08
        return sh + band(noise(n, rng, "brown"), 50, 400) * 0.3
    # room tone (default)
    return band(noise(n, rng, "brown"), 40, 300) * 0.3


AMBIENCE_KINDS = ("rain", "wind", "forest", "night", "water", "ocean", "fire", "city", "temple", "cave", "horror", "magic", "room")


# ------------------------------------------------------------------ music (algorithmic score)
NOTE = {n: i for i, n in enumerate(["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"])}
MAJOR, MINOR = (0, 2, 4, 5, 7, 9, 11), (0, 2, 3, 5, 7, 8, 10)
# mood → key, scale, bpm, chord degrees (scale steps), layers
MOODS: dict[str, dict] = {
    "calm": {"key": "F", "scale": MAJOR, "bpm": 70, "prog": (0, 5, 3, 4), "layers": ("pad", "arp")},
    "happy": {"key": "G", "scale": MAJOR, "bpm": 112, "prog": (0, 4, 5, 3), "layers": ("pad", "arp", "bass", "drums")},
    "sad": {"key": "D", "scale": MINOR, "bpm": 62, "prog": (0, 5, 2, 6), "layers": ("strings", "piano")},
    "romance": {"key": "A#", "scale": MAJOR, "bpm": 72, "prog": (0, 5, 1, 4), "layers": ("strings", "piano")},
    "suspense": {"key": "C#", "scale": MINOR, "bpm": 84, "prog": (0, 0, 5, 1), "layers": ("drone", "pulse")},
    "horror": {"key": "C", "scale": MINOR, "bpm": 60, "prog": (0, 1, 0, 6), "layers": ("drone", "cluster")},
    "action": {"key": "E", "scale": MINOR, "bpm": 140, "prog": (0, 5, 6, 4), "layers": ("strings", "bass", "drums", "pulse")},
    "wonder": {"key": "D", "scale": MAJOR, "bpm": 76, "prog": (0, 4, 5, 3), "layers": ("pad", "bells")},
    "epic": {"key": "C", "scale": MINOR, "bpm": 96, "prog": (0, 5, 2, 6), "layers": ("strings", "bass", "drums")},
    "opening": {"key": "D", "scale": MINOR, "bpm": 88, "prog": (0, 5, 2, 6), "layers": ("strings", "bells", "drums")},
    "ending": {"key": "F", "scale": MAJOR, "bpm": 68, "prog": (0, 3, 5, 4), "layers": ("strings", "piano")},
}


def _freq(midi: float) -> float:
    return 440.0 * 2 ** ((midi - 69) / 12)


def _chord(key: str, scale: tuple[int, ...], degree: int, octave: int = 4) -> list[int]:
    root = 12 * (octave + 1) + NOTE[key]
    return [root + scale[(degree + k) % 7] + 12 * ((degree + k) // 7) for k in (0, 2, 4)]


def _tone(f: float, n: int, harmonics: tuple[float, ...], decay: float | None, attack: float = 0.01) -> np.ndarray:
    x = sum(_sine(f * (i + 1), n) * a for i, a in enumerate(harmonics) if f * (i + 1) < SR / 2.2)
    e = env(n, attack, decay) if decay else env(n, attack, 10.0, hold=n / SR)
    return (x * e).astype(np.float32)


def music(mood: str, seconds: float, seed: int, intensity: float = 1.0) -> np.ndarray:
    """An original score cue for ``mood`` (see MOODS), stereo, with 1 s fades. ``intensity`` 0..1 scales the drums."""
    m = MOODS.get(mood) or MOODS["calm"]
    rng = _rng(seed)
    n = max(1, int(seconds * SR))
    L, R = np.zeros(n + SR * 3, np.float32), np.zeros(n + SR * 3, np.float32)
    # each seed is its own variation of the mood: key, tempo and where the progression starts
    beat = 60 / (m["bpm"] * float(rng.uniform(0.94, 1.06)))
    bar = 4 * beat
    key, scale, shift = m["key"], m["scale"], int(rng.choice([0, 2, -3, 5, -2, 3]))
    t, i = 0.0, int(rng.integers(len(m["prog"])))
    while t < seconds:
        chord = [x + shift for x in _chord(key, scale, m["prog"][i % len(m["prog"])])]
        _bar(L, R, m, chord, t, bar, beat, rng, intensity)
        t += bar
        i += 1
    mix = stereo(L[:n], R[:n])
    mix = np.stack([band(mix[:, 0], 30, 9000), band(mix[:, 1], 30, 9000)], axis=1)
    return fade(norm(mix, 0.7), 1.0, 1.5)


def _bar(L: np.ndarray, R: np.ndarray, m: dict, chord: list[int], t: float, bar: float, beat: float,
         rng: np.random.Generator, intensity: float) -> None:
    lay = m["layers"]
    nb = int(bar * SR) + int(0.8 * SR)
    if "pad" in lay or "strings" in lay:
        soft = "strings" in lay
        for k, note in enumerate(chord):
            x = _tone(_freq(note), nb, (1, 0.5, 0.33, 0.25, 0.2) if soft else (1, 0.3, 0.1), None, attack=0.4 if soft else 0.8)
            x *= env(nb, 0.4, 0.3, hold=bar) * 0.11
            pan = (k - 1) * 0.35
            place(L, x, t, 1 - max(0, pan))
            place(R, x, t, 1 + min(0, pan))
    if "drone" in lay:
        x = _tone(_freq(chord[0] - 24), nb, (1, 0.6, 0.3, 0.2), None, attack=1.0) * 0.2 * env(nb, 1.0, 0.5, hold=bar)
        place(L, x, t)
        place(R, x, t)
    if "cluster" in lay and rng.random() < 0.5:
        nn = int(beat * 2 * SR)
        x = sum(_tone(_freq(chord[0] + d), nn, (1, 0.2), None, attack=0.6) for d in (11, 13, 18)) * 0.05
        place(L, x, t + beat * 2)
        place(R, x * 0.8, t + beat * 2)
    if "arp" in lay or "bells" in lay or "piano" in lay:
        step = beat / (2 if "arp" in lay else 1)
        notes = chord + [chord[1] + 12]
        k, tt = 0, t
        while tt < t + bar - 1e-6:
            note = notes[k % len(notes)] + (12 if "bells" in lay else 0)
            if "piano" in lay and rng.random() < 0.25:
                tt += step
                k += 1
                continue
            nn = int(1.4 * SR)
            x = _tone(_freq(note), nn, (1, 0.4, 0.2, 0.1) if "bells" not in lay else (1, 0, 0.5, 0, 0.25), 0.5 if "bells" not in lay else 0.9)
            g = 0.09 if "piano" in lay else 0.07
            pan = 0.3 * np.sin(k)
            place(L, x * g, tt, 1 - max(0, pan))
            place(R, x * g, tt, 1 + min(0, pan))
            tt += step
            k += 1
    if "bass" in lay:
        for b in range(4 if "drums" in lay else 2):
            nn = int(beat * 0.95 * SR)
            x = _tone(_freq(chord[0] - 12), nn, (1, 0.5, 0.25), 0.25) * 0.22
            place(L, x, t + b * beat * (1 if "drums" in lay else 2))
            place(R, x, t + b * beat * (1 if "drums" in lay else 2))
    if "pulse" in lay:
        for b in range(8):
            nn = int(beat * 0.4 * SR)
            x = _tone(_freq(chord[0] - 12), nn, (1, 0.7, 0.5, 0.3), 0.06) * 0.12
            place(L, x, t + b * beat / 2)
            place(R, x, t + b * beat / 2)
    if "drums" in lay and intensity > 0:
        for b in range(4):
            kk = int(0.3 * SR)
            kick = _sine(50 + 90 * np.exp(-np.arange(kk) / SR * 30), kk) * env(kk, 0.001, 0.12) * 0.45 * intensity
            place(L, kick, t + b * beat)
            place(R, kick, t + b * beat)
            if b % 2 == 1:
                sn = band(noise(kk, rng), 800, 7000) * env(kk, 0.001, 0.07) * 0.25 * intensity
                place(L, sn, t + b * beat, 0.9)
                place(R, sn, t + b * beat, 1.1)
            hat = band(noise(int(0.05 * SR), rng), 6000, 12000) * env(int(0.05 * SR), 0.001, 0.015) * 0.12 * intensity
            for h in (0, 0.5):
                place(L, hat, t + (b + h) * beat, 1.1)
                place(R, hat, t + (b + h) * beat, 0.9)
