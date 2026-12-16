"""Hardware Manager: detects CPU, RAM, NVIDIA GPU, CUDA, NVENC and disk, and picks a hardware profile.

Profiles (``HARDWARE_PROFILE``): AUTO (default), CPU_ONLY, NVIDIA_LOW_VRAM, NVIDIA_STANDARD, NVIDIA_HIGH_VRAM,
GPU_ADVANCED. The names GPU_LOW_VRAM / GPU_STANDARD / GPU_HIGH_VRAM are accepted as aliases of the NVIDIA_* ones.
AUTO picks CPU_ONLY unless ``nvidia-smi`` answers inside this container/process; then the profile follows the
GPU's memory (< 6 GB = low VRAM, e.g. RTX 2050 4 GB). A GPU that is *detected* is not the same as GPU inference
that *works*: ``gpu_verified`` is true only after a real CUDA test (PyTorch in a subprocess) succeeded, and NVENC
is used for encoding only after a real test encode succeeded. Nothing here installs drivers or downloads models.

All checks are cheap and cached; the slow ones (CUDA test, NVENC test encode) run once per process.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

from .config import Settings

PROFILES: dict[str, dict] = {
    "CPU_ONLY": {
        "label": "CPU only",
        "device": "cpu",
        "precision": "fp32",
        "image_sizes": [[512, 512], [512, 768], [512, 896], [768, 512]],
        "image_batch": 1,
        "max_video_frames": 0,
        "whisper_device": "cpu",
        "whisper_compute": "int8",
        "ollama_gpu_layers": 0,
        "offload": [],
        "note": "Everything runs on the CPU. Image generation is slow (minutes per image); real AI video is not offered.",
    },
    "NVIDIA_LOW_VRAM": {
        "label": "NVIDIA low VRAM (≤ 6 GB)",
        "device": "cuda",
        "precision": "fp16",
        "image_sizes": [[512, 512], [512, 768], [512, 896], [768, 512]],
        "image_batch": 1,
        "max_video_frames": 16,
        "whisper_device": "cuda",
        "whisper_compute": "int8_float16",
        "ollama_gpu_layers": -1,
        "offload": [
            "sequential_cpu_offload",
            "attention_slicing",
            "vae_slicing",
            "vae_tiling",
            "memory_efficient_attention",
            "unload_after_use",
        ],
        "note": "One heavy model at a time, batch 1, 512-px class generation, fp16 with CPU offloading; final export is scaled to 1080p.",
    },
    "NVIDIA_STANDARD": {
        "label": "NVIDIA standard (6–12 GB)",
        "device": "cuda",
        "precision": "fp16",
        "image_sizes": [[768, 768], [768, 1152], [1152, 768]],
        "image_batch": 1,
        "max_video_frames": 32,
        "whisper_device": "cuda",
        "whisper_compute": "float16",
        "ollama_gpu_layers": -1,
        "offload": ["attention_slicing", "vae_tiling", "unload_after_use"],
        "note": "Larger images; still one heavy model at a time.",
    },
    "NVIDIA_HIGH_VRAM": {
        "label": "NVIDIA high VRAM (≥ 12 GB)",
        "device": "cuda",
        "precision": "fp16",
        "image_sizes": [[1024, 1024], [832, 1472], [1472, 832]],
        "image_batch": 2,
        "max_video_frames": 81,
        "whisper_device": "cuda",
        "whisper_compute": "float16",
        "ollama_gpu_layers": -1,
        "offload": ["unload_after_use"],
        "note": "Full-size generation; heavy models still run one at a time.",
    },
    "GPU_ADVANCED": {
        "label": "NVIDIA advanced (≥ 24 GB)",
        "device": "cuda",
        "precision": "bf16",
        "image_sizes": [[1024, 1024], [832, 1472], [1472, 832]],
        "image_batch": 2,
        "max_video_frames": 121,
        "whisper_device": "cuda",
        "whisper_compute": "float16",
        "ollama_gpu_layers": -1,
        "offload": [],
        "note": "Room for 5B-class video models at 720p (e.g. Wan 2.2 TI2V-5B states ≥ 24 GB); still one heavy model at a time.",
    },
}
ALIASES = {"GPU_LOW_VRAM": "NVIDIA_LOW_VRAM", "GPU_STANDARD": "NVIDIA_STANDARD", "GPU_HIGH_VRAM": "NVIDIA_HIGH_VRAM"}
NAMES = ("AUTO", *PROFILES)


def canonical(name: str) -> str:
    n = (name or "").strip().upper()
    return ALIASES.get(n, n)

_cache: dict[str, tuple[float, object]] = {}
_lock = threading.Lock()


def _cached(key: str, ttl: float, fn):  # type: ignore[no-untyped-def]
    with _lock:
        hit = _cache.get(key)
        if hit and time.monotonic() - hit[0] < ttl:
            return hit[1]
    val = fn()
    with _lock:
        _cache[key] = (time.monotonic(), val)
    return val


def clear_cache() -> None:
    with _lock:
        _cache.clear()


def _run(cmd: list[str], timeout: float = 10) -> tuple[int, str]:
    try:
        r = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            encoding="utf-8",
            errors="replace",
        )
        return r.returncode, (r.stdout or "") + (r.stderr or "")
    except (OSError, subprocess.SubprocessError) as e:
        return -1, str(e)


# ------------------------------------------------------------------ CPU / RAM / disk
def cpu() -> dict:
    def detect() -> dict:
        model = ""
        try:
            for line in (
                Path("/proc/cpuinfo")
                .read_text(encoding="utf-8", errors="replace")
                .splitlines()
            ):
                if line.lower().startswith("model name"):
                    model = line.split(":", 1)[1].strip()
                    break
        except OSError:
            model = _windows_cpu_name() or platform.processor() or ""
        return {"model": model or platform.machine(), "threads": os.cpu_count() or 1, "cores": _physical_cores()}

    info = dict(_cached("cpu", 3600, detect))
    info["utilization_pct"] = _cpu_util()
    return info


def _windows_cpu_name() -> str:
    if sys.platform != "win32":
        return ""
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as k:
            return str(winreg.QueryValueEx(k, "ProcessorNameString")[0]).strip()
    except OSError:
        return ""


def _physical_cores() -> int | None:
    """Physical cores, or None when the system does not say."""
    if sys.platform == "win32":
        import ctypes

        n = ctypes.c_ulong(0)
        fn = ctypes.windll.kernel32.GetLogicalProcessorInformationEx
        fn(0, None, ctypes.byref(n))  # RelationProcessorCore: one record per core
        buf = ctypes.create_string_buffer(n.value)
        if not n.value or not fn(0, buf, ctypes.byref(n)):
            return None
        cores = at = 0
        while at < n.value:
            size = int.from_bytes(buf.raw[at + 4:at + 8], "little")
            if size <= 0:
                return None
            cores, at = cores + 1, at + size
        return cores
    try:
        text = Path("/proc/cpuinfo").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    ids = {(re.search(r"^physical id\s*:\s*(\d+)", b, re.M), re.search(r"^core id\s*:\s*(\d+)", b, re.M)) for b in text.split("\n\n")}
    pairs = {(p[1] if p else "0", c[1]) for p, c in ids if c}
    return len(pairs) or None


_last_cpu: tuple[int, int] | None = None


def cpu_usage() -> float | None:
    """CPU load since the previous call (no sleep: made for a page that polls). The first call samples for 0.2 s."""
    global _last_cpu
    now, prev = _cpu_times(), _last_cpu
    if not now:
        return None
    if not prev or now[0] - prev[0] <= 0:
        _last_cpu = now
        return _cpu_util()
    _last_cpu = now
    return round(max(0.0, min(100.0, 100.0 * (1 - (now[1] - prev[1]) / (now[0] - prev[0])))), 1)


def _cpu_times() -> tuple[int, int] | None:
    """(total, idle) processor time counters."""
    if sys.platform == "win32":
        import ctypes

        idle, kernel, user = ctypes.c_ulonglong(), ctypes.c_ulonglong(), ctypes.c_ulonglong()
        if not ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)):
            return None
        return kernel.value + user.value, idle.value  # kernel time includes idle time
    try:
        parts = Path("/proc/stat").read_text().splitlines()[0].split()[1:]
        vals = [int(x) for x in parts]
        return sum(vals), vals[3] + (vals[4] if len(vals) > 4 else 0)
    except (OSError, ValueError, IndexError):
        return None


def _cpu_util() -> float | None:
    a = _cpu_times()
    if not a:
        return None
    time.sleep(0.2)
    b = _cpu_times()
    if not b or b[0] == a[0]:
        return None
    return round(100.0 * (1 - (b[1] - a[1]) / (b[0] - a[0])), 1)


def memory() -> dict:
    """RAM in GB as seen by this process (inside Docker: the Docker VM's memory, not the whole PC)."""
    try:
        kv = {}
        for line in Path("/proc/meminfo").read_text().splitlines():
            k, _, v = line.partition(":")
            kv[k] = int(v.split()[0]) * 1024
        total, avail = kv["MemTotal"], kv.get("MemAvailable", kv.get("MemFree", 0))
    except (OSError, KeyError, ValueError):
        total = avail = 0
        if sys.platform == "win32":
            import ctypes

            class MS(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("x", ctypes.c_ulonglong),
                ]

            m = MS()
            m.dwLength = ctypes.sizeof(MS)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)):  # type: ignore[attr-defined]
                total, avail = m.ullTotalPhys, m.ullAvailPhys
    if not total:
        return {"total_gb": None, "available_gb": None, "used_pct": None}
    return {
        "total_gb": round(total / 1024**3, 1),
        "available_gb": round(avail / 1024**3, 1),
        "used_pct": round(100 * (1 - avail / total), 1),
    }


def disk(settings: Settings) -> dict:
    u = shutil.disk_usage(settings.data_dir)
    free = u.free / 1024**3
    return {
        "path": str(settings.data_dir),
        "total_gb": round(u.total / 1024**3, 1),
        "free_gb": round(free, 1),
        "min_free_gb": settings.min_free_disk_gb,
        "low": free < settings.min_free_disk_gb,
    }


# ------------------------------------------------------------------ NVIDIA
SMI_FIELDS = (
    "name",
    "memory.total",
    "memory.used",
    "memory.free",
    "driver_version",
    "temperature.gpu",
    "utilization.gpu",
)


def parse_smi(out: str) -> list[dict]:
    gpus = []
    for line in out.strip().splitlines():
        cols = [c.strip() for c in line.split(",")]
        if len(cols) < len(SMI_FIELDS):
            continue

        def num(x: str) -> float | None:
            try:
                return float(x)
            except ValueError:
                return None

        gpus.append(
            {
                "name": cols[0],
                "vram_total_gb": round((num(cols[1]) or 0) / 1024, 2),
                "vram_used_gb": round((num(cols[2]) or 0) / 1024, 2),
                "vram_free_gb": round((num(cols[3]) or 0) / 1024, 2),
                "driver": cols[4],
                "temperature_c": num(cols[5]),
                "utilization_pct": num(cols[6]),
            }
        )
    return gpus


def nvidia(ttl: float = 5) -> dict:
    """NVIDIA GPUs visible to this process via nvidia-smi (none on a PC or container without an NVIDIA GPU)."""

    def detect() -> dict:
        if not shutil.which("nvidia-smi"):
            return {
                "present": False,
                "gpus": [],
                "reason": "nvidia-smi not found (no NVIDIA driver visible here)",
            }
        code, out = _run(
            [
                "nvidia-smi",
                f"--query-gpu={','.join(SMI_FIELDS)}",
                "--format=csv,noheader,nounits",
            ]
        )
        if code != 0:
            return {
                "present": False,
                "gpus": [],
                "reason": f"nvidia-smi failed: {out.strip()[:200]}",
            }
        gpus = parse_smi(out)
        return {
            "present": bool(gpus),
            "gpus": gpus,
            "reason": "" if gpus else "nvidia-smi listed no GPU",
        }

    return _cached("nvidia", ttl, detect)


CUDA_TEST = (
    "import json,torch\n"
    "r={'torch':torch.__version__,'cuda_build':torch.version.cuda,'available':torch.cuda.is_available()}\n"
    "if r['available']:\n"
    "  x=torch.randn(256,256,device='cuda',dtype=torch.float16); y=(x@x).float().sum().item()\n"
    "  r['device']=torch.cuda.get_device_name(0); r['matmul_ok']=y==y\n"
    "print(json.dumps(r))"
)


def torch_cuda() -> dict:
    """Real CUDA test in a subprocess (keeps torch out of the API process). Cached for the process lifetime."""

    def detect() -> dict:
        import importlib.util

        if importlib.util.find_spec("torch") is None:
            return {
                "installed": False,
                "available": False,
                "reason": "PyTorch is not installed in this container",
            }
        code, out = _run([sys.executable, "-c", CUDA_TEST], timeout=120)
        try:
            r = json.loads(out.strip().splitlines()[-1])
        except (ValueError, IndexError):
            return {
                "installed": True,
                "available": False,
                "reason": f"CUDA test failed: {out.strip()[-200:]}",
            }
        r["installed"] = True
        r["available"] = bool(r.get("available") and r.get("matmul_ok"))
        r["reason"] = (
            ""
            if r["available"]
            else "PyTorch has no working CUDA here (CPU build or no GPU passed to the container)"
        )
        return r

    return _cached("torch_cuda", 10**9, detect)


_NO_NVIDIA_MARKERS = ("libcuda", "nvcuda", "No NVENC capable devices", "Cannot init CUDA", "CUDA_ERROR_NO_DEVICE")


def _nvenc_failure_reason(out: str) -> str:
    """A readable reason for a failed h264_nvenc test encode (raw FFmpeg errors start mid-line with '0x55...] ')."""
    if any(m.lower() in out.lower() for m in _NO_NVIDIA_MARKERS):
        return "NVENC unavailable: no NVIDIA GPU/driver reachable here, so the CPU encoder libx264 is used (normal without an NVIDIA GPU)"
    lines = [re.sub(r"^\[[^\]]*\]\s*", "", ln).strip() for ln in out.strip().splitlines()]
    lines = [ln for ln in lines if ln]
    return "NVENC test encode failed, using libx264: " + ("; ".join(lines[:2])[:200] if lines else "no error output")


def nvenc(settings: Settings) -> dict:
    """h264_nvenc: listed by this FFmpeg build AND a real 1-second test encode works. Cached per process."""
    want = settings.nvenc_enabled
    if want in ("FALSE", "0", "NO", "OFF"):
        return {
            "listed": None,
            "working": False,
            "use": False,
            "reason": "NVENC_ENABLED=false",
        }

    def detect() -> dict:
        ff = shutil.which("ffmpeg")
        if not ff:
            return {"listed": False, "working": False, "reason": "ffmpeg not found"}
        _, enc = _run([ff, "-hide_banner", "-encoders"])
        listed = "h264_nvenc" in enc
        if not listed:
            return {
                "listed": False,
                "working": False,
                "reason": "this FFmpeg build has no h264_nvenc",
            }
        code, out = _run(
            [
                ff,
                "-hide_banner",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "testsrc2=size=1080x1920:rate=30:duration=1",
                "-c:v",
                "h264_nvenc",
                "-pix_fmt",
                "yuv420p",
                "-f",
                "null",
                "-",
            ],
            timeout=60,
        )
        return {
            "listed": True,
            "working": code == 0,
            "hevc_listed": "hevc_nvenc" in enc,
            "reason": "" if code == 0 else _nvenc_failure_reason(out),
        }

    r = dict(_cached("nvenc", 10**9, detect))
    r["use"] = bool(r["working"])
    if r["use"] and want not in ("TRUE", "1", "YES", "ON"):
        # AUTO: a working NVENC is not always faster. On a laptop RTX 2050 (2026-12-11) a full 1080x1920 reel took
        # 21.2 s with h264_nvenc and 12.3 s with libx264, so follow this machine's own measured encode benchmark.
        speed = encode_speeds(settings)
        if "libx264" in speed and "h264_nvenc" in speed and speed["h264_nvenc"] < speed["libx264"]:
            r["use"] = False
            r["reason"] = (f"NVENC works but measured slower here ({speed['h264_nvenc']}x vs libx264 {speed['libx264']}x "
                           "real time): using libx264. Set NVENC_ENABLED=true to force it.")
    if want in ("TRUE", "1", "YES", "ON") and not r["working"]:
        r["reason"] = (
            r.get("reason") or ""
        ) + " (NVENC_ENABLED=true, but the test encode did not work: using libx264)"
    return r


def encoder(settings: Settings) -> str:
    """The H.264 encoder to use: h264_nvenc only when verified on this machine, otherwise libx264."""
    try:
        return "h264_nvenc" if nvenc(settings)["use"] else "libx264"
    except Exception:  # noqa: BLE001 - detection must never break rendering
        return "libx264"


def docker_gpu() -> dict:
    """Inside a container: whether the NVIDIA runtime passed a GPU in (device files + nvidia-smi)."""
    in_docker = Path("/.dockerenv").exists()
    devs = (
        sorted(str(p) for p in Path("/dev").glob("nvidia*"))
        if Path("/dev").exists()
        else []
    )
    return {
        "in_docker": in_docker,
        "devices": devs[:6],
        "gpu_passed_in": bool(devs) and nvidia()["present"],
    }


# ------------------------------------------------------------------ host snapshot, container limits, change detection
HOST_STALE_S = 24 * 3600


def host_snapshot(settings: Settings) -> dict:
    """Windows host facts written by ``scripts\\check-hardware.ps1 -Snapshot`` (start-studio.ps1 runs it on every start).
    A container cannot query the host itself; nothing here executes host commands."""
    p = settings.data_dir / "hardware" / "host.json"
    try:
        d = json.loads(p.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {"available": False, "reason": "no host snapshot yet: run scripts\\check-hardware.ps1 -Snapshot (setup and start do it)"}
    if not isinstance(d, dict):
        return {"available": False, "reason": "host snapshot is not valid JSON"}
    age = max(0.0, time.time() - float(d.get("taken_at") or 0))
    for key in ("nvidia", "drives", "disks", "display_adapters", "stores"):  # PowerShell writes one item as an object
        if isinstance(d.get(key), dict):
            d[key] = [d[key]]
    return d | {"available": True, "age_s": round(age), "stale": age > HOST_STALE_S}


def _read_int(path: str) -> int | None:
    try:
        v = Path(path).read_text().split()[0]
        return None if v == "max" else int(v)
    except (OSError, ValueError, IndexError):
        return None


def container_limits() -> dict:
    """This container's own cgroup limits (Compose mem_limit/cpus), separate from the Docker VM's total memory."""
    mem_max = _read_int("/sys/fs/cgroup/memory.max")
    if mem_max is None:
        mem_max = _read_int("/sys/fs/cgroup/memory/memory.limit_in_bytes")
        if mem_max and mem_max > 1 << 60:
            mem_max = None
    cur = _read_int("/sys/fs/cgroup/memory.current") or _read_int("/sys/fs/cgroup/memory/memory.usage_in_bytes")
    cpus = None
    try:
        quota, period = Path("/sys/fs/cgroup/cpu.max").read_text().split()[:2]
        cpus = None if quota == "max" else round(int(quota) / int(period), 2)
    except (OSError, ValueError):
        pass
    return {
        "memory_limit_gb": round(mem_max / 1024**3, 2) if mem_max else None,
        "memory_used_gb": round(cur / 1024**3, 2) if cur else None,
        "cpu_limit": cpus,
    }


def memory_headroom_gb() -> float | None:
    """RAM this process can still use: the smaller of the VM's available memory and the container limit headroom."""
    m, c = memory(), container_limits()
    vals = [v for v in (m.get("available_gb"),) if v]
    if c["memory_limit_gb"] and c["memory_used_gb"] is not None:
        vals.append(round(c["memory_limit_gb"] - c["memory_used_gb"], 2))
    return min(vals) if vals else None


def fingerprint(settings: Settings) -> dict:
    """What counts as 'this hardware'. A change (new PC, RAM/GPU/driver upgrade, Docker resources) invalidates
    cached test results and benchmarks so nothing measured on the old setup is reused."""
    host = host_snapshot(settings)
    gpu = nvidia(ttl=60)
    m = memory()
    fp = {
        "cpu": cpu().get("model"),
        "threads": cpu().get("threads"),
        "ram_gb": round(float(m.get("total_gb") or 0)),
        "gpus": sorted(f"{g['name']}|{g['vram_total_gb']}|{g['driver']}" for g in gpu.get("gpus", [])),
    }
    if host.get("available"):
        fp["host_cpu"] = (host.get("cpu") or {}).get("model")
        fp["host_ram_gb"] = round(float((host.get("memory") or {}).get("total_gb") or 0))
        fp["host_gpus"] = sorted(f"{g.get('name')}|{g.get('vram_total_mb')}|{g.get('driver')}" for g in host.get("nvidia") or [])
        fp["docker_engine"] = (host.get("docker") or {}).get("engine")
    fp["id"] = hashlib.sha256(json.dumps(fp, sort_keys=True).encode()).hexdigest()[:12]
    return fp


def hardware_changes(settings: Settings) -> dict:
    """Compare with the last saved fingerprint; on a change, forget cached CUDA/NVENC results and keep a history."""
    def detect() -> dict:
        now = fingerprint(settings)
        path = settings.data_dir / "hardware" / "fingerprint.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            saved = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            saved = {}
        prev = saved.get("current") or {}
        history = list(saved.get("history") or [])
        changed = [k for k in sorted(set(now) | set(prev)) if k != "id" and prev and now.get(k) != prev.get(k)]
        if not prev or changed:
            if changed:
                history.append({"at": time.time(), "changed": changed, "before": {k: prev.get(k) for k in changed},
                                "after": {k: now.get(k) for k in changed}})
                with _lock:
                    for key in ("nvenc", "torch_cuda"):
                        _cache.pop(key, None)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"current": now, "since": time.time(), "history": history[-20:]}, ensure_ascii=False, indent=1),
                           encoding="utf-8")
            tmp.replace(path)
            saved = {"since": time.time()}
        return {"id": now["id"], "since": saved.get("since"), "changed_now": changed, "history": history[-5:]}

    return _cached("fingerprint", 300, detect)


# ------------------------------------------------------------------ profile
def auto_profile(gpu: dict) -> str:
    if not gpu.get("present"):
        return "CPU_ONLY"
    vram = max(g["vram_total_gb"] for g in gpu["gpus"])
    return (
        "NVIDIA_LOW_VRAM"
        if vram < 6
        else "NVIDIA_STANDARD" if vram < 12 else "NVIDIA_HIGH_VRAM" if vram < 24 else "GPU_ADVANCED"
    )


def chosen(settings: Settings) -> str:
    """The profile chosen on the Hardware page (saved in the database), else HARDWARE_PROFILE from .env."""
    try:
        from . import vault

        ui = vault.get_value(settings, "HARDWARE_PROFILE_UI").strip().upper()
    except Exception:  # noqa: BLE001 - database not ready
        ui = ""
    want = canonical(ui or settings.hardware_profile)
    return want if want in NAMES else "AUTO"


def choose(settings: Settings, name: str) -> None:
    from . import vault

    name = canonical(name)
    if name not in NAMES:
        raise ValueError(
            f"unknown hardware profile {name!r}; choose one of {', '.join(NAMES)}"
        )
    vault.set_value(settings, "HARDWARE_PROFILE_UI", name, secret=False)


def ai_gpu(settings: Settings) -> dict:
    """The GPU that AI work can use. Normally the one this process sees. Inside a container without GPU access it is the
    card of the Windows host, because ComfyUI, the image service and Ollama then run there (``source`` = "windows")."""
    here = nvidia()
    if here["present"] or not docker_gpu()["in_docker"]:
        return here | {"source": "here" if here["present"] else ""}
    host = host_snapshot(settings)
    gpus = [{"name": g.get("name"), "vram_total_gb": round(float(g.get("vram_total_mb") or 0) / 1024, 2), "driver": g.get("driver")}
            for g in (host.get("nvidia") or []) if host.get("available") and g.get("name") and g.get("vram_total_mb")]
    return {"present": True, "gpus": gpus, "reason": "", "source": "windows"} if gpus else here | {"source": ""}


def execution_mode(settings: Settings) -> str:
    """native-gpu | docker-gpu | hybrid (containers on the CPU, GPU AI as Windows programs) | cpu."""
    if settings.gpu_enabled in ("FALSE", "0", "NO", "OFF"):
        return "cpu"
    source = ai_gpu(settings)["source"]
    if source == "here":
        return "docker-gpu" if docker_gpu()["in_docker"] else "native-gpu"
    return "hybrid" if source == "windows" else "cpu"


def profile(settings: Settings) -> dict:
    """The active profile: the configured one, or AUTO's choice. A GPU profile without a usable GPU falls back to CPU."""
    gpu = ai_gpu(settings)
    want = chosen(settings)
    notes = []
    if settings.gpu_enabled in ("FALSE", "0", "NO", "OFF"):
        name, reason = "CPU_ONLY", "GPU_ENABLED=false"
    elif want == "AUTO":
        name, reason = auto_profile(gpu), "automatic: " + (
            f"{gpu['gpus'][0]['name']} detected" if gpu["present"] else gpu["reason"]
        )
    else:
        name, reason = want, f"chosen profile {want}"
    if name != "CPU_ONLY" and not gpu["present"]:
        notes.append(
            f"{name} was requested but no NVIDIA GPU is visible ({gpu['reason']}); "
            + (
                "using CPU_ONLY."
                if settings.cpu_fallback
                else "CPU fallback is off: GPU tasks will fail."
            )
        )
        if settings.cpu_fallback:
            name = "CPU_ONLY"
    if name != "CPU_ONLY" and gpu.get("source") == "windows":
        notes.append("This GPU is used by the AI services on Windows; work inside the containers uses the CPU.")
    return {
        "name": name,
        "requested": want,
        "reason": reason,
        "notes": notes,
    } | PROFILES[name]


def image_size(settings: Settings, aspect: str = "9:16") -> tuple[int, int]:
    """Native AI image size for the profile (the final export is scaled up separately)."""
    sizes = profile(settings)["image_sizes"]
    want = {"9:16": 0.5625, "4:5": 0.8, "1:1": 1.0, "16:9": 1.778}.get(aspect, 0.5625)
    w, h = min(sizes, key=lambda s: abs(s[0] / s[1] - want))
    return int(w), int(h)


# ------------------------------------------------------------------ report + benchmarks
def _bench_path(settings: Settings) -> Path:
    d = settings.data_dir / "hardware"
    d.mkdir(parents=True, exist_ok=True)
    return d / "benchmarks.jsonl"


def record_benchmark(
    settings: Settings, task: str, seconds: float, **info: object
) -> dict:
    row = {
        "at": time.time(),
        "task": task,
        "seconds": round(seconds, 2),
        "profile": profile(settings)["name"],
        "host": platform.node(),
        "fp": hardware_changes(settings)["id"],
    } | info
    with _bench_path(settings).open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    return row


def benchmarks(settings: Settings, limit: int = 200) -> list[dict]:
    p = _bench_path(settings)
    if not p.exists():
        return []
    rows = []
    for line in p.read_text(encoding="utf-8").splitlines()[-limit:]:
        try:
            rows.append(json.loads(line))
        except ValueError:
            continue
    return rows


def encode_speeds(settings: Settings) -> dict[str, float]:
    """Latest measured real-time factor per encoder on *this* hardware: rows carry the hardware fingerprint, so results
    from another PC or from before an upgrade are ignored (old rows without one fall back to the host name)."""
    out: dict[str, float] = {}
    host, fp = platform.node(), hardware_changes(settings)["id"]
    for row in benchmarks(settings, limit=500):
        task = str(row.get("task", ""))
        same = row.get("fp") == fp if row.get("fp") else row.get("host") == host
        if same and task.startswith("encode_") and row.get("realtime_x"):
            out[task.removeprefix("encode_")] = float(row["realtime_x"])  # type: ignore[arg-type]
    return out


def benchmark_encode(settings: Settings, seconds: int = 5) -> list[dict]:
    """Measured encode speed of a 1080x1920 test pattern with libx264 and (if working) h264_nvenc."""
    ff = shutil.which("ffmpeg") or "ffmpeg"
    out = []
    encs = ["libx264"] + (["h264_nvenc"] if nvenc(settings)["working"] else [])
    for enc in encs:
        extra = (
            ["-preset", "veryfast", "-crf", "21"]
            if enc == "libx264"
            else ["-preset", "p5", "-cq", "23"]
        )
        t = time.monotonic()
        code, msg = _run(
            [
                ff,
                "-hide_banner",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                f"testsrc2=size=1080x1920:rate=30:duration={seconds}",
                "-c:v",
                enc,
                *extra,
                "-pix_fmt",
                "yuv420p",
                "-f",
                "null",
                "-",
            ],
            timeout=600,
        )
        dt = time.monotonic() - t
        if code == 0:
            out.append(
                record_benchmark(
                    settings,
                    f"encode_{enc}",
                    dt,
                    video_seconds=seconds,
                    realtime_x=round(seconds / dt, 2),
                )
            )
        else:
            out.append({"task": f"encode_{enc}", "error": msg.strip()[-200:]})
    return out


def benchmark_ollama(settings: Settings) -> dict:
    """Measured text speed of the configured Ollama model (64 tokens, inside the heavy-AI lock)."""
    import httpx

    from .heavy import heavy

    body = {
        "model": settings.ollama_model,
        "prompt": "Write two sentences about a quiet temple in the jungle.",
        "stream": False,
        "options": {"num_predict": 64, "temperature": 0.2},
    }
    try:
        with heavy(settings, "benchmark: Ollama", timeout=600, uses=f"ollama:{settings.ollama_url}"):
            t = time.monotonic()
            r = httpx.post(
                settings.ollama_url + "/api/generate", json=body, timeout=600
            )
            r.raise_for_status()
            d = r.json()
        dt = time.monotonic() - t
    except Exception as e:  # noqa: BLE001 - report, do not crash the benchmark
        return {"task": "ollama_generate", "error": str(e)[:200]}
    tokens = int(d.get("eval_count") or 0)
    tps = tokens / (int(d.get("eval_duration") or 1) / 1e9) if tokens else 0.0
    return record_benchmark(
        settings,
        "ollama_generate",
        dt,
        model=settings.ollama_model,
        tokens=tokens,
        tokens_per_s=round(tps, 1),
        load_s=round(int(d.get("load_duration") or 0) / 1e9, 1),
        per_unit_s=round(1 / tps, 4) if tps else None,
    )


def capacity(settings: Settings) -> dict:
    """Production capacity from measured benchmarks only (no guesses)."""
    rows = benchmarks(settings)
    by: dict[str, list[float]] = {}
    for r in rows:
        if r.get("per_unit_s"):
            by.setdefault(r["task"], []).append(float(r["per_unit_s"]))
    return {
        k: {"median_s": sorted(v)[len(v) // 2], "samples": len(v)}
        for k, v in by.items()
    }


def report(settings: Settings, deep: bool = False) -> dict:
    """Everything the Hardware dashboard shows. ``deep`` adds the CUDA test (slow the first time)."""
    from . import heavy

    gpu = nvidia()
    r = {
        "cpu": cpu(),
        "memory": memory(),
        "gpu": gpu,
        "disk": disk(settings),
        "profile": profile(settings),
        "execution": execution_mode(settings),
        "nvenc": nvenc(settings),
        "encoder": encoder(settings),
        "docker": docker_gpu() | {"container": container_limits()},
        "host": host_snapshot(settings),
        "hardware_id": hardware_changes(settings),
        "memory_headroom_gb": memory_headroom_gb(),
        "checked_at": time.time(),
        "heavy_task": heavy.holder(settings),
        "ai_queue": heavy.queue(settings),
        "profiles": list(NAMES),
        "benchmarks": benchmarks(settings, 20),
        "capacity": capacity(settings),
        "settings": {
            "hardware_profile": settings.hardware_profile,
            "gpu_enabled": settings.gpu_enabled,
            "nvenc_enabled": settings.nvenc_enabled,
            "cpu_fallback": settings.cpu_fallback,
            "min_free_disk_gb": settings.min_free_disk_gb,
        },
    }
    r["cuda"] = (
        torch_cuda() if deep else _cache.get("torch_cuda", (0, {"tested": False}))[1]
    )
    r["gpu_verified"] = bool(isinstance(r["cuda"], dict) and r["cuda"].get("available"))
    return r
