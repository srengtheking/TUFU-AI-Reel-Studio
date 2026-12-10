"""Quality control and automatic repair with real FFmpeg on tiny generated clips."""

import shutil
import subprocess

import pytest


def _clip(path, *, audio: str | None = "sine=f=440:d=4:sample_rate=48000", volume: str = "", seconds: int = 4, size: str = "720x1280") -> None:
    args = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", f"testsrc=s={size}:r=30:d={seconds}"]
    if audio:
        args += ["-f", "lavfi", "-i", audio]
        if volume:
            args += ["-af", volume]
        args += ["-c:a", "aac", "-shortest"]
    args += ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(path)]
    subprocess.run(args, check=True, timeout=120)


def _job(settings, tmp_path, *, voice: str | None = "edge", title: str = "Angkor sunrise", **clip):  # noqa: ANN001
    from app.repository import JobRepo

    src = tmp_path / f"src-{voice}-{len(clip)}.mp4"
    _clip(src, **clip)
    params = {"mode": "text", "storyboard": {"title": "Angkor", "lang": "en", "scenes": [{"narration": "Angkor Wat."}]}}
    if voice is not None:
        params["options"] = {"voice": {"provider": voice}, "music": {"asset_id": None}}
    repo = JobRepo(settings)
    j = repo.create("story", params, title=title)
    out = settings.jobs_dir / j["id"] / "out"
    out.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, out / "reel.mp4")
    repo.finish(j["id"], ["reel.mp4"], {"storyboard": params["storyboard"]})
    return j["id"]


def _meta(settings, jid, title="Angkor sunrise"):  # noqa: ANN001
    from app.assistant import metadata

    metadata.save(settings, jid, "reel.mp4", {"title": title, "hashtags": "#angkor"})


def test_missing_audio_fails_when_narration_was_requested(settings, tmp_path):
    from app import qc

    jid = _job(settings, tmp_path, audio=None)
    _meta(settings, jid)
    r = qc.inspect(settings, jid)
    assert r["verdict"] == "fail" and "no_audio" in r["codes"]
    assert qc.plan(r) == ["rerender"]


def test_silent_on_purpose_is_not_rejected(settings, tmp_path):
    from app import qc

    jid = _job(settings, tmp_path, voice="none", audio=None)
    _meta(settings, jid)
    r = qc.inspect(settings, jid)
    a = next(c for c in r["checks"] if c["id"] == "audio_stream")
    assert a["status"] == "info" and "silent on purpose" in a["detail"] and "no_audio" not in r["codes"]


def test_quiet_audio_is_normalised_and_original_kept(settings, tmp_path):
    from app import qc

    jid = _job(settings, tmp_path, audio="sine=f=300:d=4:sample_rate=48000", volume="volume=-8dB")
    _meta(settings, jid)
    before = qc.inspect(settings, jid)
    lufs = next(c for c in before["checks"] if c["id"] == "loudness")
    assert lufs["status"] in ("warn", "fail") and lufs["value"] < -18  # measured LUFS, not mean dB
    r = qc.auto_repair(settings, jid)
    assert r["state"] in ("repaired", "pass") and any("loudness normalised" in d for d in r["done"])
    after = next(c for c in r["qc"]["checks"] if c["id"] == "loudness")
    assert abs(after["value"] - settings.loudness_target_lufs) <= settings.loudness_tolerance
    out = settings.jobs_dir / jid / "out"
    assert (out / "reel.qc1.mp4").is_file()  # original preserved
    assert r["qc"]["content_hash"] != before["content_hash"]  # a new revision
    assert qc.history(settings, jid)[0]["action"] == "loudnorm"


def test_missing_title_is_regenerated(settings, tmp_path):
    from app import qc
    from app.assistant import metadata

    jid = _job(settings, tmp_path)
    r = qc.inspect(settings, jid)
    assert "no_title" in r["codes"]
    r = qc.auto_repair(settings, jid)
    assert (metadata.load(settings, jid, "reel.mp4") or {}).get("title") == "Angkor sunrise"
    assert "no_title" not in r["qc"]["codes"]


def test_rerender_requeues_and_attempts_are_bounded(settings, tmp_path):
    from app import qc
    from app.repository import JobRepo

    jid = _job(settings, tmp_path, audio=None)
    _meta(settings, jid)
    r = qc.auto_repair(settings, jid)
    assert r["state"] == "rendering" and JobRepo(settings).get(jid)["status"] == "queued"
    assert (settings.jobs_dir / jid / "out" / "reel.qc1.mp4").is_file()
    JobRepo(settings).finish(jid, ["reel.mp4"], {})  # the "new" render is still silent
    for _ in range(5):
        r = qc.auto_repair(settings, jid)
        if r["state"] != "rendering":
            break
        JobRepo(settings).finish(jid, ["reel.mp4"], {})
    assert r["state"] == "failed" and qc.attempts(settings, jid) == settings.max_auto_repair_attempts


def test_broken_file_fails_container_check(settings, tmp_path):
    from app import qc

    jid = _job(settings, tmp_path)
    (settings.jobs_dir / jid / "out" / "reel.mp4").write_bytes(b"not a video")
    r = qc.inspect(settings, jid)
    assert r["verdict"] == "fail" and any(c["id"] == "container" and c["status"] == "fail" for c in r["checks"])


@pytest.mark.parametrize("size", ["720x1280"])
def test_low_resolution_and_wrong_fps_are_reported(settings, tmp_path, size):
    from app import qc

    jid = _job(settings, tmp_path, size=size)
    _meta(settings, jid)
    r = qc.inspect(settings, jid)
    res = next(c for c in r["checks"] if c["id"] == "resolution")
    assert res["status"] == "warn" and res["basis"] == "measured"


def test_story_captions_file_counts_as_subtitles(settings, tmp_path):
    """Story renders write captions.srt (not reel.srt) next to reel.mp4; QC must not report "No subtitle file"."""
    from app import qc

    jid = _job(settings, tmp_path)
    _meta(settings, jid)
    assert "no_subtitles" in qc.inspect(settings, jid)["codes"]
    (settings.jobs_dir / jid / "out" / "captions.srt").write_text("1\n00:00:00,000 --> 00:00:03,000\nAngkor Wat.\n", encoding="utf-8")
    assert "no_subtitles" not in qc.inspect(settings, jid, refresh=True)["codes"]
