"""Voice acting director: how every line is meant, from the story, the lines around it and what the original voice did.

The sound alone called two of three lines of a romantic drama "happy" and never gave a strength. Here Gemini reads the conversation and proposes; the
measured loudness and pace decide what it may ask for. A voice engine only receives what it supports (voice_director.control)."""

from __future__ import annotations

import json
from statistics import median
from typing import get_args

from ..context import JobContext
from ..media import khmer_dict
from ..providers import ProviderError, gemini
from . import common, devmode
from .movie_dubbing import Cue, Movie, checkpoint, fingerprint, load_memory
from .voice_director import Delivery, Emotion, Style, annotated_styles

BATCH = 45
FULL = 5.5  # Khmer syllables a second of the original line; the local voice speaks about 7 and needs a little air
EMOTIONS = tuple(x for x in get_args(Emotion) if x)
STYLES = get_args(Style)
SCHEMA = {
    "type": "object",
    "required": ["lines"],
    "properties": {"lines": {"type": "array", "items": {
        "type": "object",
        "required": ["id", "emotion", "intensity"],
        "properties": {
            "id": {"type": "integer"},
            "emotion": {"type": "string", "enum": list(EMOTIONS)},
            "intensity": {"type": "number"},
            "styles": {"type": "array", "items": {"type": "string", "enum": list(STYLES)}},
            "pace": {"type": "integer"},
        },
    }}},
}
TASK = (
    "You direct the voice actors of a film dub. For every line of THE CONVERSATION choose how it is meant, so the scene feels played and not read aloud. "
    "Most lines of ordinary talk are neutral or calm with an intensity of 0.2 to 0.4; use a strong feeling only where the story, the words or the original voice show it. "
    "Feelings develop: neighbouring lines of one person do not jump without a reason. 'heard' says how the original actor sounded compared with their own usual voice; trust it for "
    "loudness and pace. Its 'mood' comes from an unreliable program, trust the story more. emotion: one of the listed words. intensity: 0 to 1. styles: none, one or at most two of the "
    "listed words, only when clearly right. pace: -20 (slower) to 20 (faster), 0 when unsure. Answer every id with 'ask': true once.\n\n"
)


def heard(movie: Movie) -> dict[str, dict]:
    """Loudness and pace of every original line against the same character's usual ones."""
    level: dict[str, list[float]] = {}
    speed: dict[str, list[float]] = {}
    for c in movie.lines:
        level.setdefault(c.character, []).extend(t.level_db for t in c.turns)
        speed.setdefault(c.character, []).extend(t.pace for t in c.turns if t.pace)
    out = {}
    for c in movie.lines:
        row: dict = {}
        if c.turns and len(level[c.character]) >= 4:
            row["louder_db"] = round(median(t.level_db for t in c.turns) - median(level[c.character]), 1)
        own = [t.pace for t in c.turns if t.pace]
        if own and len(speed[c.character]) >= 4:
            row["pace"] = round(median(own) / median(speed[c.character]), 2)
        moods = [t.emotion for t in c.turns if t.emotion]
        if moods:
            row["mood"] = max(set(moods), key=moods.count)
        out[c.id] = row
    return out


def tight(c: Cue) -> bool:
    """The Khmer text already needs all the time of the original line."""
    return khmer_dict.syllables(c.text) > FULL * (c.end - c.start)


def allowed(proposal: dict, sound: dict, source: str, tight: bool = False) -> Delivery | None:
    """Only what the original supports. Nobody shouts because a word looks angry."""
    try:
        styles = [x for x in dict.fromkeys(proposal.get("styles") or []) if x in STYLES][:2]
        intensity = max(0.0, min(1.0, float(proposal["intensity"])))
        pace = max(-20, min(20, int(proposal.get("pace") or 0)))
        emotion = proposal["emotion"]
    except (KeyError, TypeError, ValueError):
        return None
    if emotion not in EMOTIONS:
        return None
    noted, louder = annotated_styles(source), sound.get("louder_db")
    if "shouting" in styles and "shouting" not in noted and (louder is None or louder < 5):
        styles.remove("shouting")
    if "whispering" in styles and "whispering" not in noted and (louder is None or louder > -4):
        styles.remove("whispering")
    if louder is not None and louder <= -4:
        intensity = min(intensity, 0.6)
    if ratio := sound.get("pace"):  # a measured pace is better than a guessed one
        pace = 0 if abs(ratio - 1) < 0.2 else max(-20, min(20, round(30 * (ratio - 1))))
    if tight:  # slower speech would end after the lips, or be sped up again
        pace = max(0, pace)
    return Delivery(emotion=emotion, intensity=round(intensity, 2), styles=styles, pace=pace)


def run_act(ctx: JobContext) -> tuple[list[str], dict]:
    from ..providers import llm, ollama
    from .movie_director import _cloud, scene_groups

    s = ollama.km_settings(_cloud(ctx.settings))
    pid = ctx.params["project_id"]
    movie = load_memory(ctx.settings, pid)
    wanted, scenes = set(ctx.params.get("cues") or []), set(ctx.params.get("scenes") or [])
    reach = devmode.allowed(ctx.settings, pid, movie.lines, wanted)
    names, sound = {c.id: c.name for c in movie.characters}, heard(movie)
    inside = {c.id for scene, cues in scene_groups(movie) if not scenes or scene.id in scenes for c in cues}
    ordered: list[Cue] = [c for c in sorted(movie.lines, key=lambda x: x.start) if c.text.strip() and c.id in reach]
    chosen = {c.id for c in ordered if c.id in inside and not c.recording and (not wanted or c.id in wanted)}
    if not chosen:
        raise ProviderError("There are no Khmer lines to direct.")
    people = [{"name": c.name, "about": " ".join(x for x in (c.identity, c.personality, c.relationships) if x)[:300]}
              for c in movie.characters if any(x.character == c.id for x in ordered)]
    found: dict[str, dict] = {}
    failed: list[dict] = []
    starts = range(0, len(ordered), BATCH)
    for number, at in enumerate(starts):
        batch = ordered[at : at + BATCH]
        if not any(c.id in chosen for c in batch):
            continue
        ctx.check()
        ctx.progress(2 + 96 * number / len(starts), f"Acting · part {number + 1}/{len(starts)}")
        cues = ordered[max(0, at - 6) : at] + batch  # some lines before, so a feeling goes on across the border
        rows = [{"id": i, "ask": c.id in chosen and i >= len(cues) - len(batch), "at": round(c.start, 1), "who": names[c.character], "says": c.source[:300], "khmer": c.text[:300],
                 "heard": sound[c.id]} for i, c in enumerate(cues)]
        summary = next((x.summary for x in sorted(movie.scenes, key=lambda x: -x.start) if x.start <= cues[-1].start), "")
        key = fingerprint("acting-v1", rows, people, movie.plot[:1200], summary, movie.tone)
        answer = checkpoint(ctx, "acting", key)
        try:
            if answer is None:
                got = llm.generate_json(
                    s, TASK + common.untrusted("STORY", f"{movie.genre} · {movie.tone}\n{movie.plot[:1200]}\n{summary[:600]}", 2200)
                    + "\n" + common.untrusted("CHARACTERS", json.dumps(people, ensure_ascii=False), 8000)
                    + "\n" + common.untrusted("THE CONVERSATION", json.dumps(rows, ensure_ascii=False), 40000),
                    SCHEMA, system=common.GUARD, temperature=0.2)
                answer = {"lines": got.get("lines") or []}
                checkpoint(ctx, "acting", key, answer)
        except ProviderError as exc:
            failed.append({"cues": [c.id for c in batch if c.id in chosen], "error": str(exc)[:300]})
            if isinstance(exc, gemini.QuotaExceeded) or len(failed) >= 3:
                break
            continue
        for x in answer["lines"]:
            i = x.get("id") if isinstance(x, dict) else None
            if type(i) is int and 0 <= i < len(cues) and rows[i]["ask"] and (one := allowed(x, sound[cues[i].id], cues[i].source, tight(cues[i]))):
                found[cues[i].id] = one.model_dump()
    return [], {"task": "act", "deliveries": found, "missing": sorted(chosen - set(found)), "failed": failed, "requires_review": True}
