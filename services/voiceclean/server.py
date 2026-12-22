"""AI Voice Cleaner service (optional, local, free models only).

* Demucs ``htdemucs`` (MIT): separates the voice from background music (two stems: vocals / the rest).
* Silero VAD 6 (MIT, model inside the wheel): speech segments.
* DeepFilterNet3 (MIT/Apache-2.0, standalone ``deep-filter`` binary): speech enhancement / noise removal.
* Speaker changes: SpeechBrain ECAPA-TDNN speaker embeddings (Apache-2.0) + agglomerative clustering; median voice
  pitch as a fallback. Approximate grouping, not a full diarization system: overlapping speech is not detected.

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


def _cores() -> int:
    """CPU cores this container may really use. More threads than that fight each other: with 8 threads on 4 cores VoxCPM2 was
    4 times slower (measured)."""
    n = os.cpu_count() or 2
    try:
        quota, period = Path("/sys/fs/cgroup/cpu.max").read_text().split()[:2]
        return n if quota == "max" else max(1, min(n, int(quota) // int(period)))
    except (OSError, ValueError):
        return n


DATA = Path(os.getenv("VOICECLEAN_DATA", "/data")).resolve()
WORK = (DATA / "voiceclean").resolve()
os.environ.setdefault("TORCH_HOME", str(DATA / "models" / "torch"))
ALLOW_DOWNLOAD = os.getenv("VOICECLEAN_ALLOW_DOWNLOAD", "false").lower() in (
    "1",
    "true",
    "yes",
)
IDLE_UNLOAD = float(os.getenv("VOICECLEAN_IDLE_UNLOAD", "300") or 300)
DEVICE_PREF = (os.getenv("VOICECLEAN_DEVICE", "AUTO") or "AUTO").upper()
THREADS = int(os.getenv("VOICECLEAN_THREADS", "0") or 0) or _cores()
DEMUCS_MODEL = os.getenv("VOICECLEAN_DEMUCS_MODEL", "htdemucs")
# speaker embeddings (Apache-2.0, ~85 MB, owner-approved 2026-12-08); empty = pitch grouping only
SPEAKER_MODEL = os.getenv(
    "VOICECLEAN_SPEAKER_MODEL", "speechbrain/spkrec-ecapa-voxceleb"
)
SPEAKER_DIR = Path(
    os.getenv(
        "VOICECLEAN_SPEAKER_DIR", "/data/models/speechbrain/spkrec-ecapa-voxceleb"
    )
)
# average-linkage cosine distance between voice groups. Calibrated 2026-12-08 on 8 test recordings: one voice merged at
# <= 0.40 (short 1-2 s English segments), two similar male voices split at 0.53, Khmer vs English voices at 0.87.
ECAPA_THRESHOLD = float(os.getenv("VOICECLEAN_SPEAKER_THRESHOLD", "0.45"))
DF_BIN = os.getenv("VOICECLEAN_DEEPFILTER", "/usr/local/bin/deep-filter")
if THREADS:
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
    return "cpu", "no CUDA device visible" + (
        " (VOICECLEAN_DEVICE=CUDA requested)" if DEVICE_PREF == "CUDA" else ""
    )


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
    th = (
        Path(os.environ.get("TORCH_HOME", "/data/models/torch")) / "hub" / "checkpoints"
    )
    hf = (
        Path(os.environ.get("HF_HOME", str(Path.home() / ".cache" / "huggingface")))
        / "hub"
    )
    found = sorted(x.name for x in th.glob("*.th")) if th.is_dir() else []
    found += sorted(
        f"hf:{x.name.removeprefix('models--')}"
        for x in hf.glob("models--*[Dd]emucs*")
        if any(x.glob("snapshots/*/*"))
    )
    return found


def _deepfilter_version() -> str:
    try:
        return subprocess.run(
            [DF_BIN, "--version"], capture_output=True, text=True, timeout=20
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def _demucs():  # type: ignore[no-untyped-def]
    if "demucs" not in _models:
        if not _demucs_checkpoints() and not ALLOW_DOWNLOAD:
            raise HTTPException(
                409,
                "Demucs weights are not downloaded (set VOICECLEAN_ALLOW_DOWNLOAD=true once; ~80 MB, MIT)",
            )
        from demucs.pretrained import get_model

        m = get_model(DEMUCS_MODEL)
        m.eval()
        _models["demucs"] = m.to(device()[0])
    return _models["demucs"]


def _speaker_model_present() -> bool:
    if not SPEAKER_MODEL:
        return False
    hf = (
        Path(os.environ.get("HF_HOME", str(Path.home() / ".cache" / "huggingface")))
        / "hub"
    )
    return any(
        (hf / f"models--{SPEAKER_MODEL.replace('/', '--')}").glob(
            "snapshots/*/embedding_model.ckpt"
        )
    )


def _ecapa():  # type: ignore[no-untyped-def]
    """SpeechBrain ECAPA-TDNN speaker encoder, or None when it is not installed/allowed (pitch grouping is used then)."""
    if "ecapa" not in _models:
        if not SPEAKER_MODEL or (not _speaker_model_present() and not ALLOW_DOWNLOAD):
            return None
        try:
            from speechbrain.inference.speaker import EncoderClassifier
            from speechbrain.utils.fetching import LocalStrategy
        except ImportError:
            return None
        _models["ecapa"] = EncoderClassifier.from_hparams(
            source=SPEAKER_MODEL,
            savedir=str(SPEAKER_DIR),
            run_opts={"device": device()[0]},
            # copies (about 85 MB, once), not links: Docker VMM cannot create symlinks in a Windows folder
            local_strategy=LocalStrategy.COPY,
        )
    return _models["ecapa"]


def _silero():  # type: ignore[no-untyped-def]
    if "silero" not in _models:
        from silero_vad import load_silero_vad

        _models["silero"] = load_silero_vad()
    return _models["silero"]


def _load(path: Path, sr: int, channels: int = 1) -> np.ndarray:
    """Decode any audio with FFmpeg to float32 (channels, samples) at ``sr``."""
    raw = subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-i",
            str(path),
            "-ac",
            str(channels),
            "-ar",
            str(sr),
            "-f",
            "f32le",
            "-",
        ],
        capture_output=True,
        check=True,
        timeout=900,
    ).stdout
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
        if (
            _models
            and time.time() - _last_used > IDLE_UNLOAD
            and _lock.acquire(blocking=False)
        ):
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
    return out | {
        "seconds": round(time.time() - t0, 2),
        "rss_mb": _rss_mb(),
        "peak_rss_mb": _peak_mb(),
        "vram_peak_mb": _vram_mb(),
        "device": device()[0],
    }


@app.get("/health")
def health() -> dict:
    dev, why = device()
    cks = _demucs_checkpoints()
    return {
        "status": "ok",
        "device": dev,
        "device_reason": why,
        "torch": torch.__version__,
        "cuda_available": torch.cuda.is_available(),
        "demucs": {
            "model": DEMUCS_MODEL,
            "present": bool(cks),
            "checkpoints": cks,
            "allow_download": ALLOW_DOWNLOAD,
            "loaded": "demucs" in _models,
            "license": "MIT",
        },
        "speaker_model": {
            "model": SPEAKER_MODEL,
            "present": _speaker_model_present(),
            "loaded": "ecapa" in _models,
            "license": "Apache-2.0",
            "threshold": ECAPA_THRESHOLD,
        },
        "emotion_model": {
            "model": EMOTION_MODEL,
            "present": _emotion_present(),
            "loaded": "emotion" in _models,
            "available": sorted(EMOTION_REGISTRY),
            "labels": list(EMOTION_LABELS.values()),
            "license": "Apache-2.0",
            "trained_on": "IEMOCAP (acted English speech)",
        },
        "silero_vad": {
            "present": True,
            "loaded": "silero" in _models,
            "license": "MIT",
        },
        "deepfilter": {
            "present": bool(_deepfilter_version()),
            "version": _deepfilter_version(),
            "license": "MIT/Apache-2.0",
        },
        "speakers": "approximate (ECAPA speaker embeddings when installed, else voice pitch; overlapping speech not detected)",
        "busy": _lock.locked(),
        "rss_mb": _rss_mb(),
        "idle_unload_s": IDLE_UNLOAD,
    }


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
        ts = get_speech_timestamps(
            torch.from_numpy(audio),
            _silero(),
            sampling_rate=16000,
            threshold=b.threshold,
            min_speech_duration_ms=b.min_speech_ms,
            min_silence_duration_ms=b.min_silence_ms,
            return_seconds=True,
        )
        segs = [
            {"start": round(float(t["start"]), 3), "end": round(float(t["end"]), 3)}
            for t in ts
        ]
        return {
            "segments": segs,
            "duration": round(len(audio) / 16000, 3),
            "model": "silero-vad 6",
        }

    return _run(go)


class SpeakersIn(PathIn):
    include_embeddings: bool = False
    min_seconds: float = Field(default=1.0, ge=0.2, le=3.0)  # shorter pieces take the nearest label
    segments: list[dict]
    threshold: float | None = Field(
        default=None, ge=0.05, le=1.5
    )  # None = the calibrated value of the method used
    method: str = Field(default="auto", pattern=r"^(auto|ecapa|pitch)$")


PITCH_THRESHOLD = 0.22  # natural-log pitch distance (≈ 25 %, ≈ 4 semitones); within one voice segments varied up to ~20 %


@app.post("/speakers")
def speakers(b: SpeakersIn) -> dict:
    """Group speech segments by voice. Preferred: SpeechBrain ECAPA-TDNN speaker embeddings (cosine distance, average
    linkage). Fallback: median voice pitch (separates only clearly different voices, e.g. a man and a woman).
    Both are approximate; overlapping speech is not detected. Segments under 1 s get the label of the nearest segment.
    """
    src = _path(b.path)

    def go() -> dict:
        import librosa
        import torch
        from scipy.cluster.hierarchy import fcluster, linkage

        audio = _load(src, 16000)[0]
        enc = _ecapa() if b.method in ("auto", "ecapa") else None
        if b.method == "ecapa" and enc is None:
            raise HTTPException(
                409,
                "speaker model not available (VOICECLEAN_SPEAKER_MODEL / download not allowed)",
            )
        feats, idx, pitch = [], [], {}
        for i, sg in enumerate(b.segments):
            x = audio[int(sg["start"] * 16000) : int(sg["end"] * 16000)]
            if len(x) < b.min_seconds * 16000:
                continue
            f0 = librosa.yin(
                x, fmin=60, fmax=400, sr=16000, frame_length=1024, hop_length=320
            )
            rms = librosa.feature.rms(y=x, frame_length=1024, hop_length=320)[0][
                : len(f0)
            ]
            v = f0[rms > np.percentile(rms, 40)]
            if len(v) >= 10:
                pitch[i] = round(float(np.median(v)))
            if enc is not None:
                with torch.no_grad():
                    e = (
                        enc.encode_batch(
                            torch.from_numpy(np.ascontiguousarray(x))[None]
                        )[0, 0]
                        .float()
                        .cpu()
                        .numpy()
                    )
                feats.append(e / (np.linalg.norm(e) + 1e-9))
                idx.append(i)
            elif i in pitch:
                feats.append(np.array([np.log(pitch[i])]))
                idx.append(i)
        if enc is not None:
            metric, t, method = (
                "cosine",
                b.threshold or ECAPA_THRESHOLD,
                (
                    "SpeechBrain ECAPA-TDNN speaker embeddings + clustering (approximate; overlapping speech not detected)"
                ),
            )
        else:
            metric, t, method = (
                "euclidean",
                b.threshold or PITCH_THRESHOLD,
                (
                    "voice pitch grouping (approximate): separates clearly different voices such as a man and a woman; "
                    "similar voices are not separated and overlapping speech is not detected"
                ),
            )
        labels = [0] * len(b.segments)
        heights: list[float] = []
        if len(feats) >= 2:
            link = linkage(np.array(feats), method="average", metric=metric)
            heights = [round(float(h), 3) for h in link[:, 2]]
            for k, g in zip(idx, fcluster(link, t=t, criterion="distance")):
                labels[k] = int(g) - 1
        for i in range(len(b.segments)):  # short segments: nearest analysed one in time
            if i not in idx and idx:
                labels[i] = labels[min(idx, key=lambda j: abs(j - i))]
        order: dict[int, int] = {}
        for lab in labels:
            order.setdefault(lab, len(order))
        out = [{**sg, "speaker": order[lab]} for sg, lab in zip(b.segments, labels)]
        if b.include_embeddings and enc is not None:
            for index, vector in zip(idx, feats, strict=True):
                out[index]["embedding"] = vector.tolist()
        for k, hz in pitch.items():
            out[k]["pitch_hz"] = hz
        return {
            "segments": out,
            "speakers": len(order),
            "method": method,
            "threshold": t,
            "merge_heights": heights,
        }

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
            stems = apply_model(
                model,
                x,
                device=device()[0],
                split=True,
                overlap=0.25,
                shifts=b.shifts,
                progress=False,
            )[0]
        stems = (stems * std + mean).cpu()
        vi = model.sources.index("vocals")
        vocals = stems[vi]
        rest = stems.sum(0) - vocals
        sf.write(out_v, vocals.T.numpy(), sr, subtype="FLOAT")
        sf.write(out_r, rest.T.numpy(), sr, subtype="FLOAT")
        return {
            "sample_rate": sr,
            "model": DEMUCS_MODEL,
            "sources": list(model.sources),
            "vocals_db": _db(vocals.numpy()),
            "rest_db": _db(rest.numpy()),
            "input_db": _db(wav.numpy()),
        }

    return _run(go)


class DenoiseIn(PathIn):
    out: str
    atten_lim_db: float | None = Field(
        default=None, ge=0, le=100
    )  # limit the noise reduction (keeps more natural voice)
    post_filter: bool = False


@app.post("/denoise")
def denoise(b: DenoiseIn) -> dict:
    src, out = _path(b.path), _path(b.out, False)

    def go() -> dict:
        with tempfile.TemporaryDirectory(dir=WORK) as td:
            inp = Path(td) / "in.wav"
            subprocess.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-y",
                    "-i",
                    str(src),
                    "-ac",
                    "1",
                    "-ar",
                    "48000",
                    "-c:a",
                    "pcm_s16le",
                    str(inp),
                ],
                check=True,
                timeout=600,
            )
            cmd = [
                DF_BIN,
                "-D",
                "-o",
                td + "/out",
            ]  # -D: compensate model delay (stays aligned with the original)
            if b.atten_lim_db is not None:
                cmd += ["--atten-lim-db", str(b.atten_lim_db)]
            if b.post_filter:
                cmd += ["--pf"]
            r = subprocess.run(
                [*cmd, str(inp)], capture_output=True, text=True, timeout=1800
            )
            res = Path(td) / "out" / "in.wav"
            if r.returncode != 0 or not res.is_file():
                raise HTTPException(
                    500, f"deep-filter failed: {(r.stderr or r.stdout)[-300:]}"
                )
            res.replace(out)
        return {
            "model": "DeepFilterNet3 (" + _deepfilter_version() + ")",
            "sample_rate": 48000,
        }

    return _run(go)


# ------------------------------------------------------------------ emotion recognition (modular)
# Registry: add better models here later. Each entry: loader -> (predict(x16k) -> {label: prob}), info.
# speechbrain-iemocap: SpeechBrain wav2vec2 IEMOCAP (Apache-2.0, 378 MB, owner-approved 2026-12-08). Rebuilt here from
# its checkpoint with plain `transformers` (same input/output layer norms and mean pooling as SpeechBrain's wrapper),
# so no code from the model repository is executed and the full facebook/wav2vec2-base weights are not downloaded
# (only its 2 KB config.json). Labels: neutral, angry, happy, sad. Trained on acted English speech (IEMOCAP).
EMOTION_MODEL = os.getenv("VOICECLEAN_EMOTION_MODEL", "speechbrain-iemocap")
EMOTION_REPO = "speechbrain/emotion-recognition-wav2vec2-IEMOCAP"
EMOTION_LABELS = {"neu": "neutral", "ang": "angry", "hap": "happy", "sad": "sad"}


def _hf_file(repo: str, name: str) -> str:
    from huggingface_hub import hf_hub_download

    try:
        return hf_hub_download(repo, name, local_files_only=True)
    except Exception:  # noqa: BLE001 - not cached yet
        if not ALLOW_DOWNLOAD:
            raise HTTPException(
                409,
                f"{repo}/{name} is not downloaded (VOICECLEAN_ALLOW_DOWNLOAD=false)",
            ) from None
        return hf_hub_download(repo, name)


def _emotion_present() -> bool:
    hf = (
        Path(os.environ.get("HF_HOME", str(Path.home() / ".cache" / "huggingface")))
        / "hub"
    )
    return any(
        (hf / f"models--{EMOTION_REPO.replace('/', '--')}").glob(
            "snapshots/*/wav2vec2.ckpt"
        )
    )


def _iemocap():  # type: ignore[no-untyped-def]
    if "emotion" not in _models:
        import torch.nn.functional as F  # noqa: N812
        from transformers import Wav2Vec2Config, Wav2Vec2Model

        cfg = Wav2Vec2Config.from_json_file(
            _hf_file("facebook/wav2vec2-base", "config.json")
        )
        enc = Wav2Vec2Model(cfg)
        sd = torch.load(
            _hf_file(EMOTION_REPO, "wav2vec2.ckpt"),
            map_location="cpu",
            weights_only=True,
        )
        sd = {k.removeprefix("model."): v for k, v in sd.items()}
        missing, unexpected = enc.load_state_dict(sd, strict=False)
        bad = [k for k in missing if not k.startswith("masked_spec_embed")]
        if bad:
            raise HTTPException(
                500,
                f"emotion checkpoint does not match wav2vec2-base ({len(bad)} missing weights, e.g. {bad[:2]})",
            )
        head = torch.load(
            _hf_file(EMOTION_REPO, "model.ckpt"), map_location="cpu", weights_only=True
        )
        w = next(
            v for k, v in head.items() if k.endswith("w.weight")
        )  # Linear 768 -> 4, no bias
        order = []
        for line in (
            Path(_hf_file(EMOTION_REPO, "label_encoder.txt"))
            .read_text(encoding="utf-8")
            .splitlines()
        ):
            if (
                "=>" in line
                and line.strip().startswith("'")
                and "starting_index" not in line
            ):
                lab, idx = line.split("=>")
                order.append((int(idx), lab.strip().strip("'")))
        labels = [EMOTION_LABELS.get(lab, lab) for _, lab in sorted(order)]
        dev = device()[0]
        enc = enc.to(dev).eval()
        w = w.to(dev)

        def predict(x: np.ndarray) -> dict[str, float]:
            with torch.no_grad():
                t = torch.from_numpy(np.ascontiguousarray(x, dtype=np.float32))[
                    None
                ].to(dev)
                t = F.layer_norm(t, t.shape[1:])  # feature extractor do_normalize=True
                h = enc(t).last_hidden_state
                h = F.layer_norm(h, h.shape[-1:])  # output_norm=True
                p = torch.softmax(h.mean(dim=1) @ w.T, dim=-1)[0].cpu().numpy()
            return {lab: round(float(v), 4) for lab, v in zip(labels, p)}

        _models["emotion"] = predict
    return _models["emotion"]


EMOTION_REGISTRY = {
    "speechbrain-iemocap": {
        "load": _iemocap,
        "labels": list(EMOTION_LABELS.values()),
        "license": "Apache-2.0",
        "trained_on": "IEMOCAP (acted English speech)",
        "size_mb": 378,
        "present": _emotion_present,
    }
}


class EmotionIn(PathIn):
    segments: list[dict]
    model: str = ""


@app.post("/emotion")
def emotion(b: EmotionIn) -> dict:
    """Per-segment emotion scores (model softmax, not calibrated for this audio). Segments < 1 s are skipped; long
    segments are scored in 8 s windows and averaged (the model saw utterance-length clips).
    """
    name = b.model or EMOTION_MODEL
    if name not in EMOTION_REGISTRY:
        raise HTTPException(
            400, f"unknown emotion model {name}; available: {sorted(EMOTION_REGISTRY)}"
        )
    src = _path(b.path)

    def go() -> dict:
        predict = EMOTION_REGISTRY[name]["load"]()
        audio = _load(src, 16000)[0]
        out = []
        for sg in b.segments:
            x = audio[int(sg["start"] * 16000) : int(sg["end"] * 16000)]
            if len(x) < 16000:
                continue
            wins = [x[i : i + 8 * 16000] for i in range(0, len(x), 8 * 16000)]
            wins = [w for w in wins if len(w) >= 16000] or [x]
            ps = [predict(w) for w in wins]
            avg = {k: round(float(np.mean([p[k] for p in ps])), 4) for k in ps[0]}
            out.append({"start": sg["start"], "end": sg["end"], "scores": avg})
        info = {
            k: v
            for k, v in EMOTION_REGISTRY[name].items()
            if k not in ("load", "present")
        }
        return {"model": name, "info": info, "segments": out}

    return _run(go)


# ------------------------------------------------------------------ acoustic voice analysis
class AnalyzeIn(PathIn):
    segments: list[dict]


def _semitones(f0: np.ndarray, ref: float) -> np.ndarray:
    return 12 * np.log2(f0 / ref)


@app.post("/analyze")
def analyze(b: AnalyzeIn) -> dict:
    """Measured voice characteristics over the given speech segments (librosa, ISC licence). Estimates are labelled."""
    src = _path(b.path)

    def go() -> dict:
        import librosa

        sr = 16000
        audio = _load(src, sr)[0]
        hop = 160  # 10 ms
        f0_all, voiced_frames, frames, onsets, flat, hfr, harm, segs_db = (
            [],
            0,
            0,
            0,
            [],
            [],
            [],
            [],
        )
        speech_s = 0.0
        ends = []  # pitch movement at the end of each segment (intonation)
        for sg in b.segments:
            x = audio[int(sg["start"] * sr) : int(sg["end"] * sr)]
            if len(x) < sr // 2:
                continue
            speech_s += len(x) / sr
            f0, vflag, _ = librosa.pyin(
                x, fmin=60, fmax=500, sr=sr, frame_length=1024, hop_length=hop
            )
            v = f0[vflag & ~np.isnan(f0)]
            frames += len(f0)
            voiced_frames += len(v)
            f0_all.append(v)
            if len(v) >= 20:
                tail = v[-20:]
                ends.append(
                    float(12 * np.log2(np.median(tail[-8:]) / np.median(tail[:8])))
                )
            env = librosa.onset.onset_strength(y=x, sr=sr, hop_length=hop)
            onsets += len(
                librosa.onset.onset_detect(
                    onset_envelope=env, sr=sr, hop_length=hop, wait=8
                )
            )  # >= 80 ms apart
            S = np.abs(librosa.stft(x, n_fft=1024, hop_length=hop)) ** 2
            loud = S.sum(axis=0) > np.percentile(S.sum(axis=0), 50)
            flat.append(
                float(np.mean(librosa.feature.spectral_flatness(S=np.sqrt(S))[0][loud]))
                if loud.any()
                else 0.0
            )
            freqs = librosa.fft_frequencies(sr=sr, n_fft=1024)
            hfr.append(
                float(
                    10
                    * np.log10(
                        (S[freqs >= 2000][:, loud].sum() + 1e-12)
                        / (S[(freqs >= 100) & (freqs < 1000)][:, loud].sum() + 1e-12)
                    )
                )
            )
            h, p = librosa.effects.hpss(x)
            harm.append(
                float(10 * np.log10((np.sum(h**2) + 1e-12) / (np.sum(p**2) + 1e-12)))
            )
            segs_db.append(_db(x))
        f0 = np.concatenate(f0_all) if f0_all else np.array([])
        total = len(audio) / sr
        pauses = []
        segs = sorted(b.segments, key=lambda s: s["start"])
        for a, c in zip(segs, segs[1:]):
            gap = c["start"] - a["end"]
            if gap > 0.15:
                pauses.append(gap)
        res: dict = {"speech_seconds": round(speech_s, 2), "duration": round(total, 2)}
        if len(f0) >= 20:
            med = float(np.median(f0))
            st = _semitones(f0, med)
            res |= {
                "f0_median_hz": round(med, 1),
                "f0_p10_hz": round(float(np.percentile(f0, 10)), 1),
                "f0_p90_hz": round(float(np.percentile(f0, 90)), 1),
                "pitch_range_semitones": round(
                    float(np.percentile(st, 90) - np.percentile(st, 10)), 2
                ),
                "pitch_variation_semitones": round(float(np.std(st)), 2),
            }
        res["voiced_fraction"] = round(voiced_frames / frames, 3) if frames else None
        res["onset_rate_per_s"] = (
            round(onsets / speech_s, 2) if speech_s else None
        )  # syllable-like peaks (estimate)
        res["pause_count"] = len(pauses)
        res["pause_mean_s"] = round(float(np.mean(pauses)), 2) if pauses else 0.0
        res["pause_ratio"] = (
            round(max(0.0, total - speech_s) / total, 3) if total else None
        )
        res["pauses_per_min"] = (
            round(len(pauses) / (speech_s / 60), 1) if speech_s else None
        )
        res["loudness_db"] = round(float(np.mean(segs_db)), 1) if segs_db else None
        res["loudness_spread_db"] = (
            round(float(np.std(segs_db)), 1) if len(segs_db) > 1 else 0.0
        )
        res["spectral_flatness"] = (
            round(float(np.mean(flat)), 4) if flat else None
        )  # high + low voicing: whisper/breathy
        res["high_low_energy_db"] = (
            round(float(np.mean(hfr)), 1) if hfr else None
        )  # vocal effort proxy (higher = more effort)
        res["harmonic_ratio_db"] = (
            round(float(np.mean(harm)), 1) if harm else None
        )  # lower = breathier/noisier (proxy)
        if ends:
            res["phrase_end_rising"] = round(sum(e > 1 for e in ends) / len(ends), 2)
            res["phrase_end_falling"] = round(sum(e < -1 for e in ends) / len(ends), 2)
        res["method"] = (
            "librosa pYIN pitch, onset peaks, STFT energy ratios, HPSS (estimates, not a trained style classifier)"
        )
        return res

    return _run(go)


class SimilarityIn(BaseModel):
    a: str
    b: str


@app.post("/similarity")
def similarity(b: SimilarityIn) -> dict:
    """Speaker similarity of two files: cosine similarity of ECAPA embeddings (1 = same embedding)."""
    pa, pb = _path(b.a), _path(b.b)

    def go() -> dict:
        enc = _ecapa()
        if enc is None:
            raise HTTPException(409, "speaker model not available")
        embs = []
        for p in (pa, pb):
            x = _load(p, 16000)[0]
            with torch.no_grad():
                e = (
                    enc.encode_batch(torch.from_numpy(np.ascontiguousarray(x))[None])[
                        0, 0
                    ]
                    .float()
                    .cpu()
                    .numpy()
                )
            embs.append(e / (np.linalg.norm(e) + 1e-9))
        return {"cosine": round(float(embs[0] @ embs[1]), 4), "model": SPEAKER_MODEL}

    return _run(go)
