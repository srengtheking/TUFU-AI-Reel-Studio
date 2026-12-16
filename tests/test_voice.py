"""VoxCPM2 integration, voice presets and the heavy-AI lock (no model needed: the service is faked)."""

from __future__ import annotations

import threading
import time

import pytest


def test_heavy_lock_serialises_and_times_out(settings):
    from app.heavy import heavy, holder
    from app.providers import ProviderError

    order: list[str] = []
    started = threading.Event()

    def first():
        with heavy(settings, "first task"):
            started.set()
            order.append("a-start")
            time.sleep(0.6)
            order.append("a-end")

    t = threading.Thread(target=first)
    t.start()
    started.wait(2)
    assert "first task" in holder(settings)
    with pytest.raises(ProviderError, match=r"first task \(pid \d+\) is still running"):
        with heavy(settings, "impatient", timeout=0.2):
            pass
    with heavy(settings, "second", timeout=5):
        order.append("b")
        with heavy(settings, "nested"):  # re-entrant in the same thread
            order.append("b-nested")
    t.join()
    assert order == ["a-start", "a-end", "b", "b-nested"]
    assert holder(settings) == ""


def test_heavy_lock_wait_can_be_cancelled(settings):
    from app.heavy import heavy

    class Cancelled(Exception):
        pass

    def check():
        raise Cancelled

    started, done = threading.Event(), threading.Event()

    def hold():
        with heavy(settings, "holder"):
            started.set()
            done.wait(3)

    t = threading.Thread(target=hold)
    t.start()
    started.wait(2)
    with pytest.raises(Cancelled):
        with heavy(settings, "waiter", timeout=5, check=check):
            pass
    done.set()
    t.join()


# ------------------------------------------------------------------ fake VoxCPM2 service
import json  # noqa: E402
import subprocess  # noqa: E402

import httpx  # noqa: E402
from conftest import upload  # noqa: E402


class FakeVoxCPM:
    """Stands in for services/voxcpm over HTTP: sine-tone WAVs whose length depends on the text."""

    def __init__(self, present: bool = True, fail: bool = False):
        self.present, self.fail, self.calls = present, fail, []
        self._get, self._post = httpx.get, httpx.post  # real ones for other hosts (e.g. Ollama)

    def get(self, url, timeout=None, **kw):
        if "voxcpm.test" not in url:
            return self._get(url, timeout=timeout, **kw)
        assert url.endswith("/health")
        return httpx.Response(200, json={"ok": True, "model_present": self.present, "loaded": False, "voxcpm": "fake"},
                              request=httpx.Request("GET", url))

    def post(self, url, json=None, timeout=None, **kw):  # noqa: A002
        if "voxcpm.test" not in url:
            return self._post(url, json=json, timeout=timeout, **kw)
        req = httpx.Request("POST", url)
        if url.endswith("/unload"):
            return httpx.Response(200, json={"loaded": False}, request=req)
        self.calls.append(json)
        if self.fail:
            return httpx.Response(500, json={"detail": "RuntimeError: out of memory"}, request=req)
        dur = max(0.6, min(4.0, len(json["text"]) / 25))
        wav = subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", f"sine=f=300:d={dur}:sample_rate=48000",
                              "-ac", "1", "-f", "wav", "-"], capture_output=True, check=True).stdout
        return httpx.Response(200, content=wav, headers={"content-type": "audio/wav", "x-gen-seconds": "1.5",
                                                         "x-audio-seconds": f"{dur:.2f}", "x-rss-mb": "4900"}, request=req)


@pytest.fixture()
def fake_vox(settings, monkeypatch):
    from app import config
    from app.providers import voxcpm

    monkeypatch.setenv("VOXCPM_URL", "http://voxcpm.test:8100")
    config.get_settings.cache_clear()
    object.__setattr__(settings, "voxcpm_url", "http://voxcpm.test:8100")  # the test's own settings object too
    fake = FakeVoxCPM()
    monkeypatch.setattr(voxcpm.httpx, "get", fake.get)
    monkeypatch.setattr(voxcpm.httpx, "post", fake.post)
    return fake


def test_control_text():
    from app.providers.voxcpm import control_text

    assert control_text() == ""
    assert control_text("deep male voice", "calm") == "(deep male voice, calm, soothing, slow)"
    assert control_text("(soft)", "custom mood") == "(soft, custom mood)"


def test_voxcpm_synthesize_sentence_timing_and_cache(fake_vox, settings, tmp_path):
    from app.providers import voxcpm

    text = "First sentence here. Second one is a little longer than the first. Third!"
    res = voxcpm.synthesize(settings, text, "en", tmp_path / "n.wav", design="young woman", emotion="cheerful", seed=7)
    assert len(fake_vox.calls) == 3 and all(c["text"].startswith("(young woman, cheerful, upbeat)") for c in fake_vox.calls)
    assert fake_vox.calls[0]["seed"] == 7 and fake_vox.calls[0]["reference_wav_b64"] is None
    assert [s[2] for s in res.sentences] == ["First sentence here.", "Second one is a little longer than the first.", "Third!"]
    assert res.sentences[1][0] > res.sentences[0][1]  # gap between sentences
    assert abs(res.duration - res.sentences[-1][1]) < 0.15
    # same inputs -> served from the per-sentence cache
    voxcpm.synthesize(settings, text, "en", tmp_path / "n2.wav", design="young woman", emotion="cheerful", seed=7)
    assert len(fake_vox.calls) == 3
    assert all(not s.get("cached") for s in res.stats)


def test_voxcpm_not_configured_and_service_error(settings, monkeypatch, tmp_path):
    from app.providers import ProviderError, voxcpm

    assert voxcpm.status(settings)["enabled"] is False
    with pytest.raises(ProviderError, match="not configured"):
        voxcpm.synthesize(settings, "Hello.", "en", tmp_path / "x.wav")
    object.__setattr__(settings, "voxcpm_url", "http://voxcpm.test:8100")
    fake = FakeVoxCPM(fail=True)
    monkeypatch.setattr(voxcpm.httpx, "post", fake.post)
    with pytest.raises(ProviderError, match="HTTP 500.*out of memory"):
        voxcpm.synthesize(settings, "Hello.", "en", tmp_path / "x.wav")


def test_voice_presets_consent_and_asset_guard(client, fake_vox, media_dir):
    audio = upload(client, media_dir / "voice.mp3")  # 4 s
    clone = {"name": "My voice", "engine": "voxcpm", "ref_asset_id": audio["id"], "ref_text": "hello"}
    assert client.post("/api/voices/presets", json=clone).status_code == 422  # no consent
    assert client.post("/api/voices/presets", json={**clone, "consent": True, "consent_statement": "short"}).status_code == 422
    assert client.post("/api/voices/presets", json={**clone, "engine": "edge", "consent": True,
                                                    "consent_statement": "I am the speaker and I consent."}).status_code == 422
    r = client.post("/api/voices/presets", json={**clone, "consent": True, "consent_statement": "I am the speaker in this recording and I consent."})
    assert r.status_code == 201, r.text
    p = r.json()
    assert p["cloned"] is True and "consent" in p["consent"] and p["consent_at"]
    assert client.delete(f"/api/assets/{audio['id']}").status_code == 409  # used by the preset
    design = client.post("/api/voices/presets", json={"name": "Narrator", "engine": "voxcpm", "design": "deep calm male", "emotion": "calm"})
    assert design.status_code == 201
    edge = client.post("/api/voices/presets", json={"name": "Edge KM", "engine": "edge", "lang": "km", "edge_voice": "km-KH-PisethNeural"})
    assert edge.status_code == 201 and edge.json()["edge_voice"] == "km-KH-PisethNeural"
    assert {x["name"] for x in client.get("/api/voices/presets").json()} == {"My voice", "Narrator", "Edge KM"}
    assert client.patch(f"/api/voices/presets/{design.json()['id']}", json={"emotion": "warm"}).json()["emotion"] == "warm"
    # preview with the cloned preset sends the 16 kHz reference + transcript
    r = client.post("/api/tts/preview", json={"text": "Testing my voice.", "lang": "en", "provider": "voxcpm", "preset_id": p["id"]})
    assert r.status_code == 200 and r.headers["content-type"] == "audio/wav" and r.content[:4] == b"RIFF"
    call = fake_vox.calls[-1]
    assert call["reference_wav_b64"] and call["prompt_wav_b64"] and call["prompt_text"] == "hello"
    assert client.delete(f"/api/voices/presets/{p['id']}").status_code == 200
    assert client.delete(f"/api/assets/{audio['id']}").status_code == 200
    st = client.get("/api/voices/status").json()
    assert st["voxcpm"]["ready"] is True and st["heavy_task"] is None
    caps = client.get("/api/capabilities").json()
    assert caps["tts"]["voxcpm"]["ready"] is True and "cheerful" in caps["tts"]["voxcpm"]["emotions"]


@pytest.mark.slow
def test_render_with_voxcpm_labels_ai_voice(client, fake_vox, settings, run_jobs):
    sb = client.post("/api/storyboard", json={"topic": "Drink water daily. Sleep eight hours. Walk after lunch.",
                                              "lang": "en", "seconds": 9, "provider": "manual"}).json()
    body = {"mode": "text", "storyboard": sb, "options": {"quality": "preview",
            "voice": {"provider": "voxcpm", "design": "warm female narrator", "emotion": "warm"}}}
    jid = client.post("/api/render/story", json=body).json()["id"]
    run_jobs()
    job = client.get(f"/api/jobs/{jid}").json()
    assert job["status"] == "done", job
    assert job["result"]["verify"]["has_audio"] is True
    meta = json.loads((settings.jobs_dir / jid / "out" / "metadata.json").read_text(encoding="utf-8"))
    assert meta["voice"]["engine"].startswith("VoxCPM2") and meta["voice"]["ai_generated_voice"] is True
    assert meta["providers"]["voice"] == "voxcpm2:design"
    assert "VoxCPM2" in meta["caption_timing"]
    assert len(fake_vox.calls) >= 3


@pytest.mark.slow
def test_render_falls_back_to_edge_when_voxcpm_fails(client, fake_vox, settings, run_jobs, fake_tts):
    fake_vox.fail = True
    sb = client.post("/api/storyboard", json={"topic": "One. Two.", "lang": "en", "seconds": 6, "provider": "manual"}).json()
    body = {"mode": "text", "storyboard": sb, "options": {"quality": "preview", "voice": {"provider": "voxcpm"}}}
    jid = client.post("/api/render/story", json=body).json()["id"]
    run_jobs()
    job = client.get(f"/api/jobs/{jid}").json()
    assert job["status"] == "done", job
    meta = json.loads((settings.jobs_dir / jid / "out" / "metadata.json").read_text(encoding="utf-8"))
    assert meta["providers"]["voice"].startswith("edge:")
    assert any("Edge" in n for n in meta["voice_notes"]) and "voice" not in meta
    # without fallback the job fails with the provider's message
    body["options"]["voice"]["fallback"] = False
    jid = client.post("/api/render/story", json=body).json()["id"]
    run_jobs()
    job = client.get(f"/api/jobs/{jid}").json()
    assert job["status"] == "failed" and "VoxCPM2" in job["error"]


# ------------------------------------------------------------------ the AI queue
def _hold(settings, started, done, what="clip"):
    from app.heavy import heavy

    def run():
        with heavy(settings, what):
            started.set()
            done.wait(10)

    t = threading.Thread(target=run)
    t.start()
    assert started.wait(3)
    return t


def test_job_outwaits_heavy_wait_and_waiting_is_not_working_time(settings):
    import dataclasses

    from app import heavy as h

    s = dataclasses.replace(settings, heavy_wait=0)
    started, done = threading.Event(), threading.Event()
    t = _hold(s, started, done)
    from app.providers import ProviderError

    with pytest.raises(ProviderError, match="clip .* is still running"):  # a click gives up after HEAVY_WAIT
        with h.heavy(s, "click"):
            pass
    told = []
    threading.Timer(2.6, done.set).start()
    with h.patient(lambda task, sec: told.append((task, sec))):
        with h.heavy(s, "job"):
            pass
    t.join()
    assert told and told[0][0].startswith("clip") and 1.9 < sum(x for _, x in told) < 3.5


def test_job_stops_waiting_for_a_task_that_runs_far_too_long(settings):
    import dataclasses

    from app import heavy as h
    from app.providers import ProviderError

    s = dataclasses.replace(settings, heavy_max_hold=0)
    started, done = threading.Event(), threading.Event()
    t = _hold(s, started, done)
    with h.patient(), pytest.raises(ProviderError, match="still running"):
        with h.heavy(s, "job"):
            pass
    done.set()
    t.join()
    assert h.queue(s) == {"running": None, "waiting": []}


def test_ai_queue_is_first_come_first_served(settings):
    from app import heavy as h

    started, done = threading.Event(), threading.Event()
    holder = _hold(settings, started, done)
    order, ts = [], []

    def task(n):
        with h.heavy(settings, f"w{n}", timeout=20):
            order.append(n)

    for n in range(4):
        ts.append(threading.Thread(target=task, args=(n,)))
        ts[-1].start()
        for _ in range(100):
            if len(h.queue(settings)["waiting"]) == n + 1:
                break
            time.sleep(0.02)
    q = h.queue(settings)
    assert q["running"]["what"] == "clip" and [w["what"] for w in q["waiting"]] == ["w0", "w1", "w2", "w3"]
    done.set()
    for t in [*ts, holder]:
        t.join()
    assert order == [0, 1, 2, 3]


def test_crashed_tasks_do_not_block_the_queue(settings):
    from app import heavy as h

    old = time.time() - 999
    q = settings.data_dir / "locks" / "queue"
    q.mkdir(parents=True, exist_ok=True)
    (q / "dead.json").write_text(json.dumps({"id": "dead", "what": "x", "since": old, "beat": old}))
    h._holder_path(settings).write_text(json.dumps({"id": "gone", "what": "crashed clip", "pid": 1, "since": old, "beat": old}))
    assert h.holder(settings) == ""  # not shown as running any more
    with h.heavy(settings, "next", timeout=1):
        assert h.holder(settings).startswith("next")


def test_crashed_process_frees_the_lock(settings):
    import os
    import sys

    from app import heavy as h

    code = ("import dataclasses,sys,time;from pathlib import Path;from app.config import get_settings;from app.heavy import heavy\n"
            "s=dataclasses.replace(get_settings(),data_dir=Path(sys.argv[1]))\n"
            "with heavy(s,'doomed'):\n print('held',flush=True);time.sleep(60)")
    p = subprocess.Popen([sys.executable, "-c", code, str(settings.data_dir)], stdout=subprocess.PIPE, text=True,
                         env=os.environ | {"DATA_DIR": str(settings.data_dir), "PYTHONPATH": os.getcwd()})
    assert p.stdout.readline().strip() == "held"
    assert h.holder(settings).startswith("doomed")
    p.kill()
    p.wait()
    with h.heavy(settings, "next", timeout=10):
        pass


def test_stuck_lock_is_put_aside(settings, monkeypatch):
    """The system still reports the lock as taken, but its owner stopped giving signs of life."""
    import os

    from app import heavy as h

    if os.name == "nt":
        pytest.skip("Windows cannot replace a file that a process has open")
    path = h._lock_path(settings)
    fd = os.open(path, os.O_RDWR | os.O_CREAT)
    assert h._try_lock(fd)
    old = time.time() - 999
    h._holder_path(settings).write_text(json.dumps({"id": "stuck", "what": "x", "pid": 1, "since": old, "beat": old}))
    monkeypatch.setattr(h, "STALE_S", 0.5)
    with h.heavy(settings, "next", timeout=5):
        pass
    os.close(fd)


def test_job_deadline_moves_while_it_waits(client, settings):
    from app.context import JobContext
    from app.repository import JobRepo

    repo = JobRepo(settings)
    job = repo.create("aivideo", {}, title="x")
    job = repo.claim_next("w1") or job
    ctx = JobContext(job, settings, repo)
    before = ctx.deadline
    ctx.waiting("ComfyUI video clip (pid 7)", 100.0)
    assert ctx.deadline == before + 100
    assert "Waiting for its turn" in repo.get(job["id"])["message"]
