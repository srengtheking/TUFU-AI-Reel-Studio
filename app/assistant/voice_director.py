"""Delivery of one line: what the owner wants, what a voice engine can really do, and cautious estimates from the original.

An engine only receives controls it has. Everything else is returned in ``ignored`` so the editor can say so.
Emotion estimates describe how a recording sounds. They are never proof of a feeling, a gender or an identity.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from statistics import median
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from ..voiceclean.expressive import EMOTION_CONTROL

Emotion = Literal["", "neutral", "happy", "sad", "angry", "fearful", "surprised", "disgusted", "calm", "excited"]
Style = Literal["whispering", "shouting", "crying", "laughing", "breathy", "hesitant", "fighting", "romantic", "sarcastic", "exhausted"]

# VoxCPM2 takes a free English description. It has no pitch, pause or breath parameter.
STYLES: dict[str, str] = {
    "whispering": "whispering",
    "shouting": "shouting, projected voice",
    "crying": "tearful, voice breaking",
    "laughing": "laughing while speaking",
    "breathy": "breathy, audible breaths",
    "hesitant": "hesitant, with short pauses",
    "fighting": "aggressive, confrontational, tense",
    "romantic": "tender, affectionate, intimate",
    "sarcastic": "sarcastic, mocking tone",
    "exhausted": "exhausted, weary, low energy",
}
CONTROLS: dict[str, tuple[str, ...]] = {
    "voxcpm": ("emotion", "intensity", "styles", "pace"),
    "edge": ("pace",),
    "recording": (),
}
# Only what the subtitle author wrote down. Sound alone does not tell a sob from a laugh here.
ANNOTATIONS: dict[str, re.Pattern[str]] = {
    "whispering": re.compile(r"whisper|murmur|under (?:his|her|their) breath", re.I),
    "shouting": re.compile(r"shout|yell|scream", re.I),
    "crying": re.compile(r"\bsob|\bcry|\bcries|weep|sniffl", re.I),
    "laughing": re.compile(r"laugh|chuckl|giggl", re.I),
    "breathy": re.compile(r"pant|gasp|breath|sigh", re.I),
    "hesitant": re.compile(r"stammer|stutter|hesitat", re.I),
    "sarcastic": re.compile(r"sarcas|mocking", re.I),
    "exhausted": re.compile(r"exhaust|weary|wearily", re.I),
}
BRACKETS = re.compile(r"\[([^\]]{1,60})\]|\(([^)]{1,60})\)")


class Delivery(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    emotion: Emotion = ""
    intensity: float = Field(default=0.5, ge=0, le=1)
    styles: list[Style] = Field(default_factory=list, max_length=3)
    pace: int = Field(default=0, ge=-30, le=30)


@dataclass(frozen=True)
class Control:
    emotion: str = ""
    rate: int = 0
    ignored: tuple[str, ...] = field(default=())


def control(delivery: Delivery | None, engine: str, text: str = "", rate: int = 0) -> Control:
    """Translate a delivery into the parameters of one engine. ``text`` is the owner's own description of the line."""
    if delivery is None:
        return Control(text, rate)
    supported = CONTROLS[engine]
    wanted = {
        "emotion": delivery.emotion not in ("", "neutral"),
        "intensity": delivery.emotion not in ("", "neutral") and delivery.intensity != 0.5,
        "styles": bool(delivery.styles),
        "pace": bool(delivery.pace),
    }
    ignored = tuple(k for k, used in wanted.items() if used and k not in supported)
    if engine != "voxcpm":
        return Control(text, max(-30, min(30, rate + delivery.pace)) if "pace" in supported else rate, ignored)
    parts = [text.strip()]
    if wanted["emotion"]:
        strength = "slightly " if delivery.intensity < 0.35 else "very " if delivery.intensity > 0.7 else ""
        parts.append(strength + EMOTION_CONTROL[delivery.emotion])
    parts.extend(STYLES[s] for s in dict.fromkeys(delivery.styles))
    if abs(delivery.pace) >= 10:
        parts.append("speaking quickly" if delivery.pace > 0 else "speaking slowly")
    return Control(", ".join(p for p in parts if p), rate, ignored)


def annotated_styles(source: str) -> list[str]:
    notes = " ".join(a or b for a, b in BRACKETS.findall(source))
    return [name for name, pattern in ANNOTATIONS.items() if pattern.search(notes)]


def estimate(lines: list[dict]) -> dict[str, dict]:
    """Suggest a delivery per cue from the saved speaker analysis and subtitle notes. Lines without evidence get none.

    ``lines``: {"id", "character", "source", "turns"}. Loudness and pace are compared with the same character's own median,
    so a quiet recording is not read as whispering and a loud mix is not read as anger.
    """
    levels: dict[str, list[float]] = {}
    paces: dict[str, list[float]] = {}
    for line in lines:
        for turn in line["turns"]:
            levels.setdefault(line["character"], []).append(turn["level_db"])
            if turn.get("pace"):
                paces.setdefault(line["character"], []).append(turn["pace"])
    out: dict[str, dict] = {}
    for line in lines:
        turns, evidence = line["turns"], []
        votes: dict[str, float] = {}
        for turn in turns:
            if turn.get("emotion") in EMOTION_CONTROL:
                votes[turn["emotion"]] = votes.get(turn["emotion"], 0.0) + turn["end"] - turn["start"]
        emotion = max(votes, key=lambda k: votes[k]) if votes else ""
        if emotion:
            evidence.append("emotion model")
        styles = annotated_styles(line["source"])
        if styles:
            evidence.append("subtitle note")
        intensity, pace = 0.5, 0
        history = levels.get(line["character"], [])
        if turns and len(history) >= 4:
            louder = median(t["level_db"] for t in turns) - median(history)
            intensity = round(max(0.1, min(1.0, 0.5 + louder / 24)), 2)
            if louder >= 9 and "shouting" not in styles:
                styles.append("shouting")
            if abs(louder) >= 3:
                evidence.append("loudness")
        if turns and "whispering" not in styles and all("whispering" in t.get("style", "") for t in turns):
            styles.append("whispering")
            evidence.append("no voiced sound")
        if "whispering" in styles and "shouting" in styles:
            styles.remove("shouting")
        speeds, own = paces.get(line["character"], []), [t["pace"] for t in turns if t.get("pace")]
        if own and len(speeds) >= 4:
            ratio = median(own) / median(speeds)
            if abs(ratio - 1) >= 0.25:
                pace = max(-20, min(20, round(30 * (ratio - 1))))
                evidence.append("pace")
        if evidence:
            delivery = Delivery(emotion=emotion, intensity=intensity, styles=styles[:3], pace=pace)  # type: ignore[arg-type]
            out[line["id"]] = {"delivery": delivery.model_dump(), "evidence": evidence}
    return out
