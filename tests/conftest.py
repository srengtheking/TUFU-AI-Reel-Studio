"""Shared fixtures: isolated data dir, generated media fixtures, API client, mocked providers."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def ff(*args: str) -> None:
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *args], check=True, timeout=120)


@pytest.fixture(scope="session")
def media_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Small generated media files (never user data)."""
    d = tmp_path_factory.mktemp("fixtures")
    ff("-f", "lavfi", "-i", "testsrc2=s=640x480:d=1", "-frames:v", "1", str(d / "landscape.jpg"))
    ff("-f", "lavfi", "-i", "smptebars=s=400x800:d=1", "-frames:v", "1", str(d / "portrait.png"))
    # 12 s landscape video with a scene change at 6 s and a tone that changes loudness
    ff("-f", "lavfi", "-i", "testsrc=s=640x360:r=25:d=6", "-f", "lavfi", "-i", "smptebars=s=640x360:r=25:d=6",
       "-f", "lavfi", "-i", "sine=f=440:d=12:sample_rate=44100",
       "-filter_complex", "[0:v][1:v]concat=n=2:v=1:a=0[v];[2:a]volume='if(lt(t,6),0.2,0.9)':eval=frame[a]",
       "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(d / "long.mp4"))
    # rotated phone-style clip (display matrix 90°), no audio
    ff("-f", "lavfi", "-i", "testsrc=s=480x270:r=30:d=3", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(d / "plain.mp4"))
    try:  # FFmpeg >= 6: display matrix side data
        ff("-display_rotation", "90", "-i", str(d / "plain.mp4"), "-c", "copy", str(d / "rotated.mp4"))
    except subprocess.CalledProcessError:  # older FFmpeg: legacy rotate tag
        ff("-i", str(d / "plain.mp4"), "-c", "copy", "-metadata:s:v:0", "rotate=90", str(d / "rotated.mp4"))
    ff("-f", "lavfi", "-i", "sine=f=330:d=4", "-c:a", "libmp3lame", "-b:a", "96k", str(d / "voice.mp3"))
    ff("-f", "lavfi", "-i", "sine=f=220:d=3", str(d / "music.wav"))
    (d / "fake.jpg").write_bytes(b"\xff\xd8\xff\xe0" + b"not really a jpeg" * 50)
    (d / "notes.txt").write_text("hello", encoding="utf-8")
    trunc = (d / "long.mp4").read_bytes()
    (d / "truncated.mp4").write_bytes(trunc[: len(trunc) // 20])
    return d


@pytest.fixture()
def settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr("app.auth.attempts", {})
    monkeypatch.setattr("app.auth.TLS", tmp_path / "tls")
    for setting in ("STUDIO_FREE_TRIAL_ENABLED", "STUDIO_FREE_TRIAL_DAYS", "STUDIO_PUBLIC_REGISTRATION", "STUDIO_LICENSE_ACTIVATION_ENABLED"):
        monkeypatch.delenv(setting, raising=False)
    monkeypatch.delenv("STUDIO_GOOGLE_ID", raising=False)
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("NVENC_ENABLED", "false")  # tests encode with libx264; NVENC logic is tested with fakes
    monkeypatch.setenv("HARDWARE_PROFILE", "AUTO")
    monkeypatch.setenv("MIN_FREE_DISK_GB", "0")  # the free-space guard is tested explicitly
    from app.providers import gemini, llm

    monkeypatch.setattr(gemini, "_slow", {})
    monkeypatch.setattr(llm, "_gemini_failed_at", 0.0)  # no Gemini cooldown carried over from another test
    monkeypatch.setenv("WORKER_MODE", os.getenv("TEST_WORKER_MODE", "off"))
    monkeypatch.setenv("OLLAMA_URL", "http://127.0.0.1:9")  # unreachable unless a test overrides
    monkeypatch.setenv("OLLAMA_GPU_URL", "off")  # never reach native Ollama on the test machine
    monkeypatch.setenv("VOXCPM_GPU_URL", "off")
    monkeypatch.setenv("IMAGEGEN_GPU_URL", "off")
    monkeypatch.setenv("WHISPER_MODEL", "")  # transcription off: tests never download models
    monkeypatch.setenv("WHISPER_ALLOW_DOWNLOAD", "false")
    monkeypatch.setenv("WHISPER_MODEL_KM", "")  # the host .env may enable a Khmer model
    monkeypatch.setenv("WHISPER_KM_CHUNK", "6")
    monkeypatch.setenv("OLLAMA_MODEL_KM", "gemma3:4b")
    monkeypatch.setenv("OLLAMA_KM_CONSTRAINED", "true")
    for k in ("PEXELS_API_KEY", "PIXABAY_API_KEY", "COMFYUI_URL", "COMFYUI_WORKFLOW", "COMFYUI_CHECKPOINT"):
        monkeypatch.setenv(k, "")  # no online providers unless a test mocks them
    for k in ("COMFYUI_VIDEO_WORKFLOW", "TOKEN_ENCRYPTION_KEY", "META_APP_ID", "GEMINI_API_KEY", "YOUTUBE_API_KEY", "GEMINI_MODEL", "TEXT_PROVIDER",
              "HF_SPACES_ENABLED", "HF_TOKEN", "KAGGLE_API_TOKEN", "KAGGLE_USERNAME", "KAGGLE_WEEKLY_GPU_H",
              "META_APP_SECRET", "GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "TIKTOK_CLIENT_KEY", "TIKTOK_CLIENT_SECRET"):
        monkeypatch.setenv(k, "")  # AI video / publishing credentials: only what a test sets
    for k in ("FREE_ONLY", "VIDEO_PROVIDER", "DAILY_AI_BUDGET_USD", "VIDEO_DAILY_LIMIT", "COMFYUI_VIDEO_COST",
              "VIDEO_GENERATION_ENABLED", "AUTO_PUBLISH_ENABLED", "REQUIRE_PUBLISH_APPROVAL", "DAILY_VIDEO_LIMIT",
              "AGENT_ENABLED", "DAILY_VIDEO_TARGET", "TIMEZONE", "TELEGRAM_BOT_ENABLED", "TELEGRAM_BOT_TOKEN",
              "TELEGRAM_ADMIN_USER_IDS", "TELEGRAM_ADMIN_CHAT_ID", "TELEGRAM_REQUIRE_APPROVAL", "TELEGRAM_APPROVAL_TIMEOUT_HOURS",
              "TELEGRAM_LANGUAGE", "TELEGRAM_TIMEZONE", "TELEGRAM_DAILY_REPORT_TIME", "TELEGRAM_POLLING_ENABLED",
              "DEFAULT_MOVIE_MODE", "REQUIRE_GENERATIVE_VIDEO", "ALLOW_STATIC_IMAGE_FALLBACK", "ALLOW_SLIDESHOW_FALLBACK",
              "VIDEO_REPAIR_ATTEMPTS", "VIDEO_SUBJECT_CHECK"):
        monkeypatch.delenv(k, raising=False)  # defaults
    monkeypatch.setenv("OPENVERSE_ENABLED", "false")
    monkeypatch.setenv("WIKIMEDIA_ENABLED", "false")
    monkeypatch.setenv("FFMPEG_THREADS", "4")
    monkeypatch.setenv("CAPTION_FONT", os.getenv("TEST_CAPTION_FONT", "Noto Sans Khmer"))
    from app import config
    from app.providers import ollama

    config.get_settings.cache_clear()
    ollama._status_cache.clear()
    s = config.get_settings()
    from app.db import migrate

    migrate(s)
    yield s
    config.get_settings.cache_clear()


@pytest.fixture()
def client(settings):
    from fastapi.testclient import TestClient

    from app.main import create_app

    import secrets
    import time
    from app.auth import digest
    from app.db import session

    proof = secrets.token_urlsafe()
    with session(settings) as db:
        db.execute("INSERT INTO studio_setup VALUES (?,?)", (digest(proof), time.time() + 60))
    with TestClient(create_app(), base_url="https://testserver", headers={"Origin": "https://testserver"}) as c:
        secret = secrets.token_urlsafe()
        result = c.post("/api/auth/setup", headers={"X-Tufu-Session": "1"}, json={
            "username": "owner", "full_name": "Test", "email": "owner@example.test", "proof": proof,
            "password": secret, "confirm": secret})
        assert result.status_code == 200
        yield c


@pytest.fixture()
def run_jobs(settings):
    """Process all queued jobs synchronously with an in-test worker."""
    from app.worker import Worker

    def _run(max_jobs: int = 20) -> None:
        from app import config

        w = Worker(config.get_settings(), worker_id="test-worker")  # picks up settings reloaded by a test
        for _ in range(max_jobs):
            if not w.run_once():
                break

    return _run


def upload(client, path: Path, **form) -> dict:
    with path.open("rb") as f:
        r = client.post("/api/assets", files={"file": (path.name, f)}, data=form)
    assert r.status_code == 201, r.text
    return r.json()


@pytest.fixture()
def fake_tts(monkeypatch: pytest.MonkeyPatch):
    """Replace Edge TTS with a local sine tone whose length depends on the text."""
    from app.providers import tts

    def synth(settings, text, lang, voice, rate, path):
        dur = max(1.0, min(8.0, len(text) / 15))
        ff("-f", "lavfi", "-i", f"sine=f=500:d={dur}", "-c:a", "libmp3lame", str(path))
        half = round(dur / 2, 2)
        sentences = [(0.05, half, text[: len(text) // 2]), (half, dur, text[len(text) // 2:])]
        return tts.TTSResult(path, dur, sentences)

    monkeypatch.setattr(tts, "synthesize", synth)
    return synth
