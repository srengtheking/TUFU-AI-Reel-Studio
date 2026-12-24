"""Voice resolution and dispatch: Edge TTS (default, fast), Piper (local CPU) or VoxCPM2 (local, optional).

``resolve`` turns render/preview options (+ an optional saved preset) into a ``VoiceSpec``;
``narrate`` synthesises with that engine. If VoxCPM2 is unavailable or fails and fallback is allowed,
the caller switches the whole video to Edge TTS (never a mix of voices) and records why.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from .config import Settings
from .providers import ProviderError, piper, tts, voxcpm
from .repository import AssetRepo, VoicePresetRepo


@dataclass
class VoiceSpec:
    engine: str  # edge | piper | voxcpm
    edge_voice: str = ""
    rate: int = 0
    design: str = ""
    emotion: str = ""
    ref_asset_id: str | None = None
    ref_path: Path | None = None
    ref_text: str = ""
    cfg: float | None = None
    steps: int | None = None
    seed: int | None = None
    preset_name: str = ""
    consent: str = ""

    def label(self) -> str:
        if self.engine == "edge":
            return f"edge:{self.edge_voice}"
        if self.engine == "piper":
            return f"piper:{self.edge_voice or piper.DEFAULT_VOICE}"
        kind = (
            "clone"
            if self.ref_path
            else ("design" if self.design or self.emotion else "default")
        )
        return f"voxcpm2:{kind}" + (f":{self.preset_name}" if self.preset_name else "")

    def key(self) -> str:
        return hashlib.sha256(repr(self).encode()).hexdigest()[:16]


def reference_wav(settings: Settings, asset_id: str, src: Path) -> Path:
    """Reference clip as 16 kHz mono WAV, max 30 s (VoxCPM2 takes 16 kHz references); cached next to the asset."""
    out = settings.assets_dir / asset_id / "voice-ref-16k.wav"
    if not out.exists():
        from .media.ffmpeg import run

        if not src.exists():
            raise ProviderError("The preset's reference audio file is missing")
        tmp = out.with_suffix(".part.wav")
        run(
            [
                "-i",
                str(src),
                "-t",
                "30",
                "-ac",
                "1",
                "-ar",
                "16000",
                "-c:a",
                "pcm_s16le",
                str(tmp),
            ],
            timeout=120,
        )
        tmp.replace(out)
    return out


def delivery_of(p: dict) -> str:
    """The saved delivery of a preset: ``preserve`` keeps the reference's own emotion and style (prompt continuation, no
    control text), ``auto`` speaks with the detected emotion/style, ``custom`` with the owner's text (stored in ``emotion``).
    Presets made before voice profiles keep their emotion field as before."""
    from .voiceclean import expressive

    mode = p.get("delivery") or "preserve"
    prof = p.get("profile") or {}
    if mode == "auto" and prof:
        return expressive.control_for("auto", (prof.get("emotion") or {}).get("emotion", ""), (prof.get("style") or {}).get("styles"))
    if mode == "preserve" and prof:  # voice profile: the reference's own delivery
        return ""
    return p.get("emotion") or ""


def resolve(
    settings: Settings,
    *,
    provider: str,
    lang: str,
    voice: str = "",
    rate: int = 0,
    preset_id: str | None = None,
    design: str = "",
    emotion: str = "",
    delivery: str | None = None,
) -> VoiceSpec:
    if preset_id:
        p = VoicePresetRepo(settings).get(preset_id)
        if not p:
            raise ProviderError("The selected voice preset no longer exists")
        if delivery:
            p = p | {"delivery": delivery}
        if p["engine"] == "edge":
            return VoiceSpec(
                "edge",
                tts.valid_voice(p["edge_voice"] or voice, lang),
                p["rate"],
                preset_name=p["name"],
            )
        ref_path = None
        if p["ref_asset_id"]:
            if not p["consent"]:
                raise ProviderError(
                    "This cloned voice has no recorded consent; edit the preset to add it"
                )
            a = AssetRepo(settings).get(p["ref_asset_id"])
            if not a or a["kind"] != "audio":
                raise ProviderError(
                    "The preset's reference audio is missing from the media library"
                )
            ref_path = reference_wav(
                settings,
                p["ref_asset_id"],
                settings.assets_dir / p["ref_asset_id"] / a["filename"],
            )
        return VoiceSpec(
            "voxcpm",
            design=design or p["design"],
            emotion=emotion or delivery_of(p),
            ref_asset_id=p["ref_asset_id"],
            ref_path=ref_path,
            ref_text=p["ref_text"],
            cfg=p["cfg"],
            steps=p["steps"],
            seed=p["seed"],
            preset_name=p["name"],
            consent=p["consent"],
        )
    if provider == "voxcpm":
        return VoiceSpec("voxcpm", design=design, emotion=emotion)
    if provider == "piper":
        return VoiceSpec("piper", voice, rate)  # voice = Piper voice key (resolved at synthesis)
    return VoiceSpec("edge", tts.valid_voice(voice, lang), rate)


def narrate(
    settings: Settings,
    spec: VoiceSpec,
    text: str,
    lang: str,
    path: Path,
    check: Callable[[], None] | None = None,
    whole: bool = False,
) -> tts.TTSResult:
    """Speak ``text``. ``whole``: several short sentences in one breath, where the engine can. Dictionary pronunciations are applied, and the timed words map back to the written terms."""
    from . import lexicon

    spoken, used = lexicon.spoken_for(settings, text, lang)
    res = _narrate(settings, spec, spoken, lang, path, check, whole)
    if used:
        res.words = lexicon.restore_timed(list(res.words or []), used)
        res.sentences = [(a, b, lexicon.restore_text(t, used)) for a, b, t in res.sentences or []]
    return res


def _narrate(
    settings: Settings,
    spec: VoiceSpec,
    text: str,
    lang: str,
    path: Path,
    check: Callable[[], None] | None = None,
    whole: bool = False,
) -> tts.TTSResult:
    if spec.engine == "voxcpm":
        return voxcpm.synthesize(  # type: ignore[no-any-return]
            settings,
            text,
            lang,
            path.with_suffix(".wav"),
            design=spec.design,
            emotion=spec.emotion,
            ref=spec.ref_path,
            ref_text=spec.ref_text,
            cfg=spec.cfg,
            steps=spec.steps,
            seed=spec.seed,
            check=check,
            **({"whole": True} if whole else {}),
        )
    if spec.engine == "piper":
        return piper.synthesize(settings, text, lang, spec.edge_voice, spec.rate, path.with_suffix(".wav"), check=check)
    return tts.synthesize(
        settings, text, lang, spec.edge_voice, spec.rate, path.with_suffix(".mp3")
    )


def preview(settings: Settings, spec: VoiceSpec, text: str, lang: str) -> Path:
    from . import lexicon

    text = lexicon.spoken_for(settings, text, lang)[0]  # preview says names the way the video will
    if spec.engine == "edge":
        return tts.preview(settings, text, lang, spec.edge_voice, spec.rate)
    key = hashlib.sha256(f"{spec.key()}|{lang}|{text}".encode()).hexdigest()[:32]
    out = settings.cache_dir / f"{spec.engine}-preview-{key}.wav"
    if not out.exists():
        tmp = settings.cache_dir / f"{spec.engine}-preview-{key}.part.wav"
        _narrate(settings, spec, text, lang, tmp)
        tmp.replace(out)
    return out


def edge_fallback(
    spec: VoiceSpec, lang: str, voice: str = "", rate: int = 0
) -> VoiceSpec:
    return VoiceSpec("edge", tts.valid_voice(voice, lang), rate)
