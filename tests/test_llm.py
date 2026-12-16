"""Text AI router: Gemini first when a key is saved, local Ollama as fallback, honest labels. Gemini HTTP is mocked."""
from __future__ import annotations

import json

import pytest


class FakeResp:
    def __init__(self, status: int, data: dict | None = None):
        self.status_code = status
        self._data = data or {}
        self.text = json.dumps(self._data)

    def json(self) -> dict:
        return self._data


def _answer(obj: dict) -> FakeResp:
    return FakeResp(200, {"candidates": [{"content": {"parts": [{"text": json.dumps(obj, ensure_ascii=False)}]},
                                          "finishReason": "STOP"}]})


STORY = {"title": "Angkor Wat", "scenes": [
    {"narration": "Angkor Wat is the largest religious monument in the world.", "visual_prompt": "Angkor Wat", "duration": 6},
    {"narration": "Follow for more history.", "visual_prompt": "temple", "duration": 4}]}


@pytest.fixture()
def gemini_api(settings, monkeypatch):
    from app import vault
    from app.providers import gemini

    vault.set_value(settings, "GEMINI_API_KEY", "AIza-test-secret-0001", secret=True)
    calls: list[dict] = []
    answers: list = []

    def post(url, headers=None, json=None, timeout=None):  # noqa: A002
        calls.append({"url": url, "headers": headers, "json": json})
        return answers.pop(0) if answers else _answer(STORY)

    monkeypatch.setattr(gemini.httpx, "post", post)
    return {"calls": calls, "answers": answers}


def test_without_key_ollama_is_the_only_provider(settings):
    from app.providers import llm

    assert llm.order(settings) == ["ollama"]
    st = llm.status(settings)
    assert st["available"] is False and "Ollama" in st["reason"] and "Gemini" in st["reason"]


def test_script_uses_gemini_first_and_is_labelled(settings, gemini_api):
    from app.providers import llm, script
    from app.schemas import StoryboardRequest

    assert llm.order(settings) == ["gemini", "ollama"]
    sb = script.generate(settings, StoryboardRequest(topic="Angkor Wat", lang="en", seconds=10, provider="ollama"))
    assert sb.source == "gemini" and len(sb.scenes) == 2
    call = gemini_api["calls"][0]
    assert call["url"].endswith("/models/gemini-3.8-flash:generateContent")
    assert call["headers"]["x-goog-api-key"] == "AIza-test-secret-0001" and "key=" not in call["url"]
    gen = call["json"]["generationConfig"]
    assert gen["responseMimeType"] == "application/json" and gen["responseJsonSchema"]["type"] == "object"


def test_schema_rejected_is_retried_with_schema_in_prompt(settings, gemini_api):
    from app.providers import ollama

    gemini_api["answers"].append(FakeResp(400, {"error": {"message": "Invalid JSON schema field", "status": "INVALID_ARGUMENT"}}))
    d = ollama.generate_json(settings, "topics please", {"type": "object", "properties": {"topics": {"type": "array"}}})
    assert d["_llm"] == "gemini:gemini-3.8-flash"
    second = gemini_api["calls"][1]["json"]
    assert "responseJsonSchema" not in second["generationConfig"] and "JSON Schema" in second["contents"][0]["parts"][0]["text"]


def test_gemini_failure_falls_back_to_ollama_with_note(settings, gemini_api, monkeypatch):
    from app.providers import ollama

    gemini_api["answers"] += [FakeResp(429, {"error": {"message": "quota", "status": "RESOURCE_EXHAUSTED"}})] * 3  # the model and both backups
    monkeypatch.setattr(ollama, "chat_json", lambda *a, **k: {"topics": ["x"]})
    d = ollama.generate_json(settings, "p", {"type": "object"})
    assert d["_llm"].startswith("ollama:") and "429" in d["_llm_note"]
    # the next call skips Gemini (cooldown) instead of waiting for another timeout
    n = len(gemini_api["calls"]) if "calls" in gemini_api else None
    d = ollama.generate_json(settings, "p", {"type": "object"})
    assert d["_llm"].startswith("ollama:") and "recently" in d["_llm_note"]
    if n is not None:
        assert len(gemini_api["calls"]) == n


def test_gemini_only_mode_does_not_fall_back(settings, gemini_api, monkeypatch):
    from app import vault
    from app.providers import ProviderError, ollama

    vault.set_value(settings, "TEXT_PROVIDER", "gemini", secret=False)
    monkeypatch.setattr(ollama, "chat_json", lambda *a, **k: pytest.fail("Ollama must not be called"))
    gemini_api["answers"].append(FakeResp(400, {"error": {"message": "API key not valid. Please pass a valid API key."}}))
    with pytest.raises(ProviderError, match="rejected the API key"):
        ollama.generate_json(settings, "p", {"type": "object"})
    assert len(gemini_api["calls"]) == 1  # a bad key is not retried


def test_ollama_only_mode_never_calls_google(settings, gemini_api, monkeypatch):
    from app import vault
    from app.providers import ollama

    vault.set_value(settings, "TEXT_PROVIDER", "ollama", secret=False)
    monkeypatch.setattr(ollama, "chat_json", lambda *a, **k: {"ok": 1})
    assert ollama.generate_json(settings, "p", {"type": "object"})["_llm"].startswith("ollama:")
    assert gemini_api["calls"] == []


def test_malformed_and_blocked_answers_give_clear_errors(settings, gemini_api):
    from app.providers import ProviderError, gemini

    gemini_api["answers"].append(FakeResp(200, {"candidates": [], "promptFeedback": {"blockReason": "SAFETY"}}))
    with pytest.raises(ProviderError, match="blocked: SAFETY"):
        gemini.generate_json(settings, "p", {"type": "object"})
    gemini_api["answers"].append(FakeResp(200, {"candidates": [{"content": {"parts": [{"text": "not json"}]}}]}))
    with pytest.raises(ProviderError, match="malformed JSON"):
        gemini.generate_json(settings, "p", {"type": "object"})


def test_topics_and_metadata_report_gemini(settings, gemini_api):
    from app import topics

    gemini_api["answers"].append(_answer({"topics": ["The history of the Khmer alphabet", "How the Mekong floods"]}))
    r = topics.suggest(settings, "education", "en", n=2)
    assert r["source"] == "Gemini (gemini-3.8-flash)" and len(r["topics"]) == 2
    gemini_api["answers"].append(_answer({"title": "Angkor Wat", "description": "A short history.", "hashtags": ["#Angkor"]}))
    m = topics.metadata(settings, "Angkor Wat", "Angkor Wat is big.")
    assert m["source"] == "Gemini (gemini-3.8-flash)" and m["hashtags"] == "#Angkor"


def test_api_settings_and_test_endpoint(settings, gemini_api, monkeypatch):
    from fastapi.testclient import TestClient

    from app.main import app
    from app.providers import gemini

    c = TestClient(app)
    assert c.put("/api/settings/keys", json={"name": "TEXT_PROVIDER", "value": "cloud"}).status_code == 400
    assert c.put("/api/settings/keys", json={"name": "GEMINI_MODEL", "value": "../x"}).status_code == 400
    assert c.put("/api/settings/keys", json={"name": "GEMINI_MODEL", "value": "gemini-3.5-flash-lite"}).status_code == 200
    keys = c.get("/api/settings").json()["keys"]
    assert keys["GEMINI_API_KEY"] == {"configured": True, "source": "ui"}  # never the value
    assert keys["GEMINI_MODEL"]["value"] == "gemini-3.5-flash-lite"
    real_get = gemini.httpx.get

    def get(url, *a, **k):  # only Google is mocked; Ollama stays unreachable
        if url.startswith(gemini.BASE):
            return FakeResp(200, {"models": [{"name": "models/gemini-3.5-flash-lite", "supportedGenerationMethods": ["generateContent"]}]})
        return real_get(url, *a, **k)

    monkeypatch.setattr(gemini.httpx, "get", get)
    r = c.post("/api/text-ai/test").json()
    assert r["ok"] is True and "gemini-3.5-flash-lite" in r["models"]
    st = c.get("/api/text-ai").json()
    assert st["primary"] == "gemini:gemini-3.5-flash-lite" and "AIza" not in json.dumps(st)
