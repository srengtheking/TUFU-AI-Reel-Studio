"""AI Sound Director: designs, renders, checks and repairs the audio of every scene (job ``sound_design``), keeps the
plan and the independent stems for targeted regeneration, and makes the opening/ending music for the movie.

Per scene: plan (automatic, or the owner's edited plan) → dialogue from the scene's own voice lines (the same cached
audio as the picture, so timing matches; saved VoxCPM2 voices act with the Director's delivery) → synthesised music,
ambience, effects and foley → mix (balance, ducking, pan, fades, limiter) → QC → up to 3 repair rounds → files.

Voice clone separation: dialogue always comes from the saved voice (whose reference is the Voice Cleaner's clean
reference when the recording had music/noise). Music and ambience are only added here, in the scene mix; nothing is
ever written back into a voice reference.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import time
from pathlib import Path

import numpy as np

from ..config import Settings
from ..db import session
from ..providers import ProviderError
from . import mixer, plan as planner, qc, synth

STEMS = ("dialogue", "narration", "music", "ambience", "sfx", "foley")
FIT_MIN, FIT_MAX = 0.85, 1.15  # a regenerated line is time-fitted to its original window within ±15 %


# ------------------------------------------------------------------ storage
def scene_dir(settings: Settings, pid: str, version: int, seq: int) -> Path:
    d = settings.data_dir / "sound" / pid / f"v{version}" / f"s{seq}"
    d.mkdir(parents=True, exist_ok=True)
    return d


def get(settings: Settings, pid: str, version: int, seq: int) -> dict | None:
    with session(settings) as c:
        r = c.execute("SELECT * FROM movie_sound WHERE project_id=? AND version=? AND seq=?", (pid, version, seq)).fetchone()
    return {"plan": json.loads(r["plan"]), "result": json.loads(r["result"]), "edited": bool(r["edited"]),
            "updated_at": r["updated_at"]} if r else None


def all_for(settings: Settings, pid: str, version: int) -> dict[int, dict]:
    with session(settings) as c:
        rows = c.execute("SELECT * FROM movie_sound WHERE project_id=? AND version=?", (pid, version)).fetchall()
    return {int(r["seq"]): {"plan": json.loads(r["plan"]), "result": json.loads(r["result"]), "edited": bool(r["edited"])} for r in rows}


def save(settings: Settings, pid: str, version: int, seq: int, plan: dict, result: dict | None = None, edited: bool | None = None) -> None:
    old = get(settings, pid, version, seq)
    res = result if result is not None else (old or {}).get("result", {})
    ed = edited if edited is not None else (old or {}).get("edited", False)
    with session(settings) as c:
        c.execute("INSERT INTO movie_sound (project_id, version, seq, plan, result, edited, updated_at) VALUES (?,?,?,?,?,?,?) "
                  "ON CONFLICT(project_id, version, seq) DO UPDATE SET plan=excluded.plan, result=excluded.result, "
                  "edited=excluded.edited, updated_at=excluded.updated_at",
                  (pid, version, seq, json.dumps(plan, ensure_ascii=False), json.dumps(res, ensure_ascii=False), int(ed), time.time()))


# ------------------------------------------------------------------ dialogue audio
def _fit(src: Path, target: float, out: Path) -> tuple[Path, float]:
    """Time-fit a regenerated line to its original window (pitch kept, atempo)."""
    from ..media.ffmpeg import media_info

    have = float(media_info(src).duration or 0)
    ratio = have / target if target > 0 else 1.0
    if abs(ratio - 1) < 0.01:
        return src, 1.0
    if not FIT_MIN <= ratio <= FIT_MAX:
        raise ProviderError(f"the new take is {have:.2f} s for a {target:.2f} s line: re-render the scene to use it")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(src), "-af", f"atempo={ratio:.4f}", "-ar", "48000", str(out)],
                   check=True, capture_output=True, timeout=120)
    return out, round(ratio, 3)


def line_audio(settings: Settings, part: dict, d: dict, base: Path, lang: str, workdir: Path) -> tuple[Path, dict]:
    """The audio for one dialogue entry: the scene's own take, or a regenerated take (new seed) fitted to the window."""
    if not d.get("seed") or not part.get("preset"):
        return base, {}
    from .. import voices

    spec = voices.resolve(settings, provider="voxcpm", lang=lang, preset_id=part["preset"], emotion=part.get("delivery", ""))
    spec.seed = int(d["seed"])
    take = voices.preview(settings, spec, part["text"], lang)
    out, ratio = _fit(take, d["end"] - d["start"], workdir / f"line{d['i']}-seed{d['seed']}.wav")
    return out, {"regenerated": True, "seed": d["seed"], "tempo": ratio}


def identity(settings: Settings, parts: list[dict], files: list[Path], workdir: Path) -> dict[int, float | None]:
    """ECAPA similarity of each saved-voice line to that voice's reference (voice cleaner service; None when unavailable)."""
    out: dict[int, float | None] = {}
    want = [i for i, p in enumerate(parts) if p.get("preset")]
    if not want or not settings.voiceclean_url:
        return out
    from ..heavy import heavy
    from ..repository import AssetRepo, VoicePresetRepo
    from ..voiceclean import client

    if not client.status(settings).get("reachable"):
        return out
    tmp = settings.data_dir / "voiceclean" / "sound-check"
    tmp.mkdir(parents=True, exist_ok=True)
    with heavy(settings, "Voice identity check", uses="voiceclean"):
        from ..providers import voxcpm

        if settings.voxcpm_url:
            voxcpm.unload(settings)
        for i in want:
            pr = VoicePresetRepo(settings).get(parts[i]["preset"])
            if not pr or not pr.get("ref_asset_id"):
                out[i] = None  # a designed voice has no reference recording
                continue
            a = AssetRepo(settings).get(pr["ref_asset_id"])
            ref = settings.assets_dir / pr["ref_asset_id"] / a["filename"] if a else None
            if not ref or not ref.is_file():
                out[i] = None
                continue
            ra, rb = tmp / f"ref-{pr['id'][:12]}{ref.suffix}", tmp / f"line-{workdir.name}-{i}.wav"
            shutil.copyfile(ref, ra)
            shutil.copyfile(files[i], rb)
            try:
                out[i] = client.call(settings, "/similarity", {"a": client.rel(settings, ra), "b": client.rel(settings, rb)})["cosine"]
            except ProviderError:
                out[i] = None
        client.unload(settings)
    return out


# ------------------------------------------------------------------ one scene
def design_scene(settings: Settings, scene: dict, cast: dict[str, dict], lang: str, genre: str, out_dir: Path,
                 plan: dict | None = None, picture_seconds: float | None = None, check_identity: bool = True,
                 seed_base: str = "", progress=None) -> tuple[dict, dict]:  # type: ignore[no-untyped-def]
    """Plan (if none), render stems, mix, QC and repair. Returns (final plan, result)."""
    from ..moviestudio import scenerender

    t0 = time.time()
    parts, notes = scenerender.spoken_parts(scene, cast, lang, genre)
    speech = scenerender._speech(settings, parts, lang)  # cached per line; synthesises (VoxCPM2/Edge) when new
    windows, total = scenerender.timing(parts, [d for _, d in speech])
    if not parts:
        total = float(picture_seconds or scene.get("duration_s") or 5.0)
    seconds = float(picture_seconds or total)
    if plan is None:
        plan = planner.build(scene, parts, windows, seconds, genre, seed_base)
    else:  # keep the owner's edits but follow the real dialogue timing
        for d, (a, b) in zip(plan["dialogue"], windows, strict=False):
            d["start"], d["end"] = a, b
        plan["duration"] = round(seconds, 3)
    work = out_dir / "work"
    work.mkdir(parents=True, exist_ok=True)
    cache: dict = {}
    attempts: list[dict] = []
    sim: dict[int, float | None] = {}
    for attempt in range(qc.MAX_ATTEMPTS + 1):
        files, takes = [], []
        for p, d, (f, _) in zip(parts, plan["dialogue"], speech, strict=True):
            try:
                path, info = line_audio(settings, p, d, f, lang, work)
            except ProviderError as e:
                path, info = f, {"error": str(e)}
                d["seed"] = None
            files.append(path)
            takes.append(info)
        stems = mixer.render_stems(plan, files, seconds, cache)
        mix, applied = mixer.mix(stems, plan)
        if check_identity and attempt == 0 or any(t.get("regenerated") for t in takes):
            sim = identity(settings, parts, files, work) if check_identity else {}
        issues = qc.check(plan, stems, mix, total if parts and picture_seconds else None, sim)  # dialogue timeline vs clip
        attempts.append({"attempt": attempt, "issues": issues, "applied": applied})
        if progress:
            progress(attempt)
        if not issues or attempt == qc.MAX_ATTEMPTS:
            break
        plan, actions, _ = qc.repair(plan, issues)
        attempts[-1]["repairs"] = actions
        if not actions:
            break
    files_out = {}
    for t in STEMS:
        p = out_dir / f"{t}.wav"
        mixer.write(stems[t], p)
        files_out[t] = p.name
    mixer.write(mix, out_dir / "mix.wav")
    files_out["mix"] = "mix.wav"
    for name in list(files_out.values()):
        mixer.waveform(out_dir / name, out_dir / name.replace(".wav", ".png"))
    final_issues = attempts[-1]["issues"]
    unsupported = [i for i in final_issues if i["type"] in ("timing", "av_sync")]
    result = {"status": "ok" if not final_issues else ("needs_attention" if unsupported or attempts[-1]["attempt"] == qc.MAX_ATTEMPTS else "warnings"),
              "issues": final_issues, "attempts": [{k: v for k, v in a.items() if k != "applied"} for a in attempts],
              "applied": attempts[-1]["applied"], "files": files_out, "seconds": round(seconds, 3),
              "levels": {t: mixer.measure(stems[t]) for t in STEMS} | {"mix": mixer.measure(mix)},
              "identity": {str(k): v for k, v in sim.items()}, "takes": takes, "notes": notes,
              "key": planner.plan_key(plan, [str(f) for f in files]), "render_s": round(time.time() - t0, 1), "at": time.time()}
    shutil.rmtree(work, ignore_errors=True)
    return plan, result


def movie_music(settings: Settings, pid: str, version: int, kind: str, seconds: float, seed: int) -> Path:
    """Opening (title card) or ending (credits) music, cached."""
    d = settings.data_dir / "sound" / pid / f"v{version}"
    d.mkdir(parents=True, exist_ok=True)
    out = d / f"{kind}-{seed}-{seconds:.2f}.wav"
    if not out.is_file():
        x = synth.music(kind, seconds, seed)
        mixer.write(x * mixer.gain(planner.DEFAULT_GAIN[kind]), out)
    return out


# ------------------------------------------------------------------ the job
def run(ctx) -> tuple[list[str], dict]:  # type: ignore[no-untyped-def]
    """Job 'sound_design': params {project_id, version, quality, seqs?, reset?}."""
    from ..media.ffmpeg import media_info
    from ..moviestudio import assembly, characters, projects, scenerender, storyboard

    s = ctx.settings
    pid, version = ctx.params["project_id"], int(ctx.params["version"])
    quality = ctx.params.get("quality") or "preview"
    p = projects.get(s, pid)
    sb = storyboard.get(s, pid, version)
    if not p or not sb:
        raise ProviderError("Storyboard not found")
    sp = projects.screenplay(s, pid, sb["screenplay_version"]) or {}
    scenes = {int(sc["seq"]): sc for sc in sp.get("scenes") or []}
    cast = {c["name"].lower(): c for c in characters.list_characters(s, p["universe"])}
    want = set(ctx.params.get("seqs") or [])
    frames = [f for f in sb["frames"] if not want or int(f["seq"]) in want]
    rkey = assembly.render_key(quality, "real" if ctx.params.get("source") == "real" else "stills")
    done, summary = 0, []
    for k, f in enumerate(frames):
        ctx.check()
        seq = int(f["seq"])
        sc = scenes.get(seq)
        if not sc:
            continue
        ctx.progress(5 + 90 * k / max(1, len(frames)), f"Sound for scene {seq}")
        old = get(s, pid, version, seq)
        clip = scenerender.cache_dir(s, pid) / str(((f.get("render") or {}).get(rkey) or {}).get("file") or "-")
        pic = float(media_info(clip).duration or 0) if clip.is_file() else None
        keep = old["plan"] if old and old["edited"] and not ctx.params.get("reset") else None
        out = scene_dir(s, pid, version, seq)
        plan, result = design_scene(s, sc, cast, p["lang"], p.get("genre") or "", out, keep, pic, seed_base=pid)
        result["picture"] = {"render": rkey, "file": clip.name if clip.is_file() else None, "seconds": pic}
        save(s, pid, version, seq, plan, result, edited=bool(keep))
        summary.append({"seq": seq, "status": result["status"], "issues": len(result["issues"]), "repairs": sum(len(a.get("repairs") or []) for a in result["attempts"])})
        done += 1
    return [], {"project_id": pid, "version": version, "scenes": done, "summary": summary}


def scene_mix_for(settings: Settings, pid: str, version: int, seq: int, clip_seconds: float) -> Path | None:
    """The scene mix to use in the movie, when it exists and matches the clip length."""
    rec = get(settings, pid, version, seq)
    if not rec or not rec["result"].get("files"):
        return None
    f = scene_dir(settings, pid, version, seq) / rec["result"]["files"]["mix"]
    if not f.is_file() or abs(float(rec["result"].get("seconds") or 0) - clip_seconds) > 0.1:
        return None
    return f


def array_seconds(x: np.ndarray) -> float:
    return len(x) / mixer.SR
