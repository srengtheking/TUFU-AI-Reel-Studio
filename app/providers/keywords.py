"""Search keywords for visuals, derived from storyboard scenes.

Stock sites are searched in English. ``visual_prompt`` (written in English by the script step) is
preferred; English narration is the next source. Khmer-only scenes are translated to English
keywords with the local Ollama model when it is available, otherwise the storyboard title / topic
keywords are used (and finally a generic mood query).
"""

from __future__ import annotations

import re

from ..config import Settings
from . import ProviderError

STOP = set(
    """a an the and or but if then than so of to in on at by for with from into onto over under about
    as is are was were be been being this that these those it its it's i you he she we they me my your our
    their his her them us do does did done have has had having will would can could should may might must
    not no yes very really just also too more most less much many some any each every all both few own
    same such only other another here there when where why how what which who whom whose while during
    before after again once up down out off above below between through until because let lets let's
    get got make makes made go going goes come comes take takes put use using used one two three first
    second third last next new now today tomorrow day days time times way ways thing things people
    person someone something everyone everything nothing tip tips step steps reason reasons fact facts
    follow like share subscribe comment watch video reel short shorts channel welcome hello hi
    variety various different kind kinds type types lot lots side next near looking look looks
    holding sitting standing showing simple healthy good great best important full
    """.split()
)
# Words that describe framing/style, not content: useless (or harmful) as stock search terms.
STYLE = set(
    """cinematic vertical horizontal shot shots photo photograph photography image picture closeup close
    up wide angle aerial view background foreground scene frame footage clip 4k 8k hd uhd realistic
    photorealistic hyperrealistic high quality detailed lighting light soft dramatic bokeh macro
    portrait landscape style render illustration digital art artwork beautiful stunning amazing
    showing shows depicting featuring overlay text caption title overhead slow motion timelapse
    close-up close-ups top-down b-roll slow-motion time-lapse high-quality high-resolution""".split()
)
# Generic verbs and modifiers: fine inside a query, useless on their own when a search is broadened
# (e.g. "doing quick stretch" must not become "doing quick").
WEAK = set(
    """doing making getting having being going taking using trying keeping starting feeling
    do make get have go take use try keep start feel help helps enjoy enjoying illuminate illuminates
    quick quickly together very really bright new old daily everyday easy simple happy little big small
    many more most some other own early late fresh nice beautiful pretty amazing awesome lovely wonderful view views""".split()
)
WORD = re.compile(r"[A-Za-z][A-Za-z\-']+")
KHMER = re.compile(r"[ក-៿]")


def english_keywords(text: str, limit: int = 4) -> list[str]:
    out: list[str] = []
    for w in WORD.findall(text or ""):
        lw = w.lower().strip("-'")
        if len(lw) < 3 or lw in STOP or lw in STYLE or lw in out:
            continue
        out.append(lw)
        if len(out) >= limit:
            break
    return out


def has_khmer(text: str) -> bool:
    return bool(KHMER.search(text or ""))


def translate_keywords(settings: Settings, text: str) -> list[str]:
    """Ask the local LLM for 2-4 English stock-search keywords for (Khmer) text."""
    from . import ollama

    data = ollama.generate_json(
        settings,
        "Give 2 to 4 short English keywords (concrete, visual nouns) that would find a matching stock "
        f"photo for this sentence. Sentence: {text[:600]}",
        {
            "type": "object",
            "properties": {"keywords": {"type": "array", "items": {"type": "string"}}},
            "required": ["keywords"],
        },
        system="You translate video narration into stock-photo search keywords. Reply with JSON only.",
    )
    kws = data.get("keywords") if isinstance(data, dict) else None
    if not isinstance(kws, list):
        return []
    return english_keywords(" ".join(str(k) for k in kws), 4)


def plan(settings: Settings, title: str, scenes: list[dict]) -> dict:
    """One look at the whole script: {"subject": "Angkor Wat temple", "scenes": [{"queries": [...], "picture": "..."}]}. Words picked sentence by
    sentence lose the subject ("know largest religious"). Needs Gemini; {} without it, then :func:`scene_query` is used."""
    from . import llm

    if not scenes or llm.order(settings)[0] != "gemini":
        return {}
    text = "\n".join(f"{i + 1}. {str(s.get('narration') or '')[:300]}" for i, s in enumerate(scenes))
    schema = {"type": "object", "required": ["subject", "scenes"], "properties": {
        "subject": {"type": "string"}, "scenes": {"type": "array", "items": {"type": "object", "required": ["queries", "picture"], "properties": {
            "queries": {"type": "array", "items": {"type": "string"}}, "picture": {"type": "string"}}}}}}
    try:
        d = llm.generate_json(settings, (
            f"You choose pictures for a short video titled: {title[:200]}\nIts {len(scenes)} sentences:\n{text}\n\n"
            "subject = 2 to 4 English words naming the main real thing or place of the video, good as a photo search (example: Angkor Wat temple). "
            f"scenes = exactly {len(scenes)} entries in order. queries = 2 English photo searches of 2 to 4 words for that sentence, concrete things a camera can "
            "see; name the real place, person or object whenever the sentence is about it, never abstract words (no 'significance', 'unity', 'energy'). For a greeting or "
            "'follow me' use the subject again. picture = one English sentence of at most 25 words that describes a simple, ordinary photograph with one main thing: who or what, the action, the "
            "place and country (a Khmer story happens in Cambodia). No text, letters or numbers in the picture. "
            "If the story has a person, describe that person with the same words every time."), schema, temperature=0.2)
    except ProviderError:
        return {}
    got = d.get("scenes") or []
    if len(got) != len(scenes):
        return {}
    clean = [[" ".join(WORD.findall(str(q)))[:80] for q in (g.get("queries") or [])[:2]] for g in got]
    return {"subject": " ".join(WORD.findall(str(d.get("subject") or "")))[:80],
            "scenes": [{"queries": [q for q in qs if q], "picture": str(g.get("picture") or "")[:400]} for qs, g in zip(clean, got, strict=True)]}


def scene_query(
    settings: Settings | None,
    *,
    visual_prompt: str,
    narration: str,
    title: str = "",
    lang: str = "en",
    allow_llm: bool = True,
) -> tuple[str, str]:
    """Return (query, how) where ``how`` says which source produced the keywords."""
    kw = english_keywords(visual_prompt)
    if len(kw) >= 2:
        return " ".join(kw[:3]), "visual prompt"
    if narration and not has_khmer(narration):
        kw2 = english_keywords(narration)
        if kw2:
            return " ".join((kw + [w for w in kw2 if w not in kw])[:3]), "narration"
    if narration and has_khmer(narration) and allow_llm and settings is not None:
        try:
            kw3 = translate_keywords(settings, narration)
            if kw3:
                return " ".join(kw3[:3]), "translated by local LLM"
        except ProviderError:
            pass
    if kw:
        return kw[0], "visual prompt"
    tk = english_keywords(title)
    if tk:
        return " ".join(tk[:2]), "title"
    return "", "none"
