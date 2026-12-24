"""Google Gemini API (cloud) for text: scripts, topics, titles, hashtags. Optional; needs a Gemini API key.

Endpoint: ``POST https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent`` with the key in the
``x-goog-api-key`` header (never in the URL, so it cannot leak through logs). JSON output is requested with
``responseMimeType: application/json`` plus the JSON Schema; if the model/API rejects the schema (HTTP 400) the request
is repeated once with the schema only described in the prompt, and the answer is parsed leniently.

Free tier (Google AI Studio pricing page, read 2026-12-06): several Flash models are "Free of charge" with rate limits;
on the free tier Google states that content is used to improve its products. Rate limits are per Google Cloud project.
"""

from __future__ import annotations

import base64
import json
import logging
import math
import re
import time
from contextvars import ContextVar
from dataclasses import replace
from typing import Any

import httpx

from ..config import Settings
from . import ProviderError

log = logging.getLogger(__name__)
BASE = "https://generativelanguage.googleapis.com/v1beta"
DEFAULT_MODEL = "gemini-3.8-flash"
# Asked in this order when the chosen model is slow, overloaded, over its limit or gone (free tier). Measured 2026-12-16: the larger models
# often gave no answer within 120 s; the small ones took 2 to 7 s, but each had short periods of "high demand", so one backup is not enough.
# 3.1 comes first because it wrote clearly better Khmer than 3.5 (docs/KHMER_QUALITY.md).
BACKUP_MODELS = ("gemini-3.1-flash-lite", "gemini-3.5-flash-lite")
JUDGE_MODEL = "gemini-3.5-flash-lite"
PATIENCE_S = 60  # longest wait for a model while another one can still be asked
SLOW_S = 600  # after such a failure the backup answers first for this long
_slow: dict[str, float] = {}  # model -> time of its last failure
_closed: dict[str, float] = {}  # model -> time when its daily limit ends, as Google said
PRIVACY_NOTE = (
    "Gemini free tier: Google states that content sent on the free tier is used to improve its products. "
    "Do not send private or confidential text."
)

# Requests and tokens of the running job, as Gemini reports them. The worker stores them with the result.
usage: ContextVar[dict | None] = ContextVar("gemini_usage", default=None)
# The daily count of the whole studio (app/gemini_quota.py). The worker sets it for every job.
ledger: ContextVar[Any] = ContextVar("gemini_ledger", default=None)


def count(model_id: str, data: object) -> None:
    if book := ledger.get():
        book.add(model_id)
    total = usage.get()
    if total is None:
        return
    meta = data.get("usageMetadata") if isinstance(data, dict) else None
    row = total.setdefault(
        model_id, {"requests": 0, "input_tokens": 0, "output_tokens": 0}
    )
    row["requests"] += 1
    if isinstance(meta, dict):
        row["input_tokens"] += int(meta.get("promptTokenCount") or 0)
        row["output_tokens"] += int(meta.get("candidatesTokenCount") or 0) + int(
            meta.get("thoughtsTokenCount") or 0
        )


_models_cache: dict[str, Any] = {"at": 0.0, "key": "", "value": None}


def api_key(settings: Settings) -> str:
    from .. import vault

    return vault.get(settings, "GEMINI_API_KEY")


def model(settings: Settings) -> str:
    from .. import vault

    m = (vault.get(settings, "GEMINI_MODEL") or DEFAULT_MODEL).strip()
    return m.removeprefix("models/")


def configured(settings: Settings) -> bool:
    return bool(api_key(settings))


def _headers(key: str) -> dict:
    return {"x-goog-api-key": key, "Content-Type": "application/json"}


class QuotaExceeded(ProviderError):
    """A subtitle request was rejected. Keep the transcript available for a later retry."""


def quota_error(response: httpx.Response, model_id: str) -> str:
    # Read structured details before truncating. Never echo the raw response or project identifiers.
    try:
        error = response.json().get("error", {})
        if not isinstance(error, dict):
            error = {}
    except (ValueError, AttributeError):
        error = {}
    details = error.get("details") or []
    ids = [
        str(v.get("quotaId", ""))
        for d in details
        if isinstance(d, dict)
        for v in (d.get("violations") or [])
        if isinstance(v, dict)
    ]
    message = str(error.get("message", ""))
    scope = re.sub("[^a-z]", "", (" ".join(ids) + message).lower())
    label = f"Gemini {model_id} quota reached (HTTP 429)."
    if re.search(r"limit:\s*0\b", message, re.I):
        return f"{label} This model reports a zero limit. Choose another available model or check project access."
    daily = "perday" in scope or "daily" in scope
    delays = [getattr(response, "headers", {}).get("Retry-After", "")]
    delays.extend(d.get("retryDelay", "") for d in details if isinstance(d, dict))
    delays.extend(re.findall(r"retry in ([0-9.]+s)", message, re.I))
    seconds = [
        math.ceil(float(value.rstrip("s")))
        for value in map(str, delays)
        if re.fullmatch(r"[0-9]{1,8}(?:\.[0-9]+)?s?", value)
    ]
    if daily:
        when = f" It opens again in about {max(seconds) / 3600:.1f} hours." if seconds else ""
        return f"{label} Daily limit reached.{when} Retry after the daily reset or choose another available model."
    if seconds:
        return f"{label} Wait at least {max(1, max(seconds))} seconds before retrying."
    return f"{label} No reset time supplied. Check the project quota or choose another available model."


def _error(r: httpx.Response) -> str:
    try:
        e = r.json().get("error") or {}
        msg = str(e.get("message") or "")[:300]
        status = str(e.get("status") or "")
    except ValueError:
        msg, status = r.text[:200], ""
    if r.status_code == 400 and ("API key" in msg or "API_KEY" in msg):
        return f"Gemini rejected the API key: {msg}"
    if r.status_code in (401, 403):
        return f"Gemini refused the request (HTTP {r.status_code} {status}): {msg}"
    if r.status_code == 404:
        return f"Gemini model not found (HTTP 404): {msg}. Pick another model on the AI Providers page."
    if r.status_code == 429:
        return f"Gemini free-tier rate limit or quota reached (HTTP 429): {msg}. Wait and retry."
    return f"Gemini error HTTP {r.status_code} {status}: {msg}".strip()


def list_models(settings: Settings, max_age: float = 600.0) -> list[str]:
    """Model ids this key can use for generateContent (cached)."""
    key = api_key(settings)
    if not key:
        raise ProviderError("No Gemini API key (GEMINI_API_KEY)")
    now = time.time()
    if (
        _models_cache["value"] is not None
        and _models_cache["key"] == key
        and now - _models_cache["at"] < max_age
    ):
        return _models_cache["value"]
    try:
        r = httpx.get(
            f"{BASE}/models",
            headers=_headers(key),
            params={"pageSize": 200},
            timeout=15,
        )
    except httpx.HTTPError as e:
        raise ProviderError(
            f"Cannot reach the Gemini API ({e.__class__.__name__})"
        ) from e
    if r.status_code >= 400:
        raise ProviderError(_error(r))
    names = [
        str(m.get("name", "")).removeprefix("models/")
        for m in r.json().get("models", [])
        if "generateContent" in (m.get("supportedGenerationMethods") or [])
    ]
    _models_cache.update(at=now, key=key, value=names)
    return names


def test_connection(settings: Settings) -> dict:
    """Checks the key and the selected model with a model-list call (no text generated)."""
    if not configured(settings):
        return {"ok": False, "message": "Add a Gemini API key (GEMINI_API_KEY) first"}
    try:
        names = list_models(settings, max_age=0)
    except ProviderError as e:
        return {"ok": False, "message": str(e)}
    m = model(settings)
    flash = [
        n
        for n in names
        if "flash" in n and "image" not in n and "tts" not in n and "live" not in n
    ][:12]
    if m not in names:
        return {
            "ok": False,
            "message": f"Key accepted, but model '{m}' is not available to this key.",
            "models": flash,
        }
    return {
        "ok": True,
        "message": f"Key accepted; model '{m}' is available (model list, no text generated).",
        "models": flash,
    }


def _body(prompt: str, schema: dict | None, system: str, temperature: float) -> dict:
    gen: dict = {"temperature": temperature, "responseMimeType": "application/json"}
    if schema is not None:
        gen["responseJsonSchema"] = schema
    body: dict = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": gen,
    }
    if system:
        body["systemInstruction"] = {"parts": [{"text": system}]}
    return body


def _text(data: dict) -> str:
    cands = data.get("candidates") or []
    if not cands:
        block = (data.get("promptFeedback") or {}).get("blockReason")
        raise ProviderError(
            f"Gemini returned no answer{f' (blocked: {block})' if block else ''}. Rephrase the topic or retry."
        )
    c = cands[0]
    parts = (c.get("content") or {}).get("parts") or []
    text = "".join(str(p.get("text", "")) for p in parts if not p.get("thought"))
    if not text.strip():
        raise ProviderError(
            f"Gemini returned an empty answer (finishReason: {c.get('finishReason', '?')}). Retry."
        )
    return text


def _parse(content: str) -> dict:
    s = content.strip()
    if s.startswith("```"):
        s = s.strip("`").removeprefix("json").strip()
    try:
        d = json.loads(s)
    except json.JSONDecodeError:
        start, end = s.find("{"), s.rfind("}")
        try:
            d = json.loads(s[start : end + 1]) if start >= 0 and end > start else None
        except json.JSONDecodeError:
            d = None
    if not isinstance(d, dict):
        raise ProviderError(
            "Gemini returned malformed JSON. Retry, or edit the script manually."
        )
    return d


class Unavailable(ProviderError):
    """This model cannot answer now (timeout, overload, limit, removed): another model may."""

    closed_s = 0.0  # seconds until the daily limit ends


def generate_json(
    settings: Settings,
    prompt: str,
    schema: dict,
    system: str = "",
    temperature: float = 0.6,
    images: list[bytes] | None = None,
) -> dict:
    """The answer, with ``_model`` = the Gemini model that really gave it. ``images`` (JPEG) are sent along with the prompt."""
    key = api_key(settings)
    if not key:
        raise ProviderError("No Gemini API key (GEMINI_API_KEY)")
    if book := ledger.get():
        book.allow()
    first = model(settings)
    models = [first, *(m for m in BACKUP_MODELS if m != first)]
    if settings.text_judge:  # a model is a poor judge of its own mistakes
        models.sort(key=lambda m: m != JUDGE_MODEL)
    models.sort(
        key=lambda m: m in _slow and time.monotonic() - _slow[m] < SLOW_S
    )  # stable: failed ones last
    now = time.monotonic()
    if all(_closed.get(m, 0) > now for m in models):  # asking again would only be refused
        hours = (min(_closed[m] for m in models) - now) / 3600
        raise QuotaExceeded(f"The free daily limit of every Gemini model is used up. The first one opens again in about {hours:.1f} hours. Finished work is kept.")
    models = [m for m in models if _closed.get(m, 0) <= now]
    errors: list[str] = []
    garbled: dict | None = None
    if all(
        m in _slow and time.monotonic() - _slow[m] < 60 for m in models
    ):  # a long translation must not wait for each line
        raise ProviderError(
            "Gemini did not answer a moment ago (timeout or limit). Try again in a minute."
        )
    for n, m in enumerate(models, 1):
        try:
            s = (
                replace(
                    settings, gemini_timeout=min(settings.gemini_timeout, PATIENCE_S)
                )
                if n < len(models)
                else settings
            )
            d = _ask(s, key, m, prompt, schema, system, temperature, images or [])
            _slow.pop(m, None)
            if settings.text_khmer and not settings.text_judge:
                from .. import khmer_quality

                if why := khmer_quality.garbled(d):
                    log.warning(
                        "%s wrote broken Khmer (%s); asking another model", m, why
                    )
                    garbled = garbled or d | {"_model": m}
                    errors.append(f"{m}: broken Khmer ({why})")
                    continue
            return d | {"_model": m}
        except Unavailable as e:
            _slow[m] = time.monotonic()
            if e.closed_s:
                _closed[m] = time.monotonic() + e.closed_s
                if book:
                    book.shut(m, e.closed_s)
            errors.append(f"{m}: {e}")
    if garbled:
        return garbled  # no model did better: the quality director reports it and the owner decides
    raise ProviderError("; ".join(errors))


def subtitle_text(settings: Settings, model_id: str, prompt: str, system: str) -> str:
    key = api_key(settings)
    if not key:
        raise ProviderError("Configure Gemini before translating subtitles.")
    if book := ledger.get():
        book.allow()
    body = _body(prompt, None, system, 0.3)
    body["generationConfig"]["responseMimeType"] = "text/plain"
    try:
        response = httpx.post(
            f"{BASE}/models/{model_id}:generateContent",
            headers=_headers(key),
            json=body,
            timeout=settings.gemini_timeout,
        )
        if response.status_code == 429:
            _slow[model_id] = time.monotonic()
            raise QuotaExceeded(quota_error(response, model_id))
        if response.status_code >= 400:
            raise ProviderError(_error(response))
        data = response.json()
        count(model_id, data)
    except (httpx.HTTPError, ValueError) as exc:
        raise ProviderError(
            "Gemini subtitle request failed. Check connectivity and retry."
        ) from exc
    try:
        return _text(data)
    except ProviderError:
        if (
            data.get("candidates")
            and data["candidates"][0].get("finishReason") == "STOP"
        ):
            return ""
        raise


def _ask(
    settings: Settings,
    key: str,
    m: str,
    prompt: str,
    schema: dict,
    system: str,
    temperature: float,
    images: list[bytes],
) -> dict:
    url = f"{BASE}/models/{m}:generateContent"
    attempts: list[dict] = [
        _body(prompt, schema, system, temperature),
        _body(
            prompt
            + "\n\nReply with one JSON object matching this JSON Schema:\n"
            + json.dumps(schema, ensure_ascii=False),
            None,
            system,
            temperature,
        ),
    ]
    for b in attempts:
        b["contents"][0]["parts"] += [
            {
                "inlineData": {
                    "mimeType": "image/jpeg",
                    "data": base64.b64encode(x).decode(),
                }
            }
            for x in images
        ]
    last = ""
    for i, body in enumerate(attempts):
        try:
            r = httpx.post(
                url, headers=_headers(key), json=body, timeout=settings.gemini_timeout
            )
        except httpx.TimeoutException as e:
            raise Unavailable(
                f"Gemini timed out after {settings.gemini_timeout} s"
            ) from e
        except httpx.HTTPError as e:
            raise ProviderError(
                f"Cannot reach the Gemini API ({e.__class__.__name__})"
            ) from e
        if (
            r.status_code == 400
            and i == 0
            and "API key" not in r.text
            and "API_KEY" not in r.text
        ):
            last = _error(
                r
            )  # schema not accepted by this model/API: retry with the schema in the prompt
            continue
        if r.status_code in (500, 503) and i == 0:
            last = _error(r)
            time.sleep(2)
            attempts.insert(
                1, body
            )  # one retry of the same request on a transient server error
            continue
        if r.status_code == 429:
            limit = Unavailable(quota_error(r, m))
            if hours := re.search(r"opens again in about ([0-9.]+) hours", str(limit)):
                limit.closed_s = float(hours[1]) * 3600
            raise limit
        if r.status_code in (404, 500, 503):
            raise Unavailable(_error(r))
        if r.status_code >= 400:
            raise ProviderError(_error(r))
        try:
            data = r.json()
            count(m, data)
            return _parse(_text(data))
        except ValueError as e:
            raise ProviderError("Gemini returned a non-JSON HTTP response") from e
    raise ProviderError(last or "Gemini request failed")
