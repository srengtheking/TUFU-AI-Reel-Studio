"""Built-in background music, synthesised locally with FFmpeg (no samples, no third-party recordings).

Tracks are simple chord-pad / pulse loops generated on first use and stored as library assets with
``origin=builtin:music:<id>`` and licence "CC0 (generated locally by TUFU)". They are deliberately
plain beds meant to sit under narration; users can upload their own licensed music instead.
"""

from __future__ import annotations

import subprocess
import uuid

from .assets import ingest_file
from .config import Settings
from .repository import AssetRepo

LOOP = 32  # seconds; 2 x 16 s chord cycle, loops seamlessly

# Chord cycle (4 s each): C, Am, F, G  /  Am, F, C, G  (frequencies in Hz)
_POP = [
    (261.63, 329.63, 392.0),
    (220.0, 261.63, 329.63),
    (174.61, 220.0, 261.63),
    (196.0, 246.94, 293.66),
]
_MINOR = [
    (220.0, 261.63, 329.63),
    (174.61, 220.0, 261.63),
    (261.63, 329.63, 392.0),
    (196.0, 246.94, 293.66),
]


def _pad(
    chords: list[tuple[float, ...]],
    octave: float = 1.0,
    attack: float = 2.5,
    gain: float = 0.12,
) -> str:
    """Expression: one chord per 4 s with a soft attack/decay envelope."""
    env = f"(1-exp(-{attack}*mod(t,4)))*exp(-0.18*mod(t,4))"
    terms = []
    for k, ch in enumerate(chords):
        tone = "+".join(f"sin(2*PI*{f * octave:.2f}*t)" for f in ch)
        terms.append(f"between(mod(t,16),{4 * k},{4 * k + 3.9999})*({tone})")
    return f"{gain}*{env}*({'+'.join(terms)})"


def _bass(chords: list[tuple[float, ...]], gain: float = 0.22) -> str:
    terms = [
        f"between(mod(t,16),{4 * k},{4 * k + 3.9999})*sin(2*PI*{ch[0] / 2:.2f}*t)"
        for k, ch in enumerate(chords)
    ]
    return f"{gain}*exp(-6*mod(t,0.5))*({'+'.join(terms)})"


KICK = "0.5*sin(2*PI*(50+90*exp(-30*mod(t,0.5)))*mod(t,0.5))*exp(-9*mod(t,0.5))"
HAT = "0.05*(2*random(0)-1)*exp(-60*mod(t+0.25,0.5))"

TRACKS: dict[str, dict] = {
    "calm": {
        "name": "Calm pad",
        "mood": "calm, reflective, educational",
        "expr": _pad(_POP),
        "post": "lowpass=f=2400,aecho=0.8:0.6:90|170:0.25|0.15",
    },
    "upbeat": {
        "name": "Upbeat pulse",
        "mood": "energetic, tips, lifestyle",
        "expr": f"{_pad(_POP, attack=8, gain=0.08)}+{_bass(_POP)}+{KICK}+{HAT}",
        "post": "lowpass=f=6000",
    },
    "cinematic": {
        "name": "Cinematic swell",
        "mood": "dramatic, story, documentary",
        "expr": f"{_pad(_MINOR, octave=0.5, attack=0.8, gain=0.16)}*(0.6+0.4*sin(2*PI*t/16))",
        "post": "lowpass=f=1800,aecho=0.8:0.7:120|240:0.3|0.2",
    },
    "lofi": {
        "name": "Soft lo-fi",
        "mood": "relaxed, food, daily life",
        "expr": f"{_pad(_MINOR, attack=4, gain=0.1)}+{KICK.replace('0.5*', '0.3*', 1)}+{HAT}",
        "post": "lowpass=f=3200,aecho=0.6:0.5:60:0.2",
    },
}


def list_tracks(settings: Settings) -> list[dict]:
    repo = AssetRepo(settings)
    out = []
    for tid, t in TRACKS.items():
        a = repo.find_by_origin(f"builtin:music:{tid}")
        out.append(
            {
                "id": tid,
                "name": t["name"],
                "mood": t["mood"],
                "asset_id": a["id"] if a else None,
                "license": "CC0 (generated locally by TUFU)",
            }
        )
    return out


def ensure_track(settings: Settings, track_id: str) -> dict:
    """Return the library asset for a built-in track, generating it on first use (~1-3 s)."""
    if track_id not in TRACKS:
        raise ValueError(f"Unknown built-in track '{track_id}'")
    repo = AssetRepo(settings)
    existing = repo.find_by_origin(f"builtin:music:{track_id}")
    if existing:
        return existing
    t = TRACKS[track_id]
    settings.tmp_dir.mkdir(parents=True, exist_ok=True)
    out = settings.tmp_dir / f"music-{uuid.uuid4().hex}.m4a"
    graph = (
        f"aevalsrc=exprs='{t['expr']}':s=48000:d={LOOP},{t['post']},"
        "afade=t=in:d=0.05,afade=t=out:st=31.95:d=0.05,loudnorm=I=-20:TP=-2,aformat=channel_layouts=stereo"
    )
    r = subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            graph,
            "-c:a",
            "aac",
            "-b:a",
            "160k",
            str(out),
        ],
        capture_output=True,
        text=True,
        timeout=120,
    )
    if r.returncode != 0 or not out.exists():
        out.unlink(missing_ok=True)
        raise RuntimeError(f"Could not generate built-in music: {r.stderr[-300:]}")
    return ingest_file(
        out,
        settings,
        original_name=f"{t['name']} (built-in).m4a",
        source="Built-in, synthesised locally by TUFU AI Reel Studio",
        license="CC0 (generated locally by TUFU)",
        origin=f"builtin:music:{track_id}",
        tags=f"music {track_id} {t['mood']}",
        expect={"audio"},
    )


def track_for_mood(text: str) -> str:
    low = (text or "").lower()
    for tid, words in (
        ("upbeat", ("tip", "hack", "fitness", "energy", "fast", "money", "fun")),
        ("cinematic", ("story", "history", "war", "mystery", "documentary", "epic")),
        ("lofi", ("food", "cook", "recipe", "coffee", "study", "relax")),
    ):
        if any(w in low for w in words):
            return tid
    return "calm"
