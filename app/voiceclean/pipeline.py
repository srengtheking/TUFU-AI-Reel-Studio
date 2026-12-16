"""AI Voice Cleaner pipeline (worker job ``voice_clean``) and the original-vs-cleaned cloning comparison
(job ``voice_clone_compare``).

Steps: validate → extract audio (the uploaded file is never changed) → speech segments → measure → separate the voice
from music (Demucs) when needed → remove noise (DeepFilterNet, or FFmpeg's FFT denoiser when the service is not
running) → measure again → pick clean single-speaker segments → trim silence → normalise → convert to the sample
rate the installed VoxCPM2 model reads → validate → save the reference to the media library.

Automatic mode skips separation / denoising when the measurements show a clean recording. Echo: no dedicated
dereverberation model is installed; DeepFilterNet attenuates some reverberation, which is reported, never claimed as
removed. Heavy work runs under the shared heavy-AI lock and VoxCPM2 is unloaded first (and vice versa), so the two
never hold RAM at the same time."""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import time
import uuid
from pathlib import Path

import numpy as np

from ..config import Settings
from ..db import session
from ..providers import ProviderError
from . import client, measure

VERSION = "vc4"
GAP_S = 0.25  # pause kept between joined speech segments
LOUDNESS = "loudnorm=I=-20:TP=-2:LRA=11"


# ------------------------------------------------------------------ records
def _row(r) -> dict:  # type: ignore[no-untyped-def]
    return dict(r) | {"options": json.loads(r["options"] or "{}"), "result": json.loads(r["result"] or "{}")}


def get(settings: Settings, cid: str) -> dict | None:
    with session(settings) as c:
        r = c.execute("SELECT * FROM voice_cleanings WHERE id=?", (cid,)).fetchone()
    return _row(r) if r else None


def for_asset(settings: Settings, asset_id: str, limit: int = 20) -> list[dict]:
    with session(settings) as c:
        rows = c.execute("SELECT * FROM voice_cleanings WHERE asset_id=? ORDER BY created_at DESC LIMIT ?", (asset_id, limit)).fetchall()
    return [_row(r) for r in rows]


def latest(settings: Settings, limit: int = 30) -> list[dict]:
    with session(settings) as c:
        rows = c.execute("SELECT * FROM voice_cleanings ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()
    return [_row(r) for r in rows]


def _save(settings: Settings, cid: str, **f: object) -> None:
    sets = ", ".join(f"{k}=?" for k in f)
    vals = [json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v for v in f.values()]
    with session(settings) as c:
        c.execute(f"UPDATE voice_cleanings SET {sets}, updated_at=? WHERE id=?", (*vals, time.time(), cid))


def defaults(settings: Settings) -> dict:
    return {"auto": settings.voice_auto_clean_enabled, "music": settings.voice_remove_background_music,
            "noise": settings.voice_remove_background_noise, "echo": settings.voice_reduce_echo.lower(),
            "trim": settings.voice_trim_silence, "normalize": settings.voice_normalize_audio}


def cache_key(asset: dict, opts: dict) -> str:
    raw = json.dumps([VERSION, asset["sha256"] or asset["id"], opts], sort_keys=True)
    return hashlib.sha256(raw.encode()).hexdigest()[:32]


def work_dir(settings: Settings, key: str) -> Path:
    d = settings.data_dir / "voiceclean" / key
    d.mkdir(parents=True, exist_ok=True)
    return d


def create(settings: Settings, asset: dict, opts: dict) -> tuple[dict, bool]:
    """A cleaning record; reuses a finished one with identical input + options (returns (row, reused))."""
    key = cache_key(asset, opts)
    with session(settings) as c:
        r = c.execute("SELECT * FROM voice_cleanings WHERE cache_key=? AND status IN ('done','unsuitable') ORDER BY created_at DESC",
                      (key,)).fetchone()
    if r and (work_dir(settings, key) / "result.json").is_file():
        return _row(r), True
    cid, now = uuid.uuid4().hex, time.time()
    with session(settings) as c:
        c.execute("INSERT INTO voice_cleanings (id, asset_id, cache_key, options, status, created_at, updated_at) VALUES (?,?,?,?,?,?,?)",
                  (cid, asset["id"], key, json.dumps(opts), "queued", now, now))
    return get(settings, cid), False  # type: ignore[return-value]


# ------------------------------------------------------------------ helpers
def model_sample_rate(settings: Settings) -> tuple[int, str]:
    """The sample rate VoxCPM2 encodes references at, read from the installed model's config."""
    cfg = settings.data_dir / "models" / "VoxCPM2" / "config.json"
    try:
        sr = int(json.loads(cfg.read_text(encoding="utf-8"))["audio_vae_config"]["sample_rate"])
        return sr, "read from the installed VoxCPM2 config.json (audio_vae_config.sample_rate)"
    except (OSError, ValueError, KeyError, TypeError):
        return 16000, "VoxCPM2 config.json not found here; 16000 Hz (the published VoxCPM2 value) used"


def _ffmpeg(args: list[object], timeout: int = 900) -> None:
    from ..media.ffmpeg import run

    run([str(a) for a in args], timeout=timeout)


def write_wav(x: np.ndarray, sr: int, out: Path, extra: list[str] | None = None, out_sr: int | None = None) -> None:
    tmp = out.with_suffix(".part.wav")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(sr), "-ac", "1", "-i", "-", *(extra or []),
                    "-ar", str(out_sr or sr), "-ac", "1", "-c:a", "pcm_s16le", str(tmp)],
                   input=x.astype(np.float32).tobytes(), check=True, capture_output=True, timeout=900)
    tmp.replace(out)


def _to48(src: Path, out: Path) -> None:
    _ffmpeg(["-y", "-i", src, "-vn", "-ac", 1, "-ar", 48000, "-c:a", "pcm_s16le", out])


def _wave_png(src: Path, out: Path) -> None:
    try:
        _ffmpeg(["-y", "-i", src, "-filter_complex", "aformat=channel_layouts=mono,showwavespic=s=900x120:colors=0x6366f1", "-frames:v", 1, out],
                timeout=120)
    except Exception:  # noqa: BLE001 - a picture is a convenience
        pass


def sample_rate(path: Path) -> int:
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries", "stream=sample_rate", "-of", "csv=p=0", str(path)],
                       capture_output=True, text=True, timeout=60)
    try:
        return int(r.stdout.strip().split(",")[0])
    except ValueError:
        return 0


def _overlap(a: dict, b: dict) -> float:
    return max(0.0, min(a["end"], b["end"]) - max(a["start"], b["start"]))


def select(segs: list[dict], x: np.ndarray, pause_db: float, *, speaker: int | None, max_s: float, min_seg: float = 1.0) -> tuple[list[dict], list[str]]:
    """Clean single-speaker segments, best measured SNR first, then back in time order. Returns (chosen, notes)."""
    notes: list[str] = []
    speakers = {s.get("speaker") for s in segs if s.get("speaker") is not None}
    if speaker is None and len(speakers) > 1:
        by: dict[int, float] = {}
        for s in segs:
            if s.get("speaker") is not None:
                by[s["speaker"]] = by.get(s["speaker"], 0) + s["end"] - s["start"]
        speaker = max(by, key=by.get)  # type: ignore[arg-type]
        notes.append(f"several voices detected: speaker {speaker + 1} (the most speech) used; choose another speaker to change it")
    cand = []
    for i, s in enumerate(segs):
        if s["end"] - s["start"] < min_seg or (speaker is not None and s.get("speaker") not in (None, speaker)):
            continue
        near = [o for j, o in enumerate(segs) if j != i and o.get("speaker") not in (None, s.get("speaker"))
                and (abs(o["start"] - s["end"]) < 0.3 or abs(s["start"] - o["end"]) < 0.3 or _overlap(o, s) > 0)]
        if near:
            continue  # possible overlapping speech at a speaker change: never in the reference
        seg = x[int(s["start"] * measure.SR): int(s["end"] * measure.SR)]
        clipped = int(np.sum(np.abs(seg) >= 0.999))
        if clipped > 3:
            continue
        cand.append({**s, "snr_db": round(measure.db(seg) - pause_db, 1)})
    cand.sort(key=lambda s: -s["snr_db"])
    chosen, total = [], 0.0
    for s in cand:
        if total >= max_s:
            break
        d = s["end"] - s["start"]
        if total + d > max_s:
            s = s | {"end": round(s["start"] + (max_s - total), 3)}
            d = s["end"] - s["start"]
            if d < min_seg:
                continue
        chosen.append(s)
        total += d
    return sorted(chosen, key=lambda s: s["start"]), notes


def join(x: np.ndarray, sr: int, segs: list[dict], trim: bool) -> np.ndarray:
    if not segs:
        return np.zeros(0, dtype=np.float32)
    if not trim:  # one continuous span (pauses kept)
        return x[int(segs[0]["start"] * sr): int(segs[-1]["end"] * sr)]
    gap = np.zeros(int(GAP_S * sr), dtype=np.float32)
    parts = []
    for s in segs:
        parts += [x[int(s["start"] * sr): int(s["end"] * sr)], gap]
    return np.concatenate(parts[:-1])


# ------------------------------------------------------------------ the job
def run(ctx) -> tuple[list[str], dict]:  # type: ignore[no-untyped-def]
    try:
        return _clean(ctx)
    except Exception as e:  # the record shows why; the job runner handles retry/cancel
        from ..media.ffmpeg import Cancelled

        if not isinstance(e, Cancelled):
            _save(ctx.settings, ctx.params["cleaning_id"], status="failed", result={"error": str(e)[:500]})
        else:
            _save(ctx.settings, ctx.params["cleaning_id"], status="cancelled")
        raise


def _clean(ctx) -> tuple[list[str], dict]:  # type: ignore[no-untyped-def]
    from ..media.ffmpeg import media_info
    from ..repository import AssetRepo

    s: Settings = ctx.settings
    cid = ctx.params["cleaning_id"]
    row = get(s, cid)
    if not row:
        raise ProviderError("Cleaning record not found")
    opts = row["options"]
    asset = AssetRepo(s).get(row["asset_id"])
    if not asset or asset["kind"] not in ("audio", "video") or (asset["kind"] == "video" and not asset["has_audio"]):
        raise ProviderError("Choose an audio file or a video with sound from the media library")
    src = s.assets_dir / asset["id"] / asset["filename"]
    if not src.is_file():
        raise ProviderError("The uploaded file is missing")
    if shutil.disk_usage(s.data_dir).free < 1024**3:
        raise ProviderError("Less than 1 GB of free disk space: cleaning stopped (free some space first)")
    key = row["cache_key"]
    wd = work_dir(s, key)
    if (wd / "result.json").is_file():  # restart after the work was finished
        res = json.loads((wd / "result.json").read_text(encoding="utf-8"))
        _save(s, cid, status=res["status"], result=res, ref_asset_id=res.get("ref_asset_id") or "", job_id=ctx.job["id"])
        return [], {"cleaning_id": cid, "status": res["status"], "cached": True}
    _save(s, cid, status="running", job_id=ctx.job["id"])
    t0 = time.time()
    steps: list[dict] = []
    timings: dict[str, float] = {}
    svc = client.status(s) if s.voice_cleaner_enabled else {"reachable": False, "reason": "VOICE_CLEANER_ENABLED=false"}
    up = bool(svc.get("reachable"))
    usage: list[dict] = []

    def step(name: str, done: bool, why: str, **extra: object) -> None:
        steps.append({"step": name, "done": done, "detail": why} | extra)

    def tick(name: str, t: float) -> None:
        timings[name] = round(time.time() - t, 2)

    # 1-2. validate + extract (range = owner's trim)
    ctx.progress(5, "Extracting the audio")
    rng = opts.get("range") or []
    orig = wd / "original.wav"
    t = time.time()
    _ffmpeg(["-y", *(["-ss", rng[0]] if rng else []), "-i", src, *(["-t", max(0.5, rng[1] - rng[0])] if rng else []),
             "-vn", "-ac", 1, "-ar", 48000, "-c:a", "pcm_s16le", orig])
    info = media_info(orig)
    if not info.duration or info.duration < 1:
        raise ProviderError("No usable audio in this file")
    tick("extract", t)
    step("extract", True, f"{asset['kind']} → 48 kHz mono WAV, {info.duration:.1f} s (the uploaded file is unchanged)")
    from ..heavy import heavy
    from ..providers import voxcpm

    with heavy(s, "AI voice cleaning", check=ctx.check, uses="voiceclean"):
        if up and s.voxcpm_url:
            voxcpm.unload(s)  # never both in RAM
        # 3. speech segments + measurements
        ctx.progress(12, "Finding speech")
        t = time.time()
        segs = None
        if up:
            v = client.call(s, "/vad", {"path": client.rel(s, orig)})
            segs, _ = v["segments"], usage.append({"step": "vad", **{k: v.get(k) for k in ("seconds", "rss_mb", "peak_rss_mb", "vram_peak_mb", "device")}})
        before = measure.inspect(orig, segs)
        tick("measure", t)
        inter = measure.interference(before)
        auto = bool(opts.get("auto", True))
        ctx.check()
        cur = orig
        removed: Path | None = None
        # 4. music
        want_music = opts.get("music", True) and (not auto or inter["music_suspected"] or inter["noise"])
        if not opts.get("music", True):
            step("music", False, "turned off")
        elif not want_music:
            step("music", False, "automatic: no background music or loud background measured")
        elif not up or not ((svc.get("demucs") or {}).get("present") or (svc.get("demucs") or {}).get("allow_download")):
            step("music", False, "Demucs is not available: " + (svc.get("reason") or "weights not downloaded"), warning=True)
        else:
            ctx.progress(20, "Separating the voice from background music (Demucs)")
            t = time.time()
            r = client.call(s, "/separate", {"path": client.rel(s, cur), "vocals": client.rel(s, wd / "vocals.wav"), "rest": client.rel(s, wd / "rest.wav")})
            tick("music", t)
            usage.append({"step": "music", **{k: r.get(k) for k in ("seconds", "rss_mb", "peak_rss_mb", "vram_peak_mb", "device")}})
            ratio = round(r["rest_db"] - r["vocals_db"], 1)
            if ratio < -30 and auto:
                step("music", False, f"Demucs found almost no background (background {ratio} dB below the voice): separation not used",
                     background_vs_voice_db=ratio)
            else:
                _to48(wd / "vocals.wav", wd / "vocals48.wav")
                cur, removed = wd / "vocals48.wav", wd / "rest.wav"
                step("music", True, f"voice separated from the background with Demucs {r['model']} (background was {ratio} dB vs the voice)",
                     background_vs_voice_db=ratio)
        ctx.check()
        # 5. noise
        want_noise = opts.get("noise", True) and (not auto or inter["noise"] or removed is not None)
        if not opts.get("noise", True):
            step("noise", False, "turned off")
        elif not want_noise:
            step("noise", False, "automatic: the recording is already quiet (no denoising needed)")
        else:
            ctx.progress(55, "Removing background noise")
            t = time.time()
            out = wd / "denoised.wav"
            if up and (svc.get("deepfilter") or {}).get("present"):
                r = client.call(s, "/denoise", {"path": client.rel(s, cur), "out": client.rel(s, out)})
                usage.append({"step": "noise", **{k: r.get(k) for k in ("seconds", "rss_mb", "peak_rss_mb", "vram_peak_mb", "device")}})
                step("noise", True, f"noise removed with {r['model']}")
            else:
                _ffmpeg(["-y", "-i", cur, "-af", "highpass=f=70,afftdn=nf=-25:tn=1", "-ac", 1, "-ar", 48000, "-c:a", "pcm_s16le", out])
                step("noise", True, "FFmpeg FFT denoiser used (the DeepFilterNet service is not running: weaker on music and crowd noise)",
                     warning=True)
            tick("noise", t)
            if removed is None:  # what the denoiser took away (for listening)
                a, b = measure.load(cur, 48000), measure.load(out, 48000)
                n = min(len(a), len(b))
                write_wav(a[:n] - b[:n], 48000, wd / "removed-noise.wav")
                removed = wd / "removed-noise.wav"
            cur = out
        # 6. echo (reported honestly)
        echo = str(opts.get("echo", "auto")).lower()
        decay = before.get("echo_decay_ms")
        if echo in ("false", "off"):
            step("echo", False, "turned off")
        elif any(x["step"] == "noise" and x["done"] and "DeepFilterNet" in x["detail"] for x in steps):
            step("echo", False, "no dedicated dereverberation model is installed; DeepFilterNet attenuates some reverberation"
                 + (f" (measured decay before: ~{decay:.0f} ms)" if decay else ""), warning=bool(decay and decay > 250))
        else:
            step("echo", False, "no dereverberation model is installed: echo is measured, not removed"
                 + (f" (decay ~{decay:.0f} ms)" if decay else ""), warning=bool(decay and decay > 250))
    # 7. cleaned full-length audio + new measurements (cleaned audio gives better speech segments)
    ctx.progress(70, "Measuring the cleaned audio")
    cleaned = wd / "cleaned.wav"
    if cur == orig:
        shutil.copyfile(orig, cleaned)
    else:
        _to48(cur, cleaned)
    segs_c = None
    if up:
        segs_c = client.call(s, "/vad", {"path": client.rel(s, cleaned)})["segments"]
    after = measure.inspect(cleaned, segs_c)
    # voices are grouped on the cleaned audio (music in the original makes the same voice look like several)
    speakers, method, sp_detail = 1, "not run (service not running or speaker selection off)", {}
    if up and s.voice_speaker_selection_enabled and after["segments"]:
        sp = client.call(s, "/speakers", {"path": client.rel(s, cleaned), "segments": after["segments"]})
        after["segments"], speakers, method = sp["segments"], sp["speakers"], sp["method"]
        sp_detail = {"threshold": sp.get("threshold"), "merge_heights": sp.get("merge_heights")}
    # 8-9. reference selection
    x16 = measure.load(cleaned)
    manual = opts.get("segment") or []
    sr_model, sr_note = model_sample_rate(s)
    if manual:
        chosen = [{"start": float(manual[0]), "end": float(manual[1])}]
        sel_notes = ["segment chosen by you"]
    else:
        chosen, sel_notes = select(after["segments"], x16, after["pause_db"], speaker=opts.get("speaker"), max_s=s.voice_ref_max_seconds)
    total = round(sum(c["end"] - c["start"] for c in chosen), 2)
    problems = []
    if total < s.voice_ref_min_seconds:
        problems.append(f"only {total} s of clean single-speaker speech found (at least {s.voice_ref_min_seconds:.0f} s needed)")
    if after["clipped_runs"] > 50:
        problems.append("the recording is clipped (distorted) in many places")
    if after["snr_db"] is not None and after["snr_db"] < 12:
        problems.append(f"even after cleaning the background is loud ({after['snr_db']} dB below the speech)")
    ref = wd / "reference.wav"
    orig_ref = wd / "reference-original.wav"
    ref_asset_id = ""
    ref_check: dict | None = None
    if not problems:
        ctx.progress(80, "Building the reference")
        filt = [LOUDNESS] if opts.get("normalize", True) else []
        x48 = measure.load(cleaned, 48000)
        write_wav(join(x48, 48000, chosen, bool(opts.get("trim", True))), 48000, ref, ["-af", ",".join(filt)] if filt else [], sr_model)
        o48 = measure.load(orig, 48000)  # the same moments from the original, for the comparison
        write_wav(join(o48, 48000, chosen, bool(opts.get("trim", True))), 48000, orig_ref, ["-af", ",".join(filt)] if filt else [], sr_model)
        rinfo = media_info(ref)
        check = measure.inspect(ref)
        ref_rate = sample_rate(ref)
        ref_check = {"duration": round(rinfo.duration or 0, 2), "sample_rate": ref_rate, "speech_seconds": check["speech_seconds"],
                     "peak_db": check["peak_db"], "snr_db": check["snr_db"]}
        if ref_rate != sr_model:
            problems.append(f"the reference was written at {ref_rate} Hz instead of the model's {sr_model} Hz")
        if not rinfo.duration or check["speech_seconds"] < s.voice_ref_min_seconds * 0.8 or check["peak_db"] > -0.1:
            problems.append(f"the built reference failed its check ({rinfo.duration or 0:.1f} s, {check['speech_seconds']} s speech, "
                            f"peak {check['peak_db']} dB)")
    status = "unsuitable" if problems else "done"
    if not problems:
        from ..assets import ingest_file

        copy = wd / "reference-for-library.wav"
        shutil.copyfile(ref, copy)
        a = ingest_file(copy, s, original_name=f"{Path(asset['original_name'] or asset['filename']).stem} (clean voice reference).wav",
                        source="voice-cleaner", license=asset["license"], origin=f"voice-clean:{asset['id']}", tags="voice-reference",
                        expect={"audio"})
        ref_asset_id = a["id"]
    _wave_png(orig, wd / "original.png")
    _wave_png(cleaned, wd / "cleaned.png")
    res = {
        "status": status, "problems": problems, "steps": steps, "before": before, "after": after,
        "speakers": speakers, "speaker_method": method, "speaker_detail": sp_detail,
        "selected": chosen, "reference_seconds": total, "selection_notes": sel_notes,
        "model_sample_rate": sr_model, "sample_rate_source": sr_note,
        "reference_check": ref_check,
        "recommended": "cleaned" if any(x["done"] for x in steps if x["step"] in ("music", "noise")) else "original",
        "files": sorted(p.name for p in wd.iterdir() if p.suffix in (".wav", ".png") and not p.name.startswith(("vocals", "reference-for"))),
        "removed": removed.name if removed else None, "ref_asset_id": ref_asset_id, "timings": timings, "service": usage,
        "service_reachable": up, "service_reason": svc.get("reason", ""), "seconds": round(time.time() - t0, 2),
        "worker_rss_mb": _rss_mb(), "version": VERSION, "at": time.time(),
    }
    (wd / "result.json").write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")
    _save(s, cid, status=status, result=res, ref_asset_id=ref_asset_id)
    return [], {"cleaning_id": cid, "status": status, "problems": problems}


def _rss_mb() -> float | None:
    try:
        import psutil

        return round(psutil.Process().memory_info().rss / 2**20, 1)
    except Exception:  # noqa: BLE001
        return None


# ------------------------------------------------------------------ cloning comparison
def run_compare(ctx) -> tuple[list[str], dict]:  # type: ignore[no-untyped-def]
    """Clone the same text from the original-audio reference and from the cleaned reference (same moments), then
    measure the background in each result. Consent was checked by the API."""
    from ..providers import voxcpm

    s: Settings = ctx.settings
    row = get(s, ctx.params["cleaning_id"])
    if not row or row["status"] != "done":
        raise ProviderError("Clean the recording first")
    wd = work_dir(s, row["cache_key"])
    text, lang = ctx.params["text"], ctx.params.get("lang", "km")
    ref_text = ctx.params.get("ref_text", "")
    client.unload(s)  # the cleaner's models leave RAM before VoxCPM2 loads
    out: dict = {"text": text, "lang": lang, "at": time.time()}
    for i, (name, ref) in enumerate((("original", wd / "reference-original.wav"), ("cleaned", wd / "reference.wav"))):
        ctx.progress(5 + 45 * i, f"Cloning with the {name} reference")
        t = time.time()
        dest = wd / f"clone-{name}.wav"
        res = voxcpm.synthesize(s, text, lang, dest, ref=ref, ref_text=ref_text, check=ctx.check)
        m = measure.inspect(dest)
        out[name] = {"file": dest.name, "seconds": round(time.time() - t, 1), "duration": round(res.duration, 2),
                     "pause_db": m["pause_db"], "snr_db": m["snr_db"], "pause_flatness": m["pause_flatness"],
                     "stats": getattr(res, "stats", [])[-1:] if getattr(res, "stats", None) else []}
    r = row["result"] | {"compare": out}
    _save(s, row["id"], result=r)
    (wd / "result.json").write_text(json.dumps(r, ensure_ascii=False), encoding="utf-8")
    return [], {"cleaning_id": row["id"], "compare": {k: v for k, v in out.items() if k in ("original", "cleaned")}}
