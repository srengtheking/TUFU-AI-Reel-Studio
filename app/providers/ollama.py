"""Minimal Ollama client with clear, actionable errors."""

from __future__ import annotations

import json
import time
from typing import Any

import httpx

from ..config import Settings
from . import ProviderError

_status_cache: dict[str, Any] = {"at": 0.0, "value": None}


def status(settings: Settings, max_age: float = 20.0) -> dict:
    now = time.time()
    if _status_cache["value"] is not None and now - _status_cache["at"] < max_age:
        return _status_cache["value"]
    value: dict[str, Any] = {
        "url": settings.ollama_url,
        "model": settings.ollama_model,
        "reachable": False,
        "model_available": False,
    }
    try:
        r = httpx.get(settings.ollama_url + "/api/tags", timeout=2.0)
        r.raise_for_status()
        names = [m.get("name", "") for m in r.json().get("models", [])]
        value["reachable"] = True
        value["models"] = names
        want = settings.ollama_model
        value["model_available"] = any(
            n == want or n == want + ":latest" or n.split(":")[0] == want for n in names
        )
    except (httpx.HTTPError, ValueError) as e:
        value["error"] = f"{type(e).__name__}: {str(e)[:120]}"
    _status_cache.update(at=now, value=value)
    return value


def generate_json(
    settings: Settings,
    prompt: str,
    schema: dict,
    system: str = "",
    temperature: float = 0.6,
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
        "options": {"temperature": temperature},
    }
    try:
        r = httpx.post(
            settings.ollama_url + "/api/chat",
            json=body,
            timeout=settings.ollama_timeout,
        )
        r.raise_for_status()
        content = r.json()["message"]["content"]
    except httpx.TimeoutException as e:
        raise ProviderError(
            "Ollama timed out. Try a shorter duration or a smaller model."
        ) from e
    except (httpx.HTTPError, KeyError, ValueError) as e:
        raise ProviderError(f"Ollama request failed: {str(e)[:200]}") from e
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
