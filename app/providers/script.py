"""Storyboard generation: manual script splitting, offline template drafts, or Ollama JSON."""

from __future__ import annotations

import math

from pydantic import ValidationError

from ..config import Settings
from ..media.captions import display_len, split_sentences
from ..schemas import Scene, Storyboard, StoryboardRequest
from . import ProviderError, llm, ollama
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

# Khmer narration constrained at decode time: Khmer letters, digits, spaces and basic punctuation only.
# Small models otherwise leak Thai/Telugu/Latin words into Khmer sentences (seen with gemma3:4b).
KHMER_TEXT_PATTERN = "^[ក-៿᧠-᧿0-9 ,.!?%​-]+$"


def _khmer_schema() -> dict:
    import copy

    schema = copy.deepcopy(STORYBOARD_SCHEMA)
    props = schema["properties"]["scenes"]["items"]["properties"]
    props["narration"]["pattern"] = KHMER_TEXT_PATTERN
    props["overlay_text"]["pattern"] = KHMER_TEXT_PATTERN.replace("]+$", "]*$")  # on-screen text, may be empty
    return schema


def from_ollama(
    settings: Settings,
    topic: str,
    lang: str,
    seconds: float,
    asset_ids: list[str],
    scene_count: int = 0,
    facts: str = "",
    category: str = "",
    fiction: bool = False,
) -> Storyboard:
    n = scene_count or (
        len(asset_ids) if asset_ids else max(2, min(10, math.ceil(seconds / 6)))
    )
    language = "Khmer (ភាសាខ្មែរ, Khmer script only)" if lang == "km" else "English"
    # Speaking-length budget so the voice-over fits the requested duration (~2.3 English words/s).
    budget = (
        f"Keep each scene's narration to one short sentence; the whole narration must be speakable in {seconds} seconds. "
        "As in normal written Khmer, put a space between phrases (captions break lines at those spaces). "
        "overlay_text must also be Khmer. "
        if lang == "km"
        else f"The whole narration must total at most {int(seconds * 2.3)} words (speakable in {seconds} seconds). "
    )
    prompt = (
        f"Create a {seconds}-second vertical short video storyboard about: {topic}\n"
        f"Write exactly {n} scenes. Narration must be natural spoken {language}, no hashtags, no emojis, no markdown. "
        f"The first scene is a strong hook. The last scene is a short call to action. "
        f"visual_prompt is a short English description of the image to show. overlay_text is at most 6 words (optional). "
        f"Durations are seconds and should sum to about {seconds}. " + budget
    )
    from .. import channels, textlibrary
    from ..assistant import common

    if lang == "km":
        prompt += ("Write the way an educated Khmer speaker talks: simple everyday words, complete sentences, correct spelling. Never invent a word "
                   "and never mix in another language. End each sentence with ។ or ?. ")
    if fiction:
        prompt += "This is an original fictional story: invent characters and events, with a beginning, a turn and an ending. Do not present it as fact. "
    elif facts:
        prompt += ("\nUse only facts from this source. Leave out anything it does not say; no other numbers, dates or names.\n"
                   + common.untrusted("SOURCE", facts, 6000) + "\n")
    else:
        prompt += "State only facts you are sure of. Prefer a general true sentence to a doubtful number, date or name. "
    prompt += channels.prompt(settings) + textlibrary.examples(settings, lang, category)
    system = "You are a concise short-form video scriptwriter. Reply with JSON only."
    constrained_note = ""
    if lang == "km" and settings.ollama_km_constrained and llm.order(settings)[0] == "ollama":
        try:
            # Repeat penalty: without it the constrained grammar often loops ("token repeat limit reached").
            data = ollama.generate_json(
                settings, prompt, _khmer_schema(), system=system, temperature=0.7,
                extra_options={"repeat_penalty": 1.25, "repeat_last_n": 128},
            )
        except ProviderError as e:
            constrained_note = f"Khmer-only decoding failed ({str(e)[:80]}); used unconstrained output."
            data = ollama.generate_json(settings, prompt, STORYBOARD_SCHEMA, system=system)
    else:
        data = ollama.generate_json(settings, prompt, STORYBOARD_SCHEMA, system=system)
    used = str(data.pop("_llm", "") or f"ollama:{ollama.with_choice(settings).ollama_model}") if isinstance(data, dict) else ""
    fallback_note = str(data.pop("_llm_note", "") or "") if isinstance(data, dict) else ""
    raw_scenes = data.get("scenes") if isinstance(data, dict) else None
    if not isinstance(raw_scenes, list) or not raw_scenes:
        raise ProviderError(
            f"{llm.label(used)} answered without scenes. Retry or write the script manually."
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
            f"{llm.label(used)} returned empty narration. Retry or write the script manually."
        )
    _assign_visuals(scenes, asset_ids)
    _fit_durations(scenes, seconds, lang)
    title = str(data.get("title") or topic).strip()
    if len(title) > 80:
        title = title[:80].rsplit(" ", 1)[0] or title[:80]
    warnings: list[str] = [fallback_note] if fallback_note else []
    if lang == "km":
        from .transcribe import khmer_ratio

        if constrained_note:
            warnings.append(constrained_note)
        fixed = khmer_cleanup(settings, scenes)
        if fixed:
            warnings.append(f"{fixed} scene(s) contained non-Khmer words or letters and were rewritten in Khmer.")
        left = [i + 1 for i, s in enumerate(scenes) if foreign_letters(s.narration)]
        if left:
            warnings.append(
                "Scene(s) " + ", ".join(map(str, left)) + " still contain non-Khmer words; edit them before rendering."
            )
        text = " ".join(s.narration for s in scenes)
        warnings.append(
            f"AI-written Khmer from {llm.label(used)} can be grammatically valid but repetitive or "
            "off-topic. Read and edit every scene before rendering."
        )
        if khmer_ratio(text) < 0.8:
            warnings.append(
                "Some narration is not in Khmer script; edit it or switch to a manual script."
            )
    spoken = sum(estimate_seconds(s.narration, lang) for s in scenes)
    if spoken > seconds * 1.3:
        warnings.append(
            f"The narration needs about {spoken:.0f} s to speak, longer than the {seconds:.0f} s target; "
            "the video will be longer unless you shorten scenes."
        )
    if repetition(s.narration for s in scenes) > 0.35:
        warnings.append("The AI script repeats itself a lot; regenerate or edit the repeated scenes.")
    source = "gemini" if used.startswith("gemini") else "ollama"
    return Storyboard(title=title, lang=lang, scenes=scenes, source=source, warnings=warnings)  # type: ignore[arg-type]


def foreign_letters(text: str) -> str:
    """Letters in a Khmer narration that are not Khmer script (English words, Thai, Telugu, ...)."""
    return "".join(
        c for c in text if c.isalpha() and not (0x1780 <= ord(c) <= 0x17FF or 0x19E0 <= ord(c) <= 0x19FF)
    )


def khmer_cleanup(settings: Settings, scenes: list[Scene]) -> int:
    """Ask the LLM to rewrite Khmer lines that contain foreign words/scripts; keep a rewrite only if it is
    more Khmer than the original and of similar length. Returns how many scenes were replaced."""
    from .transcribe import khmer_ratio

    bad = [i for i, sc in enumerate(scenes) if foreign_letters(sc.narration)]
    if not bad:
        return 0
    lines = [scenes[i].narration for i in bad]
    numbered = "\n".join(f"{k + 1}. {t}" for k, t in enumerate(lines))
    try:
        data = ollama.generate_json(
            settings,
            f"Rewrite each numbered line as natural spoken Khmer using ONLY Khmer script. Replace every English, "
            f"Thai or other foreign word with the Khmer word that has the same meaning. Keep the meaning and length. "
            f"Return exactly {len(lines)} lines in the same order, without the numbers.\n{numbered}",
            TRANSLATE_SCHEMA,
            system="You are a careful Khmer copy editor. Reply with JSON only.",
            temperature=0.3,
        )
    except ProviderError:
        return 0
    out = data.get("lines") if isinstance(data, dict) else None
    if not isinstance(out, list) or len(out) != len(lines):
        return 0
    fixed = 0
    for i, old, new in zip(bad, lines, out):
        new = str(new).strip()[:3000]
        if new and khmer_ratio(new) > khmer_ratio(old) and 0.5 <= len(new) / max(1, len(old)) <= 1.8:
            scenes[i].narration = new
            fixed += 1
    return fixed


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


def khmer_translation_ok(en: str, km: str) -> bool:
    """Reject machine Khmer that is obviously broken: not Khmer script, foreign words that are not in the English
    source (names may stay in Latin letters), looping syllables, heavy repetition, or an implausible length."""
    import re

    from ..textcheck import loops
    from .transcribe import khmer_ratio

    t = (km or "").strip()
    if not t or khmer_ratio(t) < 0.7 or loops(t):
        return False
    # Anything outside ASCII, Khmer and common punctuation is a model slip into another script: Thai, Devanagari (also
    # its danda "।"), Telugu vowel signs, Korean, Cyrillic, Arabic, CJK... were all seen live inside "Khmer" lines.
    # A whitelist, because combining vowel signs are not isalpha(). Stray JSON braces are leftovers too.
    def allowed(c: str) -> bool:
        o = ord(c)
        return o < 0x80 or 0x1780 <= o <= 0x17FF or 0x19E0 <= o <= 0x19FF or 0xA0 <= o <= 0xBF or 0x2000 <= o <= 0x206F

    if not all(allowed(c) for c in t):
        return False
    if any(c in t for c in "{}[]<>"):
        return False
    src_words = {w.lower() for w in re.findall(r"[A-Za-z]+", en or "")}
    if any(w.lower() not in src_words for w in re.findall(r"[A-Za-z]+", t) if len(w) > 1 and not w.isupper()):
        return False
    if repetition([t]) > 0.3:
        return False
    # the same 5-7 character Khmer piece 4+ times in one line: a generation loop ("ស៊ីងៗ ... ស៊ីងៗ ... ស៊ីងៗ")
    from collections import Counter

    for n in (5, 6, 7):
        grams = Counter(t[i:i + n] for i in range(len(t) - n + 1) if all("ក" <= ch <= "៿" for ch in t[i:i + n]))
        if grams and max(grams.values()) >= 4:
            return False
    ratio = len(t) / max(1, len(en or ""))
    return 0.35 <= ratio <= 3.0


def translate_lines(settings: Settings, lines: list[str], target: str) -> list[str]:
    """Translate a numbered list of short lines with the local LLM, keeping count and order. Khmer uses the
    dedicated Khmer model (OLLAMA_MODEL_KM, gemma3:4b) when installed: qwen2.5:3b produced looping, meaningless Khmer."""
    if target == "km":
        settings = khmer_settings(settings)
    lang = "natural spoken Khmer (Khmer script only, no English words)" if target == "km" else "natural English"
    numbered = "\n".join(f"{i + 1}. {t}" for i, t in enumerate(lines))
    # Bound the answer: a small model sometimes loops under the JSON grammar until the HTTP timeout. Khmer needs
    # roughly 2-3 tokens per English character; a capped, looping answer fails fast and the caller can split the batch.
    budget = 3 * sum(len(t) for t in lines) + 40 * len(lines) + 120
    data = ollama.generate_json(
        settings,
        f"Translate each numbered line into {lang}. Return exactly {len(lines)} lines in the same order, "
        f"without the numbers.\n{numbered}",
        TRANSLATE_SCHEMA,
        system="You are a careful professional translator. Reply with JSON only.",
        extra_options={"num_predict": min(4096, budget), "repeat_penalty": 1.15},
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
    sb = Storyboard(title=(tr[0] or topic)[:80], lang=lang, scenes=scenes, source=en.source)  # type: ignore[arg-type]
    from .transcribe import khmer_ratio

    warnings = [
        f"Khmer translated by {'Gemini' if en.source == 'gemini' else repr(settings.ollama_model)} from an English draft (English: \"{en.title}\"). "
        "Machine translation can be awkward; read and edit every scene before rendering."
    ]
    if khmer_ratio(" ".join(s.narration for s in scenes)) < 0.8:
        warnings.append("Some narration is not in Khmer script; edit it or switch to a manual script.")
    if repetition(s.narration for s in scenes) > 0.35:
        warnings.append("The translated script repeats itself a lot; edit the repeated scenes.")
    return sb.model_copy(update={"warnings": warnings})


def khmer_settings(settings: Settings) -> Settings:
    """Use the dedicated Khmer model (OLLAMA_MODEL_KM) when it is installed; qwen2.5:3b wrote
    incoherent Khmer in our benchmark while gemma3:4b stayed on topic. Looks on the main Ollama, then the GPU Ollama."""
    return ollama.km_settings(settings)


def generate(settings: Settings, req: StoryboardRequest) -> Storyboard:
    if req.provider == "ollama" and req.lang == "km" and req.khmer_strategy != "translate":
        settings = khmer_settings(settings)
    if req.provider == "ollama":
        if not req.topic.strip():
            raise ProviderError("Enter a topic for Ollama to write about.")
        if req.lang == "km" and req.khmer_strategy == "translate":
            return from_ollama_translated(
                settings, req.topic, req.lang, req.seconds, req.asset_ids, req.scenes
            )
        return from_ollama(
            settings, req.topic, req.lang, req.seconds, req.asset_ids, req.scenes, req.facts, req.category, req.fiction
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
