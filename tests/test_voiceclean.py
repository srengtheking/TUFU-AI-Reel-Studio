"""AI Voice Cleaner: measurements, reference selection, the cleaning job (FFmpeg fallback and a mocked AI service),
the API, consent for the cloning comparison and the clean-reference default for new voice presets.
Speech is simulated with harmonic tone bursts; nothing is downloaded and no real model runs here."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from tests.conftest import ff, upload

SR = 16000


def speechlike(path: Path, seconds: float = 14.0, noise: float = 0.0, hum: float = 0.0, sr: int = 48000, seed: int = 1) -> None:
    """1.6 s 'syllable groups' (harmonics of 140 Hz with a 4 Hz envelope) separated by 0.6 s pauses, plus noise/hum."""
    rng = np.random.default_rng(seed)
    t = np.arange(int(seconds * sr)) / sr
    voice = sum(np.sin(2 * np.pi * 140 * k * t) / k for k in range(1, 8)) * (0.5 + 0.5 * np.sin(2 * np.pi * 4 * t))
    gate = ((t % 2.2) < 1.6).astype(float)
    x = 0.25 * voice * gate + noise * rng.standard_normal(len(t)) + hum * np.sin(2 * np.pi * 220 * t)
    from app.voiceclean.pipeline import write_wav

    write_wav(np.clip(x, -1, 1).astype(np.float32), sr, path)


@pytest.fixture()
def vc(settings, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("VOICECLEAN_URL", "")
    monkeypatch.setenv("VOXCPM_URL", "")
    monkeypatch.setenv("VOICE_REF_MAX_SECONDS", "12")
    from app import config

    config.get_settings.cache_clear()
    return config.get_settings()


def test_measure_quiet_vs_noisy(tmp_path: Path, vc) -> None:
    from app.voiceclean import measure

    speechlike(tmp_path / "clean.wav")
    speechlike(tmp_path / "noisy.wav", noise=0.05)
    a, b = measure.inspect(tmp_path / "clean.wav"), measure.inspect(tmp_path / "noisy.wav")
    assert a["speech_seconds"] > 8 and len(a["segments"]) >= 5
    assert measure.interference(a)["clean"] and not measure.interference(a)["noise"]
    assert b["snr_db"] < a["snr_db"] and measure.interference(b)["noise"]
    assert a["clipped_samples"] == 0


def test_select_skips_other_speaker_and_speaker_changes() -> None:
    from app.voiceclean.pipeline import select

    x = np.full(SR * 20, 0.1, dtype=np.float32)
    segs = [{"start": 0.0, "end": 3.0, "speaker": 0}, {"start": 3.1, "end": 5.0, "speaker": 1},  # touching: both excluded
            {"start": 6.0, "end": 9.0, "speaker": 0}, {"start": 10.0, "end": 16.0, "speaker": 1}, {"start": 17.0, "end": 17.5, "speaker": 0}]
    chosen, notes = select(segs, x, -60, speaker=0, max_s=30)
    assert [(c["start"], c["end"]) for c in chosen] == [(6.0, 9.0)]  # too-short and speaker-change segments left out
    chosen, notes = select(segs, x, -60, speaker=None, max_s=30)
    assert chosen and {c["speaker"] for c in chosen} == {1} and "speaker 2" in notes[0]  # most speech
    chosen, _ = select([{"start": 0.0, "end": 20.0}], x, -60, speaker=None, max_s=7.5)
    assert chosen[0]["end"] == 7.5  # capped at the maximum reference length


def test_clean_job_ffmpeg_fallback(client, run_jobs, tmp_path: Path, vc) -> None:
    speechlike(tmp_path / "noisy.wav", noise=0.05, seconds=16)
    a = upload(client, tmp_path / "noisy.wav", license="own recording")
    st = client.get("/api/voice-cleaner/status").json()
    assert st["enabled"] and not st["service"]["reachable"] and st["reference"]["sample_rate"] > 0
    r = client.post("/api/voice-cleaner/clean", json={"asset_id": a["id"]})
    assert r.status_code == 201 and r.json()["status"] == "queued", r.text
    run_jobs()
    c = client.get(f"/api/voice-cleaner/cleanings/{r.json()['id']}").json()
    assert c["status"] == "done", c["result"]
    res = c["result"]
    noise = next(x for x in res["steps"] if x["step"] == "noise")
    music = next(x for x in res["steps"] if x["step"] == "music")
    assert noise["done"] and "FFmpeg" in noise["detail"] and not music["done"] and "not available" in music["detail"]
    assert res["after"]["pause_db"] < res["before"]["pause_db"]  # measured: the pauses got quieter
    assert res["recommended"] == "cleaned" and res["ref_asset_id"]
    from app.media.ffmpeg import media_info
    from app.voiceclean.pipeline import sample_rate

    wd = vc.data_dir / "voiceclean" / c["cache_key"]
    assert sample_rate(wd / "reference.wav") == res["model_sample_rate"] == res["reference_check"]["sample_rate"]
    assert 5 <= media_info(wd / "reference.wav").duration <= 12.6
    assert (wd / "original.wav").is_file() and (vc.assets_dir / a["id"] / a["filename"]).is_file()  # original kept
    files = c["urls"]
    assert "cleaned.wav" in files and "original.wav" in files and "removed-noise.wav" in files
    assert client.get(files["reference.wav"] + "?download=true").headers["content-disposition"].startswith("attachment")
    assert client.get(f"/api/voice-cleaner/cleanings/{c['id']}/files/..%2F..%2Fdb.sqlite").status_code == 404
    assert client.get(f"/api/voice-cleaner/cleanings/{c['id']}/files/result.json").status_code == 404
    # same input + options -> the finished cleaning is reused (no second job)
    again = client.post("/api/voice-cleaner/clean", json={"asset_id": a["id"]}).json()
    assert again["reused"] and again["id"] == c["id"]
    # clean-reference default for a new cloned voice preset; the original on request
    body = {"name": "Me", "engine": "voxcpm", "ref_asset_id": a["id"], "consent": True, "consent_statement": "My own voice, recorded today"}
    p = client.post("/api/voices/presets", json=body).json()
    assert p["reference"] == "cleaned" and p["ref_asset_id"] == res["ref_asset_id"]
    p = client.post("/api/voices/presets", json=body | {"use_original_reference": True}).json()
    assert p["reference"] == "original" and p["ref_asset_id"] == a["id"]


def test_clean_recording_is_left_alone(client, run_jobs, tmp_path: Path, vc) -> None:
    speechlike(tmp_path / "clean.wav", seconds=14)
    a = upload(client, tmp_path / "clean.wav", license="own recording")
    cid = client.post("/api/voice-cleaner/clean", json={"asset_id": a["id"]}).json()["id"]
    run_jobs()
    res = client.get(f"/api/voice-cleaner/cleanings/{cid}").json()["result"]
    assert not any(x["done"] for x in res["steps"] if x["step"] in ("music", "noise")) and res["recommended"] == "original"
    assert "already quiet" in next(x for x in res["steps"] if x["step"] == "noise")["detail"]


def test_too_little_speech_is_unsuitable(client, run_jobs, tmp_path: Path, vc) -> None:
    speechlike(tmp_path / "short.wav", seconds=3.5)
    a = upload(client, tmp_path / "short.wav", license="own recording")
    cid = client.post("/api/voice-cleaner/clean", json={"asset_id": a["id"]}).json()["id"]
    run_jobs()
    c = client.get(f"/api/voice-cleaner/cleanings/{cid}").json()
    assert c["status"] == "unsuitable" and "clean single-speaker speech" in c["result"]["problems"][0] and not c["ref_asset_id"]


def test_video_upload_audio_is_extracted(client, run_jobs, tmp_path: Path, vc) -> None:
    speechlike(tmp_path / "v.wav", seconds=12, noise=0.03)
    ff("-f", "lavfi", "-i", "color=c=black:s=320x240:r=10:d=12", "-i", str(tmp_path / "v.wav"), "-c:v", "libx264", "-preset", "ultrafast",
       "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(tmp_path / "talk.mp4"))
    a = upload(client, tmp_path / "talk.mp4", license="own recording")
    cid = client.post("/api/voice-cleaner/clean", json={"asset_id": a["id"], "range": [1.0, 11.0]}).json()["id"]
    run_jobs()
    c = client.get(f"/api/voice-cleaner/cleanings/{cid}").json()
    assert c["status"] == "done", c["result"]
    assert 9.5 <= c["result"]["before"]["duration"] <= 10.5  # the owner's trim
    assert c["result"]["steps"][0]["detail"].startswith("video")


def test_mocked_ai_service_music_path(client, run_jobs, tmp_path: Path, vc, monkeypatch: pytest.MonkeyPatch) -> None:
    """With the service 'running', Demucs + DeepFilterNet + Silero are called in order; the cleaner's models are told
    to unload before VoxCPM2 (sequential RAM use)."""
    from app.voiceclean import client as vcc
    from app.voiceclean import measure, pipeline

    speechlike(tmp_path / "voice.wav", seconds=14)
    speechlike(tmp_path / "mixed.wav", seconds=14, hum=0.08)  # loud steady 'music'
    a = upload(client, tmp_path / "mixed.wav", license="own recording")
    calls: list[str] = []
    data = vc.data_dir

    def fake_call(s, route, body):  # noqa: ANN001
        calls.append(route)
        if route == "/vad":  # stands in for Silero (finds speech under the hum, unlike the energy fallback)
            m = measure.inspect(tmp_path / "voice.wav")
            return {"segments": m["segments"], "seconds": 0.1, "device": "cpu"}
        if route == "/speakers":
            return {"segments": [x | {"speaker": 0} for x in body["segments"]], "speakers": 1, "method": "mfcc"}
        if route == "/separate":
            pipeline._ffmpeg(["-y", "-i", tmp_path / "voice.wav", data / body["vocals"]])
            pipeline._ffmpeg(["-y", "-f", "lavfi", "-i", "sine=f=220:d=14", data / body["rest"]])
            return {"vocals_db": -14.0, "rest_db": -24.0, "model": "htdemucs", "seconds": 3.0, "peak_rss_mb": 900, "device": "cpu"}
        if route == "/denoise":
            pipeline._ffmpeg(["-y", "-i", data / body["path"], data / body["out"]])
            return {"model": "DeepFilterNet3 (deep-filter 0.5.6)", "seconds": 1.0, "device": "cpu"}
        raise AssertionError(route)

    monkeypatch.setenv("VOICECLEAN_URL", "http://voiceclean.test:8120")
    from app import config

    config.get_settings.cache_clear()
    monkeypatch.setattr(vcc, "status", lambda s, timeout=2.0: {"reachable": True, "demucs": {"present": True}, "deepfilter": {"present": True}})
    monkeypatch.setattr(vcc, "call", fake_call)
    cid = client.post("/api/voice-cleaner/clean", json={"asset_id": a["id"]}).json()["id"]
    run_jobs()
    res = client.get(f"/api/voice-cleaner/cleanings/{cid}").json()["result"]
    assert calls == ["/vad", "/separate", "/denoise", "/vad", "/speakers"], calls
    steps = {x["step"]: x for x in res["steps"]}
    assert steps["music"]["done"] and steps["noise"]["done"] and "DeepFilterNet" in steps["noise"]["detail"]
    assert "attenuates some reverberation" in steps["echo"]["detail"] and not steps["echo"]["done"]  # never claimed removed
    assert res["removed"] == "rest.wav" and res["service"][1]["peak_rss_mb"] == 900
    # VoxCPM2 synthesis unloads the cleaner first
    from app.providers import voxcpm

    unloaded: list[bool] = []
    monkeypatch.setattr(vcc, "unload", lambda s: unloaded.append(True) or True)
    monkeypatch.setenv("VOXCPM_URL", "http://voxcpm.test:8100")
    config.get_settings.cache_clear()

    def fake_sentence(s, sentence, **k):  # noqa: ANN001, ANN003
        p = tmp_path / f"s{len(unloaded)}.wav"
        ff("-f", "lavfi", "-i", "sine=f=300:d=1", str(p))
        return p, {}

    monkeypatch.setattr(voxcpm, "synth_sentence", fake_sentence)
    monkeypatch.setattr("app.providers.ollama.unload_models", lambda s: None)
    voxcpm.synthesize(config.get_settings(), "Hello.", "en", tmp_path / "o.wav")
    assert unloaded and all(unloaded)  # before VoxCPM2 loads; asking twice is harmless


def test_compare_needs_consent_and_a_finished_cleaning(client, run_jobs, tmp_path: Path, vc, monkeypatch: pytest.MonkeyPatch) -> None:
    speechlike(tmp_path / "noisy.wav", noise=0.05, seconds=16)
    a = upload(client, tmp_path / "noisy.wav", license="own recording")
    cid = client.post("/api/voice-cleaner/clean", json={"asset_id": a["id"]}).json()["id"]
    assert client.post(f"/api/voice-cleaner/cleanings/{cid}/compare", json={"text": "hello there", "consent": True,
                                                                              "consent_statement": "My own voice, recorded today"}).status_code == 409
    run_jobs()
    r = client.post(f"/api/voice-cleaner/cleanings/{cid}/compare", json={"text": "hello there", "lang": "en"})
    assert r.status_code == 422 and "permission" in r.text
    r = client.post(f"/api/voice-cleaner/cleanings/{cid}/compare", json={"text": "hello there", "lang": "en", "consent": True,
                                                                          "consent_statement": "My own voice, recorded today"})
    assert r.status_code == 409 and "VoxCPM2" in r.text  # service not configured in this test
    monkeypatch.setenv("VOXCPM_URL", "http://voxcpm.test:8100")
    from app import config
    from app.providers import voxcpm
    from app.providers.tts import TTSResult

    config.get_settings.cache_clear()

    def fake_synth(s, text, lang, dest, **k):  # noqa: ANN001, ANN003
        assert Path(k["ref"]).name in ("reference.wav", "reference-original.wav")
        ff("-f", "lavfi", "-i", "sine=f=300:d=2", str(dest))
        return TTSResult(dest, 2.0, [])

    monkeypatch.setattr(voxcpm, "synthesize", fake_synth)
    monkeypatch.setattr("app.voiceclean.client.unload", lambda s: True)
    r = client.post(f"/api/voice-cleaner/cleanings/{cid}/compare", json={"text": "hello there", "lang": "en", "consent": True,
                                                                          "consent_statement": "My own voice, recorded today"})
    assert r.status_code == 201, r.text
    run_jobs()
    c = client.get(f"/api/voice-cleaner/cleanings/{cid}").json()
    cmp = c["result"]["compare"]
    assert cmp["original"]["file"] == "clone-original.wav" and cmp["cleaned"]["duration"] == 2.0
    assert "clone-cleaned.wav" in c["urls"]
    assert json.loads((vc.data_dir / "voiceclean" / c["cache_key"] / "result.json").read_text(encoding="utf-8"))["compare"]
