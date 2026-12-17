"""AI Movie Director (អ្នកដឹកនាំរឿង AI): the creative layer on top of the Cinematic Director (``director``) and the shot
production (``production``).

It does not generate anything itself and adds no model: it reads the story, screenplay and cast, chooses a creative
vision for the genre, and writes structured direction into every shot of a realistic-video production —
cinematography (angle, distance, lens, depth of field, focus, composition, palette), each character's performance
(start/end position, body movement, expression, emotion, dialogue, interactions), dialogue delivery (mapped to what
the voices can really do: speed and pitch), lighting with continuity keys, a sound plan, and continuity
requirements. Generation, motion/subject checks, bounded repair (``VIDEO_REPAIR_ATTEMPTS``, default 3), owner review
and cutting stay in ``production``; the film editor is the existing Movie Studio assembly (``source='real'``).

Everything here is deterministic and rule-based (the same screenplay always gives the same direction) and editable.
What the video models cannot be *controlled* to do is said plainly: today's providers take a text prompt (and an
optional start picture) only, so camera, lens and lighting direction are written into the prompt — not sent as
camera-control parameters — and lip sync is not available. Creative approval here never authorises publishing.
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import time
from pathlib import Path

from ..config import Settings
from ..db import session
from ..moviestudio import characters, projects, storyboard
from . import director, production

MODES = ("auto", "assisted", "manual")
GENRES: dict[str, dict] = {
    # look, pacing and techniques per genre; "angle" is the default for dramatic beats, "hold" the planned shot length
    "realistic": {"label": "Realistic cinematic", "palette": "natural colours, true-to-life skin tones", "lighting": "natural motivated light",
                  "lens": "35mm", "dof": "moderate depth of field", "angle": "eye level", "moves": ("slow dolly in", "steady tracking"),
                  "pacing": "measured", "music": "subtle cinematic score", "intensity": 2},
    "action": {"label": "Action", "palette": "high contrast, teal and orange", "lighting": "hard directional light", "lens": "24mm wide",
               "dof": "deep focus", "angle": "low angle", "moves": ("dynamic handheld", "fast tracking"), "pacing": "fast",
               "music": "driving percussion", "intensity": 5},
    "horror": {"label": "Horror", "palette": "desaturated, cold blue-green, deep blacks", "lighting": "low-key light, hard shadows",
               "lens": "24mm wide", "dof": "shallow depth of field", "angle": "low angle", "moves": ("slow creeping push in", "static camera"),
               "pacing": "slow then sudden", "music": "low drones, silence before scares", "intensity": 4},
    "romance": {"label": "Romance", "palette": "warm pastel tones", "lighting": "soft golden light, gentle backlight", "lens": "85mm portrait",
                "dof": "shallow depth of field, soft bokeh", "angle": "eye level", "moves": ("slow dolly in", "gentle orbit"),
                "pacing": "slow", "music": "soft piano and strings", "intensity": 2},
    "drama": {"label": "Drama", "palette": "muted natural colours", "lighting": "soft side light", "lens": "50mm",
              "dof": "shallow depth of field", "angle": "eye level", "moves": ("slow push in", "static camera"), "pacing": "measured",
              "music": "restrained strings", "intensity": 3},
    "fantasy": {"label": "Fantasy", "palette": "rich saturated colours, magical glow", "lighting": "volumetric light rays",
                "lens": "24mm wide", "dof": "moderate depth of field", "angle": "low angle", "moves": ("sweeping crane move", "slow dolly in"),
                "pacing": "measured", "music": "orchestral, wonder", "intensity": 3},
    "scifi": {"label": "Science fiction", "palette": "cool blues with neon accents", "lighting": "practical neon and rim light",
              "lens": "24mm wide", "dof": "moderate depth of field", "angle": "low angle", "moves": ("smooth tracking", "slow dolly in"),
              "pacing": "measured", "music": "synth textures", "intensity": 3},
    "adventure": {"label": "Adventure", "palette": "vivid natural colours", "lighting": "bright natural daylight", "lens": "24mm wide",
                  "dof": "deep focus", "angle": "low angle", "moves": ("tracking shot following the subject", "aerial push in"),
                  "pacing": "lively", "music": "heroic orchestral theme", "intensity": 4},
    "comedy": {"label": "Comedy", "palette": "bright cheerful colours", "lighting": "even bright light", "lens": "35mm",
               "dof": "deep focus", "angle": "eye level", "moves": ("static camera", "quick pan"), "pacing": "quick",
               "music": "light playful tune", "intensity": 2},
    "historical": {"label": "Historical", "palette": "warm earthy tones, film grain", "lighting": "natural window light and firelight",
                   "lens": "50mm", "dof": "moderate depth of field", "angle": "eye level", "moves": ("slow dolly in", "static camera"),
                   "pacing": "measured", "music": "traditional instruments", "intensity": 2},
    "khmer_folklore": {"label": "Khmer folklore", "palette": "warm gold and jungle green, temple stone", "lighting": "golden hour light, mist",
                       "lens": "35mm", "dof": "moderate depth of field", "angle": "low angle", "moves": ("slow dolly in", "gentle crane move"),
                       "pacing": "measured", "music": "Khmer traditional instruments (pinpeat style)", "intensity": 3},
    "documentary": {"label": "Documentary", "palette": "natural colours", "lighting": "available natural light", "lens": "35mm",
                    "dof": "deep focus", "angle": "eye level", "moves": ("handheld", "static camera"), "pacing": "measured",
                    "music": "minimal ambient score", "intensity": 1},
    "mystery": {"label": "Mystery", "palette": "muted colours, deep shadows", "lighting": "low-key light, pools of light",
                "lens": "50mm", "dof": "shallow depth of field", "angle": "high angle", "moves": ("slow push in", "static camera"),
                "pacing": "slow", "music": "sparse suspense cues", "intensity": 3},
    "thriller": {"label": "Thriller", "palette": "cold desaturated tones", "lighting": "hard light, strong shadows", "lens": "35mm",
                 "dof": "shallow depth of field", "angle": "low angle", "moves": ("handheld", "slow push in"), "pacing": "tight",
                 "music": "pulsing tension score", "intensity": 4},
    "custom": {"label": "Custom", "palette": "", "lighting": "", "lens": "35mm", "dof": "moderate depth of field", "angle": "eye level",
               "moves": ("slow dolly in", "steady tracking"), "pacing": "measured", "music": "cinematic score", "intensity": 3},
}
GENRE_WORDS = (("khmer_folklore", ("folklore", "legend", "myth", "naga", "apsara", "neak ta", "temple guardian", "រឿងព្រេង")),
               ("horror", ("horror", "ghost", "haunt", "ខ្មោច")), ("romance", ("romance", "love", "ស្នេហា")),
               ("scifi", ("science fiction", "sci-fi", "scifi", "space", "robot", "future")), ("thriller", ("thriller",)),
               ("mystery", ("mystery", "detective", "secret")), ("comedy", ("comedy", "funny", "កំប្លែង")),
               ("documentary", ("documentary",)), ("historical", ("historical", "history", "angkor era", "ប្រវត្តិ")),
               ("action", ("action", "fight", "battle")), ("adventure", ("adventure", "quest", "journey", "jungle")),
               ("fantasy", ("fantasy", "magic", "magical")), ("drama", ("drama",)))
DISTANCE = {"establishing": "extreme wide", "wide": "wide", "medium": "medium", "close-up": "close-up",
            "over-the-shoulder": "medium close-up", "point-of-view": "point of view", "tracking": "medium wide", "dolly": "medium",
            "action": "medium wide"}
LENS_FOR = {"establishing": "18mm ultra wide", "wide": "24mm wide", "close-up": "85mm portrait", "over-the-shoulder": "50mm",
            "point-of-view": "28mm"}
EMOTIONS = (("fear", ("fear", "afraid", "scared", "terrified", "ominous", "danger", "tense", "suspense", "ខ្លាច", "ភ័យ", "គ្រោះថ្នាក់")),
            ("anger", ("angry", "anger", "rage", "furious", "greed", "ខឹង")), ("sadness", ("sad", "grief", "loss", "tears", "cry", "sorry", "សោក", "ស្តាយ", "យំ", "បាត់បង់")),
            ("joy", ("joy", "happy", "smile", "laugh", "celebrat", "victory", "សប្បាយ", "រីករាយ")),
            ("determination", ("determin", "resolve", "brave", "courage", "protect", "ក្លាហាន", "ការពារ")),
            ("wonder", ("wonder", "amaz", "magic", "mystic", "enchant", "awe", "អស្ចារ្យ")),
            ("calm", ("calm", "serene", "peace", "wise", "gentle", "relief", "ស្ងប់", "កុំបារម្ភ", "សុវត្ថិភាព")))
DELIVERY = {  # what the voices can actually change: speed (%) and pitch (Hz); whisper/shout are only approximated
    "fear": {"delivery": "tense, quick, slightly higher", "rate": 8, "pitch": 6, "pause_s": 0.25},
    "anger": {"delivery": "forceful, raised voice (shouting approximated by speed and pitch)", "rate": 10, "pitch": 4, "pause_s": 0.15},
    "sadness": {"delivery": "slow and soft", "rate": -12, "pitch": -6, "pause_s": 0.6},
    "joy": {"delivery": "bright, lively", "rate": 6, "pitch": 8, "pause_s": 0.2},
    "determination": {"delivery": "firm and steady", "rate": 0, "pitch": -2, "pause_s": 0.3},
    "wonder": {"delivery": "hushed, slow (whisper approximated)", "rate": -8, "pitch": 2, "pause_s": 0.5},
    "calm": {"delivery": "calm and warm", "rate": -4, "pitch": 0, "pause_s": 0.4},
    "neutral": {"delivery": "natural", "rate": 0, "pitch": 0, "pause_s": 0.35},
}
FACE = {"fear": "eyes wide, brows raised, lips parted", "anger": "brows drawn together, jaw tight", "sadness": "eyes downcast, lips trembling",
        "joy": "warm open smile, bright eyes", "determination": "steady gaze, set jaw", "wonder": "eyes wide in awe, soft open mouth",
        "calm": "relaxed face, gentle eyes", "neutral": "natural relaxed expression"}
SFX_FOR = {"walking": "footsteps", "running": "running footsteps, breathing", "fighting": "impacts, cloth movement",
           "dancing": "footsteps on the beat", "holding": "object handling", "sitting": "cloth rustle", "crying": "soft sobbing",
           "laughing": "laughter"}
LIGHT_FOR = {"night": "moonlight, cool blue night light", "sunset": "warm sunset light, long shadows", "sunrise": "soft sunrise light, pale gold",
             "day": "natural daylight"}
INTERIOR = ("inside", "interior", "room", "hall", "chamber", "house", "cave", "temple interior", "ខាងក្នុង")
IMPROVE = ("cinematic", "acting", "camera", "dialogue", "lighting", "consistency", "action")
CAMERA_CONTROL_NOTE = ("The available video models take a text prompt and an optional start picture only: camera, lens and lighting "
                       "direction is written into the prompt, not sent as camera-control parameters, so the model may not follow it.")


# ------------------------------------------------------------------ vision
def _has(text: str, words: tuple[str, ...]) -> bool:
    return director._has(text, words)


def detect_genre(project: dict, sp: dict) -> str:
    """Folklore words first (a Khmer legend is shot as folklore), then the project's own genre field, then the story's words;
    negated words ("not historical") do not count."""
    own = str(project.get("genre") or "").strip().lower().replace(" ", "_").replace("-", "_").replace("science_fiction", "scifi")
    text = " ".join([own, str(project.get("idea") or ""), str((sp.get("data") or {}).get("logline") or ""),
                     str((sp.get("data") or {}).get("title") or "")]).lower()
    text = re.sub(r"(?<![a-z])(?:not|no|never|without)\s+(?:a\s+|an\s+)?[a-z-]+", " ", text)
    folk = dict(GENRE_WORDS)["khmer_folklore"]
    if any((w in text) if not w.isascii() else re.search("(?<![a-z])" + re.escape(w), text) for w in folk):
        return "khmer_folklore"
    if own in GENRES:
        return own
    for g, words in GENRE_WORDS:  # word starts count ("haunt" matches "haunted"); Khmer words anywhere
        if any((w in text) if not w.isascii() else re.search("(?<![a-z])" + re.escape(w), text) for w in words):
            return g
    return "realistic"


def line_emotion(line: str, mood: str = "") -> str:
    """The emotion of one spoken line: its own words first, the scene mood only when the line itself is neutral."""
    e = emotion_of(line)
    return e if e != "neutral" else emotion_of(mood)


def emotion_of(text: str) -> str:
    low = text.lower()
    for name, words in EMOTIONS:
        if any(w in low for w in words):
            return name
    return "neutral"


def _relationships(scenes: list[dict], cast: dict[str, dict]) -> list[dict]:
    """Who shares scenes and talks to whom (counted from the screenplay, not invented)."""
    pairs: dict[tuple[str, str], int] = {}
    for sc in scenes:
        names = sorted(set(director.storyboard_cast(sc, cast)))
        for i, a in enumerate(names):
            for b in names[i + 1:]:
                pairs[(a, b)] = pairs.get((a, b), 0) + 1
    return [{"characters": [a, b], "shared_scenes": n} for (a, b), n in sorted(pairs.items(), key=lambda x: -x[1])][:12]


def lighting_key(scene: dict) -> str:
    """Scenes in the same place at the same time of day share one lighting key (lighting continuity)."""
    loc = re.sub(r"[^a-z0-9ក-៿]+", "-", str(scene.get("location") or "").lower()).strip("-")[:40] or "unknown"
    return f"{loc}@{director.time_of_day(scene)}"


def vision(project: dict, sp: dict, cast: dict[str, dict], genre: str = "", mode: str = "auto") -> dict:
    data = sp.get("data") or {}
    scenes = sp.get("scenes") or []
    g = genre if genre in GENRES else detect_genre(project, sp)
    look = GENRES[g]
    arc = []
    for sc in scenes:
        e = emotion_of(f"{sc.get('mood') or ''} {sc.get('summary') or ''} {sc.get('visual') or ''}")
        arc.append({"scene": int(sc["seq"]), "emotion": e, "intensity": min(5, look["intensity"] + (1 if e in ("fear", "anger") else 0)),
                    "lighting_key": lighting_key(sc), "time_of_day": director.time_of_day(sc)})
    people = []
    for c in cast.values():
        if c.get("kind") == "narrator":
            continue
        d = c.get("data") or {}
        people.append({"name": c["name"], "role": d.get("role") or c.get("kind") or "", "personality": characters.words(str(d.get("personality") or ""), 20),
                       "look": characters.words(str(d.get("look") or ""), 24), "voice": (c.get("voice") or {}).get("voice_id") or "default",
                       "reference": bool((c.get("reference") or {}).get("image"))})
    keys: dict[str, str] = {}
    for sc in scenes:
        k = lighting_key(sc)
        keys.setdefault(k, characters.words(str(sc.get("lighting") or ""), 12) or LIGHT_FOR[director.time_of_day(sc)])
    return {"genre": g, "genre_label": look["label"], "mode": mode if mode in MODES else "auto",
            "logline": str(data.get("logline") or data.get("synopsis") or project.get("idea") or "")[:400],
            "palette": look["palette"], "lighting_style": look["lighting"], "lens": look["lens"], "depth_of_field": look["dof"],
            "camera_style": ", ".join(look["moves"]), "pacing": look["pacing"], "music": look["music"],
            "emotional_arc": arc, "characters": people, "relationships": _relationships(scenes, cast), "lighting_keys": keys,
            "camera_control": CAMERA_CONTROL_NOTE,
            "lip_sync": "not available (no lip-sync model installed); dialogue shots are labelled",
            "at": time.time()}


# ------------------------------------------------------------------ direction of one shot
def _angle(shot: dict, emotion: str, look: dict) -> str:
    acts = {s["action"] for s in shot.get("subjects") or []}
    if shot["type"] == "establishing":
        return "high angle"
    if emotion == "fear" and shot["type"] in ("wide", "medium"):
        return "high angle"  # the character looks small and vulnerable
    if acts & {"fighting", "running"} or emotion in ("anger", "determination"):
        return "low angle"
    if shot["type"] in ("close-up", "over-the-shoulder"):
        return "eye level"
    return look["angle"]


def _movement(shot: dict, look: dict, emotion: str) -> str:
    acts = {s["action"] for s in shot.get("subjects") or []}
    if acts & {"running", "fighting"}:
        return "fast tracking shot following the action" if "fast" not in look["moves"][0] else look["moves"][0]
    if acts & {"walking"}:
        return "tracking shot following the subject"
    if shot["type"] == "establishing":
        return "slow aerial push in"
    if shot["type"] in ("close-up",) and emotion in ("sadness", "wonder", "fear"):
        return "very slow push in"
    if shot["type"] == "point-of-view":
        return "first-person handheld"
    return look["moves"][shot["index"] % len(look["moves"])]


def _positions(subjects: list[dict]) -> dict[str, tuple[str, str]]:
    out = {}
    for s in subjects:
        a = s["action"]
        start = f"{s['position']} of frame"
        if a in ("walking", "running"):
            end = "center of frame, closer to camera" if s["position"] != "center" else "further into the scene"
        elif a == "sitting":
            end = f"seated, {s['position']} of frame"
        elif a == "turning":
            end = f"{s['position']} of frame, facing the other way"
        else:
            end = start
        out[s["character"]] = (start, end)
    return out


def _objective(scene: dict, shot: dict, spoken: list[dict]) -> str:
    """What the viewer must understand from this shot."""
    acts = ", ".join(f"{s['character']} {s['action']}" for s in shot.get("subjects") or []) or "the place"
    said = "; ".join(str(d.get("line_en") or d.get("line") or "") for d in spoken)
    return (f"{scene.get('title') or scene.get('summary') or 'Scene'}: {acts}" + (f". Said: {said}" if said else ""))[:300]


def _relation(shot: dict, prev: dict | None) -> str:
    if not prev:
        return "first shot of the film"
    if int(prev["scene"]) == int(shot["scene"]):
        return f"continues {prev['id']}: same place, light and clothes"
    changes = [f"{k} {prev.get(f) or '?'} → {shot.get(f) or '?'}" for k, f in (("place", "location"), ("time", "time_of_day"))
               if (prev.get(f) or "") != (shot.get(f) or "")]
    return f"new scene after {prev['id']}" + (": " + ", ".join(changes) if changes else "")


def direct_shot(shot: dict, scene: dict, look: dict, cast: dict[str, dict], vis: dict, prev: dict | None = None) -> dict:
    """Director fields for one planned shot (the production keeps its own status, attempts and checks)."""
    line_ids = shot.get("dialogue_lines") or []
    lines = [d for d in scene.get("dialogue") or [] if str(d.get("line") or "").strip()]
    spoken = [lines[i] for i in line_ids if i < len(lines)]
    emotion = emotion_of(" ".join([str((spoken[0] if spoken else {}).get("emotion") or ""), str(scene.get("mood") or ""), shot.get("mood") or ""]))
    angle = _angle(shot, emotion, look)
    move = _movement(shot, look, emotion)
    pos = _positions(shot.get("subjects") or [])
    names = [s["character"] for s in shot.get("subjects") or []]
    objects = shot.get("objects") or []
    perf = []
    for s in shot.get("subjects") or []:
        own = next((d for d in spoken if str(d.get("character") or "") == s["character"]), None)
        e = emotion_of(f"{(own or {}).get('emotion') or ''} {emotion}") if own else emotion
        perf.append({
            "character": s["character"], "start_position": pos[s["character"]][0], "end_position": pos[s["character"]][1],
            "body_movement": s["motion"], "facial_expression": FACE[e], "emotional_state": e,
            "dialogue": str((own or {}).get("line") or ""), "dialogue_en": str((own or {}).get("line_en") or ""),
            "interaction": (f"faces and reacts to {', '.join(n for n in names if n != s['character'])}" if len(names) > 1 else ""),
            "environment_interaction": (f"{director.ACTION_TEXT['holding']}: {objects[0]}" if s["action"] == "holding" and objects else
                                        "moves through the environment" if s["action"] in ("walking", "running") else ""),
        })
    dlg = []
    for d in spoken:
        e = emotion_of(str(d.get("emotion") or "") + " " + emotion)
        dlg.append({"character": str(d.get("character") or ""), "line": str(d.get("line") or ""), "emotion": e} | DELIVERY[e])
    key = lighting_key(scene)
    tod = director.time_of_day(scene)
    loc = str(scene.get("location") or "").lower()
    light = vis["lighting_keys"].get(key) or LIGHT_FOR[tod]
    if any(w in loc for w in INTERIOR) and tod == "night":
        light += ", warm candle or lantern light"
    if vis["genre"] == "horror":
        light += ", dramatic shadows"
    sfx = list(dict.fromkeys([SFX_FOR[s["action"]] for s in shot.get("subjects") or [] if s["action"] in SFX_FOR]
                             + [m.split(" ")[0] for m in shot.get("environment_motion") or []]))
    continuity = [f"{p['character']}: same face, hair and clothing as the reference sheet" for p in perf]
    if shot.get("start_frame") == "previous_last_frame":
        continuity.append("continues from the last frame of the previous shot")
    if prev and int(prev["scene"]) == int(shot["scene"]):
        continuity.append(f"same lighting as the previous shot ({light})")
        keep = {s["character"]: s["position"] for s in prev.get("subjects") or []}
        for s in shot.get("subjects") or []:
            if s["character"] in keep and keep[s["character"]] != s["position"] and "center" not in (keep[s["character"]], s["position"]):
                continuity.append(f"screen direction: {s['character']} stays on the {keep[s['character']]}")
    continuity += [f"keep the {o}" for o in objects[:2]]
    refs = [n for n in names if (cast.get(n.lower()) or {}).get("reference", {}).get("image")]
    cam = {"distance": DISTANCE.get(shot["type"], "medium"), "angle": angle, "movement": move,
           "lens": LENS_FOR.get(shot["type"], look["lens"]), "depth_of_field": "shallow depth of field" if shot["type"] in (
               "close-up", "over-the-shoulder") else look["dof"],
           "focus": (names[0] if len(names) == 1 else (str(spoken[0].get("character")) if spoken else "the scene")) if names else "the environment",
           "composition": ("symmetrical, centered" if shot["type"] == "establishing" else
                           "rule of thirds, two characters facing each other" if len(names) > 1 else "rule of thirds"),
           "control": "prompt only"}
    out = {
        "direction": {
            "objective": _objective(scene, shot, spoken), "previous": _relation(shot, prev),
            "description": f"{cam['distance']} {shot['type']} shot, {angle}, {move}" + (f" — {', '.join(names)}" if names else ""),
            "camera": cam, "performances": perf, "dialogue_direction": dlg, "emotion": emotion,
            "lighting": {"key": key, "description": light, "time_of_day": tod, "palette": vis["palette"]},
            "sound": {"dialogue": [f"{d['character']}: {d['delivery']}" for d in dlg], "music": vis["music"] if not spoken else f"{vis['music']} (ducked under the voices)",
                      "ambience": shot.get("environment_motion") or [], "sfx": sfx, "silence": emotion == "fear" and not spoken,
                      "transition": "music swells into the cut" if shot.get("transition") == "fade" else "straight cut",
                      "status": "planned here; the AI Sound Director makes the effects, ambience, score and mix per scene (Sound tab)"},
            "continuity": continuity, "reference_images": refs, "lip_sync": "not available" if spoken else "none needed",
        },
    }
    return out


def direction_prompt(shot: dict, visual: str) -> tuple[str, str]:
    """(prompt, negative prompt): the Cinematic Director's prompt plus the director's camera, acting and light words."""
    d = shot["direction"]
    cam = d["camera"]
    acting = "; ".join(f"{p['character']} {p['facial_expression']}" + (f", {p['interaction']}" if p["interaction"] else "")
                       for p in d["performances"])
    extra = [f"{cam['angle']}, {cam['lens']} lens, {cam['depth_of_field']}, {cam['composition']}",
             acting, f"{d['lighting']['description']}, {d['lighting']['palette']}" if d["lighting"]["palette"] else d["lighting"]["description"]]
    base = director.video_prompt(shot | {"camera": cam["movement"]}, visual)  # one camera instruction, not "static" and "push in" together
    prompt = ". ".join([base] + [x for x in extra if x])
    negative = ("static image, frozen frame, slideshow, still photo, morphing face, extra limbs, distorted hands, flicker, text, watermark, "
                "subtitles, logo, inconsistent clothing")
    return prompt[:1700], negative


# ------------------------------------------------------------------ production with direction
def _context(settings: Settings, project_id: str, version: int) -> tuple[dict, dict, dict, dict[str, dict]]:
    p = projects.get(settings, project_id)
    sb = storyboard.get(settings, project_id, version)
    if not p or not sb:
        raise ValueError("Movie project or storyboard not found")
    sp = projects.screenplay(settings, project_id, sb["screenplay_version"]) or {}
    cast = {c["name"].lower(): c for c in characters.list_characters(settings, p["universe"])}
    return p, sb, sp, cast


def apply(shots: list[dict], sp: dict, cast: dict[str, dict], vis: dict) -> list[dict]:
    look = GENRES[vis["genre"]]
    scenes = {int(sc["seq"]): sc for sc in sp.get("scenes") or []}
    out, prev = [], None
    for sh in shots:
        sc = scenes.get(int(sh["scene"]), {"seq": sh["scene"]})
        if sh.get("status") in production.DONE_SHOTS:  # accepted shots keep their direction (regenerate them to change it)
            out.append(sh)
            prev = sh
            continue
        sh = sh | direct_shot(sh, sc, look, cast, vis, prev)
        sh["prompt"], sh["negative"] = direction_prompt(sh, str(sc.get("visual") or sc.get("summary") or ""))
        sh["key"] = hashlib.sha256(sh["prompt"].encode()).hexdigest()[:16]
        out.append(sh)
        prev = sh
    return out


def direct(settings: Settings, prod_id: str, genre: str = "", mode: str = "auto") -> dict:
    """Write the vision and the direction of every shot into a production that has its shot list."""
    pr = production.get(settings, prod_id)
    if not pr:
        raise ValueError("Production not found")
    p, sb, sp, cast = _context(settings, pr["project_id"], pr["storyboard_version"])
    vis = vision(p, sp, cast, genre, mode)
    shots = apply(pr["shots"], sp, cast, vis)
    for sh in shots:
        sh["revisions"] = [{"at": time.time(), "by": "director", "change": "directed", "fields": []}]
    production.save(settings, prod_id, shots=shots, settings=pr["settings"] | {"director": vis})
    return production.get(settings, prod_id)  # type: ignore[return-value]


def start(settings: Settings, project_id: str, version: int = 0, *, genre: str = "", mode: str = "auto", aspect: str = "9:16",
          clip_seconds: float = 5.0, provider: str = "auto", max_shots: int = 120, gen_quality: str = "", keep_look: bool = False) -> dict:
    """A directed production: the Cinematic Director's shot list, then the Movie Director's vision and direction.
    ``version`` 0 = the project's latest storyboard; a project without one is *prepared* by the movie workflow first
    (screenplay → character sheets → storyboard → shot plan), then directed."""
    p = projects.get(settings, project_id)
    if not p:
        raise ValueError("Movie project not found")
    if genre and genre not in GENRES:
        raise ValueError(f"Unknown style {genre}")
    if not version:
        sbs = storyboard.versions(settings, project_id)
        version = sbs[0]["version"] if sbs else 0
    mode_v = settings.default_movie_mode if settings.default_movie_mode in production.GENERATIVE else "REALISTIC_VIDEO"
    name = p.get("title") or p["idea"][:60]
    if not version:
        pr = production.create_pending(settings, project_id=project_id, title=f"Directed: {name}", mode=mode_v, aspect=aspect,
                                       clip_seconds=clip_seconds, provider=provider, max_shots=max_shots, gen_quality=gen_quality,
                                       keep_look=keep_look)
        pending = {"pending": True, "genre": genre, "genre_label": GENRES[genre]["label"] if genre else "", "mode": mode if mode in MODES else "auto"}
        chain = {"on": True, "quality": "preview", "by": "director", "at": time.time(), "prepare": True,
                 "hold_after_plan": mode != "auto"}  # assisted/manual: stop when the plan is ready for review
        production.save(settings, pr["id"], settings=pr["settings"] | {"director": pending, "chain": chain})
        return production.get(settings, pr["id"])  # type: ignore[return-value]
    _context(settings, project_id, version)  # the storyboard exists
    pr = production.create(settings, source="movie", mode=mode_v, project_id=project_id, version=version, aspect=aspect,
                           clip_seconds=clip_seconds, provider=provider, style="realistic", max_shots=max_shots,
                           title=f"Directed: {name} (v{version})", gen_quality=gen_quality, keep_look=keep_look)
    pr = direct(settings, pr["id"], genre, mode)
    chain = {"on": mode == "auto", "quality": "preview", "by": "director", "at": time.time()}  # assisted/manual: the owner switches it on
    production.save(settings, pr["id"], settings=pr["settings"] | {"chain": chain})
    return production.get(settings, pr["id"])  # type: ignore[return-value]


def is_pending(pr: dict) -> bool:
    return bool(((pr.get("settings") or {}).get("director") or {}).get("pending"))


def is_directed(pr: dict) -> bool:
    return bool((pr.get("settings") or {}).get("director"))


def _load(settings: Settings, prod_id: str) -> dict:
    pr = production.get(settings, prod_id)
    if not pr or not is_directed(pr):
        raise ValueError("Directed production not found")
    return pr


def _revise(shot: dict, by: str, change: str, fields: list[str], before: dict) -> dict:
    revs = list(shot.get("revisions") or [])
    revs.append({"at": time.time(), "by": by[:80], "change": change[:200], "fields": fields, "before": before})
    return shot | {"revisions": revs[-30:]}


def _replan(settings: Settings, pr: dict, shot: dict) -> dict:
    p, _, sp, cast = _context(settings, pr["project_id"], pr["storyboard_version"])
    sc = next((x for x in sp.get("scenes") or [] if int(x["seq"]) == int(shot["scene"])), {})
    shot["prompt"], shot["negative"] = direction_prompt(shot, str(sc.get("visual") or sc.get("summary") or ""))
    shot["key"] = hashlib.sha256(shot["prompt"].encode()).hexdigest()[:16]
    return shot


def _reset(shot: dict) -> dict:
    """Back to planned so the next run generates it again; earlier attempts are kept (revision history)."""
    if shot["status"] == "planned":
        return shot
    return shot | {"status": "planned", "accepted": None, "retry_round": int(shot.get("retry_round") or 0) + 1}


EDITABLE = {"camera.angle", "camera.movement", "camera.distance", "camera.lens", "camera.depth_of_field", "camera.composition", "camera.focus",
            "lighting.description", "emotion", "type", "seconds"}


def edit_shot(settings: Settings, prod_id: str, shot_id: str, changes: dict, actor: str = "owner") -> dict:
    """Owner edit of a shot's direction (camera, lighting, emotion, performances, type, length). The shot is generated again."""
    pr = _load(settings, prod_id)
    shots = pr["shots"]
    i = next((k for k, s in enumerate(shots) if s["id"] == shot_id), None)
    if i is None:
        raise ValueError("Shot not found")
    sh = json.loads(json.dumps(shots[i]))
    before, fields = {}, []
    for k, v in changes.items():
        if k == "performances":
            if not isinstance(v, list):
                raise ValueError("performances must be a list")
            byname = {p["character"]: p for p in sh["direction"]["performances"]}
            for item in v:
                cur = byname.get(str(item.get("character")))
                if not cur:
                    raise ValueError(f"{item.get('character')} is not in this shot")
                for f in ("body_movement", "facial_expression", "start_position", "end_position", "interaction", "environment_interaction"):
                    if f in item:
                        before[f"{cur['character']}.{f}"] = cur[f]
                        cur[f] = str(item[f])[:200]
                        fields.append(f"{cur['character']}.{f}")
            continue
        if k not in EDITABLE:
            raise ValueError(f"{k} cannot be edited here")
        if k == "seconds":
            v = float(v)
            if not 2 <= v <= 8:
                raise ValueError("A shot is 2 to 8 seconds")
            before[k] = sh["seconds"]
            sh["seconds"] = round(v, 2)
        elif k == "type":
            if v not in director.SHOT_TYPES:
                raise ValueError(f"Shot type must be one of {', '.join(director.SHOT_TYPES)}")
            before[k] = sh["type"]
            sh["type"] = v
        elif k == "emotion":
            if v not in DELIVERY:
                raise ValueError(f"Emotion must be one of {', '.join(DELIVERY)}")
            before[k] = sh["direction"]["emotion"]
            sh["direction"]["emotion"] = v
            for p in sh["direction"]["performances"]:
                p["emotional_state"], p["facial_expression"] = v, FACE[v]
        else:
            grp, f = k.split(".")
            before[k] = sh["direction"][grp].get(f)
            sh["direction"][grp][f] = str(v)[:200]
        fields.append(k)
    if not fields:
        raise ValueError("Nothing to change")
    sh = _reset(_replan(settings, pr, _revise(sh, actor, "edited", fields, before)))
    shots[i] = sh
    pr["result"].pop("cut", None)
    production.save(settings, prod_id, shots=shots, result=pr["result"], status=production._overall(shots))
    return production.get(settings, prod_id)  # type: ignore[return-value]


def improve(settings: Settings, prod_id: str, aspect: str, *, scene: int | None = None, shot_id: str = "", actor: str = "owner") -> dict:
    """Fixed, explainable improvements (no free-form commands): stronger acting, camera, dialogue, lighting, consistency,
    action realism or overall cinematic look, for one shot, one scene or the whole movie. Changed shots are generated again."""
    if aspect not in IMPROVE:
        raise ValueError(f"Choose one of: {', '.join(IMPROVE)}")
    pr = _load(settings, prod_id)
    shots = pr["shots"]
    vis = pr["settings"]["director"]
    look = GENRES[vis["genre"]]
    touched = 0
    for i, sh in enumerate(shots):
        if (shot_id and sh["id"] != shot_id) or (scene is not None and int(sh["scene"]) != int(scene)):
            continue
        d = json.loads(json.dumps(sh["direction"]))
        before = {"direction": sh["direction"]}
        if aspect == "acting":
            for p in d["performances"]:
                p["facial_expression"] = FACE[p["emotional_state"]] + ", clearly readable emotion, natural blinking and breathing"
                p["body_movement"] += ", expressive body language with deliberate gestures"
        elif aspect == "camera":
            d["camera"]["movement"] = look["moves"][(sh["index"] + 1) % len(look["moves"])]
            d["camera"]["composition"] += ", strong foreground depth"
        elif aspect == "dialogue":
            for x in d["dialogue_direction"]:
                x["rate"], x["pitch"] = x["rate"] - 4, x["pitch"] + (2 if x["emotion"] in ("joy", "fear", "anger") else -2)
                x["pause_s"] = round(x["pause_s"] + 0.15, 2)
                x["delivery"] += ", more emotional, with pauses"
        elif aspect == "lighting":
            d["lighting"]["description"] += ", cinematic backlight and soft contrast"
        elif aspect == "consistency":
            d["continuity"] = list(dict.fromkeys(d["continuity"] + ["identical face, hairstyle and clothing in every shot",
                                                                    "start from the previous shot's last frame"]))
            sh["start_frame"] = sh["start_frame"] if sh["index"] == 0 else "previous_last_frame"
        elif aspect == "action":
            for p in d["performances"]:
                p["body_movement"] += ", realistic weight and momentum, natural motion blur"
            sh["seconds"] = min(sh["seconds"], 4.0)  # short, achievable action shots
        elif aspect == "cinematic":
            d["camera"]["lens"], d["camera"]["depth_of_field"] = d["camera"]["lens"], "shallow depth of field, anamorphic look"
            d["lighting"]["description"] += ", film grain, cinematic colour grade"
        sh = _revise(sh | {"direction": d}, actor, f"improve {aspect}", [aspect], before)
        shots[i] = _reset(_replan(settings, pr, sh))
        touched += 1
    if not touched:
        raise ValueError("No matching shot")
    pr["result"].pop("cut", None)
    production.save(settings, prod_id, shots=shots, result=pr["result"], status=production._overall(shots))
    return production.get(settings, prod_id) | {"changed": touched}  # type: ignore[operator]


def regenerate(settings: Settings, prod_id: str, *, scene: int | None = None, shot_id: str = "", actor: str = "owner") -> dict:
    """Only the chosen shot or scene is generated again (earlier attempts stay in the history); the rest is kept."""
    pr = _load(settings, prod_id)
    shots, n = pr["shots"], 0
    for i, sh in enumerate(shots):
        if (shot_id and sh["id"] == shot_id) or (scene is not None and not shot_id and int(sh["scene"]) == int(scene)):
            shots[i] = _reset(_revise(sh, actor, "regenerate", [], {}))
            n += 1
    if not n:
        raise ValueError("No matching shot")
    pr["result"].pop("cut", None)
    production.save(settings, prod_id, shots=shots, result=pr["result"], status=production._overall(shots))
    return production.get(settings, prod_id) | {"changed": n}  # type: ignore[operator]


def change_style(settings: Settings, prod_id: str, genre: str, actor: str = "owner") -> dict:
    """New genre: every shot that is not accepted yet is directed again (accepted shots are kept until regenerated)."""
    if genre not in GENRES:
        raise ValueError(f"Unknown style {genre}")
    pr = _load(settings, prod_id)
    if is_pending(pr):  # still being prepared: the style is used when the shots are directed
        d = pr["settings"]["director"] | {"genre": genre, "genre_label": GENRES[genre]["label"]}
        production.save(settings, prod_id, settings=pr["settings"] | {"director": d})
        return production.get(settings, prod_id)  # type: ignore[return-value]
    p, _, sp, cast = _context(settings, pr["project_id"], pr["storyboard_version"])
    vis = vision(p, sp, cast, genre, pr["settings"]["director"].get("mode", "auto"))
    shots = apply(pr["shots"], sp, cast, vis)
    shots = [_revise(s, actor, f"style {genre}", ["style"], {}) if s.get("status") not in production.DONE_SHOTS else s for s in shots]
    production.save(settings, prod_id, shots=shots, settings=pr["settings"] | {"director": vis})
    return production.get(settings, prod_id)  # type: ignore[return-value]


# ------------------------------------------------------------------ continuity director
def continuity_plan(pr: dict, cast: dict[str, dict]) -> list[dict]:
    """Problems visible in the plan itself (before anything is generated)."""
    out = []
    shots = pr["shots"]
    for a, b in zip(shots, shots[1:], strict=False):
        if int(a["scene"]) != int(b["scene"]):
            continue
        if a.get("time_of_day") != b.get("time_of_day"):
            out.append({"shot": b["id"], "kind": "time_of_day", "detail": f"{a.get('time_of_day')} → {b.get('time_of_day')} inside one scene"})
        la, lb = (a.get("direction") or {}).get("lighting", {}).get("key"), (b.get("direction") or {}).get("lighting", {}).get("key")
        if la and lb and la != lb:
            out.append({"shot": b["id"], "kind": "lighting", "detail": f"lighting key {la} → {lb} inside one scene"})
    for sh in shots:
        out += [{"shot": sh["id"], "kind": "contradiction", "detail": d + " (edit the shot before generating)"}
                for d in director.contradictions(str(sh.get("prompt") or ""), len(sh.get("subjects") or []))]
        for s in sh.get("subjects") or []:
            ch = cast.get(s["character"].lower())
            if not ch:
                out.append({"shot": sh["id"], "kind": "character", "detail": f"{s['character']} is not in the cast"})
            elif not (ch.get("reference") or {}).get("image"):
                out.append({"shot": sh["id"], "kind": "reference", "detail": f"{s['character']} has no reference sheet (identity cannot be held)"})
    seen = set()
    return [x for x in out if (x["shot"], x["kind"], x["detail"]) not in seen and not seen.add((x["shot"], x["kind"], x["detail"]))]  # type: ignore[func-returns-value]


def mean_rgb(path: Path, at: str) -> tuple[float, float, float] | None:
    """Average colour of the first (``at='first'``) or last frame of a clip (objective, FFmpeg only)."""
    args = ["ffmpeg", "-hide_banner", "-loglevel", "error"] + (["-sseof", "-0.2"] if at == "last" else []) + [
        "-i", str(path), "-frames:v", "1", "-vf", "scale=1:1:flags=area", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    try:
        raw = subprocess.run(args, capture_output=True, timeout=60, check=True).stdout
    except (subprocess.SubprocessError, OSError):
        return None
    return (raw[0], raw[1], raw[2]) if len(raw) >= 3 else None


LIGHT_JUMP = 60.0  # summed RGB difference between the end of one shot and the start of the next in the same scene


def continuity_clips(settings: Settings, pr: dict) -> list[dict]:
    """Measured problems between accepted shots of the same scene: a big jump in overall colour/brightness at a cut
    (lighting or location continuity). Objective measurement; it cannot see faces or clothes."""
    from ..repository import AssetRepo

    repo = AssetRepo(settings)

    def path_of(aid: str) -> Path | None:
        a = repo.get(aid)
        p = settings.assets_dir / aid / a["filename"] if a else None
        return p if p and p.is_file() else None

    out = []
    shots = [s for s in pr["shots"] if s["status"] in production.DONE_SHOTS and s.get("accepted")]
    for a, b in zip(shots, shots[1:], strict=False):
        if int(a["scene"]) != int(b["scene"]):
            continue
        pa, pb = path_of(a["accepted"]["asset_id"]), path_of(b["accepted"]["asset_id"])
        if not pa or not pb:
            continue
        ca, cb = mean_rgb(pa, "last"), mean_rgb(pb, "first")
        if ca and cb:
            diff = sum(abs(x - y) for x, y in zip(ca, cb, strict=True))
            if diff > LIGHT_JUMP:
                out.append({"shot": b["id"], "kind": "lighting_jump", "detail": f"colour/brightness jumps by {diff:.0f} (of 765) at the cut from {a['id']}",
                            "repair": "regenerate this shot from the previous shot's last frame"})
    return out


# ------------------------------------------------------------------ dashboard
def review(settings: Settings, pr: dict) -> dict:
    """Director review: objective checks per shot (motion, subject, continuity) kept apart from what is not assessed."""
    _, _, _, cast = _context(settings, pr["project_id"], pr["storyboard_version"])
    shots = pr["shots"]
    failed = [{"shot": s["id"], "scene": s["scene"], "attempts": len(s["attempts"]),
               "last": ((s["attempts"][-1] if s["attempts"] else {}).get("qc") or {}).get("verdict"),
               "reason": (s["attempts"][-1] if s["attempts"] else {}).get("rejected_for") or
               ((s["attempts"][-1] if s["attempts"] else {}).get("qc") or {}).get("reason") or (s["attempts"][-1] if s["attempts"] else {}).get("error", "")}
              for s in shots if s["status"] == "needs_owner_review"]
    return {
        "objective": {"accepted": sum(s["status"] in production.DONE_SHOTS for s in shots), "failed": failed,
                      "continuity_plan": continuity_plan(pr, cast), "continuity_clips": continuity_clips(settings, pr)},
        "visual": [{"shot": s["id"], "scene": s["scene"], "status": v["status"], "people": v.get("same_people", "not_asked"), "people_note": v.get("people_note", ""),
                    "seen": v.get("seen", ""), "faults": v.get("faults", []), "model": v.get("model", ""), "note": v.get("note", "")}
                   for s in shots if (v := ((s.get("accepted") or (s["attempts"][-1] if s["attempts"] else {})).get("visual")))],
        "not_assessed": ["acting quality, facial expressions and emotion (owner review; the visual review only looks for clear faults)",
                         "dialogue/lip synchronisation (no lip-sync model)", "whether the camera direction was followed (prompt-only control)"],
    }


def progress(settings: Settings, pr: dict) -> dict:
    shots = pr["shots"]
    done = sum(s["status"] in production.DONE_SHOTS + ("skipped",) for s in shots)
    times = [a["took_s"] for s in shots for a in s["attempts"] if a.get("took_s")]
    left = len(shots) - done
    eta = round(left * (sum(times) / len(times)) * 1.5) if times else None
    return {"shots": len(shots), "done": done, "needs_review": sum(s["status"] == "needs_owner_review" for s in shots),
            "planned": sum(s["status"] == "planned" for s in shots), "attempts": sum(len(s["attempts"]) for s in shots),
            "eta_s": eta, "eta_basis": (f"measured average of {len(times)} attempt(s) × 1.5 for repairs" if times else
                                        "unknown until the first shot has been generated")}


PIPELINE = (
    ("master_agent", "AI Master Agent selects a production opportunity"), ("story", "AI Story Writer"), ("screenplay", "AI Screenwriter"),
    ("vision", "AI Movie Director: creative vision"), ("characters", "AI Character Designer: reference sheets"),
    ("shots", "AI Cinematographer: shot plan"), ("acting", "AI Acting Director: performances"), ("video", "AI Video Generator"),
    ("dialogue", "AI Dialogue Director: speech"), ("sound", "AI Sound Director: audio plan"), ("review", "AI Movie Director: shot review"),
    ("repair", "AI Repair Agent"), ("edit", "AI Film Editor: assembly"), ("poster", "AI Poster Studio"), ("trailer", "AI Trailer Generator"),
    ("reels", "AI Reel Generator"), ("qc", "AI Quality Inspector"), ("approval", "Telegram owner approval"),
    ("publish", "AI Publisher (approved content only)"), ("analytics", "AI Growth Agent (actual analytics)"),
)


def _published(settings: Settings, project_id: str, version: int) -> tuple[str, str]:
    """Posts of approved movie pieces (movie_export jobs): their real publishing status, nothing assumed."""
    with session(settings) as c:
        rows = c.execute("SELECT p.status, p.platform, j.params FROM publish_jobs p JOIN jobs j ON j.id=p.video_job_id "
                         "WHERE j.kind='movie_export'").fetchall()
    mine = [r for r in rows if (lambda d: d.get("project_id") == project_id and d.get("version") == version)(json.loads(r["params"] or "{}"))]
    if not mine:
        return "todo", "approved pieces only, after a separate publishing approval"
    counts: dict[str, int] = {}
    for r in mine:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    st = "done" if all(r["status"] == "published" for r in mine) else "waiting"
    return st, ", ".join(f"{n} {k}" for k, n in sorted(counts.items()))


def _prep_pipeline(settings: Settings, pr: dict) -> list[dict]:
    """The workflow of a production that is still being prepared (no storyboard yet)."""
    from . import chain as wf

    p = projects.get(settings, pr["project_id"]) or {}
    sp = projects.screenplay(settings, pr["project_id"]) or {}
    cast = [c for c in characters.list_characters(settings, p["universe"]) if c.get("kind") != "narrator"] if p else []
    refs = sum(bool((c.get("reference") or {}).get("image")) for c in cast)
    sbs = storyboard.versions(settings, pr["project_id"])
    ch = wf.cfg(pr)
    sp_state = {"ready": "done", "generating": "in progress", "failed": "failed"}.get(sp.get("status", ""), "todo")
    state = {
        "master_agent": ("on" if ch.get("on") else "off", "preparing the movie" + (f"; stopped: {ch['stopped']}" if ch.get("stopped") else "")),
        "story": ("done" if p.get("idea") else "todo", (p.get("idea") or "")[:80]),
        "screenplay": (sp_state, f"v{sp['version']}, {len(sp.get('scenes') or [])} scenes" if sp else "not written yet"),
        "vision": ("planned", pr["settings"]["director"].get("genre_label") or "chosen from the screenplay"),
        "characters": ("done" if cast and refs == len(cast) else "partial" if refs else "todo", f"{refs}/{len(cast)} reference sheets"),
        "shots": ("in progress" if sbs else "todo", f"storyboard v{sbs[0]['version']} {sbs[0]['status']}" if sbs else "storyboard not made yet"),
    }
    return [{"step": k, "label": label, "status": state.get(k, ("todo", ""))[0], "detail": state.get(k, ("todo", ""))[1]} for k, label in PIPELINE]


def pipeline(settings: Settings, pr: dict) -> list[dict]:
    """Where this movie is in the 20-step workflow, from stored evidence only (nothing is assumed done)."""
    from ..moviestudio import assembly, review as mreview

    if is_pending(pr):
        return _prep_pipeline(settings, pr)
    p, sb, sp, cast = _context(settings, pr["project_id"], pr["storyboard_version"])
    shots = pr["shots"]
    from . import chain as wf

    ch = wf.cfg(pr)
    order = ("final", "preview") if ch.get("quality") == "final" else ("preview", "final")
    rk = next((assembly.render_key(q, "real") for q in order if (sb.get("movie") or {}).get(assembly.render_key(q, "real"))),
              assembly.render_key(order[0], "real"))
    real = (sb.get("movie") or {}).get(rk) or {}
    promo = real.get("promo") or {}
    refs = [c for c in cast.values() if c.get("kind") != "narrator"]
    revs = mreview.state(settings, p["id"], sb["version"], rk) if real else {}
    gen = [s for s in shots if s["attempts"]]
    state = {
        "master_agent": ("on" if ch.get("on") else "off", ("automatic workflow on: every step is logged in the Master Agent's decisions"
                                                            if ch.get("on") else "automatic workflow off: the owner starts each step")
                         + (f"; stopped: {ch['stopped']}" if ch.get("stopped") else "")),
        "story": ("done" if p.get("idea") else "todo", p.get("idea", "")[:80]),
        "screenplay": ("done" if sp.get("scenes") else "todo", f"v{sb['screenplay_version']}, {len(sp.get('scenes') or [])} scenes"),
        "vision": ("done", pr["settings"]["director"]["genre_label"]),
        "characters": ("done" if refs and all((c.get("reference") or {}).get("image") for c in refs) else "partial",
                       f"{sum(bool((c.get('reference') or {}).get('image')) for c in refs)}/{len(refs)} reference sheets"),
        "shots": ("done", f"{len(shots)} shots"), "acting": ("done", "performances written for every shot"),
        "video": ("done" if all(s["status"] in production.DONE_SHOTS + ("skipped",) for s in shots) else "in progress" if gen else "todo",
                  f"{sum(s['status'] in production.DONE_SHOTS for s in shots)}/{len(shots)} shots accepted"),
        "dialogue": ("planned", "delivery mapped to voice speed/pitch; voices are made when the scenes are cut"),
        "sound": _sound_state(settings, p["id"], sb["version"]),
        "review": ("done" if gen else "todo", "motion + subject checks per attempt"),
        "repair": ("done" if any(len(s["attempts"]) > 1 for s in shots) else "n/a" if gen else "todo", "bounded automatic retries"),
        "edit": ("done" if real else "todo", real.get("file", "Finish the movie with source 'real'")),
        "poster": ("done" if promo.get("posters") else "todo", ""), "trailer": ("done" if promo.get("trailer") else "todo", ""),
        "reels": ("done" if promo.get("reels") else "todo", ""), "qc": ((real.get("qc") or {}).get("status") or "todo", ""),
        "approval": ("done" if revs and all(r["status"] == "approved" for r in revs.values()) else "waiting" if revs else "todo", ""),
        "publish": _published(settings, p["id"], sb["version"]),
        "analytics": ("n/a", "after publishing (actual platform figures only)"),
    }
    return [{"step": k, "label": label, "status": state[k][0], "detail": state[k][1]} for k, label in PIPELINE]


def _sound_state(settings, pid: str, version: int) -> tuple[str, str]:
    """The AI Sound Director's progress for this storyboard: scenes designed and their QC status."""
    from ..sound import director as sound

    recs = sound.all_for(settings, pid, version)
    if not recs:
        return ("todo", "run the AI Sound Director (dialogue, effects, ambience, score, mix, QC)")
    st = [r["result"].get("status") for r in recs.values()]
    bad = sum(x == "needs_attention" for x in st)
    return ("done" if not bad else "partial", f"{len(recs)} scenes mixed, {bad} need attention; lip sync not available (no GPU)")
