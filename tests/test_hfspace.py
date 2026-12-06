"""Hugging Face Spaces adapter: opt-in, quota parsing, runtime checks, Gradio job handling. Network is mocked."""
from __future__ import annotations

import shutil
import types

import pytest


class _Status:
    def __init__(self, code, rank=None, size=None):
        self.code = types.SimpleNamespace(name=code)
        self.rank, self.queue_size, self.progress_data = rank, size, None


class FakeJob:
    def __init__(self, result=None, exc=None, done=True, code="PROCESSING"):
        self._r, self._e, self._d, self._code = result, exc, done, code
        self.cancelled = False

    def done(self):
        return self._d

    def status(self):
        return _Status(self._code, 0, 3)

    def result(self, timeout=None):
        if self._e:
            raise self._e
        return self._r

    def cancel(self):
        self.cancelled = True
        return True


@pytest.fixture()
def hf(settings, monkeypatch, media_dir, tmp_path):
    from app import config
    from app.videogen import hfspace

    monkeypatch.setenv("HF_SPACES_ENABLED", "true")
    config.get_settings.cache_clear()
    s = config.get_settings()
    ctl = {"calls": [], "job": None, "stage": "RUNNING", "endpoints": {"/text_to_video", "/image_to_video", "/generate_video"}}

    def out_file():
        d = s.data_dir / "tmp" / "hfspace" / "abc"
        d.mkdir(parents=True, exist_ok=True)
        f = d / "video.mp4"
        shutil.copyfile(media_dir / "plain.mp4", f)
        return f

    class FakeClient:
        def __init__(self, space, **kw):
            assert kw.get("analytics_enabled") is False
            ctl["calls"].append(("client", space, bool(kw.get("token"))))

        def view_api(self, **kw):
            return {"named_endpoints": {e: {} for e in ctl["endpoints"]}}

        def submit(self, api_name, **kw):
            ctl["calls"].append(("submit", api_name, kw))
            return ctl["job"] or FakeJob(result=({"video": str(out_file()), "subtitles": None}, 7))

    monkeypatch.setattr(hfspace.HFSpaceVideo, "_client", lambda self, space: FakeClient(space, token=self.token(), analytics_enabled=False))
    monkeypatch.setattr(hfspace, "space_stage", lambda space, token="": (ctl["stage"], "zero-a10g"))
    ctl["settings"], ctl["out_file"] = s, out_file
    return ctl


def _req(**kw):
    from app.videogen.base import VideoRequest

    return VideoRequest(**{"mode": "text", "prompt": "Angkor Wat at sunrise", "duration": 4, **kw})


def test_off_by_default_and_nothing_sent(settings):
    from app import videogen

    with pytest.raises(videogen.PolicyError, match="Hugging Face Spaces is off"):
        videogen.choose(settings, _req(), "hfspace")


def test_models_are_free_and_wan_is_image_only(hf):
    from app import videogen

    s = hf["settings"]
    cands = videogen.choose(s, _req(), "hfspace")
    assert [m.id for _, m in cands] == ["ltx-fast"]
    p = videogen.provider(s, "hfspace")
    q = p.quota()
    assert q.limit_s == 120 and "anonymous" in q.label
    assert all(m.cost_class == "free" for m in p.models())


def test_generate_text_to_video_end_to_end(hf, tmp_path):
    from app import videogen
    from app.videogen import quota

    s = hf["settings"]
    asset, info = videogen.generate(s, _req(aspect="9:16"), tmp_path / "w", provider_name="hfspace", poll_interval=0)
    assert info["provider"] == "hfspace" and info["model"] == "ltx-fast" and asset["kind"] == "video"
    sub = next(c for c in hf["calls"] if c[0] == "submit")
    assert sub[1] == "/text_to_video" and sub[2]["mode"] == "text-to-video"
    assert (sub[2]["width_ui"], sub[2]["height_ui"]) == (480, 832) and sub[2]["duration_ui"] == 4
    assert "hf.co" not in str(asset) and "AI video: Hugging Face" in asset["source"]
    st = quota.state(s, "hfspace", videogen.provider(s, "hfspace").quota())
    assert st["used_s"] >= 0 and not st["exhausted"]


def test_image_to_video_uses_wan_endpoint(hf, tmp_path, media_dir):
    from app import videogen

    s = hf["settings"]
    img = media_dir / "portrait.png"
    asset, info = videogen.generate(s, _req(mode="image", image_path=img, image_sha="x"), tmp_path / "w",
                                    provider_name="hfspace", model="wan22-fast", poll_interval=0)
    sub = next(c for c in hf["calls"] if c[0] == "submit")
    assert sub[1] == "/generate_video" and sub[2]["duration_seconds"] == 4.0


def test_zerogpu_quota_error_marks_exhausted_and_pauses(hf, tmp_path):
    from app import videogen
    from app.videogen import quota

    s = hf["settings"]
    hf["job"] = FakeJob(exc=RuntimeError("You have exceeded your free GPU quota (120s left). Try again in 2:30:00"))
    with pytest.raises(videogen.QuotaPaused) as e:
        videogen.generate(s, _req(), tmp_path / "w", provider_name="hfspace", poll_interval=0)
    st = quota.state(s, "hfspace", videogen.provider(s, "hfspace").quota())
    assert st["exhausted"] and 8900 < st["reset_at"] - __import__("time").time() <= 9000
    assert e.value.resume_at == pytest.approx(st["reset_at"], abs=2)
    # next request is refused before anything is sent
    n = len(hf["calls"])
    with pytest.raises(videogen.QuotaPaused):
        videogen.choose(s, _req(prompt="other"), "hfspace")
    assert len(hf["calls"]) == n


def test_space_not_running_is_clear(hf, tmp_path):
    from app import videogen
    from app.providers import ProviderError

    hf["stage"] = "RUNTIME_ERROR"
    with pytest.raises(ProviderError, match="not running"):
        videogen.generate(hf["settings"], _req(), tmp_path / "w", provider_name="hfspace", poll_interval=0)


def test_missing_endpoint_is_not_invented(hf, tmp_path):
    from app import videogen
    from app.providers import ProviderError

    hf["endpoints"] = {"/predict"}
    with pytest.raises(ProviderError, match="no longer publishes /text_to_video"):
        videogen.generate(hf["settings"], _req(), tmp_path / "w", provider_name="hfspace", poll_interval=0)


def test_classify_and_queue_status():
    from app.videogen import hfspace
    from app.videogen.base import ProviderBusy, QuotaExhausted

    assert isinstance(hfspace.classify_error("ZeroGPU quota exceeded. Try again in 0:05:00"), QuotaExhausted)
    assert isinstance(hfspace.classify_error("Queue is full"), ProviderBusy)
    assert not isinstance(hfspace.classify_error("CUDA out of memory"), (QuotaExhausted, ProviderBusy))
