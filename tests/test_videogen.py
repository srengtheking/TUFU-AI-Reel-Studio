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

        def quota(self):
            return ctl.get("quota")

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
            return [ModelInfo("fake2-free", "Fake2 Free", FREE, ["text"], ["9:16"], [5], ["720p"]),
                    ModelInfo("fake2-trial", "Fake2 Trial", FREE_TRIAL, ["text"], ["9:16"], [5], ["720p"])]

        def quota(self):
            return ctl.get("quota2")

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

    assert list(videogen.PROVIDERS) == ["comfyui", "hfspace", "kaggle"]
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
    assert info["provider"] == "fake2" and info["model"] == "fake2-free"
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
    assert st["free_only"] is True and {p["name"] for p in st["providers"]} == {"comfyui", "hfspace", "kaggle"}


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


# ------------------------------------------------------------------ zero-cost policy: trials, quotas, pause
def test_free_only_blocks_trials_and_promotional_offers(settings, fakevid, monkeypatch):
    from app import videogen

    monkeypatch.setattr(videogen, "PROVIDERS", {**videogen.PROVIDERS, "fake2": fakevid["Fake2"]})
    with pytest.raises(videogen.PolicyError, match="trial"):
        videogen.choose(settings, _req(duration=5), "fake2", "fake2-trial")
    assert [m.id for _, m in videogen.choose(settings, _req(duration=5), "fake2")] == ["fake2-free"]


def test_tracked_quota_skips_provider_and_pauses_when_all_used(settings, fakevid, monkeypatch):
    from app import videogen
    from app.videogen import quota
    from app.videogen.base import QuotaSpec

    spec = QuotaSpec("daily_rolling", 60, "Fake GPU minute")
    fakevid["quota"] = spec
    quota.consume(settings, "fake", spec, 30)
    st = quota.state(settings, "fake", spec)
    assert st["remaining_s"] == 30 and not st["exhausted"]
    quota.consume(settings, "fake", spec, 31)
    assert quota.state(settings, "fake", spec)["exhausted"]
    with pytest.raises(videogen.QuotaPaused) as e:
        videogen.choose(settings, _req(), "fake")
    assert e.value.resume_at > 0 and "used up until about" in str(e.value)
    # another permitted free provider is still used automatically
    monkeypatch.setattr(videogen, "PROVIDERS", {**videogen.PROVIDERS, "fake2": fakevid["Fake2"]})
    assert videogen.choose(settings, _req(duration=5))[0][0].name == "fake2"
    quota.reset(settings, "fake")
    assert not quota.state(settings, "fake", spec)["exhausted"]


def test_provider_reported_exhaustion_falls_back_then_pauses(settings, fakevid, tmp_path, monkeypatch):
    from app import videogen
    from app.videogen import quota
    from app.videogen.base import QuotaExhausted, QuotaSpec

    fakevid["quota"] = QuotaSpec("daily_rolling", 300, "Fake GPU minutes")
    monkeypatch.setattr(videogen, "PROVIDERS", {**videogen.PROVIDERS, "fake2": fakevid["Fake2"]})
    fakevid["submit"].append(QuotaExhausted("You have exceeded your free GPU quota. Try again in 1:00:00", quota.parse_retry_after("Try again in 1:00:00")))
    asset, info = videogen.generate(settings, _req(duration=5), tmp_path / "w", poll_interval=0, busy_wait_s=0)
    assert info["provider"] == "fake2" and any("quota" in n for n in info["notes"])
    st = quota.state(settings, "fake", fakevid["quota"])
    assert st["exhausted"] and 3500 < st["reset_at"] - __import__("time").time() <= 3600
    # fake2 also runs out: nothing permitted is left -> pause, not failure, and no paid model is tried
    fakevid["quota2"] = QuotaSpec("daily_rolling", 1, "Fake2 GPU second")
    quota.consume(settings, "fake2", fakevid["quota2"], 5)
    with pytest.raises(videogen.QuotaPaused):
        videogen.generate(settings, _req(duration=5, prompt="a different prompt"), tmp_path / "w2", poll_interval=0)


def test_parse_retry_after():
    import time

    from app.videogen import quota

    assert abs(quota.parse_retry_after("ZeroGPU quota exceeded. Try again in 13:16:25") - time.time() - 47785) < 2
    assert abs(quota.parse_retry_after("try again in 5:07") - time.time() - 307) < 2
    assert quota.parse_retry_after("some other error") is None


def test_worker_pauses_job_until_quota_resets(settings, client, fakevid):
    import time

    from app import videogen
    from app.repository import JobRepo
    from app.videogen import quota
    from app.videogen.base import QuotaSpec
    from app.worker import Worker

    fakevid["quota"] = QuotaSpec("daily_rolling", 10, "Fake GPU seconds")
    quota.mark_exhausted(settings, "fake", time.time() + 3600, "used up", fakevid["quota"])
    r = client.post("/api/video/generate", json={"prompt": "Lotus pond", "provider": "fake"})
    assert r.status_code == 202, r.text
    jid = r.json()["id"]
    assert Worker(settings).run_once()
    job = client.get(f"/api/jobs/{jid}").json()
    assert job["status"] == "queued" and job["message"].startswith("Paused"), job
    assert not Worker(settings).run_once()  # not claimable before the reset
    quota.reset(settings, "fake")
    from app.db import session

    with session(settings) as c:
        c.execute("UPDATE jobs SET not_before=? WHERE id=?", (time.time() - 1, jid))
    assert Worker(settings).run_once()
    assert client.get(f"/api/jobs/{jid}").json()["status"] == "done"
    assert JobRepo(settings).get(jid)["attempts"] == 1
    assert videogen.QuotaPaused.__mro__[1] is videogen.PolicyError


def test_zero_retry_time_and_app_timezone(settings):
    """Live ZeroGPU answer 'Try again in 0:00:00' must still block until the window resets; times in Asia/Phnom_Penh."""
    import time

    from app.videogen import quota
    from app.videogen.base import QuotaSpec

    spec = QuotaSpec("daily_rolling", 120, "ZeroGPU")
    quota.consume(settings, "x", spec, 41)
    until = quota.mark_exhausted(settings, "x", quota.parse_retry_after("120s requested vs. -60s left. Try again in 0:00:00"), "q", spec)
    assert until > time.time() + 23 * 3600 and quota.state(settings, "x", spec)["exhausted"]
    assert quota.fmt_time(settings, 0) == "later"
    from datetime import datetime
    from zoneinfo import ZoneInfo

    ts = 1796620203.0
    assert quota.fmt_time(settings, ts) == datetime.fromtimestamp(ts, ZoneInfo("Asia/Phnom_Penh")).strftime("%Y-%m-%d %H:%M")


def test_short_clip_boomerang_fills_scene(tmp_path, media_dir):
    import types

    from app.media import ffmpeg as F
    from app.media import render as R

    src = tmp_path / "short.mp4"
    F.run(["-f", "lavfi", "-i", "testsrc=s=320x240:r=24:d=1.5", "-c:v", "libx264", "-pix_fmt", "yuv420p", src])
    ctx = types.SimpleNamespace(work=tmp_path, ffmpeg=lambda args, **k: F.run(args))
    R.video_clip(ctx, src, 4.0, 0.0, (360, 640), tmp_path / "out.mp4")
    i = F.media_info(tmp_path / "out.mp4")
    assert (i.width, i.height) == (360, 640) and abs(i.duration - 4.0) < 0.1


def test_webm_clip_is_stored_and_delivered_as_h264_mp4(settings, client, fakevid, tmp_path, monkeypatch):
    from app import videogen
    from app.media import ffmpeg
    from app.repository import AssetRepo
    from app.worker import Worker

    webm = tmp_path / "comfy.webm"
    ffmpeg.run(["-f", "lavfi", "-i", "testsrc2=size=480x832:rate=16:duration=1", "-c:v", "libvpx-vp9", "-b:v", "500k",
                "-deadline", "realtime", "-cpu-used", "8", webm])
    monkeypatch.setattr(videogen.PROVIDERS["fake"], "fetch", lambda self, st, dest, check=None: shutil.copyfile(webm, dest))

    def run_job() -> Path:
        jid = client.post("/api/video/generate", json={"prompt": "Boat on a river"}).json()["id"]
        assert Worker(settings).run_once()
        job = client.get(f"/api/jobs/{jid}").json()
        assert job["status"] == "done", job
        ctl.append(job["result"]["asset"])
        out = tmp_path / f"{jid}.mp4"
        out.write_bytes(client.get(job["outputs"][0]).content)
        return out

    ctl: list = []
    out = run_job()
    info = ffmpeg.media_info(out)
    assert ffmpeg.is_h264_mp4(out) and (info.width, info.height, info.frames) == (480, 832, 16)  # 16 fps kept
    a = AssetRepo(settings).get(ctl[0]["id"])
    stored = settings.assets_dir / a["id"] / a["filename"]
    assert a["filename"].endswith(".mp4") and ffmpeg.is_h264_mp4(stored)
    shutil.copyfile(webm, stored)  # like a clip stored before the fix: the reused clip is converted on delivery
    assert ffmpeg.is_h264_mp4(run_job()) and len(fakevid["submits"]) == 1


def test_local_comfyui_clip_takes_the_heavy_ai_turn(settings, fakevid, tmp_path, monkeypatch):
    import dataclasses

    from app import videogen
    from app.heavy import holder

    s = dataclasses.replace(settings, comfyui_url="http://host.docker.internal:8188")
    seen = []

    class P:
        name = "comfyui"

    with videogen._local_turn(s, P(), None):
        seen.append(holder(s))
    with videogen._local_turn(dataclasses.replace(s, comfyui_url="http://192.168.1.5:8188"), P(), None):
        seen.append(holder(s))  # ComfyUI on another computer does not use this one's memory
    P.name = "hfspace"
    with videogen._local_turn(s, P(), None):
        seen.append(holder(s))
    assert "ComfyUI video clip" in seen[0] and seen[1:] == ["", ""]


def test_daily_limit_pauses_the_job_until_tomorrow(settings, fakevid, tmp_path, monkeypatch):
    """A long production must stop at the limit and go on the next day, not spend an attempt on every shot."""
    import dataclasses
    import time

    from app import videogen

    s = dataclasses.replace(settings, video_daily_limit=1)
    videogen.generate(s, _req(), tmp_path / "a", poll_interval=0, provider_name="fake")
    with pytest.raises(videogen.QuotaPaused, match="Daily AI video limit") as e:
        videogen.generate(s, _req(prompt="Another river"), tmp_path / "b", poll_interval=0, provider_name="fake")
    assert 0 < e.value.resume_at - time.time() <= 86400 + 60
