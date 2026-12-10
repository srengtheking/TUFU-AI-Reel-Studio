"""Supported-language registry: the single source of truth for which languages the app may generate, translate, dub,
subtitle or offer in menus. Backend validation and the frontend (via ``GET /api/languages``) use these rules.

Policy (owner decision 2026-12-07): Thai is not supported. ``DISABLED_LANGUAGES`` (default ``th,th-TH,tha``) lists
languages that can never become a generation, translation, voice, subtitle or agent target. Existing records that
mention a disabled language are kept unchanged; they must be switched to a supported language before regenerating or
publishing. Detecting a disabled language (e.g. Thai letters in a Khmer script, Thai speech in an upload) stays
possible so the app can report it.
"""

from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Language:
    code: str
    name: str
    native: str
    voice_female: str  # Edge TTS (online, unofficial, free) voice used for dubbing
    voice_male: str
    tier: str  # "content": scripts, reels, agent, captions; "translation": AI Video Translator targets only


# Only languages that the app actually handles. Content languages are verified end to end (scripts, voices, captions,
# Khmer review); translation languages use machine translation + Edge TTS dubbing in the AI Video Translator.
REGISTRY: dict[str, Language] = {lg.code: lg for lg in (
    Language("km", "Khmer", "ភាសាខ្មែរ", "km-KH-SreymomNeural", "km-KH-PisethNeural", "content"),
    Language("en", "English", "English", "en-US-AriaNeural", "en-US-GuyNeural", "content"),
    Language("vi", "Vietnamese", "Tiếng Việt", "vi-VN-HoaiMyNeural", "vi-VN-NamMinhNeural", "translation"),
    Language("zh", "Chinese (Simplified)", "中文", "zh-CN-XiaoxiaoNeural", "zh-CN-YunxiNeural", "translation"),
    Language("ja", "Japanese", "日本語", "ja-JP-NanamiNeural", "ja-JP-KeitaNeural", "translation"),
    Language("ko", "Korean", "한국어", "ko-KR-SunHiNeural", "ko-KR-InJoonNeural", "translation"),
    Language("fr", "French", "Français", "fr-FR-DeniseNeural", "fr-FR-HenriNeural", "translation"),
    Language("es", "Spanish", "Español", "es-ES-ElviraNeural", "es-ES-AlvaroNeural", "translation"),
    Language("id", "Indonesian", "Bahasa Indonesia", "id-ID-GadisNeural", "id-ID-ArdiNeural", "translation"),
)}

DEFAULT_APP_LANGUAGE = "en"
DEFAULT_CONTENT_LANGUAGE = "km"
DEFAULT_SECONDARY_LANGUAGE = "en"

# Names and codes people (or AI output) use for a language -> canonical code.
ALIASES: dict[str, str] = {
    "th": "th", "th-th": "th", "th_th": "th", "tha": "th", "thai": "th", "ภาษาไทย": "th", "ไทย": "th", "ថៃ": "th", "ភាសាថៃ": "th",
    "km": "km", "km-kh": "km", "km_kh": "km", "khm": "km", "khmer": "km", "cambodian": "km", "ខ្មែរ": "km", "ភាសាខ្មែរ": "km",
    "en": "en", "en-us": "en", "en-gb": "en", "eng": "en", "english": "en",
    "vi": "vi", "vietnamese": "vi", "zh": "zh", "zh-cn": "zh", "chinese": "zh", "ja": "ja", "japanese": "ja",
    "ko": "ko", "korean": "ko", "fr": "fr", "french": "fr", "es": "es", "spanish": "es", "id": "id", "indonesian": "id",
}
NAMES = {"th": "Thai"}  # names of disabled languages, for error messages only


class LanguageError(ValueError):
    """A language that is not supported (or disabled by policy) was requested as a target."""


def disabled() -> set[str]:
    raw = os.environ.get("DISABLED_LANGUAGES", "th,th-TH,tha")
    return {normalize(x) for x in raw.split(",") if x.strip()} | {"th"}  # Thai stays disabled whatever the env says


def normalize(raw: str | None) -> str:
    v = str(raw or "").strip().lower()
    return ALIASES.get(v, v)


def is_disabled(raw: str | None) -> bool:
    return normalize(raw) in disabled()


def enabled() -> dict[str, Language]:
    off = disabled()
    return {k: v for k, v in REGISTRY.items() if k not in off}


def content_languages() -> list[str]:
    return [k for k, v in enabled().items() if v.tier == "content"]


def check(raw: str | None, purpose: str = "content", *, allowed: set[str] | list[str] | tuple[str, ...] | None = None) -> str:
    """Canonical code of a supported language, or LanguageError with a message the user can act on."""
    code = normalize(raw)
    if code in disabled():
        raise LanguageError(f"{NAMES.get(code, code)} ({raw}) is not supported by TUFU AI Studio and cannot be used for {purpose}. "
                            "Choose Khmer, English or another supported language.")
    ok = set(allowed) if allowed is not None else set(enabled())
    if code not in ok:
        raise LanguageError(f"Language '{raw}' is not supported for {purpose}. Supported: {', '.join(sorted(ok))}")
    return code


def public() -> dict:
    """What the frontend may show (served by GET /api/languages)."""
    en = enabled()
    return {
        "content": [{"code": k, "name": en[k].name, "native": en[k].native} for k in content_languages()],
        "translation": [{"code": k, "name": v.name, "native": v.native} for k, v in en.items()],
        "app": [{"code": "en", "name": "English"}, {"code": "km", "name": "ខ្មែរ"}],
        "defaults": {"app": DEFAULT_APP_LANGUAGE, "content": DEFAULT_CONTENT_LANGUAGE, "secondary": DEFAULT_SECONDARY_LANGUAGE},
        "disabled": sorted(disabled()),
        "note": "Thai is not supported by this application.",
    }
