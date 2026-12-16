"""Movie Studio A14: trailer, posters and promotional reels cut from a finished, quality-checked movie.

Everything is cut from the finished movie file (so voices, burned-in captions and the mix are the movie's own) and
labelled with the movie's honest sources. Nothing is published: the files wait in the Movie Studio; publishing
goes through the normal approval flow. Re-assembling the movie removes them (they would no longer match).

* **Trailer** (15–60 s): the strongest scenes by deterministic score (conflict/action words, dialogue), the final
  scene left out (no ending spoilers), one complete spoken line per scene (never cut mid-sentence when a line fits),
  in story order, then a title card; one continuous music bed ducked under the voices; −16 LUFS; English subtitle
  track from the movie's English cues.
* **Posters**: 1080×1920 and 1080×1080 PNG — the key scene's approved picture (or a movie frame for AI-video
  movies), darkened at the bottom, Khmer + English title through libass/Noto Sans Khmer, a small sources line.
* **Reels** (up to 3, 8–30 s): one scene each from its start to the end of the last whole spoken line that fits,
  plus a "watch the full movie" card; −16 LUFS; English subtitle track.
"""

from __future__ import annotations

import math
import re
import time
from pathlib import Path

from ..media import captions as cap
from ..media.ffmpeg import audio_encode_args, media_info, mp4_args, video_encode_args
from ..media.render import filter_escape
from ..providers import ProviderError
from . import assembly, characters, movieqc, projects, scenerender, storyboard

HOOK_WORDS = ("fight", "battle", "attack", "chase", "run", "escape", "danger", "threat", "storm", "fire", "magic", "portal",
              "glow", "roar", "scream", "confront", "steal", "greed", "secret", "curse", "spirit", "monster", "trap", "fall")
MOMENT_MAX, MOMENT_PAD_IN, MOMENT_PAD_OUT = 6.5, 0.3, 0.45
CARD_S, END_CARD_S, XFADE = 4.0, 3.0, 0.25
REEL_MIN, REEL_MAX = 8.0, 30.0
LOUDNORM = "loudnorm=I=-16:TP=-1.5:LRA=11"
POSTER_SIZES = {"9x16": (1080, 1920), "1x1": (1080, 1080)}
LABELS = {
    "en": {"watch": "Watch the full movie", "stills": "Pictures made with AI · Made with TUFU AI Reel Studio",
           "real": "AI video · Made with TUFU AI Reel Studio", "soon": "Coming soon"},
    "km": {"watch": "មើលភាពយន្តពេញ", "stills": "រូបភាពបង្កើតដោយ AI · បង្កើតដោយ TUFU AI Reel Studio",
           "real": "វីដេអូ AI · បង្កើតដោយ TUFU AI Reel Studio", "soon": "ឆាប់ៗនេះ"},
}


def _has(text: str, word: str) -> bool:
    return re.search(r"(?<![a-z])" + re.escape(word), text) is not None


def score(scene: dict, spoken: int) -> int:
    """Deterministic interest score: conflict/action words (up to 3) count double, dialogue lines (up to 2) once."""
    text = " ".join(str(scene.get(k) or "") for k in ("visual", "summary", "mood", "title", "location")).lower()
    hits = sum(_has(text, w) for w in HOOK_WORDS)
    lines = len([d for d in scene.get("dialogue") or [] if str(d.get("line") or "").strip()])
    return 2 * min(3, hits) + min(2, lines) + (spoken > 0)


def ranked(scenes: dict[int, dict], spans: list[dict], spoken: dict[int, list[dict]]) -> list[int]:
    """Scenes by score (ties: story order); the final scene is left out when there are three or more."""
    seqs = [int(s["seq"]) for s in spans if int(s["seq"]) in scenes]
    if len(seqs) >= 3:
        seqs = seqs[:-1]
    return sorted(seqs, key=lambda q: (-score(scenes[q], len(spoken.get(q) or [])), q))


def line_windows(settings, scene: dict, cast: dict, lang: str, genre: str = "") -> list[tuple[float, float, str]]:  # type: ignore[no-untyped-def]
    """(start, end, who) of each spoken part inside the scene clip — the renderer's own timing."""
    parts, _ = scenerender.spoken_parts(scene, cast, lang, genre)
    if not parts:
        return []
    speech = scenerender._speech(settings, parts, lang)  # cached voice lines: no new synthesis
    wins, _ = scenerender.timing(parts, [d for _, d in speech])
    return [(a, b, p["who"]) for (a, b), p in zip(wins, parts, strict=True)]


def pick_moment(windows: list[tuple[float, float, str]], scene_len: float, max_s: float = MOMENT_MAX) -> tuple[float, float, bool]:
    """(start, end, whole_line) inside the scene: the first dialogue line that fits, else narration, else a cut."""
    for want_dialogue in (True, False):
        for a, b, who in windows:
            if (who != "Narrator") == want_dialogue and b - a + MOMENT_PAD_IN + MOMENT_PAD_OUT <= max_s:
                return max(0.0, a - MOMENT_PAD_IN), min(scene_len, b + MOMENT_PAD_OUT), True
    start = min(1.0, scene_len / 4)
    return start, min(scene_len, start + max_s - 1), False


def reel_span(windows: list[tuple[float, float, str]], scene_len: float, max_s: float = REEL_MAX) -> tuple[float, float, bool]:
    """From the scene start to the end of the last whole line that fits (at least REEL_MIN when the scene allows)."""
    end = 0.0
    for _, b, _ in windows:
        if b + MOMENT_PAD_OUT <= max_s:
            end = b + MOMENT_PAD_OUT
    whole = end > 0
    if not whole:
        end = min(scene_len, max_s)
    return 0.0, min(scene_len, max(end, min(REEL_MIN, scene_len))), whole


# ------------------------------------------------------------------ cutting
def _cut(ctx, movie: Path, start: float, dur: float, out: Path, fade_in: bool = True) -> None:  # type: ignore[no-untyped-def]
    """Frame-accurate cut from the finished movie with short fades (same codecs as the cards, so they join)."""
    vf = (f"fade=t=in:st=0:d={XFADE}," if fade_in else "") + f"fade=t=out:st={max(0.0, dur - XFADE):.3f}:d={XFADE}"
    af = (f"afade=t=in:st=0:d={XFADE}," if fade_in else "") + f"afade=t=out:st={max(0.0, dur - XFADE):.3f}:d={XFADE}"
    ctx.ffmpeg(["-ss", f"{start:.3f}", "-i", movie, "-t", f"{dur:.3f}", "-map", "0:v:0", "-map", "0:a:0", "-vf", vf, "-af", af,
                *video_encode_args(), *audio_encode_args(), *mp4_args(), out])


def _join(ctx, clips: list[Path], out: Path) -> None:  # type: ignore[no-untyped-def]
    lst = out.with_suffix(".txt")
    lst.write_text("".join(f"file '{c.as_posix()}'\n" for c in clips), encoding="utf-8")
    ctx.ffmpeg(["-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", out])


def _subs(cues: list, ranges: list[tuple[float, float, float]]) -> list:  # type: ignore[type-arg]
    """Movie cues inside each (movie_start, movie_end, new_offset) range, moved to the new timeline."""
    out = []
    for a, b, off in ranges:
        for c in cues:
            s, e = max(c.start, a), min(c.end, b)
            if e - s >= 0.4:
                out.append(cap.Cue(round(s - a + off, 3), round(e - a + off, 3), c.text))
    return out


def _finish(ctx, joined: Path, out: Path, en_cues: list, music: Path | None, music_volume: float) -> dict:  # type: ignore[type-arg,no-untyped-def]
    """Music bed (ducked under the cut's own sound), loudness to −16 LUFS, English subtitle track; then measured."""
    dur = float(media_info(joined).duration or 0)
    args: list[object] = ["-i", joined]
    if music:
        args += ["-stream_loop", "-1", "-i", music]
        fc = (f"[1:a]volume={music_volume:.3f},afade=t=in:d=1,afade=t=out:st={max(0.0, dur - 1.5):.3f}:d=1.5,atrim=0:{dur:.3f}[m];"
              f"[0:a]asplit=2[sp][key];[m][key]{assembly.SIDECHAIN}[duck];[sp][duck]amix=inputs=2:duration=first:normalize=0,{LOUDNORM}[aout]")
    else:
        fc = f"[0:a]{LOUDNORM}[aout]"
    sub_args: list[object] = []
    srt = out.with_suffix(".en.srt")
    if en_cues:
        srt.write_text(cap.to_srt(en_cues), encoding="utf-8")
        srt.with_suffix(".vtt").write_text(cap.to_vtt(en_cues), encoding="utf-8")
        args += ["-i", srt]
        sub_args = ["-map", f"{len([a for a in args if a == '-i']) - 1}:s", "-c:s", "mov_text", "-metadata:s:s:0", "language=eng"]
    tmp = out.with_suffix(".part.mp4")
    ctx.ffmpeg([*args, "-filter_complex", fc, "-map", "0:v", "-map", "[aout]", *sub_args, "-c:v", "copy", *audio_encode_args(),
                "-t", f"{dur:.3f}", *mp4_args(), tmp])
    info = media_info(tmp)
    if not info.has_audio or abs(float(info.duration or 0) - dur) > 1.0:
        tmp.unlink(missing_ok=True)
        raise ProviderError(f"{out.name}: the result failed its check (audio or length)")
    tmp.replace(out)
    loud = assembly.measure_loudness(out)
    return {"file": out.name, "duration": round(float(info.duration or 0), 2), "size": [info.width, info.height],
            "lufs": loud["lufs"], "true_peak": loud["true_peak"], "subtitles": {"en": srt.name} if en_cues else {}}


def clean_moment(start: float, end: float, cues: list) -> tuple[float, bool]:  # type: ignore[type-arg]
    """(seconds, free of captions): the middle of the longest stretch of the scene without a caption, away from the fades."""
    edge = min(0.7, (end - start) / 4)
    at, last, best = start + edge, end - edge, (0.0, 0.0)
    for c in sorted(cues, key=lambda c: c.start):
        if c.end <= at or c.start >= last:
            continue
        best = max(best, (c.start - at, at))
        at = max(at, c.end)
    best = max(best, (last - at, at))
    return (best[1] + best[0] / 2, True) if best[0] >= 0.3 else ((start + end) / 2, False)


def _poster(ctx, image: Path, project: dict, sp: dict, size: tuple[int, int], label: str, out: Path) -> dict:  # type: ignore[no-untyped-def]
    w, h = size
    text, styles = assembly.title_text(project, sp, size)
    fs_small = max(18, round(w * 0.024))
    styles = styles | {"Small": (fs_small, "&H00C8C8C8", False)}
    pos = rf"{{\an2\pos({w // 2},{int(h * 0.86)})}}"
    body = pos + text + rf"\N{{\rSmall}}\N{assembly._esc(label)}"
    ass = out.with_suffix(".ass")
    ass.write_text(assembly._ass(size, ctx.settings.caption_font, styles, body, 2.0), encoding="utf-8")
    sub = f"ass={ass.name}"
    if ctx.settings.fonts_dir:
        sub += f":fontsdir={filter_escape(Path(ctx.settings.fonts_dir).as_posix())}"
    # a smooth dark gradient over the lower part so the title reads on any picture (no hard band edges)
    fade_a, fade_b = int(h * 0.42), int(h * 0.42)
    fc = (f"[0:v]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},format=rgba[bg];"
          f"color=c=black:s={w}x{h},format=rgba,geq=r=0:g=0:b=0:a='215*clip((Y-{fade_a})/{fade_b},0,1)'[g];"
          f"[bg][g]overlay=format=auto,format=rgb24,{sub}[out]")
    ctx.ffmpeg(["-i", image, "-filter_complex", fc, "-map", "[out]", "-frames:v", "1", out.name], cwd=out.parent)
    ass.unlink(missing_ok=True)
    return {"file": out.name, "size": [w, h]}


# ------------------------------------------------------------------ job
def check_ready(sb: dict, rkey: str) -> list[str]:
    movie = (sb.get("movie") or {}).get(rkey)
    if not movie:
        return ["Finish the movie in this quality first"]
    qc = movie.get("qc")
    if not qc:
        return ["Check the movie's quality first (Check quality)"]
    if qc["status"] == "fail":
        return ["The movie failed its quality check: fix it first (" + "; ".join(
            c["label"] for c in qc["checks"] if c["status"] == "fail")[:300] + ")"]
    return []


def run(ctx) -> tuple[list[str], dict]:  # type: ignore[no-untyped-def]
    """Worker job 'movie_promo': params {project_id, version, quality, source, trailer_seconds, reels, posters}."""
    s = ctx.settings
    pr = ctx.params
    pid, version = pr["project_id"], int(pr["version"])
    quality = pr.get("quality") or "preview"
    source = "real" if pr.get("source") == "real" else "stills"
    rkey = assembly.render_key(quality, source)
    p = projects.get(s, pid)
    sb = storyboard.get(s, pid, version)
    if not p or not sb:
        raise ProviderError("Storyboard not found")
    if problems := check_ready(sb, rkey):
        raise ProviderError("; ".join(problems))
    movie = sb["movie"][rkey]
    sp = projects.screenplay(s, pid, sb["screenplay_version"]) or {}
    scenes = {int(sc["seq"]): sc for sc in sp.get("scenes") or []}
    cast = {c["name"].lower(): c for c in characters.list_characters(s, p["universe"])}
    lang = p["lang"]
    lab = LABELS.get(lang, LABELS["en"])
    mdir = scenerender.movie_dir(s, pid)
    mfile = mdir / movie["file"]
    size = tuple(movie["size"])
    spans = movieqc.timeline(movie, sb, rkey)
    span_of = {int(x["seq"]): x for x in spans}
    windows = {q: line_windows(s, scenes[q], cast, lang, p.get("genre") or "") for q in span_of if q in scenes}
    spoken = {q: scenerender.spoken_parts(scenes[q], cast, lang, p.get("genre") or "")[0] for q in windows}
    order = ranked(scenes, spans, spoken)
    if not order:
        raise ProviderError("The movie has no scenes to cut from")
    en_file = (movie.get("subtitles") or {}).get("en")
    en_cues = movieqc.parse_srt((mdir / en_file).read_text(encoding="utf-8")) if en_file and (mdir / en_file).is_file() else []
    mp = movie.get("params") or {}
    music_path, music_credit = assembly._music(ctx, str(mp.get("music") or "auto"), p, sp)
    mv = min(0.6, max(0.0, float(mp.get("music_volume", 0.22)))) * 0.8
    base = Path(movie["file"]).stem
    work = ctx.work
    out: dict = {"movie_file": movie["file"], "movie_at": movie["at"], "at": time.time(), "label":
                 f"cut from the movie — {movie.get('label', '')}", "music": music_credit, "notes": []}

    # trailer
    tsec = float(pr.get("trailer_seconds", 30) or 0)
    if tsec > 0:
        ctx.progress(5, "Choosing trailer moments")
        budget = tsec - CARD_S
        n = max(1, min(len(order), math.floor(budget / 4.5)))
        chosen = []
        for q in order:
            if len(chosen) >= n or budget < 3:
                break
            sc_len = span_of[q]["end"] - span_of[q]["start"]
            a, b, whole = pick_moment(windows.get(q) or [], sc_len, min(MOMENT_MAX, budget))
            chosen.append({"seq": q, "start": round(span_of[q]["start"] + a, 3), "end": round(span_of[q]["start"] + b, 3),
                           "whole_line": whole})
            budget -= b - a
        chosen.sort(key=lambda m: m["seq"])
        clips, ranges, t = [], [], 0.0
        for i, m in enumerate(chosen):
            ctx.check()
            c = work / f"tmoment{i}.mp4"
            _cut(ctx, mfile, m["start"], m["end"] - m["start"], c)
            d = float(media_info(c).duration or 0)
            ranges.append((m["start"], m["start"] + d, t))
            clips.append(c)
            t += d
        text, styles = assembly.title_text(p, sp, size)
        text += rf"\N{{\rSub}}{assembly._esc(lab['soon'])}"
        key = storyboard.frames_dir(s, pid) / str(next((f.get("image") for f in sb["frames"] if int(f["seq"]) == order[0]), "") or "-")
        assembly._card(ctx, assembly._ass(size, s.caption_font, styles, text, CARD_S), CARD_S, size, work / "tcard.mp4",
                       key if key.is_file() else None)
        clips.append(work / "tcard.mp4")
        _join(ctx, clips, work / "trailer-joined.mp4")
        ctx.progress(35, "Mixing the trailer")
        res = _finish(ctx, work / "trailer-joined.mp4", mdir / f"{base}-trailer.mp4", _subs(en_cues, ranges), music_path, mv)
        out["trailer"] = res | {"moments": chosen, "cut_lines": sum(not m["whole_line"] for m in chosen)}
        if out["trailer"]["cut_lines"]:
            out["notes"].append(f"Trailer: {out['trailer']['cut_lines']} moment(s) had no spoken line short enough and were cut by time")

    # posters
    if pr.get("posters", True):
        ctx.progress(55, "Posters")
        key_seq = order[0]
        frame = next((f for f in sb["frames"] if int(f["seq"]) == key_seq), {})
        img = storyboard.frames_dir(s, pid) / str(frame.get("image") or "-")
        if source == "real" or not img.is_file() or not frame.get("approved"):
            img = work / "keyframe.png"
            mid, clean = clean_moment(span_of[key_seq]["start"], span_of[key_seq]["end"], en_cues)
            ctx.ffmpeg(["-ss", f"{mid:.3f}", "-i", mfile, "-frames:v", "1", img])
            out["notes"].append(f"Poster: picture taken from the movie at {mid:.1f} s (scene {key_seq})"
                                + ("" if clean else "; the burned-in captions are visible, because someone speaks during the whole scene"))
        out["posters"] = [_poster(ctx, img, p, sp, sz, lab["real" if source == "real" else "stills"], mdir / f"{base}-poster-{name}.png")
                          | {"scene": key_seq} for name, sz in POSTER_SIZES.items()]

    # reels
    nreels = max(0, min(3, int(pr.get("reels", 3))))
    reels = []
    for i, q in enumerate(order[:nreels]):
        ctx.check()
        ctx.progress(65 + 10 * i, f"Reel {i + 1}")
        sc_len = span_of[q]["end"] - span_of[q]["start"]
        a, b, whole = reel_span(windows.get(q) or [], sc_len)
        start = span_of[q]["start"] + a
        c = work / f"reel{i}.mp4"
        _cut(ctx, mfile, start, b - a, c, fade_in=False)
        d = float(media_info(c).duration or 0)
        text, styles = assembly.title_text(p, sp, size)
        assembly._card(ctx, assembly._ass(size, s.caption_font, styles, rf"{{\rSub}}{assembly._esc(lab['watch'])}\N{{\rTitle}}" + text,
                                          END_CARD_S), END_CARD_S, size, work / f"rcard{i}.mp4", None)
        _join(ctx, [c, work / f"rcard{i}.mp4"], work / f"reel{i}-joined.mp4")
        res = _finish(ctx, work / f"reel{i}-joined.mp4", mdir / f"{base}-reel{i + 1}.mp4",
                      _subs(en_cues, [(start, start + d, 0.0)]), music_path, mv)
        reels.append(res | {"scene": q, "whole_lines": whole})
    out["reels"] = reels
    ctx.progress(95, "Saving")
    sb = storyboard.get(s, pid, version)
    cur = (sb.get("movie") or {}).get(rkey) or {}  # type: ignore[union-attr]
    if cur.get("at") != movie["at"]:
        raise ProviderError("The movie was assembled again while the trailer was being made: start again")
    storyboard.save(s, pid, version, movie=(sb.get("movie") or {}) | {rkey: cur | {"promo": out}})  # type: ignore[union-attr]
    from . import review

    review.invalidate(s, pid, version, rkey, "the trailer, posters and reels were made again",
                      ["trailer", "reel1", "reel2", "reel3", "poster-9x16", "poster-1x1"])
    files = [x["file"] for x in ([out.get("trailer")] if out.get("trailer") else []) + out.get("posters", []) + reels]
    return [], {"project_id": pid, "version": version, "quality": quality, "files": files, "notes": out["notes"]}
