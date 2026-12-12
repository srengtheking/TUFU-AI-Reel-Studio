"""Hardware Manager, NVENC selection, storage guard/cleanup and the hardware API (no real GPU needed: fakes)."""

import json
import os
import time

import pytest


@pytest.fixture()
def hw(settings):
    from app import hardware

    hardware.clear_cache()
    yield hardware
    hardware.clear_cache()


SMI = "NVIDIA GeForce RTX 2050, 4096, 512, 3584, 566.36, 52, 7\n"


def test_parse_smi_and_auto_profile(hw):
    g = hw.parse_smi(SMI)
    assert g[0]["name"] == "NVIDIA GeForce RTX 2050" and g[0]["vram_total_gb"] == 4.0 and g[0]["temperature_c"] == 52
    assert hw.auto_profile({"present": True, "gpus": g}) == "NVIDIA_LOW_VRAM"
    assert hw.auto_profile({"present": True, "gpus": [{"vram_total_gb": 8}]}) == "NVIDIA_STANDARD"
    assert hw.auto_profile({"present": True, "gpus": [{"vram_total_gb": 16}]}) == "NVIDIA_HIGH_VRAM"
    assert hw.auto_profile({"present": True, "gpus": [{"vram_total_gb": 24}]}) == "GPU_ADVANCED"  # realistic video brief
    assert hw.auto_profile({"present": False, "gpus": []}) == "CPU_ONLY"


def test_cpu_only_pc_selects_cpu_and_gpu_request_falls_back(hw, settings, monkeypatch):
    monkeypatch.setattr(hw, "nvidia", lambda ttl=5: {"present": False, "gpus": [], "reason": "nvidia-smi not found"})
    assert hw.profile(settings)["name"] == "CPU_ONLY"
    hw.choose(settings, "NVIDIA_LOW_VRAM")
    p = hw.profile(settings)
    assert p["name"] == "CPU_ONLY" and p["requested"] == "NVIDIA_LOW_VRAM" and "no NVIDIA GPU" in p["notes"][0]
    with pytest.raises(ValueError):
        hw.choose(settings, "SUPER_GPU")


def test_rtx2050_selects_low_vram_with_conservative_sizes(hw, settings, monkeypatch):
    monkeypatch.setattr(hw, "nvidia", lambda ttl=5: {"present": True, "gpus": hw.parse_smi(SMI), "reason": ""})
    p = hw.profile(settings)
    assert p["name"] == "NVIDIA_LOW_VRAM" and p["image_batch"] == 1 and p["precision"] == "fp16"
    assert max(max(w, h) for w, h in p["image_sizes"]) <= 896 and "vae_tiling" in p["offload"]
    assert hw.image_size(settings, "9:16") == (512, 896) and hw.image_size(settings, "16:9") == (768, 512)
    monkeypatch.setenv("GPU_ENABLED", "false")
    from app.config import get_settings

    get_settings.cache_clear()
    assert hw.profile(get_settings())["name"] == "CPU_ONLY"


def test_encoder_uses_nvenc_only_after_a_working_test_encode(hw, settings, monkeypatch):
    from app.media import ffmpeg

    assert hw.encoder(settings) == "libx264"  # NVENC_ENABLED=false in tests
    assert ffmpeg.video_encode_args()[1] == "libx264"
    monkeypatch.setenv("NVENC_ENABLED", "auto")
    from app.config import get_settings

    get_settings.cache_clear()
    s = get_settings()
    calls = []

    def run(cmd, timeout=10):  # noqa: ANN001
        calls.append(cmd)
        return (0, "V....D h264_nvenc NVIDIA NVENC H.264") if "-encoders" in cmd else (1, "No NVENC capable devices found")

    monkeypatch.setattr(hw, "_run", run)
    monkeypatch.setattr(hw.shutil, "which", lambda x: "/usr/bin/" + x)
    r = hw.nvenc(s)
    assert r["listed"] and not r["working"] and hw.encoder(s) == "libx264"  # listed is not enough
    assert r["reason"].startswith("NVENC unavailable: no NVIDIA GPU")
    hw.clear_cache()
    monkeypatch.setattr(hw, "_run", lambda cmd, timeout=10: (0, "h264_nvenc hevc_nvenc"))
    assert hw.encoder(s) == "h264_nvenc"
    args = ffmpeg.video_encode_args()
    assert args[:2] == ["-c:v", "h264_nvenc"] and "yuv420p" in args


def test_auto_skips_nvenc_measured_slower_on_this_machine(hw, monkeypatch):
    import dataclasses
    import json

    from app.config import get_settings

    monkeypatch.setenv("NVENC_ENABLED", "auto")
    get_settings.cache_clear()
    s = get_settings()
    monkeypatch.setattr(hw, "_run", lambda cmd, timeout=10: (0, "h264_nvenc hevc_nvenc"))
    monkeypatch.setattr(hw.shutil, "which", lambda x: "/usr/bin/" + x)
    monkeypatch.setattr(hw.platform, "node", lambda: "THIS-PC")
    bench = s.data_dir / "hardware" / "benchmarks.jsonl"
    bench.parent.mkdir(parents=True, exist_ok=True)
    rows = [{"task": "encode_libx264", "realtime_x": 8.0, "host": "OTHER-PC"},
            {"task": "encode_h264_nvenc", "realtime_x": 4.0, "host": "OTHER-PC"}]
    bench.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    assert hw.encoder(s) == "h264_nvenc"  # another computer's numbers do not count
    rows += [{"task": "encode_libx264", "realtime_x": 8.0, "host": "THIS-PC"},
             {"task": "encode_h264_nvenc", "realtime_x": 5.5, "host": "THIS-PC"}]
    bench.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    r = hw.nvenc(s)
    assert r["working"] and not r["use"] and "slower" in r["reason"] and hw.encoder(s) == "libx264"
    assert hw.encoder(dataclasses.replace(s, nvenc_enabled="TRUE")) == "h264_nvenc"  # forcing still works
    with bench.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"task": "encode_h264_nvenc", "realtime_x": 12.0, "host": "THIS-PC"}) + "\n")
    assert hw.encoder(s) == "h264_nvenc"  # latest measurement wins


def test_storage_guard_pauses_and_cleanup_is_limited(settings, monkeypatch):
    from app import storage

    import dataclasses

    settings = dataclasses.replace(settings, min_free_disk_gb=10**6)
    with pytest.raises(storage.StoragePaused) as e:
        storage.guard(settings, "story")
    assert e.value.resume_at > time.time() and "GB free" in str(e.value)
    old = time.time() - 40 * 86400
    keep = settings.data_dir / "jobs" / "j1" / "reel.mp4"
    tmp = settings.data_dir / "tmp" / "junk.bin"
    cache = settings.data_dir / "cache" / "x.json"
    fresh = settings.data_dir / "tmp" / "new.bin"
    for p in (keep, tmp, cache, fresh):
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"x" * 1000)
    for p in (keep, tmp, cache):
        os.utime(p, (old, old))
    dry = storage.cleanup(settings, dry_run=True)
    assert dry["files"] == 2 and tmp.exists()
    storage.cleanup(settings, dry_run=False)
    assert not tmp.exists() and not cache.exists() and fresh.exists() and keep.exists()
    u = storage.usage(settings, max_age=0)
    assert u["categories"]["projects"]["used_gb"] >= 0 and u["min_free_gb"] == 10**6 and u["low"]


def test_worker_pauses_heavy_job_on_low_disk(client, settings, monkeypatch):
    from app import storage
    from app.repository import JobRepo
    from app.worker import Worker

    monkeypatch.setenv("MIN_FREE_DISK_GB", str(10**6))
    monkeypatch.setattr(storage, "free_gb", lambda s: 5.0)
    job = JobRepo(settings).create("story", {"x": 1}, title="t")
    from app.config import get_settings

    get_settings.cache_clear()
    w = Worker(get_settings())
    w.process(JobRepo(settings).claim_next(w.id))
    j = JobRepo(settings).get(job["id"])
    assert j["status"] != "failed" and "low disk space" in j["message"]


def test_hardware_api(client, monkeypatch):
    from app import hardware

    monkeypatch.setattr(hardware, "nvidia", lambda ttl=5: {"present": False, "gpus": [], "reason": "none"})
    r = client.get("/api/hardware").json()
    assert r["profile"]["name"] == "CPU_ONLY" and r["encoder"] == "libx264" and "queue" in r and r["memory"]["total_gb"]
    assert client.post("/api/hardware/profile", json={"profile": "bogus"}).status_code == 422
    assert client.post("/api/hardware/profile", json={"profile": "cpu_only"}).json()["name"] == "CPU_ONLY"
    assert "categories" in client.get("/api/storage").json()
    assert client.post("/api/storage/cleanup", json={}).json()["dry_run"] is True


def test_unknown_telegram_bot_token_is_redacted(settings):
    """Regression: the redaction pattern contained a literal backspace character and never matched."""
    from app import vault

    tok = "1234567890:" + "A" * 35
    out = vault.redact(settings, f"POST https://api.telegram.org/bot{tok}/sendMessage failed; token {tok}")
    assert tok not in out and "bot***/sendMessage" in out


def test_nvenc_failure_reason_is_readable(hw):
    raw = ("[h264_nvenc @ 0x55883e778bc0] Cannot load libcuda.so.1\n"
           "Error initializing output stream 0:0 -- Error while opening encoder for output stream #0:0")
    assert "no NVIDIA GPU" in hw._nvenc_failure_reason(raw) and "0x55" not in hw._nvenc_failure_reason(raw)
    other = hw._nvenc_failure_reason("[h264_nvenc @ 0x1] OpenEncodeSessionEx failed: unsupported device (2)\n")
    assert other == "NVENC test encode failed, using libx264: OpenEncodeSessionEx failed: unsupported device (2)"


def test_host_snapshot_is_read_and_normalised(hw, settings):
    p = settings.data_dir / "hardware" / "host.json"
    assert not hw.host_snapshot(settings)["available"]
    p.parent.mkdir(parents=True, exist_ok=True)
    snap = {"taken_at": __import__("time").time() - 60, "cpu": {"model": "CPU X", "threads": 12}, "memory": {"total_gb": 15.7},
            "nvidia": {"name": "GPU Y", "vram_total_mb": 4096, "driver": "610.78"}, "drives": {"letter": "D:", "free_gb": 80}}
    p.write_text("﻿" + json.dumps(snap), encoding="utf-8")  # PowerShell may write a BOM
    h = hw.host_snapshot(settings)
    assert h["available"] and not h["stale"] and h["nvidia"][0]["name"] == "GPU Y" and h["drives"][0]["letter"] == "D:"
    p.write_text("not json", encoding="utf-8")
    assert not hw.host_snapshot(settings)["available"]


def test_hardware_change_invalidates_cached_results_and_benchmarks(hw, settings, monkeypatch):
    gpu = {"present": False, "gpus": [], "reason": "none"}
    monkeypatch.setattr(hw, "nvidia", lambda ttl=5: gpu)
    first = hw.hardware_changes(settings)
    assert first["changed_now"] == []  # first run only records the baseline
    hw._cache["nvenc"] = (0, {"working": True})
    hw.record_benchmark(settings, "encode_libx264", 1.0, realtime_x=3.0)
    assert hw.encode_speeds(settings) == {"libx264": 3.0}
    hw.clear_cache()
    gpu.update(present=True, gpus=[{"name": "RTX", "vram_total_gb": 4.0, "driver": "610"}])
    hw._cache["nvenc"] = (__import__("time").monotonic(), {"working": True})
    second = hw.hardware_changes(settings)
    assert second["changed_now"] == ["gpus"] and second["id"] != first["id"]
    assert "nvenc" not in hw._cache  # re-tested on the new hardware
    assert hw.encode_speeds(settings) == {}  # the old machine's benchmark no longer counts
    saved = json.loads((settings.data_dir / "hardware" / "fingerprint.json").read_text(encoding="utf-8"))
    assert saved["history"][-1]["changed"] == ["gpus"]


def test_container_limits_without_cgroup_files_are_unknown(hw, monkeypatch):
    monkeypatch.setattr(hw, "_read_int", lambda path: None)
    assert hw.container_limits() == {"memory_limit_gb": None, "memory_used_gb": None, "cpu_limit": None}
