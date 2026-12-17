"""Audio and lip-sync model registry for the AI Sound Director.

What runs today is the original procedural synthesiser (``app/sound/synth.py``): numpy only, CPU, no download, every
sound created from scratch, so the output is ours to use commercially. Stable Audio Open and ACE-Step (music/effects)
and MuseTalk / LatentSync / Wav2Lip (lip sync) are *prepared* adapters: the registry records their licence terms and
hardware needs, the selection is read from ``.env``, and every adapter refuses with a clear message until the model is
installed and tested on an NVIDIA GPU computer. Nothing here downloads anything.
"""

from __future__ import annotations

import os
from pathlib import Path

from ..config import Settings
from ..providers import ProviderError

MUSIC_MODELS: dict[str, dict] = {
    "procedural": {
        "name": "TUFU original synthesiser",
        "kind": "music+sfx+ambience",
        "status": "active",
        "needs_gpu": False,
        "download": "none",
        "licence": "Original code and sound in this repository; output is owned by you.",
        "commercial": True,
        "notes": "Rule-based score (11 moods), 13 ambience beds and 21 effect types; deterministic per seed.",
    },
    "stable-audio-open": {
        "name": "Stable Audio Open 1.0 (stabilityai/stable-audio-open-1.0)",
        "kind": "sfx+ambience+short music",
        "status": "prepared",
        "needs_gpu": True,
        "download": "about 5 GB weights (gated on Hugging Face: accept the licence with your own account)",
        "licence": "Stability AI Community License: free commercial use for individuals/organisations under USD 1M annual "
        "revenue; above that an enterprise licence is required. Trained on Freesound CC0/CC-BY and Free Music Archive audio.",
        "commercial": "conditional",
        "notes": "Up to 47 s per generation, 44.1 kHz stereo. Good for effects and textures; weaker for long structured music.",
    },
    "ace-step": {
        "name": "ACE-Step v1 3.5B (ACE-Step/ACE-Step-v1-3.5B)",
        "kind": "music",
        "status": "prepared",
        "needs_gpu": True,
        "download": "about 8 GB weights",
        "licence": "Apache-2.0 code and weights (check the model card at install time). Generated music must still not "
        "imitate copyrighted songs or artists.",
        "commercial": True,
        "notes": "Full songs up to about 4 minutes from tags/lyrics; recommended 8 GB+ VRAM.",
    },
}

LIPSYNC_MODELS: dict[str, dict] = {
    "none": {
        "name": "No lip sync",
        "status": "active",
        "needs_gpu": False,
        "licence": "-",
        "commercial": True,
        "notes": "Scenes keep their picture; dialogue is synchronised to the scene timeline only.",
    },
    "musetalk": {
        "name": "MuseTalk 1.5 (TMElyralab)",
        "status": "prepared",
        "needs_gpu": True,
        "licence": "Code MIT; weights usable commercially per the model card, but it depends on third-party models "
        "(sd-vae, whisper, dwpose, face-parse) with their own terms: review before commercial use.",
        "commercial": "check",
        "notes": "Real-time-capable face-region inpainting, 256x256 mouth area; needs a visible frontal face.",
    },
    "latentsync": {
        "name": "LatentSync 1.6 (ByteDance)",
        "status": "prepared",
        "needs_gpu": True,
        "licence": "Apache-2.0 (check the repository at install time).",
        "commercial": True,
        "notes": "Diffusion-based, sharper mouths, about 18 GB VRAM for 512px; slow.",
    },
    "wav2lip": {
        "name": "Wav2Lip (Rudrabha)",
        "status": "prepared",
        "needs_gpu": True,
        "licence": "Research / non-commercial only (commercial use requires a licence from Sync Labs).",
        "commercial": False,
        "notes": "Old but light; blurry mouth region. Listed for comparison only: not suitable for commercial reels.",
    },
}


def music_choice() -> str:
    want = os.getenv("SOUND_MUSIC_MODEL", "procedural").strip().lower() or "procedural"
    return want if want in MUSIC_MODELS else "procedural"


def lipsync_choice() -> str:
    want = os.getenv("LIPSYNC_MODEL", "none").strip().lower() or "none"
    return want if want in LIPSYNC_MODELS else "none"


def model_dir(settings: Settings) -> Path:
    return settings.data_dir / "models" / "sound"


def installed(settings: Settings, key: str) -> bool:
    """A prepared model counts as installed only when its folder exists with a TUFU 'tested' marker in it."""
    return (model_dir(settings) / key / "TUFU_TESTED").is_file()


def gpu() -> dict:
    from .. import hardware

    g = hardware.nvidia()
    return {"present": g["present"], "gpus": [x.get("name") for x in g["gpus"]], "reason": g.get("reason", "")}


def _row(settings: Settings, key: str, info: dict, selected: str, g: dict) -> dict:
    ready = info["status"] == "active" or (installed(settings, key) and (g["present"] or not info["needs_gpu"]))
    if key == "musetalk":
        from ..api_lipsync import online

        ready = online()
    why = ""
    if not ready:
        why = "needs an NVIDIA GPU and has not been installed or tested yet" if not g["present"] else "not installed and tested yet"
    return {"key": key, **info, "selected": key == selected, "ready": ready, "why_not": why}


def status(settings: Settings) -> dict:
    g = gpu()
    m, ls = music_choice(), lipsync_choice()
    music = [_row(settings, k, v, m, g) for k, v in MUSIC_MODELS.items()]
    lips = [_row(settings, k, v, ls, g) for k, v in LIPSYNC_MODELS.items()]
    notes = []
    if m != "procedural" and not next(r for r in music if r["key"] == m)["ready"]:
        notes.append(f"SOUND_MUSIC_MODEL={m} is not ready here; the original synthesiser is used instead.")
    if ls != "none" and not next(r for r in lips if r["key"] == ls)["ready"]:
        notes.append(f"LIPSYNC_MODEL={ls} is not ready here; scenes are rendered without lip sync.")
    return {"gpu": g, "music": music, "lipsync": lips, "active_music": m if not notes or m == "procedural" else "procedural",
            "active_lipsync": ls if ls == "none" or next(r for r in lips if r["key"] == ls)["ready"] else "none", "notes": notes,
            "downloads": "Nothing is downloaded automatically. Install a prepared model only on the GPU computer, after "
            "reviewing its licence, then add a TUFU_TESTED file once a real test has passed."}


def generate_music(settings: Settings, mood: str, seconds: float, seed: int):
    """Music for a scene from the selected model. Only the procedural synthesiser runs in this build."""
    key = music_choice()
    if key == "procedural" or not installed(settings, key):
        from . import synth

        return synth.music(mood, seconds, seed), "procedural"
    raise ProviderError(f"{MUSIC_MODELS[key]['name']} is prepared but its inference adapter has not been tested on a GPU yet; "
                        "set SOUND_MUSIC_MODEL=procedural")


def lipsync(settings: Settings, video: Path, audio: Path, out: Path) -> Path:
    """Lip-sync one scene clip to its dialogue. No model is tested yet, so this refuses honestly."""
    key = lipsync_choice()
    if key == "none":
        raise ProviderError("Lip sync is off (LIPSYNC_MODEL=none)")
    info = LIPSYNC_MODELS[key]
    if not gpu()["present"]:
        raise ProviderError(f"{info['name']} needs an NVIDIA GPU; none is visible on this computer")
    if not installed(settings, key):
        raise ProviderError(f"{info['name']} is not installed and tested yet (see AI_SOUND_DIRECTOR_GUIDE.md, Lip sync)")
    raise ProviderError(f"{info['name']} adapter is prepared but has not been run on real video yet; it stays disabled until tested")
