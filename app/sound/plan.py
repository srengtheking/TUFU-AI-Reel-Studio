"""AI Sound Director — the sound plan of one scene: dialogue timing and acting, music cue, ambience layers, sound
effects, foley and character reactions, read from the screenplay (English and Khmer keywords) and the real dialogue
timing of the rendered scene.

Synchronisation honesty: on animated stills there is no visible motion to detect, so effects are timed from the
screenplay: an action named in a spoken line is placed at that line (just before it, for footsteps/doors), an action
named in the scene description is placed in the lead-in or in pauses between lines, never on top of a voice for loud
one-shots. With generated AI video, the plan uses the shot timeline when it exists; motion-tracked sync is not done.
"""

from __future__ import annotations

import hashlib
import json
import re

TRACKS = ("dialogue", "narration", "music", "ambience", "sfx", "foley", "opening", "ending")
DEFAULT_GAIN = {"dialogue": 0.0, "narration": 0.0, "music": -16.0, "ambience": -20.0, "sfx": -8.0, "foley": -12.0,
                "opening": -6.0, "ending": -6.0}
DUCK_DB = {"music": -10.0, "ambience": -6.0, "sfx": -10.0, "foley": -4.0}  # extra reduction while someone speaks (effect tails too)
PLAN_VERSION = 1

AMBIENCE_WORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("rain", ("rain", "raining", "storm", "downpour", "drizzle", "monsoon", "ភ្លៀង", "ព្យុះ")),
    ("wind", ("wind", "windy", "storm", "breeze", "gust", "gale", "ខ្យល់")),
    ("forest", ("forest", "jungle", "woods", "tree", "grove", "ព្រៃ", "ដើមឈើ")),
    ("water", ("river", "stream", "waterfall", "lake", "pond", "canal", "ទន្លេ", "ស្ទឹង", "បឹង", "ទឹកធ្លាក់")),
    ("ocean", ("sea", "ocean", "beach", "shore", "wave", "សមុទ្រ", "ឆ្នេរ")),
    ("fire", ("fire", "campfire", "torch", "flame", "burning", "hearth", "ភ្លើង")),
    ("city", ("city", "street", "market", "town", "traffic", "road", "ទីក្រុង", "ផ្សារ", "ផ្លូវ")),
    ("temple", ("temple", "pagoda", "shrine", "monastery", "ប្រាសាទ", "វត្ត")),
    ("cave", ("cave", "tunnel", "cavern", "ល្អាង", "រូង")),
    ("magic", ("magic", "spell", "glowing", "enchanted", "spirit", "វេទមន្ត", "អាថ៌កំបាំង")),
    ("night", ("night", "midnight", "moonlight", "dark", "យប់", "ពេលយប់")),
)
OUTDOOR_WORDS = ("veranda", "porch", "balcony", "garden", "field", "fields", "palm", "village", "hill", "mountain", "outdoor", "outside",
                 "sunrise", "sunset", "វាលស្រែ", "ភូមិ", "ភ្នំ")
# event kind → (track, words, placement). placement: "before" a line, "at" a line, "lead" (scene lead-in), "gaps"
EVENT_WORDS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("running", "foley", ("run", "runs", "running", "ran", "chase", "chases", "flee", "rush", "sprint", "រត់", "ដេញ")),
    ("footsteps", "foley", ("walk", "walks", "walked", "walking", "step", "steps", "approach", "approaches", "enter", "enters", "arrive", "arrives", "footstep", "ដើរ", "ចូល", "មកដល់")),
    ("door", "sfx", ("door", "gate", "ទ្វារ")),
    ("knock", "sfx", ("knock", "knocking", "គោះ")),
    ("thunder", "sfx", ("thunder", "lightning", "storm", "រន្ទះ", "ផ្គរ")),
    ("horse", "sfx", ("horse", "rider", "cavalry", "សេះ")),
    ("vehicle", "sfx", ("car", "truck", "motorbike", "engine", "bus", "tuk-tuk", "ឡាន", "ម៉ូតូ", "រថយន្ត")),
    ("dog", "sfx", ("dog", "bark", "barking", "ឆ្កែ")),
    ("bird", "sfx", ("bird", "birds", "crow", "eagle", "បក្សី", "សត្វស្លាប")),
    ("sword", "sfx", ("sword", "blade", "clash", "duel", "ដាវ", "លំពែង")),
    ("impact", "sfx", ("fight", "punch", "hit", "strike", "fall", "falls", "kick", "attack", "វាយ", "ធាក់", "ដួល")),
    ("explosion", "sfx", ("explosion", "explode", "blast", "bomb", "ផ្ទុះ")),
    ("whoosh", "sfx", ("swing", "leap", "jump", "dash", "fly", "flies", "throw", "លោត", "ហោះ")),
    ("heartbeat", "foley", ("heartbeat", "heart pounding", "បេះដូង")),
)
LOUD = {"thunder", "explosion", "impact", "sword", "door", "knock", "dog", "horse", "vehicle", "sting"}
GENRE_MOOD = {"horror": "horror", "action": "action", "romance": "romance", "documentary": "calm", "fantasy": "wonder",
              "comedy": "happy", "drama": "sad", "historical": "epic", "adventure": "epic", "thriller": "suspense",
              "mystery": "suspense", "educational": "calm", "family": "happy", "sci": "wonder"}
EMOTION_MOOD = {"fear": "suspense", "anger": "action", "sadness": "sad", "joy": "happy", "determination": "epic",
                "wonder": "wonder", "calm": "calm", "neutral": ""}
ENERGY = {"fear": "tense", "anger": "high", "sadness": "low", "joy": "high", "determination": "firm", "wonder": "hushed",
          "calm": "low", "neutral": "normal"}
SPEED = {"fear": "slightly fast", "anger": "fast", "sadness": "slow", "joy": "slightly fast", "determination": "steady",
         "wonder": "slow", "calm": "slightly slow", "neutral": "natural"}
REACTION = {"fear": ("gasp", "before"), "sadness": ("sigh", "after")}


def _has(text: str, words: tuple[str, ...]) -> bool:
    return any((w in text) if not w.isascii() else re.search(r"(?<![a-z])" + re.escape(w) + r"(?![a-z])", text) for w in words)


def _seed(*parts: object) -> int:
    return int(hashlib.sha256(json.dumps(parts, ensure_ascii=False, default=str).encode()).hexdigest()[:8], 16)


def scene_text(scene: dict) -> str:
    return " ".join(str(scene.get(k) or "") for k in ("location", "visual", "action", "lighting", "summary", "mood")).lower()


def ambience_layers(scene: dict, genre: str) -> list[dict]:
    text = scene_text(scene)
    kinds = [k for k, words in AMBIENCE_WORDS if _has(text, words)]
    if "rain" in kinds and "wind" not in kinds and _has(text, ("storm", "ព្យុះ")):
        kinds.append("wind")
    if "horror" in (genre or "").lower() and "horror" not in kinds:
        kinds.append("horror")
    if not kinds:  # an open place without a named sound gets soft wind, not the hum of a closed room
        kinds = ["wind"] if _has(text, OUTDOOR_WORDS) else ["room"]
    gains = {"rain": 0.0, "wind": -3.0, "night": -4.0, "horror": -2.0, "magic": -4.0, "room": -6.0}
    return [{"kind": k, "gain_db": gains.get(k, -2.0)} for k in kinds[:4]]


def music_mood(scene: dict, genre: str, emotions: list[str]) -> str:
    g = (genre or "").lower()
    from ..realvideo.moviedirector import emotion_of

    e = emotion_of(scene_text(scene))
    if e == "neutral" and emotions:
        e = max(set(emotions), key=emotions.count)
    mood = EMOTION_MOOD.get(e, "")
    if "horror" in g and mood in ("", "suspense", "calm"):
        return "horror"
    if mood:
        return mood
    return next((m for k, m in GENRE_MOOD.items() if k in g), "calm")


def _gaps(windows: list[tuple[float, float]], total: float) -> list[tuple[float, float]]:
    """Silent stretches (no voice) in the scene, at least 0.4 s long."""
    out, t = [], 0.0
    for a, b in windows:
        if a - t >= 0.4:
            out.append((t, a))
        t = max(t, b)
    if total - t >= 0.4:
        out.append((t, total))
    return out


def build(scene: dict, parts: list[dict], windows: list[tuple[float, float]], total: float, genre: str = "",
          seed_base: str = "") -> dict:
    """A complete automatic plan. ``parts``/``windows``: the scene's spoken parts and their timing (scenerender.timing)."""
    from ..realvideo.moviedirector import DELIVERY, line_emotion

    mood_text = str(scene.get("mood") or "")
    speakers: list[str] = []
    for p in parts:
        if p["who"] != "Narrator" and p["who"] not in speakers:
            speakers.append(p["who"])
    pans = {w: (-0.3 if i % 2 == 0 else 0.3) * (1 if len(speakers) > 1 else 0) for i, w in enumerate(speakers)}
    dialogue, emotions = [], []
    for i, (p, (a, b)) in enumerate(zip(parts, windows, strict=True)):
        e = p.get("emotion") or line_emotion(p["text"], mood_text)
        emotions.append(e)
        dialogue.append({"i": i, "who": p["who"], "track": "narration" if p["who"] == "Narrator" else "dialogue",
                         "text": p["text"], "start": a, "end": b, "pan": pans.get(p["who"], 0.0), "emotion": e,
                         "delivery": p.get("delivery") or DELIVERY[e]["delivery"], "energy": ENERGY[e], "speed": SPEED[e],
                         "pause_after": p.get("pause"), "voice": "saved VoxCPM2 voice" if p.get("preset") else "Edge TTS",
                         "seed": None})
    events: list[dict] = []
    gaps = _gaps(windows, total)
    text = scene_text(scene)
    used: set[str] = set()
    # actions named in a spoken line → at that line
    for d in dialogue:
        low = d["text"].lower()
        for kind, track, words in EVENT_WORDS:
            if _has(low, words) and kind not in used:
                at = max(0.0, d["start"] - (0.8 if kind in ("footsteps", "running", "door") else 0.0))
                events.append(_event(kind, track, at, d["end"] - at if kind in ("footsteps", "running") else None,
                                     d["pan"], f"named in line {d['i'] + 1}"))
                used.add(kind)
    # actions in the scene description → lead-in / pauses
    for kind, track, words in EVENT_WORDS:
        if kind in used or not _has(text, words):
            continue
        if kind in ("footsteps", "running"):
            end = windows[0][0] if windows else total
            events.append(_event(kind, track, 0.1, max(1.2, end - 0.1), 0.0, "scene description (lead-in)"))
        elif kind == "thunder":
            for a, b in gaps[:2]:
                events.append(_event(kind, track, a + min(0.3, (b - a) / 3), None, 0.0, "scene description (in a pause)"))
        else:
            a, _ = gaps[0] if gaps else (0.0, total)
            events.append(_event(kind, track, a + 0.1, None, 0.0, "scene description (in a pause)"))
        used.add(kind)
    # character reactions (synthesised breath, not the character's own voice)
    for k, d in enumerate(dialogue):
        if d["track"] == "dialogue" and d["emotion"] in REACTION:
            kind, where = REACTION[d["emotion"]]
            at = d["start"] - 0.45 if where == "before" else d["end"] + 0.05
            prev_end = dialogue[k - 1]["end"] if k else 0.0
            next_start = dialogue[k + 1]["start"] if k + 1 < len(dialogue) else total
            if at >= prev_end + 0.05 and (where == "before" or next_start - at >= 0.7):  # only in a real pause
                events.append(_event(kind, "foley", at, None, d["pan"], f"reaction of {d['who']} ({d['emotion']})"))
    if "running" in used:
        run_end = max((e["start"] + (e["duration"] or 0) for e in events if e["kind"] == "running"), default=0.0)
        events.append(_event("breathing", "foley", run_end, None, 0.0, "after running"))
    if "horror" in (genre or "").lower() and gaps:
        events.append(_event("sting", "sfx", max(0.0, gaps[-1][0]), None, 0.0, "horror genre: sting in the last pause"))
    for k, e in enumerate(events):
        e["id"] = f"e{k + 1}"
        e["seed"] = _seed(seed_base, scene.get("seq"), e["kind"], k)
    mood = music_mood(scene, genre, [e for e in emotions if e != "neutral"])
    return {"version": PLAN_VERSION, "seq": scene.get("seq"), "duration": round(total, 3), "genre": genre,
            "tracks": {t: {"gain_db": DEFAULT_GAIN[t], "mute": False, "solo": False} for t in TRACKS},
            "duck_db": dict(DUCK_DB), "dialogue": dialogue,
            "music": {"mood": mood, "seed": _seed(seed_base, scene.get("seq"), "music"), "intensity": 0.6 if mood != "action" else 1.0},
            "ambience": ambience_layers(scene, genre), "ambience_seed": _seed(seed_base, scene.get("seq"), "ambience"),
            "events": events, "edited": False,
            "sync": "timed from the screenplay and the real dialogue timing; no motion analysis of the picture"}


def _event(kind: str, track: str, start: float, duration: float | None, pan: float, why: str) -> dict:
    gain = {"thunder": -6.0, "explosion": -2.0, "sting": -6.0, "heartbeat": -4.0, "bird": -10.0, "gasp": -6.0,
            "sigh": -6.0, "breathing": -8.0}.get(kind, -4.0 if kind in LOUD else -6.0)
    return {"kind": kind, "track": track, "start": round(max(0.0, start), 3), "duration": round(duration, 3) if duration else None,
            "gain_db": gain, "pan": pan, "why": why, "mute": False}


def plan_key(plan: dict, speech: list[str]) -> str:
    """Changes when anything audible changes (plan, voices)."""
    blob = json.dumps([plan, speech], sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(blob.encode()).hexdigest()[:20]
