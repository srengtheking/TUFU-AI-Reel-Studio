"""Movie QC (A13): measure a finished movie, tie every problem to its scene, and repair what can be repaired safely.

Checks (all measured on the file or read from the project, nothing estimated):

* streams — H.264 yuv420p at the planned size, AAC audio, subtitle tracks
* length — title + scenes + credits add up; the scenes against the project's planned minutes (reported, never trimmed)
* loudness — EBU R128 integrated −16 LUFS ±2, true peak ≤ −1 dBTP
* picture — black frames and frozen frames inside a scene (title/credits cards and fades excluded)
* sound — silences longer than planned inside a scene that has speech
* subtitles — every language file: cue length, overlaps, cues after the end, every speaking scene covered,
  English reading speed and line length
* Khmer — every spoken line through the same quality gate as translation (script, foreign letters, loops)
* freshness — scenes changed or re-rendered after the movie was made

Automatic repairs (logged, the previous file kept as ``*.before-repair.mp4``): re-render stale scenes and assemble
again with the movie's own settings; loudness correction (audio only, picture and subtitles copied); subtitle timing
fixes (files rewritten and tracks re-muxed). Everything else becomes an owner action with a reason — new pictures
are never approved automatically, lines are never rewritten automatically, and nothing is published.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import time
from pathlib import Path

from ..config import Settings
from ..media import captions as cap
from ..providers import ProviderError
from . import assembly, characters, projects, scenerender, storyboard

LUFS_TARGET, LUFS_PASS, LUFS_WARN = -16.0, 2.0, 3.0
PEAK_PASS, PEAK_WARN = -1.0, 0.0
BLACK_MIN_S = 1.0  # longer black inside a scene is a problem (fades are ~0.6 s at scene edges)
EDGE_S = 0.8  # ignore black/freeze/silence this close to a scene boundary (fades, lead-in, tail)
FREEZE_MIN_S = 3.0
SILENCE_MIN_S = 2.5
CUE_MIN_FAIL, CUE_MIN_WARN = 0.5, 0.8
EN_MAX_CPS, EN_MAX_LINE = 20.0, 42
LENGTH_WARN = 0.25  # scenes more than 25 % longer or shorter than planned
MAX_ROUNDS = 2
ORDER = {"pass": 0, "warn": 1, "fail": 2}


def _check(cid: str, label: str, status: str, detail: str, *, scene: int | None = None, repair: str = "",
           owner: str = "") -> dict:
    return {"id": cid, "label": label, "status": status, "detail": detail, "scene": scene, "repair": repair, "owner": owner}


def _probe(path: Path) -> dict:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                          "stream=codec_type,codec_name,width,height,pix_fmt,r_frame_rate:stream_tags=language:format=duration",
                          "-of", "json", str(path)], capture_output=True, text=True, timeout=120)
    return json.loads(out.stdout or "{}")


def parse_srt(text: str) -> list[cap.Cue]:
    def sec(s: str) -> float:
        h, m, rest = s.replace(",", ".").split(":")
        return int(h) * 3600 + int(m) * 60 + float(rest)

    cues = []
    for block in re.split(r"\n\s*\n", text.replace("\r\n", "\n").strip()):
        lines = block.split("\n")
        m = next((re.match(r"([\d:,.]+)\s*-->\s*([\d:,.]+)", ln) for ln in lines if "-->" in ln), None)
        if m:
            body = lines[[i for i, ln in enumerate(lines) if "-->" in ln][0] + 1:]
            cues.append(cap.Cue(sec(m.group(1)), sec(m.group(2)), "\n".join(body).strip()))
    return cues


def _context(settings: Settings, pid: str, version: int, rkey: str) -> tuple[dict, dict, dict, dict, dict, dict]:
    p = projects.get(settings, pid)
    sb = storyboard.get(settings, pid, version)
    if not p or not sb:
        raise ProviderError("Storyboard not found")
    movie = (sb.get("movie") or {}).get(rkey)
    if not movie:
        raise ProviderError(f"There is no finished movie ({rkey}) for this storyboard yet")
    sp = projects.screenplay(settings, pid, sb["screenplay_version"]) or {}
    scenes = {int(sc["seq"]): sc for sc in sp.get("scenes") or []}
    cast = {c["name"].lower(): c for c in characters.list_characters(settings, p["universe"])}
    return p, sb, movie, sp, scenes, cast


def timeline(movie: dict, sb: dict, rkey: str) -> list[dict]:
    """Scene spans on the movie timeline (stored by newer assemblies; rebuilt from scene durations otherwise)."""
    if movie.get("timeline"):
        return movie["timeline"]
    out, t = [], float(movie.get("title_seconds") or 0)
    for f in sb["frames"]:
        d = float(((f.get("render") or {}).get(rkey) or {}).get("duration") or 0)
        out.append({"seq": f["seq"], "start": round(t, 3), "end": round(t + d, 3)})
        t += d
    return out


def _scene_at(spans: list[dict], a: float, b: float) -> dict | None:
    """The scene in which a problem span lies for at least 0.5 s, ignoring the edges of the scene (fades, lead-in)."""
    best, most = None, 0.5
    for s in spans:
        inner = min(b, s["end"] - EDGE_S) - max(a, s["start"] + EDGE_S)
        if inner >= most:
            best, most = s, inner
    return best


def inspect(settings: Settings, pid: str, version: int, quality: str = "preview", source: str = "stills") -> dict:
    from ..assistant import review
    from ..providers import script

    rkey = assembly.render_key(quality, source)
    p, sb, movie, sp, scenes, cast = _context(settings, pid, version, rkey)
    path = scenerender.movie_dir(settings, pid) / movie["file"]
    if not path.is_file():
        raise ProviderError("The movie file is missing: assemble it again")
    checks: list[dict] = []
    spans = timeline(movie, sb, rkey)
    size = tuple(movie.get("size") or scenerender.SIZES[quality][sb["settings"].get("aspect", "9:16")])

    # streams
    pr = _probe(path)
    streams = pr.get("streams") or []
    v = next((x for x in streams if x["codec_type"] == "video"), {})
    a = [x for x in streams if x["codec_type"] == "audio"]
    subs = [x for x in streams if x["codec_type"] == "subtitle"]
    dur = float((pr.get("format") or {}).get("duration") or 0)
    ok = v.get("codec_name") == "h264" and v.get("pix_fmt") == "yuv420p" and (v.get("width"), v.get("height")) == size and a
    checks.append(_check("streams", "Video and audio streams", "pass" if ok else "fail",
                         f"{v.get('codec_name')} {v.get('pix_fmt')} {v.get('width')}×{v.get('height')} {v.get('r_frame_rate')}, "
                         f"{len(a)} audio ({a[0]['codec_name'] if a else '-'}), {len(subs)} subtitle track(s)",
                         owner="" if ok else "Assemble the movie again"))

    # length: the parts add up; the scenes against the plan
    scenes_s = sum(s["end"] - s["start"] for s in spans)
    parts = float(movie.get("title_seconds") or 0) + scenes_s + float(movie.get("credits_seconds") or 0)
    checks.append(_check("duration", "Length adds up", "pass" if abs(dur - parts) <= 1.0 else "fail",
                         f"file {dur:.1f} s; title + scenes + credits {parts:.1f} s",
                         repair="" if abs(dur - parts) <= 1.0 else "reassemble"))
    planned = float(p.get("minutes") or 0) * 60
    if planned:
        ratio = scenes_s / planned - 1
        longest = sorted(spans, key=lambda s: s["end"] - s["start"], reverse=True)[:3]
        tip = ", ".join(f"scene {s['seq']} ({s['end'] - s['start']:.0f} s)" for s in longest)
        checks.append(_check("plan_length", "Length against the plan", "pass" if abs(ratio) <= LENGTH_WARN else "warn",
                             f"scenes {scenes_s:.0f} s for {planned:.0f} s planned ({ratio:+.0%})",
                             owner="" if abs(ratio) <= LENGTH_WARN else
                             f"Not trimmed automatically. To shorten: tighten narration or dialogue in the longest scenes — {tip}"))

    # picture and sound, measured in one FFmpeg pass
    m = review.measure(path, dur, timeout=900)
    if m.get("error"):
        checks.append(_check("analysis", "Picture and sound analysis", "warn", m["error"]))
    else:
        lufs, tp = m.get("lufs"), m.get("true_peak")
        if lufs is None:
            checks.append(_check("loudness", "Loudness", "fail", "no loudness measured (silent?)", owner="Check the audio"))
        else:
            off = abs(lufs - LUFS_TARGET)
            st = "pass" if off <= LUFS_PASS else "warn" if off <= LUFS_WARN else "fail"
            checks.append(_check("loudness", "Loudness (EBU R128)", st, f"{lufs:.1f} LUFS (target {LUFS_TARGET:g} ±{LUFS_PASS:g})",
                                 repair="" if st == "pass" else "loudness"))
        if tp is not None:
            st = "pass" if tp <= PEAK_PASS else "warn" if tp <= PEAK_WARN else "fail"
            checks.append(_check("true_peak", "Peak level", st, f"{tp:.1f} dBTP (limit {PEAK_PASS:g})", repair="" if st == "pass" else "loudness"))
        stills = source != "real"
        for kind, spans_found, min_s in (("black", m.get("black") or [], BLACK_MIN_S), ("freeze", m.get("freeze") or [], FREEZE_MIN_S)):
            bad = [(x, y, _scene_at(spans, x, y)) for x, y in spans_found if y - x >= min_s]
            bad = [b for b in bad if b[2]]  # on the title/credits cards a dark or still picture is normal
            for x, y, s in bad:
                status = "fail" if kind == "black" or not stills else "warn"
                owner = ("Look at this scene: draw a new picture (it must be approved again) and render the scene"
                         if stills else "Retry the shot in the Realistic AI Video Studio")
                checks.append(_check(f"{kind}_{s['seq']}", "Black picture" if kind == "black" else "Frozen picture", status,
                                     f"{x:.1f}–{y:.1f} s ({y - x:.1f} s) in scene {s['seq']}" +
                                     (" (an animated still with a slow move can look frozen)" if kind == "freeze" and stills else ""),
                                     scene=s["seq"], owner=owner))
            if not bad:
                checks.append(_check(kind, "Black picture" if kind == "black" else "Frozen picture", "pass", "none inside the scenes"))
        long_sil = []
        for x, y in m.get("silence") or []:
            s = _scene_at(spans, x, y)
            if s and y - x >= SILENCE_MIN_S and scenes.get(int(s["seq"])) and scenerender.spoken_parts(scenes[int(s["seq"])], cast, p["lang"], p.get("genre") or "")[0]:
                long_sil.append((x, y, s))
        for x, y, s in long_sil:
            checks.append(_check(f"silence_{s['seq']}", "Long silence", "warn", f"{y - x:.1f} s of silence at {x:.1f} s in scene {s['seq']}",
                                 scene=s["seq"], owner="Listen to the scene: a voice line may be missing"))
        if not long_sil:
            checks.append(_check("silence", "Long silence", "pass", f"no silence over {SILENCE_MIN_S:g} s inside speaking scenes"))

    # subtitles
    mdir = scenerender.movie_dir(settings, pid)
    spoken = {seq: scenerender.spoken_parts(sc, cast, p["lang"], p.get("genre") or "")[0] for seq, sc in scenes.items()}
    for lang, fname in (movie.get("subtitles") or {}).items():
        f = mdir / fname
        if not f.is_file():
            checks.append(_check(f"subs_{lang}", f"Subtitles ({lang})", "fail", "file missing", repair="reassemble"))
            continue
        cues = parse_srt(f.read_text(encoding="utf-8"))
        issues, warns = [], []
        short = [c for c in cues if c.end - c.start < CUE_MIN_FAIL]
        over = [c for i, c in enumerate(cues[1:]) if c.start < cues[i].end - 0.01]
        late = [c for c in cues if c.end > dur + 0.05]
        if short:
            issues.append(f"{len(short)} cue(s) shorter than {CUE_MIN_FAIL:g} s")
        if over:
            issues.append(f"{len(over)} overlapping cue(s)")
        if late:
            issues.append(f"{len(late)} cue(s) after the end")
        if n := sum(1 for c in cues if CUE_MIN_FAIL <= c.end - c.start < CUE_MIN_WARN):
            warns.append(f"{n} cue(s) shorter than {CUE_MIN_WARN:g} s")
        for s in spans:
            want = [x for x in spoken.get(int(s["seq"])) or [] if (x["en"] if lang == "en" and p["lang"] != "en" else x["text"])]
            if want and not any(s["start"] - 0.05 <= c.start < s["end"] for c in cues):
                issues.append(f"scene {s['seq']} has speech but no cue")
        if lang == "en":
            fast = [c for c in cues if len(c.text.replace("\n", " ")) / max(0.1, c.end - c.start) > EN_MAX_CPS]
            wide = [c for c in cues if any(len(ln) > EN_MAX_LINE for ln in c.text.split("\n"))]
            if fast:
                warns.append(f"{len(fast)} cue(s) faster than {EN_MAX_CPS:g} characters/s")
            if wide:
                warns.append(f"{len(wide)} line(s) over {EN_MAX_LINE} characters")
        timing_fixable = bool(short or over or late)
        status = "fail" if issues else "warn" if warns else "pass"
        checks.append(_check(f"subs_{lang}", f"Subtitles ({lang})", status,
                             f"{len(cues)} cues" + (": " + "; ".join(issues + warns) if issues or warns else ", timing ok"),
                             repair="subtitles" if timing_fixable else ("reassemble" if issues else "")))

    # Khmer lines
    if p["lang"] == "km":
        bad_lines = []
        for seq, ps in sorted(spoken.items()):
            for x in ps:
                if not script.khmer_translation_ok(x["en"] or x["text"], x["text"]):
                    bad_lines.append(f"scene {seq} ({x['who']}): {x['text'][:40]}")
        n = sum(len(ps) for ps in spoken.values())
        checks.append(_check("khmer", "Khmer lines (quality gate)", "fail" if bad_lines else "pass",
                             f"{n - len(bad_lines)} of {n} lines pass" + (": " + " | ".join(bad_lines[:5]) if bad_lines else
                                                                          " (script and form only — meaning needs a Khmer speaker)"),
                             owner="Edit these lines in the scene editor" if bad_lines else ""))

    # freshness: scenes changed or re-rendered after the movie
    stale = assembly.check_ready(settings, p, sb, quality, source)
    newer = [f["seq"] for f in sb["frames"] if float(((f.get("render") or {}).get(rkey) or {}).get("at") or 0) > float(movie.get("at") or 0) + 1]
    if stale:
        checks.append(_check("fresh", "Scenes up to date", "fail", "; ".join(stale[:5]),
                             repair="rerender" if source != "real" else "", owner="" if source != "real" else "Cut the scenes again"))
    elif newer:
        checks.append(_check("fresh", "Scenes up to date", "fail", f"scene(s) {', '.join(map(str, newer))} were rendered after the movie",
                             repair="reassemble"))
    else:
        checks.append(_check("fresh", "Scenes up to date", "pass", "the movie uses the current scene renders"))

    worst = max((c["status"] for c in checks), key=ORDER.__getitem__, default="pass")
    return {"status": worst, "checks": checks, "file": movie["file"], "duration": round(dur, 2), "at": time.time(),
            "counts": {k: sum(c["status"] == k for c in checks) for k in ORDER},
            "scenes": sorted({c["scene"] for c in checks if c["scene"] and c["status"] != "pass"}),
            "repairable": sorted({c["repair"] for c in checks if c["repair"] and c["status"] != "pass"}),
            "owner_actions": [f"{c['label']}: {c['owner']}" for c in checks if c["owner"] and c["status"] != "pass"]}


# ------------------------------------------------------------------ repairs
def _backup(path: Path) -> None:
    shutil.copy2(path, path.with_name(path.stem + ".before-repair.mp4"))


def fix_loudness(ctx, path: Path, measured: float, peak: float | None) -> str:  # type: ignore[no-untyped-def]
    """Two-pass-style correction: gain to the target, then a true-peak limiter; picture and subtitles copied."""
    gain = LUFS_TARGET - measured
    if peak is not None:
        gain = min(gain, PEAK_PASS - 0.5 - peak) if gain > 0 else gain
    tmp = path.with_suffix(".qc.mp4")
    _backup(path)
    ctx.ffmpeg(["-i", path, "-map", "0", "-c", "copy", "-c:a", "aac", "-b:a", "192k",
                "-af", f"volume={gain:.2f}dB,alimiter=limit={10 ** ((PEAK_PASS - 0.5) / 20):.4f}:level=false",
                "-movflags", "+faststart", tmp])
    tmp.replace(path)
    return f"loudness: gain {gain:+.1f} dB with a peak limiter"


def fix_subtitles(ctx, path: Path, files: dict[str, Path], duration: float) -> str:  # type: ignore[no-untyped-def]
    """Clip cues to the end, remove overlaps, join cues shorter than the minimum into a neighbour; rewrite SRT/VTT
    and put the tracks back into the movie (picture and sound copied)."""
    n_fixed = 0
    for f in files.values():
        cues = parse_srt(f.read_text(encoding="utf-8"))
        out: list[cap.Cue] = []
        for c in cues:
            if c.start >= duration - CUE_MIN_FAIL:
                n_fixed += 1
                continue  # starts after (or right at) the end of the movie: nothing to show
            c = cap.Cue(c.start, min(c.end, duration), c.text)
            if out and c.start < out[-1].end:
                out[-1] = cap.Cue(out[-1].start, max(out[-1].start + 0.1, c.start), out[-1].text)
                n_fixed += 1
            if c.end - c.start < CUE_MIN_FAIL:
                if out and c.start - out[-1].end < 0.3:
                    out[-1] = cap.Cue(out[-1].start, c.end, f"{out[-1].text}\n{c.text}")
                else:
                    out.append(cap.Cue(c.start, min(duration, c.start + CUE_MIN_FAIL), c.text))
                n_fixed += 1
                continue
            if c.end > c.start:
                out.append(c)
        f.write_text(cap.to_srt(out), encoding="utf-8")
        f.with_suffix(".vtt").write_text(cap.to_vtt(out), encoding="utf-8")
    tmp = path.with_suffix(".qc.mp4")
    _backup(path)
    args: list[object] = ["-i", path]
    for f in files.values():
        args += ["-i", f]
    meta: list[object] = []
    for j, lang in enumerate(files):
        meta += [f"-metadata:s:s:{j}", f"language={ {'km': 'khm', 'en': 'eng'}.get(lang, lang)}"]
    maps: list[object] = ["-map", "0:v", "-map", "0:a"] + [x for j in range(len(files)) for x in ("-map", f"{j + 1}:s")]
    ctx.ffmpeg([*args, *maps, "-c", "copy", "-c:s", "mov_text", *meta, "-movflags", "+faststart", tmp])
    tmp.replace(path)
    return f"subtitles: {n_fixed} cue(s) fixed, tracks re-muxed"


def _rerender_and_assemble(ctx, pid: str, version: int, quality: str, source: str, movie: dict, seqs: list[int]) -> str:  # type: ignore[no-untyped-def]
    s = ctx.settings
    p = projects.get(s, pid)
    sb = storyboard.get(s, pid, version)
    sp = projects.screenplay(s, pid, sb["screenplay_version"]) or {}  # type: ignore[index]
    scenes = {int(sc["seq"]): sc for sc in sp.get("scenes") or []}
    cast = {c["name"].lower(): c for c in characters.list_characters(s, p["universe"])}  # type: ignore[index]
    frames = sb["frames"]  # type: ignore[index]
    done = []
    for i, f in enumerate(frames):
        if seqs and int(f["seq"]) not in seqs:
            continue
        if source == "real" or not f.get("approved"):
            continue  # real-video scenes are cut by their production; unapproved pictures wait for the owner
        info = scenerender.render_scene(ctx, p, f, scenes[int(f["seq"])], cast, quality, sb["settings"].get("aspect", "9:16"))  # type: ignore[index]
        info.pop("notes", None)
        frames[i]["render"] = (f.get("render") or {}) | {quality: info}
        if not info.get("cached"):
            done.append(f["seq"])
    storyboard.save(s, pid, version, frames=frames)
    params = {"quality": quality, "source": source} | (movie.get("params") or {})
    old = ctx.params
    ctx.params = {"project_id": pid, "version": version} | params
    try:
        assembly.run(ctx)
    finally:
        ctx.params = old
    return f"re-rendered scene(s) {', '.join(map(str, done)) or 'none'} and assembled the movie again"


def run(ctx) -> tuple[list[str], dict]:  # type: ignore[no-untyped-def]
    """Worker job 'movie_qc': params {project_id, version, quality, source, repair (default true)}."""
    s = ctx.settings
    pid, version = ctx.params["project_id"], int(ctx.params["version"])
    quality = ctx.params.get("quality") or "preview"
    source = "real" if ctx.params.get("source") == "real" else "stills"
    rkey = assembly.render_key(quality, source)
    repair = bool(ctx.params.get("repair", True))
    log: list[dict] = []
    ctx.progress(5, "Measuring the movie")
    qc = inspect(s, pid, version, quality, source)
    first = qc
    for rnd in range(1, MAX_ROUNDS + 1):
        if not repair or not qc["repairable"]:
            break
        ctx.check()
        _, sb, movie, *_ = _context(s, pid, version, rkey)
        path = scenerender.movie_dir(s, pid) / movie["file"]
        acts = qc["repairable"]
        if "rerender" in acts or "reassemble" in acts:
            seqs = sorted({c["scene"] for c in qc["checks"] if c["repair"] == "rerender" and c["scene"]})
            ctx.progress(20 + 30 * (rnd - 1), "Rendering stale scenes and assembling again")
            log.append({"round": rnd, "action": "reassemble", "detail": _rerender_and_assemble(ctx, pid, version, quality, source, movie, seqs),
                        "at": time.time()})
        else:
            if "loudness" in acts:
                c = next(c for c in qc["checks"] if c["id"] == "loudness")
                lufs = float(re.match(r"(-?[\d.]+)", c["detail"]).group(1))  # type: ignore[union-attr]
                tp = next((float(re.match(r"(-?[\d.]+)", x["detail"]).group(1)) for x in qc["checks"] if x["id"] == "true_peak"), None)  # type: ignore[union-attr]
                log.append({"round": rnd, "action": "loudness", "detail": fix_loudness(ctx, path, lufs, tp), "at": time.time()})
            if "subtitles" in acts:
                files = {lang: scenerender.movie_dir(s, pid) / f for lang, f in (movie.get("subtitles") or {}).items()}
                log.append({"round": rnd, "action": "subtitles", "detail": fix_subtitles(ctx, path, files, qc["duration"]),
                            "at": time.time()})
        ctx.progress(60 + 15 * rnd, "Measuring again after the repair")
        qc = inspect(s, pid, version, quality, source)
    qc |= {"repairs": log, "before": {"status": first["status"], "counts": first["counts"]} if log else None}
    if log and not any(x["action"] == "reassemble" for x in log):  # (a new cut withdraws everything itself)
        from . import review

        review.invalidate(s, pid, version, rkey, "a quality repair changed the movie", ["movie"])
    sb = storyboard.get(s, pid, version)
    movie = (sb.get("movie") or {}).get(rkey) or {}  # type: ignore[union-attr]
    storyboard.save(s, pid, version, movie=(sb.get("movie") or {}) | {rkey: movie | {"qc": qc}})  # type: ignore[union-attr]
    return [], {"project_id": pid, "version": version, "quality": quality, "source": source, "qc": {
        k: qc[k] for k in ("status", "counts", "scenes", "repairable", "owner_actions", "repairs")}}
