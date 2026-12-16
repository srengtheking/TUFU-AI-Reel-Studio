"""Text AI router: Gemini (cloud, when a key is configured) first, local Ollama as the fallback.

``TEXT_PROVIDER`` (``.env`` or the AI Providers page):
* ``auto`` (default): Gemini when a key is saved, otherwise Ollama; if Gemini fails, Ollama is tried.
* ``gemini``: Gemini only (no fallback; errors are shown).
* ``ollama``: local Ollama only (nothing is sent to Google).

Khmer is the exception: the small local model writes invented words (docs/KHMER_QUALITY.md). While Gemini is set up, ``auto`` never
falls back to Ollama for Khmer; the caller gets the error and tries again later. ``KHMER_LOCAL_FALLBACK=true`` allows it.

The answer carries ``_llm`` = the provider/model that actually produced it, so scripts are labelled honestly.
"""

from __future__ import annotations

import time

from ..config import Settings
from . import ProviderError, gemini, ollama

MODES = ("auto", "gemini", "ollama")
GEMINI_COOLDOWN_S = 600  # in auto mode, after a Gemini failure go straight to Ollama for 10 minutes
_gemini_failed_at = 0.0


def mode(settings: Settings) -> str:
    from .. import vault

    m = (vault.get(settings, "TEXT_PROVIDER") or "auto").strip().lower()
    return m if m in MODES else "auto"


def order(settings: Settings) -> list[str]:
    m = mode(settings)
    if m == "gemini":
        return ["gemini"]
    if m == "ollama":
        return ["ollama"]
    if not gemini.configured(settings):
        return ["ollama"]
    return ["gemini"] if settings.text_khmer and not settings.khmer_local_fallback else ["gemini", "ollama"]


def _ollama_ready(settings: Settings) -> tuple[bool, str]:
    st = ollama.status(settings)
    if not st.get("reachable"):
        return False, "Ollama is not reachable"
    if not st.get("model_available"):
        return False, f"Ollama model '{settings.ollama_model}' is not installed"
    return True, ""


def status(settings: Settings) -> dict:
    """What would answer a script request now (no network call to Google)."""
    settings = ollama.with_choice(settings)
    gem = {"configured": gemini.configured(settings), "model": gemini.model(settings), "privacy": gemini.PRIVACY_NOTE}
    ok_o, why_o = _ollama_ready(settings)
    chain = []
    for name in order(settings):
        if name == "gemini" and gem["configured"]:
            chain.append(f"gemini:{gem['model']}")
        elif name == "ollama" and ok_o:
            chain.append(f"ollama:{settings.ollama_model}")
    reason = ""
    if not chain:
        reason = ("Gemini selected but no API key saved" if mode(settings) == "gemini"
                  else why_o + (" and no Gemini API key is saved" if not gem["configured"] else ""))
    return {"mode": mode(settings), "available": bool(chain), "chain": chain, "primary": chain[0] if chain else "",
            "reason": reason, "gemini": gem, "ollama": {"ready": ok_o, "reason": why_o, "model": settings.ollama_model}}


def available(settings: Settings) -> bool:
    return status(settings)["available"]


def label(tag: str) -> str:
    """'gemini:gemini-3.8-flash' -> 'Gemini (gemini-3.8-flash)'."""
    name, _, model = (tag or "").partition(":")
    return f"{'Gemini' if name == 'gemini' else 'Ollama' if name == 'ollama' else name} ({model})" if model else tag


def generate_json(settings: Settings, prompt: str, schema: dict, system: str = "", temperature: float = 0.6,
                  extra_options: dict | None = None) -> dict:
    global _gemini_failed_at
    settings = ollama.with_choice(settings)
    errors: list[str] = []
    names = order(settings)
    cooling = len(names) > 1 and time.monotonic() - _gemini_failed_at < GEMINI_COOLDOWN_S and _gemini_failed_at > 0
    if cooling:
        names = [n for n in names if n != "gemini"]
    for name in names:
        try:
            if name == "gemini":
                d = gemini.generate_json(settings, prompt, schema, system=system, temperature=temperature)
                tag = f"gemini:{d.pop('_model', '') or gemini.model(settings)}"
            else:
                d = ollama.chat_json(settings, prompt, schema, system=system, temperature=temperature, extra_options=extra_options)
                tag = f"ollama:{settings.ollama_model}"
        except ProviderError as e:
            errors.append(str(e))
            if name == "gemini":
                _gemini_failed_at = time.monotonic()
            continue
        d["_llm"] = tag
        if errors:
            d["_llm_note"] = f"Gemini failed ({errors[0][:160]}); used local Ollama."
        elif cooling:
            d["_llm_note"] = "Gemini failed recently; used local Ollama (Gemini is tried again after 10 minutes)."
        return d
    if len(errors) == 1:
        raise ProviderError(errors[0])
    raise ProviderError(" | ".join(errors) or "No text AI available")
