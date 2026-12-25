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

    monkeypatch.setattr(server, "_memory", lambda: {"free_gb": 30.0})  # not what this computer has at the moment
    monkeypatch.setattr(server, "_load", load)
    monkeypatch.setattr(server, "_speak", speak)
    monkeypatch.setattr(server, "_release_cache", lambda: None)
    answer = TestClient(server.app).post("/synthesize", json={"text": "x", "seed": 1})
    assert answer.status_code == status and seen["loads"] == loads
    assert not server._state["busy"] and server._lock.acquire(blocking=False)


def test_the_program_refuses_in_words_when_the_pc_is_full(monkeypatch):
    monkeypatch.setenv("VOXCPM_IDLE_UNLOAD", "0")
    path = Path(__file__).parents[1] / "services/voxcpm/server.py"
    spec = importlib.util.spec_from_file_location("voxcpm_server_full", path)
    server = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(__import__("sys").modules, "voxcpm_server_full", server)
    spec.loader.exec_module(server)
    monkeypatch.setitem(__import__("sys").modules, "soundfile", type("sf", (), {}))
    assert server._memory()["free_gb"] > 0
    monkeypatch.setattr(server.os, "name", "nt")
    left = {"free_gb": 4.0}
    monkeypatch.setattr(server, "_memory", lambda: left)
    monkeypatch.setattr(server, "_release_cache", lambda: None)
    monkeypatch.setattr(server, "_load", lambda: pytest.fail("loaded without room"))
    monkeypatch.setitem(server._state, "load_s", None)
    left["free_gb"] = 5.0
    with pytest.raises(server.HTTPException):
        server._need_room()
    server._state["load_s"] = 16.0  # this program was loaded before and still holds most of what a load needs
    server._need_room()
    for free, loaded in ((4.0, False), (1.0, True)):  # not loaded: the whole model has to fit. Loaded: it leaves before Windows ends the program.
        left["free_gb"], server._state["model"] = free, object() if loaded else None
        with pytest.raises(server.HTTPException) as refused:
            server.synthesize(server.SynthRequest(text="x"))
        assert refused.value.status_code == 503 and "free memory" in refused.value.detail and server._state["model"] is None
        assert server._lock.acquire(blocking=False)
        server._lock.release()


class Answer:
    headers = {"content-type": "application/json"}

    def __init__(self, status, content=b"", text=""):
        self.status_code, self.content, self.text = status, content, text


def test_a_full_pc_makes_the_job_wait_and_other_models_leave(settings, monkeypatch):
    import dataclasses

    from app import heavy
    from app.providers import NoRoom, ProviderError, voxcpm

    s = dataclasses.replace(settings, voxcpm_url="http://cpu", voxcpm_gpu_url="off")
    answers = [Answer(503, text="Not enough free memory on this PC"), Answer(503, text="Not enough free memory on this PC"), Answer(200, b"RIFF")]
    freed, waited = [], []
    clock = iter(range(0, 10000, 5))
    monkeypatch.setattr(heavy.time, "monotonic", lambda: next(clock))
    monkeypatch.setattr(voxcpm.httpx, "post", lambda *a, **k: answers.pop(0) if len(answers) > 1 else answers[0])
    monkeypatch.setattr(heavy, "free_others", lambda s, uses: freed.append(uses))
    monkeypatch.setattr(heavy.time, "sleep", lambda x: None)
    with heavy.patient(lambda why, seconds: waited.append(why)):
        assert voxcpm.synth_sentence(s, "hello")[0].read_bytes() == b"RIFF"
    assert freed == ["voxcpm"] and set(waited) == {"Free memory"}
    answers[:] = [Answer(503, text="Not enough free memory on this PC")]
    with pytest.raises(ProviderError, match="free memory"):  # a click in the browser does not wait ten minutes
        voxcpm.synth_sentence(s, "other")
    # A job that waited in vain stops. As a ProviderError it would lose this line, and wait again at the next one.
    with heavy.patient(lambda *a: None), pytest.raises(NoRoom, match="finished voices are kept") as stopped:
        voxcpm.synth_sentence(s, "third")
    assert not isinstance(stopped.value, ProviderError)


def test_a_voice_program_that_ends_is_started_again_and_the_line_is_not_lost(settings, monkeypatch):
    import dataclasses

    import httpx

    from app import heavy, hosthelper
    from app.providers import ProviderError, native, voxcpm

    s = dataclasses.replace(settings, voxcpm_url="http://cpu", voxcpm_gpu_url="http://gpu")
    state, asked, started = {"on": True}, [], []

    def post(url, **k):
        asked.append(url)
        if not state["on"]:
            raise httpx.RemoteProtocolError("the server ended")
        return Answer(200, b"RIFF" + str(len(asked)).encode())

    def get(url, **k):
        if not state["on"]:
            raise httpx.ConnectError("nobody there")
        return type("R", (), {"json": lambda self: {"model_present": True}})()

    monkeypatch.setattr(voxcpm, "_worked", set())
    monkeypatch.setattr(native, "_seen", {})
    monkeypatch.setattr(voxcpm.httpx, "post", post)
    monkeypatch.setattr(native.httpx, "get", get)
    monkeypatch.setattr(heavy.time, "sleep", lambda x: None)
    monkeypatch.setattr(hosthelper, "request", lambda s, action, names: (started.append((action, names)), state.update(on=True)))
    with heavy.patient():
        voxcpm.synth_sentence(s, "one")
        state["on"] = False
        assert voxcpm.synth_sentence(s, "two")[0].is_file()
    assert started == [("start", ["voxcpm"])] and asked == ["http://gpu/synthesize"] * 3
    # Nobody starts it again: the job goes on with the container, or says that there is none.
    monkeypatch.setattr(hosthelper, "request", lambda *a: (_ for _ in ()).throw(hosthelper.HelperError("off")))
    state["on"] = False
    clock = iter(range(0, 100000, 40))
    monkeypatch.setattr(heavy.time, "monotonic", lambda: next(clock))
    with heavy.patient(), pytest.raises(ProviderError, match="unavailable"):
        voxcpm.synth_sentence(s, "three")
    assert asked[-1] == "http://cpu/synthesize"


def test_nothing_heavy_starts_when_windows_is_nearly_out_of_memory(settings, monkeypatch):
    from app import heavy, hosthelper
    from app.providers import ProviderError

    left, freed = {"free_gb": 1.0}, []
    monkeypatch.setattr(hosthelper, "memory", lambda s: left)

    def unload(s, name):
        freed.append(name)
        if name == "ollama" and len(freed) < 9:
            left["free_gb"] = 6.0

    monkeypatch.setattr(heavy, "_unload", unload)
    monkeypatch.setattr(heavy.time, "sleep", lambda x: None)
    with heavy.heavy(settings, "Speech", uses="voxcpm"):
        assert "voxcpm" not in freed and "whisper" in freed
    left["free_gb"], ran = 1.0, []
    clock = iter(x / 2 for x in range(100000))
    monkeypatch.setattr(heavy.time, "monotonic", lambda: next(clock))
    with pytest.raises(ProviderError, match="memory left"), heavy.heavy(settings, "Speech", uses="voxcpm"):
        ran.append(1)
    left.clear()  # no helper: nothing is known, and nothing is held up
    with heavy.heavy(settings, "Speech", uses="voxcpm"):
        ran.append(2)
    assert ran == [2]


def test_the_model_file_is_read_one_tensor_at_a_time(tmp_path, monkeypatch):
    torch = pytest.importorskip("torch")
    monkeypatch.syspath_prepend(str(Path(__file__).parents[1] / "services/voxcpm"))
    import json

    from lowmem import Tensors

    a, b = torch.arange(6, dtype=torch.float32), torch.ones(2, 2, dtype=torch.bfloat16)
    table = {"a": {"dtype": "F32", "shape": [2, 3], "data_offsets": [0, 24]}, "b": {"dtype": "BF16", "shape": [2, 2], "data_offsets": [24, 32]}, "__metadata__": {"x": "y"}}
    head = json.dumps(table).encode()
    file = tmp_path / "m.safetensors"
    file.write_bytes(len(head).to_bytes(8, "little") + head + a.numpy().tobytes() + b.view(torch.int16).numpy().tobytes())
    with Tensors(file) as f:
        assert f.keys() == ["a", "b"] and torch.equal(f.get_tensor("a"), a.reshape(2, 3)) and torch.equal(f.get_tensor("b"), b)
    file.write_bytes(file.read_bytes()[:-3])
    with Tensors(file) as f, pytest.raises(OSError, match="ends inside b"):
        f.get_tensor("b")
