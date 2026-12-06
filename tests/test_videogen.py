"""AI video layer: free-only policy, limits, cache, resume, fallback, credential vault. All provider HTTP is mocked."""
from __future__ import annotations

import shutil
from pathlib import Path

import pytest


class FakeResp:
    def __init__(self, status: int, data: dict | None = None, text: str = ""):
        self.status_code = status
        self._data = data
        self.text = text or (str(data) if data else "")
        self.headers: dict = {}

    def json(self) -> dict:
        if self._data is None:
            raise ValueError("no json")
        return self._data


def _fake_classes(ctl: dict, media_dir: Path):
    from app.videogen.base import FREE, FREE_TRIAL, PAID, ModelInfo, ProviderBusy, TaskStatus, VideoProvider

    class Fake(VideoProvider):
        name, label, key_name = "fake", "Fake Video", ""
        license_note = "Fake licence"

        def models(self):
            return [ModelInfo("fake-free", "Fake Free", FREE, ["text", "image"], ["9:16", "16:9", "1:1"], [], ["1080p"]),
                    ModelInfo("fake-paid", "Fake Paid", PAID, ["text"], ["9:16"], [5], ["720p"], usd_per_second=0.025)]

        def configured(self):
            return (ctl["configured"], "" if ctl["configured"] else "Add a fake key")

        def test_connection(self):
            return {"ok": True, "message": "ok"}

        def submit(self, req):
            ctl["submits"].append(req)
            if ctl["submit"]:
                a = ctl["submit"].pop(0)
                if a == "busy":
                    raise ProviderBusy("Fake error HTTP 503: video queue is full")
                if isinstance(a, Exception):
                    raise a
                return a
            return f"task-{len(ctl['submits'])}"

        def poll(self, task_id, model):
            ctl["polls"].append(task_id)
            if ctl["status"] == "failed":
                return TaskStatus("failed", error="generation failed api_key=fk-secret-123456")
            if ctl["status"] == "running":
                return TaskStatus("running")
            return TaskStatus("succeeded", 1.0, "https://cdn.example/v.mp4")

        def cancel(self, task_id):
            ctl["cancelled"].append(task_id)
            return True

        def fetch(self, st, dest, check=None):
            shutil.copyfile(media_dir / "plain.mp4", dest)

    class Fake2(Fake):
        name, label = "fake2", "Fake Video Two"

        def models(self):
            return [ModelInfo("fake2-trial", "Fake2 Trial", FREE_TRIAL, ["text"], ["9:16"], [5], ["720p"])]

        def submit(self, req):
            ctl["submits2"].append(req)
            return "f2-task"

    return Fake, Fake2


@pytest.fixture()
def fakevid(settings, monkeypatch, media_dir):
    """Registers fake providers in the AI video registry (first in auto order)."""
    from app import videogen

    ctl: dict = {"configured": True, "submit": [], "status": "succeeded", "submits": [], "submits2": [], "polls": [],
                 "cancelled": []}
    Fake, Fake2 = _fake_classes(ctl, media_dir)
    monkeypatch.setattr(videogen, "PROVIDERS", {"fake": Fake, **videogen.PROVIDERS})
    ctl["Fake2"] = Fake2
    return ctl


def _req(**kw):
    from app.videogen.base import VideoRequest

    return VideoRequest(**{"mode": "text", "prompt": "Angkor Wat at sunrise", **kw})


def test_only_comfyui_remains_and_cloud_providers_are_gone(settings):
    from app import vault, videogen

    assert list(videogen.PROVIDERS) == ["comfyui"]
    assert "BIGMODEL_API_KEY" not in vault.CONFIGURABLE and "AGNES_API_KEY" not in vault.CONFIGURABLE
    with pytest.raises(videogen.PolicyError, match="Unknown or removed"):
        videogen.choose(settings, _req(), "agnes")


def test_no_provider_configured_is_refused_before_any_call(settings):
    from app import videogen

    with pytest.raises(videogen.PolicyError) as e:
        videogen.choose(settings, _req())
    assert "COMFYUI" in str(e.value) or "ComfyUI" in str(e.value)


def test_free_only_blocks_paid_and_unknown(settings, fakevid, monkeypatch):
    from app import videogen

    with pytest.raises(videogen.PolicyError, match="FREE_ONLY"):
        videogen.choose(settings, _req(duration=5), "fake", "fake-paid")
    assert [m.id for _, m in videogen.choose(settings, _req(duration=5), "fake")] == ["fake-free"]
    # ComfyUI with unknown cost is never treated as free
    monkeypatch.setenv("COMFYUI_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("COMFYUI_VIDEO_WORKFLOW", "wf.json")
    from app import config

    config.get_settings.cache_clear()
    s = config.get_settings()
    with pytest.raises(videogen.PolicyError, match="not free"):
        videogen.choose(s, _req(), "comfyui")


def test_paid_needs_approval_and_budget(settings, fakevid, monkeypatch):
    from app import config, videogen

    monkeypatch.setenv("FREE_ONLY", "false")
    config.get_settings.cache_clear()
    s = config.get_settings()
    with pytest.raises(videogen.PolicyError, match="Approve the cost"):
        videogen.choose(s, _req(duration=5), "fake", "fake-paid")
    # approved, but DAILY_AI_BUDGET_USD defaults to 0: the reservation refuses before submit
    with pytest.raises(videogen.PolicyError, match="budget"):
        videogen._reserve(s, "fake", 0.125)


def test_generate_stores_asset_and_cache_avoids_second_call(settings, fakevid, tmp_path):
    from app import videogen

    asset, info = videogen.generate(settings, _req(), tmp_path / "w", poll_interval=0)
    assert asset["kind"] == "video" and asset["origin"].startswith("aivideo:fake:")
    assert info["provider"] == "fake" and info["model"] == "fake-free" and not info["cached"] and info["cost_usd"] == 0
    assert "Angkor" in fakevid["submits"][0].full_prompt()
    asset2, info2 = videogen.generate(settings, _req(), tmp_path / "w2", poll_interval=0)
    assert info2["cached"] and asset2["id"] == asset["id"]
    assert len(fakevid["submits"]) == 1  # no second quota request
    gens = videogen.list_generations(settings)
    assert gens[0]["status"] == "succeeded" and gens[0]["license"] == "Fake licence"
    assert videogen.usage(settings, "fake")["requests"] == 1


def test_daily_limit(settings, fakevid, tmp_path, monkeypatch):
    from app import config, videogen

    monkeypatch.setenv("VIDEO_DAILY_LIMIT", "1")
    config.get_settings.cache_clear()
    s = config.get_settings()
    videogen.generate(s, _req(), tmp_path / "a", poll_interval=0)
    with pytest.raises(Exception, match="Daily AI video limit"):
        videogen.generate(s, _req(prompt="A different prompt"), tmp_path / "b", poll_interval=0, provider_name="fake")
    assert len(fakevid["submits"]) == 1


def test_failed_generation_is_recorded_and_redacted(settings, fakevid, tmp_path):
    from app import videogen
    from app.providers import ProviderError

    fakevid["status"] = "failed"
    with pytest.raises(ProviderError):
        videogen.generate(settings, _req(), tmp_path / "w", poll_interval=0, provider_name="fake")
    st = next(p for p in videogen.status(settings) if p["name"] == "fake")
    assert st["last_error"] and "fk-secret-123456" not in st["last_error"]
    assert videogen.list_generations(settings)[0]["status"] == "failed"


def test_resume_polls_existing_task_instead_of_resubmitting(settings, fakevid, tmp_path):
    import time
    import uuid

    from app import videogen
    from app.db import session

    gid = uuid.uuid4().hex
    with session(settings) as c:
        c.execute("INSERT INTO video_generations (id, job_id, provider, model, mode, prompt, params, cache_key, remote_id, status, "
                  "cost_usd_est, license, created_at, updated_at) VALUES (?, 'job1', 'fake', 'fake-free', 'text', 'p', "
                  "'{}', 'k', 'task-old', 'running', 0, '', ?, ?)", (gid, time.time(), time.time()))
    asset, info = videogen.generate(settings, _req(), tmp_path / "w", poll_interval=0, job_id="job1")
    assert info["remote_id"] == "task-old" and fakevid["submits"] == []
    assert fakevid["polls"] == ["task-old"]


def test_auto_falls_through_to_next_provider_on_submit_error(settings, fakevid, tmp_path, monkeypatch):
    from app import videogen
    from app.providers import ProviderError

    monkeypatch.setattr(videogen, "PROVIDERS", {**videogen.PROVIDERS, "fake2": fakevid["Fake2"]})
    fakevid["submit"].append(ProviderError("Fake error HTTP 400: bad prompt"))
    asset, info = videogen.generate(settings, _req(duration=5), tmp_path / "w", poll_interval=0, busy_wait_s=0)
    assert info["provider"] == "fake2" and info["model"] == "fake2-trial"
    assert any("bad prompt" in n for n in info["notes"])


def test_busy_provider_is_resubmitted_until_accepted(settings, fakevid, tmp_path, monkeypatch):
    """'Queue full' (503/429) means nothing started: wait and resubmit, do not fail the job."""
    from app import videogen

    monkeypatch.setattr(videogen, "BUSY_DELAYS", (0,))
    fakevid["submit"] += ["busy", "busy", "task-ok"]
    msgs: list[str] = []
    asset, info = videogen.generate(settings, _req(), tmp_path / "w", provider_name="fake", poll_interval=0,
                                    progress=lambda f, m: msgs.append(m))
    assert info["remote_id"] == "task-ok" and len(fakevid["submits"]) == 3
    assert any("busy" in m and "retry 2" in m for m in msgs)
    assert videogen.usage(settings, "fake")["requests"] == 1  # one reservation, not three


def test_busy_provider_gives_up_after_wait_and_cancel_stops_waiting(settings, fakevid, tmp_path):
    from app import videogen
    from app.media.ffmpeg import Cancelled

    fakevid["submit"] += ["busy"]
    with pytest.raises(videogen.ProviderError, match="stayed busy"):
        videogen.generate(settings, _req(), tmp_path / "w", provider_name="fake", poll_interval=0, busy_wait_s=0)

    def check():
        raise Cancelled()

    fakevid["submit"] += ["busy"]
    with pytest.raises(Cancelled):
        videogen.generate(settings, _req(prompt="other"), tmp_path / "w", provider_name="fake", poll_interval=0, check=check)


def test_cancel_cancels_remote_and_marks_row(settings, fakevid, tmp_path):
    from app import videogen
    from app.media.ffmpeg import Cancelled

    fakevid["status"] = "running"

    def check():
        raise Cancelled()

    with pytest.raises(Cancelled):
        videogen.generate(settings, _req(), tmp_path / "w", poll_interval=0, check=check)
    assert videogen.list_generations(settings)[0]["status"] == "cancelled" and fakevid["cancelled"] == ["task-1"]


# ------------------------------------------------------------------ vault
def test_vault_encrypts_and_never_returns_secrets(settings, client):
    from app import vault
    from app.db import session

    r = client.put("/api/settings/keys", json={"name": "GEMINI_API_KEY", "value": "bm-very-secret-999"})
    assert r.status_code == 200 and "bm-very-secret-999" not in r.text
    with session(settings) as c:
        raw = c.execute("SELECT value FROM app_settings WHERE key='GEMINI_API_KEY'").fetchone()["value"]
    assert "bm-very-secret-999" not in raw
    assert vault.get(settings, "GEMINI_API_KEY") == "bm-very-secret-999"
    view = client.get("/api/settings").text
    assert "bm-very-secret-999" not in view and '"configured":true' in view.replace(" ", "")
    for path in ("/api/video/providers", "/api/capabilities"):
        assert "bm-very-secret-999" not in client.get(path).text
    # public ids are shown, unknown names refused
    client.put("/api/settings/keys", json={"name": "GOOGLE_CLIENT_ID", "value": "123.apps.googleusercontent.com"})
    assert client.get("/api/settings").json()["keys"]["GOOGLE_CLIENT_ID"]["value"].startswith("123.")
    assert client.put("/api/settings/keys", json={"name": "PATH", "value": "x"}).status_code == 400
    assert "bm-very-secret-999" not in vault.redact(settings, "error key=bm-very-secret-999&x")
    assert client.delete("/api/settings/keys/GEMINI_API_KEY").json()["configured"] is False


def test_redact_token_patterns(settings):
    from app import vault

    vault.set_value(settings, "GEMINI_API_KEY", "ag-abcdef123456", secret=True)
    out = vault.redact(settings, 'Bad request {"access_token": "EAAB1234", "x": 1} key ag-abcdef123456')
    assert "EAAB1234" not in out and "ag-abcdef123456" not in out


# ------------------------------------------------------------------ API + worker
def test_api_generate_refuses_clearly_without_provider(client):
    r = client.post("/api/video/generate", json={"prompt": "A boat on the Mekong"})
    assert r.status_code == 409 and "No AI video provider" in r.json()["detail"]
    est = client.post("/api/video/estimate", json={"prompt": "A boat on the Mekong"}).json()
    assert est["ok"] is False
    st = client.get("/api/video/providers").json()
    assert st["free_only"] is True and {p["name"] for p in st["providers"]} == {"comfyui"}


def test_worker_aivideo_job_end_to_end(settings, client, fakevid):
    from app.worker import Worker

    r = client.post("/api/video/generate", json={"prompt": "Lotus pond, slow pan", "camera": "pan_left"})
    assert r.status_code == 202, r.text
    jid = r.json()["id"]
    assert Worker(settings).run_once()
    job = client.get(f"/api/jobs/{jid}").json()
    assert job["status"] == "done", job
    assert job["result"]["fallback_used"] is False and "AI-generated video" in job["result"]["label"]
    assert job["outputs"] == [f"/media/{jid}/video.mp4"]
    assert client.get(job["outputs"][0]).status_code == 200


def test_worker_animated_image_fallback_is_labelled(settings, client, media_dir):
    from app.worker import Worker

    with (media_dir / "landscape.jpg").open("rb") as f:
        aid = client.post("/api/assets", files={"file": ("l.jpg", f, "image/jpeg")}).json()["id"]
    r = client.post("/api/video/generate", json={"mode": "image", "prompt": "gentle zoom", "image_asset_id": aid,
                                                 "fallback": "animated_image", "duration": 3})
    assert r.status_code == 202, r.text
    assert Worker(settings).run_once()
    job = client.get(f"/api/jobs/{r.json()['id']}").json()
    assert job["status"] == "done", job
    res = job["result"]
    assert res["kind"] == "fallback" and "NOT generative AI video" in res["label"] and res["fallback_reason"]


def test_image_mode_requires_asset(client):
    assert client.post("/api/video/generate", json={"mode": "image", "prompt": "abc"}).status_code == 422


def test_free_only_default_and_paths(settings):
    assert settings.free_only is True and settings.daily_ai_budget_usd == 0
    assert Path(settings.data_dir).exists()


# ------------------------------------------------------------------ one-click integration
def _auto(client, run_jobs, **extra):
    body = {"topic": "Angkor", "script": "Angkor Wat rises at dawn. Monks walk past the moat.", "seconds": 10,
            "visuals": {"source": "template"}, "music": "none", "options": {"quality": "preview", "voice": {"provider": "none"}},
            **extra}
    r = client.post("/api/generate", json=body)
    assert r.status_code == 202, r.text
    run_jobs()
    return client.get(f"/api/jobs/{r.json()['id']}").json()


def test_one_click_prefer_ai_video_labels_scenes(settings, client, fakevid, run_jobs):
    j = _auto(client, run_jobs, ai_video="prefer", ai_video_scenes=1)
    assert j["status"] == "done", j
    ai = j["result"]["auto"]["ai_video"]
    assert ai[0]["ok"] and ai[0]["provider"] == "fake"
    labels = j["result"]["metadata"]["visuals"]
    assert "AI-generated video" in labels[0] and "AI-generated video" not in labels[1]
    assert len(fakevid["submits"]) == 1  # quota guard: only one clip requested


def test_one_click_only_mode_fails_clearly_without_provider(settings, client, run_jobs):
    j = _auto(client, run_jobs, ai_video="only")
    assert j["status"] == "failed" and "AI video 'only' mode" in j["message"]


def test_one_click_prefer_without_provider_falls_back_with_note(settings, client, run_jobs):
    j = _auto(client, run_jobs, ai_video="prefer")
    assert j["status"] == "done", j
    assert any("AI video unavailable" in n for n in j["result"]["auto"]["notes"])
    assert len(j["result"]["auto"]["ai_video"]) == 1  # stopped after the policy refusal instead of retrying every scene
