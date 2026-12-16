"""Minimal Ollama client with clear, actionable errors."""

from __future__ import annotations

import json
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

import httpx

from ..config import Settings
from . import ProviderError

_status_cache: dict[str, tuple[float, dict]] = {}  # url -> (time, tags)


def has_model(names: list[str], want: str) -> bool:
    return any(n == want or n == want + ":latest" or n.split(":")[0] == want for n in names)


def _tags(url: str, max_age: float) -> dict:
    now = time.time()
    hit = _status_cache.get(url)
    if hit and now - hit[0] < max_age:
        return hit[1]
    cached: dict[str, Any] = {"url": url, "reachable": False, "models": []}
    try:
        r = httpx.get(url + "/api/tags", timeout=2.0)
        r.raise_for_status()
        cached["models"] = [m.get("name", "") for m in r.json().get("models", [])]
        cached["reachable"] = True
    except (httpx.HTTPError, ValueError) as e:
        cached["error"] = f"{type(e).__name__}: {str(e)[:120]}"
    _status_cache[url] = (now, cached)
    return cached


def status(settings: Settings, max_age: float = 20.0) -> dict:
    """Reachability and installed models. Only the tag list is cached (per URL), so callers asking about
    different models (e.g. a separate Khmer model) get correct ``model_available`` values."""
    cached = _tags(settings.ollama_url, max_age)
    value: dict[str, Any] = {**cached, "model": settings.ollama_model}
    value["model_available"] = has_model(cached["models"], settings.ollama_model)
    if settings.ollama_model_km:
        value["model_km"] = settings.ollama_model_km
        value["model_km_available"] = has_model(cached["models"], settings.ollama_model_km)
    return value


def gpu_url(settings: Settings) -> str:
    """URL of the second (GPU) Ollama, or "" when there is none. ``auto`` means native Ollama for Windows seen from
    a container (Docker Desktop resolves host.docker.internal; Ollama itself stays bound to the host's localhost)."""
    v = settings.ollama_gpu_url
    if v.lower() in ("off", "false", "0", "no", "none"):
        return ""
    if v.lower() == "auto":
        v = "http://host.docker.internal:11434" if Path("/.dockerenv").exists() else ""
    return "" if not v or v == settings.ollama_url else v


def gpu_status(settings: Settings, max_age: float = 20.0) -> dict:
    url = gpu_url(settings)
    if not url:
        return {"configured": False}
    return {"configured": True, **_tags(url, max_age)}


# Model choices saved on the AI Models page (database, so the worker process sees them too)
CHOICE_KEYS = {"default": "OLLAMA_MODEL_CHOICE", "khmer": "OLLAMA_MODEL_KM_CHOICE"}


def _choice(settings: Settings, role: str) -> str:
    from .. import vault

    try:
        return vault.get_value(settings, CHOICE_KEYS[role]).strip()
    except Exception:  # noqa: BLE001 - no database yet: the .env value applies
        return ""


def _use(settings: Settings, name: str) -> Settings | None:
    """Settings that answer with model ``name`` on whichever Ollama has it, or None when neither has it."""
    if has_model(_tags(settings.ollama_url, 20)["models"], name):
        return replace(settings, ollama_model=name, ollama_model_fixed=True)
    g = gpu_status(settings)
    if g.get("reachable") and has_model(g["models"], name):
        return replace(settings, ollama_model=name, ollama_url=g["url"], ollama_model_fixed=True)
    return None


def with_choice(settings: Settings) -> Settings:
    """Apply the default text model chosen on the AI Models page. A choice that is no longer installed is ignored."""
    if settings.ollama_model_fixed:
        return settings
    name = _choice(settings, "default")
    if not name or name == settings.ollama_model:
        return settings
    return _use(settings, name) or settings


def km_settings(settings: Settings) -> Settings:
    """Settings for Khmer/non-English writing: OLLAMA_MODEL_KM on the main Ollama when installed there, else on the
    GPU Ollama (native Windows) when that one has it, else unchanged (OLLAMA_MODEL writes the Khmer).
    ``text_khmer`` tells the router that this is Khmer (see providers.llm.order)."""
    settings = replace(settings, text_khmer=True)
    chosen = _choice(settings, "khmer")
    if chosen and (s := _use(settings, chosen)):
        return s
    km = settings.ollama_model_km
    if not km or km == settings.ollama_model:
        return settings
    return _use(settings, km) or settings


def generate_json(
    settings: Settings,
    prompt: str,
    schema: dict,
    system: str = "",
    temperature: float = 0.6,
    extra_options: dict | None = None,
) -> dict:
    """Text AI entry point used across the app: routed by TEXT_PROVIDER (Gemini first when a key is saved,
    then local Ollama). See providers/llm.py. The result's ``_llm`` names the provider that answered."""
    from . import llm

    return llm.generate_json(settings, prompt, schema, system=system, temperature=temperature, extra_options=extra_options)


def chat_json(
    settings: Settings,
    prompt: str,
    schema: dict,
    system: str = "",
    temperature: float = 0.6,
    extra_options: dict | None = None,
) -> dict:
    st = status(settings, max_age=0)
    if not st["reachable"]:
        raise ProviderError(
            f"Ollama is not reachable at {settings.ollama_url}. Start it (docker compose up -d ollama) or use the offline template/manual script."
        )
    if not st["model_available"]:
        raise ProviderError(
            f"Ollama model '{settings.ollama_model}' is not installed. Run: docker compose exec ollama ollama pull {settings.ollama_model} — or write the script manually."
        )
    body = {
        "model": settings.ollama_model,
        "messages": ([{"role": "system", "content": system}] if system else [])
        + [{"role": "user", "content": prompt}],
        "stream": False,
        "format": schema,
        "options": {"temperature": temperature, **(extra_options or {})},
    }
    from ..heavy import heavy

    try:
        with heavy(settings, f"Ollama ({settings.ollama_model})", uses=f"ollama:{settings.ollama_url}"):
            r = _chat(settings, body, temperature)
        content = r.json()["message"]["content"]
    except httpx.TimeoutException as e:
        raise ProviderError(
            "Ollama timed out. Try a shorter duration or a smaller model."
        ) from e
    except (httpx.HTTPError, KeyError, ValueError) as e:
        raise ProviderError(f"Ollama request failed: {str(e)[:200]}") from e
    return _parse(content)


def _chat(settings: Settings, body: dict, temperature: float) -> httpx.Response:
    for attempt in range(2):
        r = httpx.post(settings.ollama_url + "/api/chat", json=body, timeout=settings.ollama_timeout)
        # Ollama sometimes answers 500 mid-generation under a JSON grammar (sampling failure);
        # one retry with a different temperature usually succeeds.
        if r.status_code >= 500 and attempt == 0:
            body["options"] = {**body["options"], "temperature": min(1.0, temperature + 0.15)}
            continue
        break
    r.raise_for_status()
    return r


def unload_models(settings: Settings) -> list[str]:
    """Ask Ollama (and the GPU Ollama, if any) to free the RAM/VRAM of every loaded model. Best effort; returns names."""
    names = _unload(settings.ollama_url)
    if gpu_url(settings):
        names += [n + " (GPU Ollama)" for n in _unload(gpu_url(settings))]
    return names


def _unload(url: str) -> list[str]:
    try:
        r = httpx.get(url + "/api/ps", timeout=2.0)
        r.raise_for_status()
        names = [m.get("name", "") for m in r.json().get("models", []) if m.get("name")]
        for n in names:
            httpx.post(url + "/api/generate", json={"model": n, "keep_alive": 0}, timeout=30)
        return names
    except (httpx.HTTPError, ValueError):
        return []


def _parse(content: str) -> dict:
    try:
        return json.loads(content)
    except json.JSONDecodeError:
        # Salvage the first JSON object in the text
        start, end = content.find("{"), content.rfind("}")
        if start >= 0 and end > start:
            try:
                return json.loads(content[start : end + 1])
            except json.JSONDecodeError:
                pass
        raise ProviderError(
            "Ollama returned malformed JSON. Retry, or edit the script manually."
        ) from None
