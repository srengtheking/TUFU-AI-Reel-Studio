"""AI Cinematic Director: turns screenplay scenes into short, model-sized video shots with structured motion
instructions, continuity state and a video prompt.

Deterministic (no AI call, so it runs offline and the same screenplay always gives the same plan): shot types,
camera moves, character actions, expressions and environment motion are read from the screenplay's own words
(shot, camera, visual, summary, lighting, mood, dialogue). The plan is editable before generation.

Long scenes are never one generation: a scene becomes as many shots as its speech and planned length need, each at
most ``clip_seconds`` long (what one free/low-VRAM generation can make).
"""

from __future__ import annotations

import hashlib
import math
import re

from ..moviestudio import characters

SHOT_TYPES = ("establishing", "wide", "medium", "close-up", "over-the-shoulder", "point-of-view", "tracking", "dolly", "action")
SHOT_WORDS = (
    ("over-the-shoulder", ("over-the-shoulder", "over the shoulder", "ots")),
    ("point-of-view", ("point-of-view", "point of view", "pov")),
    ("close-up", ("close-up", "close up", "closeup", "extreme close")),
    ("establishing", ("establishing", "aerial", "drone")),
    ("tracking", ("tracking", "follow", "steadicam")),
    ("dolly", ("dolly", "push in", "pull back")),
    ("wide", ("wide", "long shot", "full shot")),
    ("medium", ("medium", "mid shot", "waist")),
)
CAMERA_FOR = {
    "establishing": "slow aerial push in", "wide": "slow dolly in", "medium": "steady camera, slight push in",
    "close-up": "static close-up, shallow depth of field", "over-the-shoulder": "over-the-shoulder, gentle handheld",
    "point-of-view": "first-person point of view, gentle handheld", "tracking": "tracking shot following the subject",
    "dolly": "smooth dolly move", "action": "dynamic handheld camera",
}
ACTIONS = (
    ("running", ("run", "runs", "running", "chase", "chases", "flee", "flees", "rush", "rushes", "sprint")),
    ("fighting", ("fight", "fights", "battle", "strike", "strikes", "attack", "attacks", "confront", "confronts", "struggle")),
    ("dancing", ("dance", "dances", "dancing")),
    ("rowing", ("row", "rows", "rowing", "paddle", "paddles", "paddling")),
    ("walking", ("walk", "walks", "walking", "stroll", "wander", "wanders", "steps", "enter", "enters", "approach", "approaches")),
    ("sitting", ("sit", "sits", "sitting", "kneel", "kneels", "kneeling", "crouch", "crouches")),
    ("turning", ("turn", "turns", "turning", "looks back", "spins")),
    ("crying", ("cry", "cries", "crying", "tears", "weep", "weeps", "sob")),
    ("laughing", ("laugh", "laughs", "laughing", "giggle")),
    ("gesturing", ("point", "points", "reach", "reaches", "raise", "raises", "wave", "waves", "gesture")),
    ("holding", ("hold", "holds", "holding", "touch", "touches", "pick", "picks", "grab", "grabs", "carry", "carries")),
    ("standing", ("stand", "stands", "standing", "waits", "watches")),
)
ACTION_TEXT = {
    "running": "runs forward, arms pumping, hair and clothes moving", "fighting": "moves in a fast defensive struggle",
    "dancing": "dances with flowing body movement", "rowing": "rows the boat with steady strokes, arms and back moving",
    "walking": "walks forward with natural steps, arms swinging slightly",
    "sitting": "sits and shifts naturally, breathing visibly", "turning": "turns the head and shoulders slowly",
    "crying": "cries softly, shoulders trembling", "laughing": "laughs, head tilting back", "gesturing": "gestures with one hand",
    "holding": "handles an object carefully with both hands", "standing": "stands, shifting weight, blinking and breathing",
    "talking": "talks, mouth moving, small head movements and hand gestures",
}
# These go on while somebody speaks: "walks along the path" must not turn into a talking head that stands still.
KEEP_WHILE_SPEAKING = ("running", "walking", "rowing", "dancing", "sitting", "holding")
ENVIRONMENT = (
    (("jungle", "forest", "tree", "leaves", "clearing", "ព្រៃ"), "leaves and branches sway in the wind"),
    (("rain", "storm", "ភ្លៀង"), "rain falls and splashes"),
    (("river", "lake", "water", "waterfall", "sea", "pond", "stream", "ទឹក"), "water ripples and flows"),
    (("fire", "flame", "torch", "candle", "campfire", "lantern", "ភ្លើង"), "flames flicker"),
    (("smoke", "mist", "fog", "steam", "dust"), "mist drifts slowly"),
    (("sky", "cloud", "sunset", "sunrise", "dawn", "dusk"), "clouds drift across the sky"),
    (("wind", "storm", "breeze"), "wind moves hair and clothes"),
    (("market", "crowd", "crowded", "busy street"), "people move in the background"),  # a village or street alone may be empty
    (("boat", "canoe"), "the boat glides on the water"),
    (("car", "bus", "motorbike", "tuk-tuk", "cart"), "a vehicle moves in the background"),
    (("glow", "glowing", "magic", "portal"), "light shimmers and changes softly")  # "light" alone made every shot flicker,
)
EXPRESSIONS = (
    (("tense", "fear", "afraid", "ominous", "danger", "worried", "suspense"), "worried, tense expression"),
    (("angry", "rage", "furious"), "angry expression"), (("sad", "grief", "loss", "tears"), "sad expression"),
    (("joy", "happy", "celebrat", "smile", "victory"), "warm smile"), (("determin", "resolve", "brave"), "determined expression"),
    (("surpris", "shock", "amaz", "wonder", "mystic", "enchant", "magical"), "amazed, wide-eyed expression"),
    (("calm", "serene", "peace", "contemplat", "wise", "respect", "resolution"), "calm, thoughtful expression"),
)
TIME_WORDS = (("night", ("night", "moon", "midnight")), ("sunset", ("sunset", "dusk", "twilight", "evening")),
              ("sunrise", ("sunrise", "dawn")), ("day", ("day", "sunlight", "noon", "morning")))
OBJECT_RE = re.compile(r"\b(?:the|a|an|her|his|their)\s+((?:[a-z-]+\s){0,2}(?:tablet|statue|lion|door|doors|gate|portal|sword|"
                       r"lantern|torch|book|scroll|boat|stone|map|amulet|necklace|bowl|basket|drum|bag|key|box))\b")

# One shot cannot show both sides of a pair. Word lists, so only a warning: "from dusk till dawn" can be meant.
CONFLICTS = (
    ("time", "night", ("night", "midnight", "moonlight", "moonlit")), ("time", "morning", ("sunrise", "dawn", "morning")),
    ("time", "noon", ("noon", "midday")), ("time", "evening", ("sunset", "dusk", "evening", "twilight")),
    ("weather", "rain", ("rain", "storm", "downpour")), ("weather", "clear sky", ("clear sky", "cloudless", "bright sunshine", "blue sky")),
    ("posture", "sitting", ("sits", "sitting", "seated", "kneels", "kneeling")), ("posture", "standing", ("stands", "standing")),
    ("posture", "lying", ("lies down", "lying")), ("posture", "running", ("runs", "running")),
    ("camera", "still camera", ("static camera", "locked camera", "fixed camera")),
    ("camera", "moving camera", ("tracking shot", "camera follows", "drone", "dolly", "orbit")),
)
MAX_PEOPLE = 2  # more people in one shot: the small local video model mixes up faces and limbs

MAX_SHOTS_PER_SCENE = 12
SPEECH_CPS = {"km": 11.0, "en": 14.0}  # characters per second, only for planning before the voices exist


def _has(text: str, words: tuple[str, ...]) -> bool:
    return any((w in text) if not w.isascii() else re.search("(?<![a-z])" + re.escape(w) + "(?![a-z])", text) for w in words)


def contradictions(text: str, people: int = 0) -> list[str]:
    """What one shot cannot show at the same time. Found in the plan, before an expensive generation."""
    low, out = text.lower(), []
    for topic in dict.fromkeys(t for t, _, _ in CONFLICTS):
        found = [name for t, name, words in CONFLICTS if t == topic and _has(low, words)]
        if len(found) > 1 and not (topic == "posture" and people > 1):  # two people may sit and stand
            out.append(f"{topic}: {' and '.join(found)} in one shot")
    if people > MAX_PEOPLE:
        out.append(f"people: {people} in one shot; the local video model is reliable with up to {MAX_PEOPLE}")
    return out


def shot_type(scene: dict) -> str:
    text = f"{scene.get('shot') or ''} {scene.get('camera') or ''}".lower()
    for kind, words in SHOT_WORDS:
        if _has(text, words):
            return kind
    return "wide"


def _first_action(text: str) -> str:
    """The action word that comes first in the text wins ("sits on the steps" is sitting, not walking)."""
    low = text.lower()
    best: tuple[int, str] | None = None
    for kind, words in ACTIONS:
        for w in words:
            m = re.search("(?<![a-z])" + re.escape(w) + "(?![a-z])", low)
            if m and (best is None or m.start() < best[0]):
                best = (m.start(), kind)
    return best[1] if best else "standing"


def action_of(text: str) -> str:
    return _first_action(text)


def environment_of(scene: dict) -> list[str]:
    text = " ".join(str(scene.get(k) or "") for k in ("location", "visual", "lighting", "summary")).lower()
    return [motion for words, motion in ENVIRONMENT if _has(text, words)][:3]


def expression_of(text: str) -> str:
    low = text.lower()
    for words, expr in EXPRESSIONS:
        if any(w in low for w in words):
            return expr
    return "natural expression"


def time_of_day(scene: dict) -> str:
    text = f"{scene.get('lighting') or ''} {scene.get('visual') or ''} {scene.get('summary') or ''}".lower()
    for kind, words in TIME_WORDS:
        if _has(text, words):
            return kind
    return "day"


def objects_of(scene: dict) -> list[str]:
    text = f"{scene.get('visual') or ''} {scene.get('summary') or ''}".lower()
    return list(dict.fromkeys(m.group(1) for m in OBJECT_RE.finditer(text)))[:4]


def _sentence_for(name: str, text: str) -> str:
    """The clause right after a mention of this character ("Srey, kneeling before the lion, Lao standing tall" gives
    Srey "kneeling…" and Lao "standing tall"); the first mention that carries an action wins, else the whole text."""
    found = []
    for m in re.finditer(re.escape(name) + r"[^.;!?]*", text, flags=re.IGNORECASE):
        parts = [c for c in re.split(r",|(?<![a-z])and(?![a-z])", m.group(0)[len(name):]) if c.strip()]
        found += parts[:2]  # the name's own clause and the next one ("Thong, his face bruised, confronts …")
    return next((c for c in found if action_of_raw(c) != "standing"), found[0] if found else "")


def action_of_raw(text: str) -> str:
    return _first_action(text)


def speech_seconds(text: str, lang: str) -> float:
    return len(text) / SPEECH_CPS.get(lang, 12.0)


def plan_scene(scene: dict, cast: dict[str, dict], lang: str, *, clip_seconds: float = 5.0, frame: dict | None = None,
               speech: list[float] | None = None, style: str = "") -> list[dict]:
    """Shots for one scene. ``speech`` = real durations of narration + each dialogue line when known."""
    seq = int(scene["seq"])
    lines = [d for d in scene.get("dialogue") or [] if str(d.get("line") or "").strip()]
    narration = str(scene.get("narration") or "").strip()
    if speech is None:
        speech = ([speech_seconds(narration, lang)] if narration else []) + [speech_seconds(d["line"], lang) for d in lines]
    need = max(float(scene.get("duration_s") or 0), sum(speech) + 0.35 * max(0, len(speech) - 1) + 1.1)
    n = max(1, min(MAX_SHOTS_PER_SCENE, math.ceil(need / clip_seconds)))
    visual = str(scene.get("visual") or scene.get("summary") or "")
    base_type = shot_type(scene)
    env = environment_of(scene)
    tod = time_of_day(scene)
    present = characters.words(", ".join(storyboard_cast(scene, cast)), 40).split(", ") if cast else []
    present = [p for p in present if p]
    positions = {name: ("left", "right", "center")[i % 3] if len(present) > 1 else "center" for i, name in enumerate(present)}
    mood = f"{scene.get('mood') or ''} {visual}"
    # the speech timeline of the scene (same layout as the renderer: lead-in, then each part with a short pause)
    parts = (["narration"] if narration else []) + [i for i in range(len(lines))]
    windows, t = [], 0.4
    for d in speech[: len(parts)]:
        windows.append((t, t + d))
        t += d + 0.35
    seconds = round(min(clip_seconds, max(2.0, need / n)), 2)
    shots: list[dict] = []
    for k in range(n):
        # the spoken part that overlaps this shot the most (a short line inside a long shot still counts)
        lo, hi = k * seconds, (k + 1) * seconds
        overlaps = [(min(hi, b) - max(lo, a), i) for i, (a, b) in enumerate(windows)]
        best = max(overlaps, default=(0.0, -1))
        active = parts[best[1]] if best[0] > 0.05 else None
        line = lines[active] if isinstance(active, int) else None
        who = str((line or {}).get("character") or "")
        if k == 0:
            kind, focus = ("establishing" if base_type in ("wide", "establishing") and n > 2 else base_type), present
        elif line:
            kind = "close-up" if k % 2 else ("over-the-shoulder" if len(present) > 1 else "medium")
            focus = [who] if who.lower() in cast else present
        else:
            kind = ("medium", "tracking", "wide", "close-up")[(k - 1) % 4]
            focus = present
        subjects = []
        for name in focus or []:
            ch = cast.get(name.lower())
            act = action_of(_sentence_for(name, visual) or (visual if len(focus) == 1 else ""))
            speaks = bool(line) and name == who
            if speaks and act not in KEEP_WHILE_SPEAKING:
                act = "talking"
            own = next((d for d in lines if d.get("character") == name), None)
            subjects.append({
                "character": name, "position": positions.get(name, "center"), "action": act,
                "motion": ACTION_TEXT[act] + (", speaking quietly" if speaks and act != "talking" else ""), "expression": expression_of(f"{(line or own or {}).get('emotion') or ''} {mood}"),
                "look": characters.words(((ch or {}).get("data") or {}).get("look") or "", 24),
                "safety": characters.safety_words((ch or {}).get("data") or {}) if ch else "",
            })
        line_idx = [active] if isinstance(active, int) else []
        shots.append({
            "id": f"s{seq:03d}-{k + 1:02d}", "scene": seq, "index": k, "type": kind,
            "camera": CAMERA_FOR.get(kind, "steady camera"), "subjects": subjects, "environment_motion": env,
            "lighting": characters.words(str(scene.get("lighting") or ""), 12), "time_of_day": tod,
            "location": str(scene.get("location") or ""), "objects": objects_of(scene),
            "mood": characters.words(str(scene.get("mood") or ""), 6), "seconds": seconds,
            "dialogue_lines": line_idx, "narration": active == "narration",
            "transition": "fade" if k == 0 and seq > 1 else "cut",
            "start_frame": ("storyboard" if frame and frame.get("approved") and frame.get("image") else "text") if k == 0
                           else "previous_last_frame",
            "lip_sync": "needed" if line_idx else "none",
            "sfx": [m.split(" ")[0] for m in env] + (["footsteps"] if any(s["action"] in ("walking", "running") for s in subjects) else []),
            "style": style,
        })
    for s in shots:
        s["prompt"] = video_prompt(s, visual)
        s["key"] = hashlib.sha256(s["prompt"].encode()).hexdigest()[:16]
    return shots


def storyboard_cast(scene: dict, cast: dict[str, dict]) -> list[str]:
    names = [str(x) for x in scene.get("characters") or []] + [str(d.get("character") or "") for d in scene.get("dialogue") or []]
    visual = str(scene.get("visual") or "").lower()
    names += [c["name"] for k, c in cast.items() if k in visual]
    out: list[str] = []
    for n in names:
        ch = cast.get(n.lower())
        if ch and ch.get("kind") != "narrator" and n not in out and len(out) < 3:
            out.append(ch["name"])
    return out


STYLE_WORDS = {"realistic": "photorealistic cinematic film footage", "2d_animation": "2D animated film",
               "3d_animation": "3D animated film, Pixar-like rendering", "anime": "anime film"}


def video_prompt(shot: dict, visual: str) -> str:
    """One prompt for a text/image-to-video model: motion first (what moves), then look, place and light."""
    safety = [s["safety"] for s in shot["subjects"] if s.get("safety")]
    who = []
    for s in shot["subjects"]:
        who.append(f"{s['character']} ({s['look']}) on the {s['position']} {s['motion']}, {s['expression']}"
                   if s["position"] != "center" else f"{s['character']} ({s['look']}) {s['motion']}, {s['expression']}")
    parts = [
        STYLE_WORDS.get(shot.get("style") or "", "cinematic film footage"),
        f"{shot['type']} shot, {shot['camera']}",
        *dict.fromkeys(safety),
        "; ".join(who),
        ", ".join(shot["environment_motion"]),
        characters.words(visual, 28),
        f"{shot['time_of_day']}, {shot['lighting']}",
        "continuous natural motion, consistent character appearance, no text",
    ]
    return ". ".join(p for p in parts if p)


def plan_movie(screenplay: dict, cast: dict[str, dict], lang: str, *, frames: dict[int, dict] | None = None,
               clip_seconds: float = 5.0, style: str = "", speech: dict[int, list[float]] | None = None) -> dict:
    scenes = screenplay.get("scenes") or []
    shots: list[dict] = []
    for sc in scenes:
        shots += plan_scene(sc, cast, lang, clip_seconds=clip_seconds, frame=(frames or {}).get(int(sc["seq"])),
                            speech=(speech or {}).get(int(sc["seq"])), style=style)
    seconds = sum(s["seconds"] for s in shots)
    needs_sync = sum(1 for s in shots if s["lip_sync"] == "needed")
    return {"shots": shots, "count": len(shots), "seconds": round(seconds, 1), "clip_seconds": clip_seconds,
            "lip_sync_shots": needs_sync, "actions": sorted({x["action"] for s in shots for x in s["subjects"]}),
            "environment": sorted({e for s in shots for e in s["environment_motion"]})}
