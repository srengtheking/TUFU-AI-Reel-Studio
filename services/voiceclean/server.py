"""AI Voice Cleaner service (optional, local, free models only).

* Demucs ``htdemucs`` (MIT): separates the voice from background music (two stems: vocals / the rest).
* Silero VAD 6 (MIT, model inside the wheel): speech segments.
* DeepFilterNet3 (MIT/Apache-2.0, standalone ``deep-filter`` binary): speech enhancement / noise removal.
* Speaker changes: median voice pitch per speech segment + agglomerative clustering. This is an *approximate*,
  conservative grouping, not a diarization model: similar voices and overlapping speech are not detected.

Files are exchanged through the shared data volume (``/data/voiceclean`` only), never by URL. One request runs at a
time; models are loaded on first use and unloaded after ``VOICECLEAN_IDLE_UNLOAD`` seconds or on ``/unload`` (the
studio unloads this service before VoxCPM2 runs, so the two never hold RAM together). Demucs weights are only
downloaded when ``VOICECLEAN_ALLOW_DOWNLOAD=true`` (owner-approved)."""

from __future__ import annotations

import gc
import os
import resource
import subprocess
import tempfile
import threading
import time
from pathlib import Path

import numpy as np
import soundfile as sf
import torch
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

DATA = Path(os.getenv("VOICECLEAN_DATA", "/data")).resolve()
WORK = (DATA / "voiceclean").resolve()
os.environ.setdefault("TORCH_HOME", str(DATA / "models" / "torch"))
ALLOW_DOWNLOAD = os.getenv("VOICECLEAN_ALLOW_DOWNLOAD", "false").lower() in ("1", "true", "yes")
IDLE_UNLOAD = float(os.getenv("VOICECLEAN_IDLE_UNLOAD", "300") or 300)
DEVICE_PREF = (os.getenv("VOICECLEAN_DEVICE", "AUTO") or "AUTO").upper()
THREADS = int(os.getenv("VOICECLEAN_THREADS", "0") or 0)
DEMUCS_MODEL = os.getenv("VOICECLEAN_DEMUCS_MODEL", "htdemucs")
DF_BIN = os.getenv("VOICECLEAN_DEEPFILTER", "/usr/local/bin/deep-filter")
if THREADS > 0:
    torch.set_num_threads(THREADS)

app = FastAPI(title="TUFU voice cleaner")
_lock = threading.Lock()
_models: dict[str, object] = {}
_last_used = time.time()


def _rss_mb() -> float:
    try:
        with open("/proc/self/status") as f:
            for line in f:
                if line.startswith("VmRSS:"):
                    return round(int(line.split()[1]) / 1024, 1)
    except OSError:
        pass
    return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)


def _peak_mb() -> float:
    return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)


def device() -> tuple[str, str]:
    cuda = torch.cuda.is_available()
    if DEVICE_PREF == "CPU":
        return "cpu", "VOICECLEAN_DEVICE=CPU"
    if cuda:
        return "cuda", f"CUDA available ({torch.cuda.get_device_name(0)})"
    return "cpu", "no CUDA device visible" + (" (VOICECLEAN_DEVICE=CUDA requested)" if DEVICE_PREF == "CUDA" else "")


def _vram_mb() -> float | None:
    if torch.cuda.is_available():
        return round(torch.cuda.max_memory_allocated() / 2**20, 1)
    return None


def _path(p: str, must_exist: bool = True) -> Path:
    q = (DATA / p).resolve() if not os.path.isabs(p) else Path(p).resolve()
    if not q.is_relative_to(WORK):
        raise HTTPException(400, "paths must be inside the voiceclean work folder")
    if must_exist and not q.is_file():
        raise HTTPException(404, f"{p} not found")
    if not must_exist:
        q.parent.mkdir(parents=True, exist_ok=True)
    return q


def _demucs_checkpoints() -> list[str]:
    """Downloaded Demucs weights: demucs 4.1 fetches them through the Hugging Face cache (HF_HOME), older releases
    through torch.hub (TORCH_HOME)."""
    th = Path(os.environ.get("TORCH_HOME", "/data/models/torch")) / "hub" / "checkpoints"
    hf = Path(os.environ.get("HF_HOME", str(Path.home() / ".cache" / "huggingface"))) / "hub"
    found = sorted(x.name for x in th.glob("*.th")) if th.is_dir() else []
    found += sorted(f"hf:{x.name.removeprefix('models--')}" for x in hf.glob("models--*[Dd]emucs*") if any(x.glob("snapshots/*/*")))
    return found


def _deepfilter_version() -> str:
    try:
        return subprocess.run([DF_BIN, "--version"], capture_output=True, text=True, timeout=20).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def _demucs():  # type: ignore[no-untyped-def]
    if "demucs" not in _models:
        if not _demucs_checkpoints() and not ALLOW_DOWNLOAD:
            raise HTTPException(409, "Demucs weights are not downloaded (set VOICECLEAN_ALLOW_DOWNLOAD=true once; ~80 MB, MIT)")
        from demucs.pretrained import get_model

        m = get_model(DEMUCS_MODEL)
        m.eval()
        _models["demucs"] = m.to(device()[0])
    return _models["demucs"]


def _silero():  # type: ignore[no-untyped-def]
    if "silero" not in _models:
        from silero_vad import load_silero_vad

        _models["silero"] = load_silero_vad()
    return _models["silero"]


def _load(path: Path, sr: int, channels: int = 1) -> np.ndarray:
    """Decode any audio with FFmpeg to float32 (channels, samples) at ``sr``."""
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-ac", str(channels), "-ar", str(sr), "-f", "f32le", "-"],
                         capture_output=True, check=True, timeout=900).stdout
    return np.frombuffer(raw, dtype=np.float32).reshape(-1, channels).T.copy()


def _db(x: np.ndarray) -> float:
    r = float(np.sqrt(np.mean(np.square(x, dtype=np.float64)))) if x.size else 0.0
    return round(20 * np.log10(r), 1) if r > 1e-9 else -120.0


def _unload() -> list[str]:
    names = list(_models)
    _models.clear()
    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()
    try:  # give freed heap memory back to the system (glibc keeps it otherwise; measured 1.35 GB held after unload)
        import ctypes

        ctypes.CDLL("libc.so.6").malloc_trim(0)
    except (OSError, AttributeError):
        pass
    return names


def _idle_loop() -> None:
    while True:
        time.sleep(15)
        if _models and time.time() - _last_used > IDLE_UNLOAD and _lock.acquire(blocking=False):
            try:
                _unload()
            finally:
                _lock.release()


threading.Thread(target=_idle_loop, daemon=True).start()


def _run(fn):  # type: ignore[no-untyped-def]
    """One request at a time; measure wall time, RSS and VRAM."""
    global _last_used
    if not _lock.acquire(timeout=1800):
        raise HTTPException(503, "busy")
    t0 = time.time()
    if torch.cuda.is_available():
        torch.cuda.reset_peak_memory_stats()
    try:
        out = fn()
    finally:
        _last_used = time.time()
        _lock.release()
    return out | {"seconds": round(time.time() - t0, 2), "rss_mb": _rss_mb(), "peak_rss_mb": _peak_mb(), "vram_peak_mb": _vram_mb(),
                  "device": device()[0]}


@app.get("/health")
def health() -> dict:
    dev, why = device()
    cks = _demucs_checkpoints()
    return {"status": "ok", "device": dev, "device_reason": why, "torch": torch.__version__, "cuda_available": torch.cuda.is_available(),
            "demucs": {"model": DEMUCS_MODEL, "present": bool(cks), "checkpoints": cks, "allow_download": ALLOW_DOWNLOAD,
                       "loaded": "demucs" in _models, "license": "MIT"},
            "silero_vad": {"present": True, "loaded": "silero" in _models, "license": "MIT"},
            "deepfilter": {"present": bool(_deepfilter_version()), "version": _deepfilter_version(), "license": "MIT/Apache-2.0"},
            "speakers": "approximate (voice pitch grouping, not a diarization model; similar voices and overlapping speech not detected)",
            "busy": _lock.locked(), "rss_mb": _rss_mb(), "idle_unload_s": IDLE_UNLOAD}


@app.post("/unload")
def unload() -> dict:
    with _lock:
        return {"unloaded": _unload()}


class PathIn(BaseModel):
    path: str


class VadIn(PathIn):
    min_speech_ms: int = Field(default=250, ge=50, le=5000)
    min_silence_ms: int = Field(default=300, ge=50, le=5000)
    threshold: float = Field(default=0.5, ge=0.1, le=0.95)


@app.post("/vad")
def vad(b: VadIn) -> dict:
    src = _path(b.path)

    def go() -> dict:
        from silero_vad import get_speech_timestamps

        audio = _load(src, 16000)[0]
        ts = get_speech_timestamps(torch.from_numpy(audio), _silero(), sampling_rate=16000, threshold=b.threshold,
                                   min_speech_duration_ms=b.min_speech_ms, min_silence_duration_ms=b.min_silence_ms, return_seconds=True)
        segs = [{"start": round(float(t["start"]), 3), "end": round(float(t["end"]), 3)} for t in ts]
        return {"segments": segs, "duration": round(len(audio) / 16000, 3), "model": "silero-vad 6"}

    return _run(go)


class SpeakersIn(PathIn):
    segments: list[dict]
    # average-linkage distance in natural-log pitch units; 0.22 ≈ 25 % (≈ 4 semitones) apart
    threshold: float = Field(default=0.22, ge=0.05, le=1.0)


@app.post("/speakers")
def speakers(b: SpeakersIn) -> dict:
    """Group speech segments by voice pitch (approximate, conservative). Calibrated on test recordings: within one
    voice the per-segment median pitch varied up to ~20 %, so only voices whose typical pitch differs by more than
    ~25 % (e.g. a man and a woman) are separated. Two similar voices are NOT separated, and MFCC averages were
    measured to be unreliable for this (one voice looked like up to 10 voices). Segments under 1 s get the label of
    the nearest segment."""
    src = _path(b.path)

    def go() -> dict:
        import librosa
        from scipy.cluster.hierarchy import fcluster, linkage

        audio = _load(src, 16000)[0]
        feats, idx, pitch = [], [], []
        for i, sg in enumerate(b.segments):
            x = audio[int(sg["start"] * 16000): int(sg["end"] * 16000)]
            if len(x) < 16000:
                continue
            f0 = librosa.yin(x, fmin=60, fmax=400, sr=16000, frame_length=1024, hop_length=320)
            rms = librosa.feature.rms(y=x, frame_length=1024, hop_length=320)[0][: len(f0)]
            v = f0[rms > np.percentile(rms, 40)]
            if len(v) < 10:
                continue
            hz = float(np.median(v))
            feats.append([np.log(hz)])
            pitch.append(round(hz))
            idx.append(i)
        labels = [0] * len(b.segments)
        if len(feats) >= 2:
            groups = fcluster(linkage(np.array(feats), method="average", metric="euclidean"), t=b.threshold, criterion="distance")
            for k, g in zip(idx, groups):
                labels[k] = int(g) - 1
            for i in range(len(b.segments)):  # short segments: nearest analysed one in time
                if i not in idx and idx:
                    labels[i] = labels[min(idx, key=lambda j: abs(j - i))]
        order: dict[int, int] = {}
        for lab in labels:
            order.setdefault(lab, len(order))
        out = [{**sg, "speaker": order[lab]} for sg, lab in zip(b.segments, labels)]
        for k, hz in zip(idx, pitch):
            out[k]["pitch_hz"] = hz
        return {"segments": out, "speakers": len(order),
                "method": "voice pitch grouping (approximate): separates clearly different voices such as a man and a woman; "
                          "similar voices are not separated and overlapping speech is not detected"}

    return _run(go)


class SeparateIn(PathIn):
    vocals: str
    rest: str
    shifts: int = Field(default=0, ge=0, le=4)


@app.post("/separate")
def separate(b: SeparateIn) -> dict:
    src, out_v, out_r = _path(b.path), _path(b.vocals, False), _path(b.rest, False)

    def go() -> dict:
        from demucs.apply import apply_model

        model = _demucs()
        sr = int(model.samplerate)
        wav = torch.from_numpy(_load(src, sr, 2))
        ref = wav.mean(0)
        mean, std = ref.mean(), ref.std() + 1e-8
        x = ((wav - mean) / std)[None].to(device()[0])
        with torch.inference_mode():
            stems = apply_model(model, x, device=device()[0], split=True, overlap=0.25, shifts=b.shifts, progress=False)[0]
        stems = (stems * std + mean).cpu()
        vi = model.sources.index("vocals")
        vocals = stems[vi]
        rest = stems.sum(0) - vocals
        sf.write(out_v, vocals.T.numpy(), sr, subtype="FLOAT")
        sf.write(out_r, rest.T.numpy(), sr, subtype="FLOAT")
        return {"sample_rate": sr, "model": DEMUCS_MODEL, "sources": list(model.sources), "vocals_db": _db(vocals.numpy()),
                "rest_db": _db(rest.numpy()), "input_db": _db(wav.numpy())}

    return _run(go)


class DenoiseIn(PathIn):
    out: str
    atten_lim_db: float | None = Field(default=None, ge=0, le=100)  # limit the noise reduction (keeps more natural voice)
    post_filter: bool = False


@app.post("/denoise")
def denoise(b: DenoiseIn) -> dict:
    src, out = _path(b.path), _path(b.out, False)

    def go() -> dict:
        with tempfile.TemporaryDirectory(dir=WORK) as td:
            inp = Path(td) / "in.wav"
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(src), "-ac", "1", "-ar", "48000", "-c:a", "pcm_s16le", str(inp)],
                           check=True, timeout=600)
            cmd = [DF_BIN, "-D", "-o", td + "/out"]  # -D: compensate model delay (stays aligned with the original)
            if b.atten_lim_db is not None:
                cmd += ["--atten-lim-db", str(b.atten_lim_db)]
            if b.post_filter:
                cmd += ["--pf"]
            r = subprocess.run([*cmd, str(inp)], capture_output=True, text=True, timeout=1800)
            res = Path(td) / "out" / "in.wav"
            if r.returncode != 0 or not res.is_file():
                raise HTTPException(500, f"deep-filter failed: {(r.stderr or r.stdout)[-300:]}")
            res.replace(out)
        return {"model": "DeepFilterNet3 (" + _deepfilter_version() + ")", "sample_rate": 48000}

    return _run(go)
