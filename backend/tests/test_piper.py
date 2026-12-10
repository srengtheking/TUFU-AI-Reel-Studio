"""Piper TTS adapter (piper-tts module and voice files mocked; no model download)."""
from __future__ import annotations

import json
import types

import pytest


@pytest.fixture()
def fake_piper(settings, monkeypatch):
    from app.providers import piper

    d = piper.models_dir(settings)
    d.mkdir(parents=True, exist_ok=True)
    (d / "en_US-test-medium.onnx").write_bytes(b"onnx")
    (d / "en_US-test-medium.onnx.json").write_text(json.dumps({"language": {"code": "en_US"}, "audio": {"sample_rate": 16000}}))
    (d / "en_US-test-medium.MODEL_CARD").write_text("License: CC BY 4.0")
    calls = {}

    class Voice:
        @staticmethod
        def load(path):
            calls["load"] = path
            return Voice()

        def synthesize(self, text, syn_config=None):
            calls["cfg"] = syn_config
            for n in (8000, 16000):  # 0.5 s and 1.0 s of silence, one chunk per sentence
                yield types.SimpleNamespace(sample_rate=16000, audio_int16_bytes=b"\0\0" * n)

    mod = types.SimpleNamespace(PiperVoice=Voice, SynthesisConfig=lambda length_scale: {"length_scale": length_scale})
    monkeypatch.setattr(piper, "_module", lambda: mod)
    piper._loaded.clear()
    return calls


def test_status_and_khmer_refused(settings, fake_piper):
    from app.providers import ProviderError, piper

    st = piper.status(settings)
    assert st["ready"] and st["voices"] == ["en_US-test-medium"] and st["khmer"] is False
    assert "CC BY 4.0" in piper.installed(settings)[0]["model_card"]
    with pytest.raises(ProviderError, match="no Khmer"):
        piper.resolve_voice(settings, "", "km")


def test_synthesize_wav_and_sentence_timings(settings, fake_piper, tmp_path):
    from app.providers import piper

    res = piper.synthesize(settings, "Hello there. This is Piper.", "en", "", 25, tmp_path / "n.wav")
    assert (tmp_path / "n.wav").exists() and abs(res.duration - 1.5) < 0.05
    assert [round(a, 2) for a, b, _ in res.sentences] == [0.0, 0.5] and res.sentences[1][2] == "This is Piper."
    assert fake_piper["cfg"]["length_scale"] == 0.8  # +25 % rate -> shorter phonemes


def test_api_lists_installed_and_validates_download(client, fake_piper, monkeypatch):
    from app.providers import piper

    monkeypatch.setattr(piper, "catalog", lambda s, max_age=0: {})
    r = client.get("/api/voices/piper?lang=en").json()
    assert r["installed_voices"][0]["key"] == "en_US-test-medium"
    assert client.post("/api/voices/piper/download", json={"key": "../../etc"}).status_code == 400
    assert client.get("/api/capabilities").json()["tts"]["piper"]["ready"] is True
