"""Normalized AI provider inventory: shape, honesty of states, isolation of failures (no network, no models)."""

from __future__ import annotations

from app.ai import registry

KEYS = {"key", "label", "capabilities", "languages", "runs", "hardware", "license", "model", "version", "state", "available", "reason", "details"}


def test_inventory_reports_every_provider_in_one_shape(settings):
    inv = registry.inventory(settings)
    providers = inv["providers"]
    assert providers, "inventory must not be empty"
    for p in providers:
        assert set(p) == KEYS, p["key"]
        assert p["state"] in ("ready", "unavailable", "disabled", "error")
        assert p["available"] == (p["state"] == "ready")
        assert set(p["capabilities"]) <= set(registry.CAPABILITIES), p["key"]
        if not p["available"]:
            assert p["reason"], f"{p['key']} is not ready but gives no reason"
    keys = {p["key"] for p in providers}
    assert {"ffmpeg", "ollama", "edge_tts", "piper", "voxcpm2", "whisper", "ai_image"} <= keys
    assert set(inv["capabilities"]) == set(registry.CAPABILITIES)


def test_unreachable_services_are_not_reported_ready(settings):
    by_key = {p["key"]: p for p in registry.inventory(settings)["providers"]}
    # conftest points Ollama at a closed port and disables Whisper
    assert by_key["ollama"]["state"] == "unavailable"
    assert by_key["whisper"]["state"] in ("disabled", "unavailable")
    # GPU-only sound models are never ready without their tested install marker
    assert not any(p["available"] for p in by_key.values() if p["key"] in ("sound:ace-step", "sound:stable-audio-open"))


def test_broken_adapter_is_isolated(settings, monkeypatch):
    def boom(s):
        raise RuntimeError("adapter exploded")

    monkeypatch.setitem(registry.SOURCES, "image", boom)
    inv = registry.inventory(settings)
    err = [p for p in inv["providers"] if p["state"] == "error"]
    assert len(err) == 1 and "adapter exploded" in err[0]["reason"]
    assert any(p["key"] == "ffmpeg" for p in inv["providers"])


def test_capability_filter(settings):
    inv = registry.inventory(settings, capability="speech_synthesis")
    assert inv["providers"] and all("speech_synthesis" in p["capabilities"] for p in inv["providers"])
    assert list(inv["capabilities"]) == ["speech_synthesis"]


def test_providers_endpoint(client):
    r = client.get("/api/ai/providers")
    assert r.status_code == 200
    body = r.json()
    assert "providers" in body and "capabilities" in body
    r = client.get("/api/ai/providers", params={"capability": "not_a_capability"})
    assert r.status_code == 422
