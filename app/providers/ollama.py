"""Minimal Ollama client with clear, actionable errors."""

from __future__ import annotations

import json
import time
from typing import Any

import httpx

from ..config import Settings
from . import ProviderError

_status_cache: dict[str, Any] = {"at": 0.0, "value": None}


def has_model(names: list[str], want: str) -> bool:
    return any(n == want or n == want + ":latest" or n.split(":")[0] == want for n in names)


def status(settings: Settings, max_age: float = 20.0) -> dict:
    """Reachability and installed models. Only the tag list is cached, so callers asking about
    different models (e.g. a separate Khmer model) get correct ``model_available`` values."""
    now = time.time()
    cached = _status_cache["value"]
    if cached is None or now - _status_cache["at"] >= max_age or cached.get("url") != settings.ollama_url:
        cached = {"url": settings.ollama_url, "reachable": False, "models": []}
        try:
            r = httpx.get(settings.ollama_url + "/api/tags", timeout=2.0)
            r.raise_for_status()
            cached["models"] = [m.get("name", "") for m in r.json().get("models", [])]
            cached["reachable"] = True
        except (httpx.HTTPError, ValueError) as e:
            cached["error"] = f"{type(e).__name__}: {str(e)[:120]}"
        _status_cache.update(at=now, value=cached)
    value: dict[str, Any] = {**cached, "model": settings.ollama_model}
    value["model_available"] = has_model(cached["models"], settings.ollama_model)
    if settings.ollama_model_km:
        value["model_km"] = settings.ollama_model_km
        value["model_km_available"] = has_model(cached["models"], settings.ollama_model_km)
    return value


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
        with heavy(settings, f"Ollama ({settings.ollama_model})"):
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
    """Ask Ollama to free the RAM of every loaded model (keep_alive=0). Best effort; returns names."""
    try:
        r = httpx.get(settings.ollama_url + "/api/ps", timeout=2.0)
        r.raise_for_status()
        names = [m.get("name", "") for m in r.json().get("models", []) if m.get("name")]
        for n in names:
            httpx.post(settings.ollama_url + "/api/generate", json={"model": n, "keep_alive": 0}, timeout=30)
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
