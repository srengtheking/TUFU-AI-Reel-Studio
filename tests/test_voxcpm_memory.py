"""The voice service on the graphics card: one lack of memory is repaired by a clean start, a second one is reported."""

import importlib.util
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient


class OutOfMemoryError(RuntimeError):  # the name torch uses
    pass


@pytest.mark.parametrize(("failures", "status", "loads"), [(0, 200, 1), (1, 200, 2), (2, 500, 2)])
def test_one_lack_of_memory_is_repaired(monkeypatch, failures, status, loads):
    monkeypatch.setenv("VOXCPM_IDLE_UNLOAD", "0")
    path = Path(__file__).parents[1] / "services/voxcpm/server.py"
    spec = importlib.util.spec_from_file_location("voxcpm_server_memory", path)
    server = importlib.util.module_from_spec(spec)
    # pydantic looks the annotations up in the module
    monkeypatch.setitem(__import__("sys").modules, "voxcpm_server_memory", server)
    spec.loader.exec_module(server)
    # The library that writes WAV files is only installed beside the model.
    monkeypatch.setitem(__import__("sys").modules, "soundfile", type("sf", (), {"write": staticmethod(lambda buf, *a, **k: buf.write(b"RIFF"))}))
    seen = {"loads": 0, "left": failures}

    class Model:
        tts_model = type("T", (), {"sample_rate": 48000})

    def load():
        if server._state["model"] is None:
            seen["loads"] += 1
            server._state["model"] = Model()
        return server._state["model"]

    def speak(model, seed, kwargs):
        if seen["left"]:
            seen["left"] -= 1
            raise OutOfMemoryError("CUDA out of memory")
        return np.zeros(4800, np.float32)

    monkeypatch.setattr(server, "_load", load)
    monkeypatch.setattr(server, "_speak", speak)
    monkeypatch.setattr(server, "_release_cache", lambda: None)
    answer = TestClient(server.app).post("/synthesize", json={"text": "x", "seed": 1})
    assert answer.status_code == status and seen["loads"] == loads
    assert not server._state["busy"] and server._lock.acquire(blocking=False)
