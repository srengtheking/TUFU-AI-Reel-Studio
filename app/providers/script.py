"""Storyboard generation: manual script splitting, offline template drafts, or Ollama JSON."""

from __future__ import annotations

import math

from pydantic import ValidationError

from ..config import Settings
from ..media.captions import display_len, split_sentences
from ..schemas import Scene, Storyboard, StoryboardRequest
from . import ProviderError, ollama
from .visual import TEMPLATES

# Approximate speaking speed in display clusters per second
SPEECH_RATE = {"en": 14.0, "km": 9.0}
MOTIONS = ["zoom_in", "pan_right", "zoom_out", "pan_left"]


def estimate_seconds(text: str, lang: str) -> float:
    return display_len(text) / SPEECH_RATE.get(lang, 14.0)


def _assign_visuals(scenes: list[Scene], asset_ids: list[str]) -> None:
    for i, s in enumerate(scenes):
        if asset_ids:
            s.asset_id = asset_ids[i % len(asset_ids)]
            s.template = None
        elif not s.asset_id and not s.template:
            s.template = TEMPLATES[i % len(TEMPLATES)]
        s.motion = MOTIONS[i % len(MOTIONS)]  # type: ignore[assignment]


def _fit_durations(scenes: list[Scene], seconds: float, lang: str) -> None:
    """Give each scene an equal share of the target, but never less than its estimated speech time."""
    base = seconds / max(1, len(scenes))
    for sc in scenes:
        est = estimate_seconds(sc.narration, lang) + 0.4 if sc.narration else 0.0
        sc.duration = round(min(120.0, max(2.0, base, est)), 2)


def _balanced_groups(sentences: list[str], k: int) -> list[list[str]]:
    """Split sentences into k contiguous, non-empty groups with similar speech length."""
    k = max(1, min(k, len(sentences)))
    target = sum(display_len(x) for x in sentences) / k
    groups: list[list[str]] = [[]]
    size = 0
    for i, sentence in enumerate(sentences):
        remaining_sentences = len(sentences) - i
        remaining_groups = k - len(groups)
        if (
            groups[-1]
            and remaining_groups > 0
            and (size >= target or remaining_sentences <= remaining_groups)
        ):
            groups.append([])
            size = 0
        groups[-1].append(sentence)
        size += display_len(sentence)
    return groups


def from_script(
    text: str, lang: str, seconds: float, asset_ids: list[str], scene_count: int = 0
) -> Storyboard:
    sentences = split_sentences(text) or [text.strip()]
    if asset_ids and not scene_count:
        scene_count = len(asset_ids)
    if not scene_count:
        scene_count = max(1, min(12, math.ceil(seconds / 6), len(sentences)))
    scene_count = max(1, min(scene_count, 60))
    n_groups = scene_count if asset_ids else min(scene_count, len(sentences))
    groups = _balanced_groups(sentences, min(n_groups, len(sentences)))
    groups += [
        [] for _ in range(n_groups - len(groups))
    ]  # extra image scenes without narration
    sep = "" if lang == "km" else " "
    scenes = [
        Scene(id=f"s{i + 1}", narration=sep.join(g).strip())
        for i, g in enumerate(groups)
    ]
    _assign_visuals(scenes, asset_ids)
    _fit_durations(scenes, seconds, lang)
    return Storyboard(title=sentences[0][:80], lang=lang, scenes=scenes, source="manual")  # type: ignore[arg-type]


TEMPLATE_TEXT = {
    "en": [
        "Here is something about {t} you should know.",
        "First, {t} matters more than most people think.",
        "Second, small daily steps make {t} easier.",
        "Finally, share what you learn about {t} with others.",
        "Follow for more short tips.",
    ],
    "km": [
        "នេះគឺជារឿងសំខាន់អំពី {t} ដែលអ្នកគួរដឹង។",
        "ទីមួយ {t} មានសារៈសំខាន់ជាងអ្វីដែលមនុស្សភាគច្រើនគិត។",
        "ទីពីរ ជំហានតូចៗរៀងរាល់ថ្ងៃធ្វើឱ្យ {t} កាន់តែងាយស្រួល។",
        "ចុងក្រោយ ចែករំលែកអ្វីដែលអ្នកបានរៀនអំពី {t} ជាមួយអ្នកដទៃ។",
        "តាមដានយើងសម្រាប់គន្លឹះខ្លីៗបន្ថែមទៀត។",
    ],
}


def from_template(
    topic: str, lang: str, seconds: float, asset_ids: list[str]
) -> Storyboard:
    """Offline, deterministic draft. Clearly a generic outline the user is expected to edit."""
    t = topic.strip()[:120] or ("this topic" if lang == "en" else "ប្រធានបទនេះ")
    lines = [ln.format(t=t) for ln in TEMPLATE_TEXT[lang]]
    n = len(asset_ids) if asset_ids else min(len(lines), max(2, math.ceil(seconds / 6)))
    if n < len(lines):
        lines = lines[: n - 1] + [lines[-1]] if n > 1 else lines[:1]
    scenes = [
        Scene(
            id=f"s{i + 1}",
            narration=lines[i % len(lines)] if i < len(lines) else "",
            overlay_text=t if i == 0 else "",
        )
        for i in range(n)
    ]
    _assign_visuals(scenes, asset_ids)
    _fit_durations(scenes, seconds, lang)
    return Storyboard(title=t, lang=lang, scenes=scenes, source="template")  # type: ignore[arg-type]


STORYBOARD_SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "scenes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "narration": {"type": "string"},
                    "visual_prompt": {"type": "string"},
                    "overlay_text": {"type": "string"},
                    "duration": {"type": "number"},
                },
                "required": ["narration", "visual_prompt", "duration"],
            },
        },
    },
    "required": ["title", "scenes"],
}


def from_ollama(
    settings: Settings,
    topic: str,
    lang: str,
    seconds: float,
    asset_ids: list[str],
    scene_count: int = 0,
) -> Storyboard:
    n = scene_count or (
        len(asset_ids) if asset_ids else max(2, min(10, math.ceil(seconds / 6)))
    )
    language = "Khmer (ភាសាខ្មែរ, Khmer script only)" if lang == "km" else "English"
    prompt = (
        f"Create a {seconds}-second vertical short video storyboard about: {topic}\n"
        f"Write exactly {n} scenes. Narration must be natural spoken {language}, no hashtags, no emojis, no markdown. "
        f"The first scene is a strong hook. The last scene is a short call to action. "
        f"visual_prompt is a short English description of the image to show. overlay_text is at most 6 words (optional). "
        f"Durations are seconds and should sum to about {seconds}."
    )
    data = ollama.generate_json(
        settings,
        prompt,
        STORYBOARD_SCHEMA,
        system="You are a concise short-form video scriptwriter. Reply with JSON only.",
    )
    raw_scenes = data.get("scenes") if isinstance(data, dict) else None
    if not isinstance(raw_scenes, list) or not raw_scenes:
        raise ProviderError(
            "Ollama response had no scenes. Retry or write the script manually."
        )
    scenes: list[Scene] = []
    for i, rs in enumerate(raw_scenes[:60]):
        if not isinstance(rs, dict):
            continue
        try:
            dur = float(rs.get("duration") or 5)
        except (TypeError, ValueError):
            dur = 5.0
        try:
            scenes.append(
                Scene(
                    id=f"s{i + 1}",
                    narration=str(rs.get("narration", ""))[:3000].strip(),
                    visual_prompt=str(rs.get("visual_prompt", ""))[:1000].strip(),
                    overlay_text=str(rs.get("overlay_text", "") or "")[:200].strip(),
                    duration=min(120.0, max(1.0, dur)),
                )
            )
        except ValidationError:
            continue
    scenes = [s for s in scenes if s.narration]
    if not scenes:
        raise ProviderError(
            "Ollama returned empty narration. Retry or write the script manually."
        )
    _assign_visuals(scenes, asset_ids)
    _fit_durations(scenes, seconds, lang)
    title = str(data.get("title") or topic).strip()
    if len(title) > 80:
        title = title[:80].rsplit(" ", 1)[0] or title[:80]
    warnings: list[str] = []
    if lang == "km":
        from .transcribe import khmer_ratio

        text = " ".join(s.narration for s in scenes)
        warnings.append(
            f"AI-written Khmer from '{settings.ollama_model}' can be grammatically valid but repetitive or "
            "off-topic. Read and edit every scene before rendering."
        )
        if khmer_ratio(text) < 0.8:
            warnings.append(
                "Some narration is not in Khmer script; edit it or switch to a manual script."
            )
    if repetition(s.narration for s in scenes) > 0.35:
        warnings.append("The AI script repeats itself a lot; regenerate or edit the repeated scenes.")
    return Storyboard(title=title, lang=lang, scenes=scenes, source="ollama", warnings=warnings)  # type: ignore[arg-type]


def repetition(texts) -> float:  # type: ignore[no-untyped-def]
    """Share of repeated content: duplicated scene lines plus repeated 4-grams (grapheme clusters for
    Khmer, words otherwise). 0 = no repetition, 1 = everything repeated."""
    from ..media.captions import clusters, is_khmer

    lines = [t.strip() for t in texts if t and t.strip()]
    if not lines:
        return 0.0
    dup_lines = 1 - len(set(lines)) / len(lines)
    grams: list[tuple[str, ...]] = []
    for t in lines:
        units = [c for c in clusters(t) if c.strip()] if is_khmer(t) else t.lower().split()
        grams += [tuple(units[i : i + 4]) for i in range(max(0, len(units) - 3))]
    dup_grams = 1 - len(set(grams)) / len(grams) if grams else 0.0
    return round(max(dup_lines, dup_grams), 3)


TRANSLATE_SCHEMA = {
    "type": "object",
    "properties": {"lines": {"type": "array", "items": {"type": "string"}}},
    "required": ["lines"],
}


def translate_lines(settings: Settings, lines: list[str], target: str) -> list[str]:
    """Translate a numbered list of short lines with the local LLM, keeping count and order."""
    lang = "natural spoken Khmer (Khmer script only, no English words)" if target == "km" else "natural English"
    numbered = "\n".join(f"{i + 1}. {t}" for i, t in enumerate(lines))
    data = ollama.generate_json(
        settings,
        f"Translate each numbered line into {lang}. Return exactly {len(lines)} lines in the same order, "
        f"without the numbers.\n{numbered}",
        TRANSLATE_SCHEMA,
        system="You are a careful professional translator. Reply with JSON only.",
    )
    out = data.get("lines") if isinstance(data, dict) else None
    if not isinstance(out, list) or len(out) != len(lines):
        raise ProviderError("The translation did not return the expected number of lines; retry or edit manually.")
    return [str(x).strip()[:3000] for x in out]


def from_ollama_translated(
    settings: Settings, topic: str, lang: str, seconds: float, asset_ids: list[str], scene_count: int = 0
) -> Storyboard:
    """Write the storyboard in English (where small models are strongest), then translate to ``lang``."""
    from .keywords import has_khmer

    topic_en = translate_lines(settings, [topic], "en")[0] if has_khmer(topic) else topic
    en = from_ollama(settings, topic_en, "en", seconds, asset_ids, scene_count)
    if lang == "en":
        return en
    texts = [en.title] + [sc.narration for sc in en.scenes] + [sc.overlay_text or "-" for sc in en.scenes]
    tr = translate_lines(settings, texts, lang)
    n = len(en.scenes)
    scenes = []
    for i, sc in enumerate(en.scenes):
        overlay = tr[1 + n + i] if sc.overlay_text else ""
        scenes.append(sc.model_copy(update={"narration": tr[1 + i], "overlay_text": overlay[:200]}))
    _fit_durations(scenes, seconds, lang)
    sb = Storyboard(title=(tr[0] or topic)[:80], lang=lang, scenes=scenes, source="ollama")  # type: ignore[arg-type]
    from .transcribe import khmer_ratio

    warnings = [
        f"Khmer translated by '{settings.ollama_model}' from an English draft (English: \"{en.title}\"). "
        "Machine translation can be awkward; read and edit every scene before rendering."
    ]
    if khmer_ratio(" ".join(s.narration for s in scenes)) < 0.8:
        warnings.append("Some narration is not in Khmer script; edit it or switch to a manual script.")
    if repetition(s.narration for s in scenes) > 0.35:
        warnings.append("The translated script repeats itself a lot; edit the repeated scenes.")
    return sb.model_copy(update={"warnings": warnings})


def generate(settings: Settings, req: StoryboardRequest) -> Storyboard:
    if req.provider == "ollama":
        if not req.topic.strip():
            raise ProviderError("Enter a topic for Ollama to write about.")
        if req.lang == "km" and req.khmer_strategy == "translate":
            return from_ollama_translated(
                settings, req.topic, req.lang, req.seconds, req.asset_ids, req.scenes
            )
        return from_ollama(
            settings, req.topic, req.lang, req.seconds, req.asset_ids, req.scenes
        )
    if req.provider == "template":
        return from_template(req.topic, req.lang, req.seconds, req.asset_ids)
    if not req.topic.strip():
        if req.asset_ids:  # image reel without narration
            scenes = [
                Scene(
                    id=f"s{i + 1}",
                    duration=max(1.0, round(req.seconds / len(req.asset_ids), 2)),
                )
                for i in range(len(req.asset_ids))
            ]
            _assign_visuals(scenes, req.asset_ids)
            return Storyboard(lang=req.lang, scenes=scenes, source="manual")
        raise ProviderError("Enter narration text or choose a script generator.")
    return from_script(req.topic, req.lang, req.seconds, req.asset_ids, req.scenes)
