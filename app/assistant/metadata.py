"""Titles, per-platform descriptions and grouped hashtags for one finished video, plus saved (edited) metadata.

The text AI writes from the real transcript/subtitles only. Attribution and the AI disclosure are added by code,
not by the model, so they are never dropped or invented. No hashtag is called "trending": no verified trend data
source is connected, and the response says so.
"""

from __future__ import annotations

import json
import re
import time

from ..config import Settings
from ..db import session
from ..providers import ProviderError
from . import common

STYLES = ("engaging", "educational", "storytelling", "professional", "emotional", "funny", "documentary", "question",
          "search-optimized")
STYLE_HINT = {
    "engaging": "lively and curious, makes people want to watch",
    "educational": "clear, says what the viewer will learn",
    "storytelling": "sets up a story or moment",
    "professional": "calm, precise, no exclamation marks",
    "emotional": "warm and human, honest feelings only",
    "funny": "light and playful, only if the content allows it",
    "documentary": "factual narrator tone",
    "question": "phrased as a real question the video answers",
    "search-optimized": "starts with the main keywords people would search for",
}
# Official limits used for validation (characters unless noted).
LIMITS = {
    "youtube": {"title": 100, "description_bytes": 5000, "hashtags_max": 15},
    "tiktok": {"caption": 2200},
    "facebook": {"description": 63206, "title": 255},
}
CLICKBAIT = re.compile(r"you won'?t believe|gone wrong|shocking|100% (?:real|guaranteed)|must watch|"
                       r"\bviral\b|doctors hate|insane|ពិតជាមិនគួរឱ្យជឿ", re.I)
LOCATION_TAGS = {"km": ["Cambodia", "កម្ពុជា"], "th": ["Thailand"], "vi": ["VietNam"], "ja": ["Japan"],
                 "ko": ["Korea"], "zh": ["China"], "fr": ["France"], "es": ["Espana"], "id": ["Indonesia"]}
LANG_TAGS = {"km": ["Khmer", "ខ្មែរ"], "th": ["ภาษาไทย"], "vi": ["TiengViet"], "zh": ["中文"], "ja": ["日本語"],
             "ko": ["한국어"], "fr": ["Francais"], "es": ["Espanol"], "id": ["BahasaIndonesia"], "en": ["English"]}
AI_DISCLOSURE = {
    "en": "Made with AI tools (TUFU AI Reel Studio).",
    "km": "វីដេអូនេះបង្កើតដោយប្រើឧបករណ៍ AI (TUFU AI Reel Studio)។",
}
TRANSLATED_NOTE = {
    "en": "AI-translated voice and subtitles.",
    "km": "សំឡេង និងអក្សររត់ បកប្រែដោយ AI។",
}


def _language(code: str) -> str:
    if code == "km":
        return "natural, everyday Cambodian Khmer in Khmer script (not a word-for-word translation)"
    return f"{common.lang_name(code)} ({common.LANGS.get(code, ('', code))[1]})"


def _ctx_prompt(ctx: dict) -> str:
    return (common.untrusted("CURRENT TITLE", ctx["title"], 300) + "\n" +
            common.untrusted("TRANSCRIPT", ctx["script"] or "(no speech)", 3000))


_SCRIPTS = {"km": r"[ក-៿]", "th": r"[฀-๿]", "cjk": r"[぀-ヿ一-鿿가-힯]", "latin": r"[A-Za-z]"}


def clean_tag(tag: str) -> str:
    t = re.sub(r"[^\wក-៿฀-๿぀-ヿ一-鿿가-힯]", "", str(tag).lstrip("#"))
    if sum(1 for rx in _SCRIPTS.values() if re.search(rx, t)) > 1:
        return ""  # mixed scripts (e.g. Khmer+Latin glued together) are model glitches, not real hashtags
    return t[:30] if len(t) >= 2 else ""


def dedupe(tags: list[str], taken: set[str] | None = None) -> list[str]:
    seen = taken if taken is not None else set()
    out = []
    parts = [p for t in tags for p in re.split(r"[\s,#]+", str(t))]  # models sometimes return "#a #b" as one item
    for t in parts:
        c = clean_tag(t)
        if c and c.lower() not in seen:
            seen.add(c.lower())
            out.append(c)
    return out


# ------------------------------------------------------------------ titles
def title_problems(title: str) -> list[str]:
    p = []
    if not title.strip():
        p.append("empty")
    if len(title) > LIMITS["youtube"]["title"]:
        p.append(f"{len(title)} characters: YouTube allows 100")
    if "<" in title or ">" in title:
        p.append("YouTube does not allow < or >")
    if CLICKBAIT.search(title):
        p.append("sounds like clickbait")
    if title.count("!") > 2 or (sum(ch.isupper() for ch in title) > 0.6 * max(1, sum(ch.isalpha() for ch in title)) and len(title) > 12):
        p.append("too many capitals or exclamation marks")
    return p


def titles(settings: Settings, job_id: str, file: str, lang: str | None = None, styles: list[str] | None = None,
           per_style: int = 1) -> dict:
    ctx = common.video_context(settings, job_id, file)
    lang = lang if lang in common.LANGS else ctx["lang"]
    styles = [s for s in (styles or ["engaging", "educational", "question", "search-optimized"]) if s in STYLES][:9] or ["engaging"]
    per_style = max(1, min(3, per_style))
    schema = {"type": "object", "properties": {"titles": {"type": "array", "items": {"type": "object", "properties": {
        "style": {"type": "string"}, "title": {"type": "string"}}, "required": ["style", "title"]}}}, "required": ["titles"]}
    prompt = (f"Write {per_style} title(s) for each style for a short vertical video, in {_language(lang)}. Styles: "
              + "; ".join(f"{s} = {STYLE_HINT[s]}" for s in styles)
              + ". Each title at most 90 characters, only about what the transcript really says, no clickbait, no "
              "false promises, no ALL CAPS, at most one emoji.\n" + _ctx_prompt(ctx))
    d = common_llm(settings, prompt, schema, 0.7, lang)
    out = []
    for t in d.get("titles", []):
        title = " ".join(str(t.get("title", "")).split()).strip("\"' ")[:150]
        style = str(t.get("style", "")).lower()
        if not title:
            continue
        out.append({"style": style if style in STYLES else styles[0], "title": title, "length": len(title),
                    "problems": title_problems(title)})
    if not out:
        raise common.AssistantError("The AI returned no usable titles; try again")
    return {"lang": lang, "titles": out, "model": d.get("_llm", "")}


def common_llm(settings: Settings, prompt: str, schema: dict, temperature: float = 0.5, lang: str | None = None) -> dict:
    from ..providers import llm

    try:
        return llm.generate_json(common.llm_settings(settings, lang), prompt, schema, system=common.GUARD, temperature=temperature)
    except ProviderError as e:
        raise common.AssistantError(f"Text AI unavailable: {e}. Start Ollama (or save a Gemini key) or write the text yourself.") from e


# ------------------------------------------------------------------ hashtags
def hashtags(settings: Settings, job_id: str, file: str, lang: str | None = None, count: int = 8, ctx: dict | None = None) -> dict:
    ctx = ctx or common.video_context(settings, job_id, file)
    lang = lang if lang in common.LANGS else ctx["lang"]
    count = max(3, min(15, count))
    schema = {"type": "object", "properties": {"main": {"type": "array", "items": {"type": "string"}},
                                               "niche": {"type": "array", "items": {"type": "string"}}},
              "required": ["main", "niche"]}
    d = common_llm(settings, (
        f"Suggest hashtags for this short video. main: 2-4 broad topic hashtags. niche: 3-6 specific hashtags about "
        f"the exact subject. Use {_language(lang)} or common English tags people really search. No spaces inside a "
        "tag, no generic spam like #fyp #viral #foryou.\n" + _ctx_prompt(ctx)), schema, 0.4, lang)
    taken: set[str] = set()
    spam = {"fyp", "foryou", "foryoupage", "viral", "trending", "explore", "xyzbca"}
    groups = {
        "main": [t for t in dedupe(d.get("main", []), taken) if t.lower() not in spam][:4],
        "niche": [t for t in dedupe(d.get("niche", []), taken) if t.lower() not in spam][:6],
        "language": dedupe(LANG_TAGS.get(lang, []), taken),
        "location": dedupe(LOCATION_TAGS.get(lang, []), taken),
        "trending": [],
    }
    # one language and one location tag are always kept; topic tags fill the rest
    reserved = groups["language"][:1] + groups["location"][:1]
    topic = groups["main"] + groups["niche"]
    flat = ["#" + t for t in topic[:max(1, count - len(reserved))] + reserved]
    for t in groups["language"][1:] + groups["location"][1:]:
        if len(flat) < count:
            flat.append("#" + t)
    return {"lang": lang, "groups": groups, "hashtags": " ".join(flat), "count": len(flat), "model": d.get("_llm", ""),
            "trending_note": "No verified trend data source is connected, so no hashtag is marked as trending."}


# ------------------------------------------------------------------ descriptions
def _footer(ctx: dict, lang: str) -> list[str]:
    lines = []
    src = ctx.get("source")
    if src and (src.get("attribution") or str(src.get("source", "")).startswith("url-import")):
        lines.append(("Source: " if lang != "km" else "ប្រភព៖ ") + (src.get("attribution") or src.get("name") or ""))
    if ctx["ai_generated"]:
        lines.append(AI_DISCLOSURE["km" if lang == "km" else "en"])
    if ctx["kind"] == "translate":
        lines.append(TRANSLATED_NOTE["km" if lang == "km" else "en"])
    return [x for x in lines if x.strip()]


def platform_check(name: str, title: str, text: str, tags: str) -> list[str]:
    p = []
    if name == "youtube":
        body = f"{text}\n\n{tags}".strip()
        if len(body.encode()) > LIMITS["youtube"]["description_bytes"]:
            p.append("YouTube description is over 5000 bytes")
        if "<" in body or ">" in body:
            p.append("YouTube does not allow < or > in descriptions")
        if len(tags.split()) > LIMITS["youtube"]["hashtags_max"]:
            p.append("YouTube ignores all hashtags when there are more than 15")
        p += [f"title: {x}" for x in title_problems(title)]
    elif name == "tiktok":
        if len(f"{title}\n{text}\n{tags}") > LIMITS["tiktok"]["caption"]:
            p.append("TikTok caption is over 2200 characters")
    elif len(text) > LIMITS["facebook"]["description"]:
        p.append("Facebook text is too long")
    return p


def descriptions(settings: Settings, job_id: str, file: str, lang: str | None = None, platforms: list[str] | None = None,
                 title: str = "", hashtag_count: int = 8) -> dict:
    ctx = common.video_context(settings, job_id, file)
    lang = lang if lang in common.LANGS else ctx["lang"]
    platforms = [p for p in (platforms or list(common.PLATFORMS)) if p in common.PLATFORMS] or list(common.PLATFORMS)
    schema = {"type": "object", "properties": {
        "summary": {"type": "string"}, "keywords": {"type": "array", "items": {"type": "string"}},
        "facebook": {"type": "object", "properties": {"hook": {"type": "string"}, "body": {"type": "string"}, "cta": {"type": "string"}},
                     "required": ["hook", "body", "cta"]},
        "tiktok": {"type": "object", "properties": {"hook": {"type": "string"}, "body": {"type": "string"}, "cta": {"type": "string"}},
                   "required": ["hook", "body", "cta"]},
        "youtube": {"type": "object", "properties": {"hook": {"type": "string"}, "body": {"type": "string"}, "cta": {"type": "string"}},
                    "required": ["hook", "body", "cta"]}},
        "required": ["summary", "facebook", "tiktok", "youtube"]}
    d = common_llm(settings, (
        f"Write post descriptions in {_language(lang)} for this short video. summary: one accurate sentence about "
        "what the video actually shows/says. For each platform give hook (one short opening line), body and cta "
        "(a polite call to action like follow/comment, no begging, no false urgency). facebook: friendly, 2-4 "
        "sentences. tiktok: very short, 1-2 sentences. youtube: 2-3 sentences with the main keywords early. "
        "Only facts from the transcript; no invented numbers, dates or names.\n" + _ctx_prompt(ctx)), schema, 0.5)
    tags = hashtags(settings, job_id, file, lang, hashtag_count, ctx=ctx)
    footer = _footer(ctx, lang)
    out = {}
    for name in platforms:
        part = d.get(name) or {}
        lines = [str(part.get("hook", "")).strip(), str(part.get("body", "")).strip(), str(part.get("cta", "")).strip()]
        text = "\n\n".join(x for x in lines[:2] if x)
        if lines[2]:
            text += "\n\n" + lines[2]
        if footer:
            text += "\n\n" + "\n".join(footer)
        tg = tags["hashtags"] if name != "tiktok" else " ".join(tags["hashtags"].split()[:5])
        out[name] = {"text": text.strip(), "hashtags": tg, "length": len(text), "problems": platform_check(name, title or ctx["title"], text, tg)}
    return {"lang": lang, "summary": str(d.get("summary", ""))[:500], "keywords": [str(k)[:40] for k in d.get("keywords", [])][:10],
            "platforms": out, "hashtag_groups": tags["groups"], "trending_note": tags["trending_note"],
            "footer": footer, "model": d.get("_llm", "")}


def translate_text(settings: Settings, text: str, lang: str) -> dict:
    """Translate a description/title into another language (e.g. 'Translate the description into Khmer')."""
    if lang not in common.LANGS:
        raise common.AssistantError("Unsupported language")
    schema = {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}
    d = common_llm(settings, f"Translate into {_language(lang)}. Keep hashtags, names and line breaks. Return only the "
                             f"translation.\n" + common.untrusted("TEXT", text, 5000), schema, 0.2)
    return {"lang": lang, "text": str(d.get("text", "")).strip(), "model": d.get("_llm", "")}


# ------------------------------------------------------------------ saved metadata (user edits)
def save(settings: Settings, job_id: str, file: str, data: dict) -> dict:
    common.video_path(settings, job_id, file)
    clean = {
        "title": str(data.get("title", ""))[:150],
        "lang": data.get("lang") if data.get("lang") in common.LANGS else None,
        "descriptions": {p: str((data.get("descriptions") or {}).get(p, ""))[:6000] for p in common.PLATFORMS},
        "hashtags": " ".join("#" + t for t in dedupe(str(data.get("hashtags", "")).split()))[:600],
        "cover": str(data.get("cover", ""))[:80] if re.fullmatch(r"[\w.-]{0,80}", str(data.get("cover", ""))) else "",
        "copyright_confirmed": bool(data.get("copyright_confirmed")),
        "ai_disclosure": bool(data.get("ai_disclosure", True)),
    }
    with session(settings) as c:
        c.execute("INSERT INTO video_meta (job_id, file, data, updated_at) VALUES (?,?,?,?) "
                  "ON CONFLICT(job_id, file) DO UPDATE SET data=excluded.data, updated_at=excluded.updated_at",
                  (job_id, file, json.dumps(clean, ensure_ascii=False), time.time()))
    return clean | {"saved": True}


def load(settings: Settings, job_id: str, file: str) -> dict | None:
    with session(settings) as c:
        r = c.execute("SELECT data, updated_at FROM video_meta WHERE job_id=? AND file=?", (job_id, file)).fetchone()
    return json.loads(r["data"]) | {"updated_at": r["updated_at"]} if r else None
