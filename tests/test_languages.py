"""Thai is not supported: it cannot be chosen through the registry, the API, the AI assistant, the Master Agent, the
planner, Telegram, voices, Whisper or the frontend. Khmer and English keep working; historical data is not touched."""

import pathlib
import re

import pytest

THAI = ["th", "th-TH", "tha", "Thai", "THAI", "ภาษาไทย"]


@pytest.mark.parametrize("raw", THAI)
def test_registry_refuses_every_thai_identifier(raw):
    from app import languages

    assert languages.is_disabled(raw)
    with pytest.raises(languages.LanguageError, match="Thai .* not supported"):
        languages.check(raw, "translation")


def test_registry_lists_no_thai_and_keeps_khmer_english():
    from app import languages
    from app.assistant import common
    from app.providers import tts

    assert "th" not in languages.enabled() and "th" not in common.LANGS and "th" not in tts.VOICES
    assert languages.content_languages() == ["km", "en"]
    assert languages.check("km") == "km" and languages.check("English") == "en" and languages.check("vi") == "vi"
    pub = languages.public()
    codes = {x["code"] for k in ("content", "translation", "app") for x in pub[k]}
    assert "th" not in codes and pub["defaults"] == {"app": "en", "content": "km", "secondary": "en"} and "th" in pub["disabled"]


def test_env_cannot_re_enable_thai(monkeypatch):
    from app import languages

    monkeypatch.setenv("DISABLED_LANGUAGES", "")
    assert languages.is_disabled("th")


def test_languages_api(client):
    r = client.get("/api/languages").json()
    assert [x["code"] for x in r["content"]] == ["km", "en"] and all(x["code"] != "th" for x in r["translation"])
    s = client.get("/api/assistant/status").json()
    assert "th" not in s["languages"] and "km" in s["languages"] and "en" in s["languages"]


@pytest.mark.parametrize("raw", ["th", "th-TH", "tha", "Thai"])
def test_translate_api_rejects_thai_with_clear_message(client, raw):
    r = client.post("/api/assistant/translate", json={"job_id": "a" * 32, "file": "reel.mp4", "target_lang": raw})
    assert r.status_code == 422 and "not supported" in r.text


def test_translate_api_still_accepts_supported_target_validation(client):
    r = client.post("/api/assistant/translate", json={"job_id": "a" * 32, "file": "reel.mp4", "target_lang": "km"})
    assert r.status_code != 422  # passes language validation (the dummy video itself is unknown)


def test_assistant_chat_refuses_thai():
    from app.assistant import chat

    from app.config import get_settings

    r = chat.respond(get_settings(), "Translate this video into Thai")
    assert "not supported" in r["reply"] and not r.get("proposed_action") and r["target_lang"] is None


def test_master_agent_and_planner_reject_thai(client):
    from app.master import MasterConfig

    with pytest.raises(ValueError, match="Thai is not supported"):
        MasterConfig(langs=["th"])
    assert MasterConfig(langs=["km", "en"]).langs == ["km", "en"]
    cfg = client.get("/api/master/config").json()
    assert client.put("/api/master/config", json=cfg | {"langs": ["km", "th-TH"]}).status_code == 422
    r = client.post("/api/plans", json={"langs": ["th"], "days": 1, "per_day": 1, "use_llm": False, "research": False})
    assert r.status_code in (400, 422) and "Thai" in r.text


def test_telegram_language_setting_and_edits_refuse_thai(client, settings):
    from app.telegram import handlers

    assert client.put("/api/telegram/config", json={"language": "th"}).status_code == 422
    assert handlers.parse_intent(settings, "translate this into Thai") == {"intent": "unsupported_language"}
    assert handlers.parse_intent(settings, "change the title to ภาษาไทย") == {"intent": "unsupported_language"}
    assert handlers.parse_intent(settings, "translate it to Khmer") == {"intent": "translate", "lang": "km"}


def test_telegram_ai_reading_of_thai_is_not_turned_into_english(settings, monkeypatch):
    from app.providers import llm
    from app.telegram import handlers

    monkeypatch.setattr(llm, "generate_json", lambda *a, **k: {"intent": "translate", "lang": "th"}, raising=False)
    from app.assistant import metadata

    monkeypatch.setattr(metadata, "common_llm", lambda *a, **k: {"intent": "translate", "lang": "th"}, raising=False)
    d = handlers._llm_intent(settings, "make it in the neighbour's language")
    assert d in (None, {"intent": "unsupported_language"})  # never silently "en"


def test_whisper_thai_speech_is_reported_unsupported(settings, monkeypatch, tmp_path):
    from app.providers import ProviderError, transcribe

    class Info:
        language = "th"

    class Model:
        def transcribe(self, *a, **k):
            return iter(()), Info()

    monkeypatch.setattr(transcribe, "status", lambda *a, **k: {"ready": True})
    monkeypatch.setattr(transcribe, "_read_wav16k", lambda *a, **k: [0.0] * 16000)
    monkeypatch.setattr(transcribe, "_load", lambda *a, **k: Model())
    monkeypatch.setattr(transcribe, "_km_model_ref", lambda *a, **k: "")
    with pytest.raises(ProviderError, match="Thai speech detected"):
        transcribe._transcribe(settings, tmp_path / "a.wav", None)


def test_frontend_offers_no_thai():
    rx = re.compile(r"[฀-๿]|['\"]th['\"]|['\"]th-TH['\"]|\bThai\b")
    hits = [f"{p}:{i}" for p in pathlib.Path("frontend/src").rglob("*.js*")
            for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1) if rx.search(line)]
    assert hits == []
