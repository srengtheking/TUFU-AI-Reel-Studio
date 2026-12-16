"""Windows helper link: live GPU in the metrics, and start/stop requests for the local AI services."""
from __future__ import annotations

import json
import time

import pytest

GPU = {"name": "NVIDIA GeForce RTX 2050", "vram_total_mb": 4096, "vram_used_mb": 2048, "utilization_pct": 37, "temperature_c": 52}


def helper(settings, **kw) -> None:  # noqa: ANN001, ANN003
    d = settings.data_dir / "host"
    d.mkdir(parents=True, exist_ok=True)
    body = {"at": time.time(), "gpu": GPU, "action": None,
            "services": {"comfyui": {"installed": True, "running": False}, "imagegen": {"installed": True, "running": True},
                         "voxcpm": {"installed": True, "running": False}}} | kw
    (d / "status.json").write_text(json.dumps(body), encoding="utf-8")


@pytest.fixture()
def no_gpu_here(monkeypatch):
    from app import hardware

    monkeypatch.setattr(hardware, "nvidia", lambda ttl=5: {"present": False, "gpus": [], "reason": "no nvidia-smi"})


def test_metrics_show_the_windows_gpu_live_and_never_old_numbers(client, settings, no_gpu_here):
    helper(settings)
    assert client.get("/api/system/metrics").json()["gpu"] == {"name": GPU["name"], "load_pct": 37, "vram_used_gb": 2.0, "vram_total_gb": 4.0,
                                                               "temperature_c": 52, "live": True}
    helper(settings, at=time.time() - 60)  # the helper has stopped: its last numbers are not "now"
    gpu = client.get("/api/system/metrics").json()["gpu"]
    assert gpu is None or (gpu["live"] is False and gpu["load_pct"] is None)


def test_start_needs_the_helper_and_one_action_at_a_time(client, settings):
    r = client.post("/api/local-ai", json={"action": "start", "services": ["comfyui"]})
    assert r.status_code == 409 and "host-helper.ps1" in r.json()["detail"]
    assert client.get("/api/local-ai").json()["helper"] is False

    helper(settings)
    r = client.post("/api/local-ai", json={"action": "start", "services": ["comfyui"]})
    assert r.status_code == 202 and r.json()["action"]["state"] == "waiting"
    sent = json.loads((settings.data_dir / "host" / "request.json").read_text(encoding="utf-8"))
    assert (sent["action"], sent["services"]) == ("start", ["comfyui"]) and len(sent["id"]) == 32
    assert client.post("/api/local-ai", json={"action": "stop"}).status_code == 409  # still waiting

    (settings.data_dir / "host" / "request.json").unlink()
    helper(settings, action={"id": sent["id"], "action": "start", "services": "comfyui", "state": "running", "message": ""})
    got = client.get("/api/local-ai").json()
    assert got["action"]["services"] == ["comfyui"] and [s["running"] for s in got["services"]] == [False, True, False]
    assert client.post("/api/local-ai", json={"action": "stop"}).status_code == 409


@pytest.mark.parametrize("body", [{"action": "restart"}, {"action": "start", "services": ["ollama"]}, {"action": "start", "services": []},
                                  {"action": "stop", "services": ["comfyui; calc"]}])
def test_only_fixed_actions_and_services(client, settings, body):
    helper(settings)
    assert client.post("/api/local-ai", json=body).status_code == 422
    assert not (settings.data_dir / "host" / "request.json").exists()
