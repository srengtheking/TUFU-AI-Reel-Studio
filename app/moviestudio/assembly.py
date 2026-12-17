"""AI Movie Studio — movie assembly (A12): title card, scenes, end credits, music + ambience mix, subtitles.

Input: the cached scene clips of one storyboard version (A11). Every scene must be rendered, approved and unchanged
since its render. Steps:

1. Title card (blurred, darkened first frame + title in the project language and the English title) and end credits
   (story source, cast and voices, picture source, music and licence) — both drawn with libass, so Khmer is shaped.
2. Title + scenes + credits are joined without re-encoding the picture.
3. Audio: the scenes' speech, a music bed (built-in CC0 track, the user's own licensed upload, or none) and quiet
   ambience beds synthesised locally per scene (jungle, temple, night, water, magic, room) — the beds are ducked
   under speech, the whole movie is loudness-normalised (EBU R128, -16 LUFS integrated, -1.5 dBTP).
4. Subtitles in the project language and in English (from the English originals kept with every line), as SRT and
   VTT files and as soft subtitle tracks in the MP4. The scene clips already carry burned-in captions.

Only the audio is re-encoded, so a 4–5 minute movie is assembled in well under a minute on this CPU.
"""

from __future__ import annotations

import re
import subprocess
import time
from pathlib import Path

from .. import music
from ..config import Settings
from ..media import captions as cap
from ..media.ffmpeg import AUDIO_RATE, audio_encode_args, media_info, mp4_args, video_encode_args
from ..media.render import AUDIO_NORM, filter_escape
from ..providers import ProviderError
from . import characters, projects, scenerender, storyboard

TITLE_S = 4.5
CREDITS_MIN_S, CREDITS_PER_LINE = 7.0, 0.45
SHORT_FILM_S = 60.0  # below this the still cards are shortened, or they would be a third of the film
FADE = 0.6
TARGET_LUFS, TARGET_TP = -16.0, -1.5
SIDECHAIN = "sidechaincompress=threshold=0.02:ratio=8:attack=20:release=600"

LABELS = {
    "en": {"story": "Story", "cast": "Cast and voices", "pictures": "Pictures", "music": "Music", "ambience": "Ambience",
           "ai_story": "AI draft ({src})", "edited": "edited by hand", "ai_pictures": "AI images ({src}) with camera moves — not AI video",
           "ai_video": "AI video ({src}), every shot motion-checked",
           "other_pictures": "Character sheets and placeholder cards", "amb_value": "synthesised locally (CC0)",
           "no_music": "none", "made": "Made with TUFU AI Reel Studio", "narrator": "Narrator"},
    "km": {"story": "សាច់រឿង", "cast": "តួអង្គ និងសំឡេង", "pictures": "រូបភាព", "music": "តន្ត្រី", "ambience": "សំឡេងបរិយាកាស",
           "ai_story": "សេចក្ដីព្រាងដោយ AI ({src})", "edited": "កែសម្រួលដោយមនុស្ស",
           "ai_pictures": "រូបភាព AI ({src}) មានចលនាកាមេរ៉ា — មិនមែនវីដេអូ AI ទេ",
           "ai_video": "វីដេអូ AI ({src}) ពិនិត្យចលនាគ្រប់ឈុត",
           "other_pictures": "សន្លឹកតួអង្គ និងកាតជំនួស", "amb_value": "បង្កើតក្នុងកុំព្យូទ័រ (CC0)",
           "no_music": "គ្មាន", "made": "បង្កើតដោយ TUFU AI Reel Studio", "narrator": "អ្នកនិទានរឿង"},
}

# Ambience beds, synthesised with FFmpeg (no recordings). Keywords are matched against location, visual and lighting.
AMBIENCE_WORDS = (
    ("night", ("night", "moon", "star", "dark sky", "យប់")),
    ("water", ("river", "water", "rain", "waterfall", "lake", "sea", "stream", "ទឹក", "ភ្លៀង")),
    ("magic", ("portal", "magic", "mystic", "new world", "spirit", "glow", "ethereal", "វេទមន្ត")),
    ("temple", ("temple", "cave", "hall", "inside", "chamber", "ruin", "ប្រាសាទ")),
    ("jungle", ("jungle", "forest", "clearing", "tree", "village", "field", "ព្រៃ")),
)
_BROWN = "anoisesrc=c=brown:r=48000:a=0.5"
AMBIENCE = {
    "jungle": ("anoisesrc=c=pink:r=48000:a=0.3,highpass=f=500,lowpass=f=5000,volume=0.22[n];"
               "aevalsrc=exprs='0.10*sin(2*PI*2900*t+4*sin(2*PI*11*t))*lt(mod(t,3.7),0.14)"
               "+0.07*sin(2*PI*3600*t+3*sin(2*PI*17*t))*lt(mod(t+1.3,5.3),0.1)':s=48000[b];[n][b]amix=inputs=2:normalize=0"),
    "temple": f"{_BROWN},lowpass=f=350,volume=0.45,aecho=0.8:0.6:120:0.3",
    "night": (f"{_BROWN},lowpass=f=300,volume=0.25[n];aevalsrc=exprs='0.045*sin(2*PI*4400*t)*lt(mod(t,0.06),0.025)"
              "*lt(mod(t,1.3),0.6)':s=48000[b];[n][b]amix=inputs=2:normalize=0"),
    "water": (f"anoisesrc=c=white:r=48000:a=0.3,bandpass=f=1200:width_type=o:w=2,volume=0.3[n];{_BROWN},lowpass=f=250,"
              "volume=0.25[l];[n][l]amix=inputs=2:normalize=0"),
    "magic": (f"{_BROWN},lowpass=f=500,volume=0.35,tremolo=f=0.2:d=0.6[n];aevalsrc=exprs='0.025*sin(2*PI*880*t)*(0.5+0.5*"
              "sin(2*PI*0.25*t))+0.018*sin(2*PI*1320*t)*(0.5+0.5*sin(2*PI*0.17*t))':s=48000[b];[n][b]amix=inputs=2:normalize=0"),
    "room": f"{_BROWN},lowpass=f=300,volume=0.3",
}


def _has(text: str, words: tuple[str, ...]) -> bool:
    """Whole English words ("star" is not in "stark"); Khmer has no spaces between words, so a plain substring."""
    return any((w in text) if not w.isascii() else re.search("(?<![a-z])" + re.escape(w) + "s?(?![a-z])", text) for w in words)


def ambience_for(scene: dict) -> str:
    """The location decides (a jungle scene with a glowing stone is still a jungle); night overrides it."""
    where = str(scene.get("location") or "").lower()
    full = " ".join(str(scene.get(k) or "") for k in ("location", "visual", "lighting", "summary")).lower()
    if _has(f"{where} {scene.get('lighting') or ''}".lower(), AMBIENCE_WORDS[0][1]):
        return "night"
    for text in (where, full):
        for kind, words in AMBIENCE_WORDS:
            if _has(text, words):
                return kind
    return "room"


def movie_name(version: int, quality: str, ext: str = "mp4") -> str:
    return f"movie-sb{version}-{quality}.{ext}"


# ------------------------------------------------------------------ checks
def render_key(quality: str, source: str = "stills") -> str:
    """Scene clips made from generated AI video shots are kept next to the still renders, under ``real-<quality>``."""
    return f"real-{quality}" if source == "real" else quality


def check_ready(settings: Settings, project: dict, sb: dict, quality: str, source: str = "stills") -> list[str]:
    """Problems that block assembly (empty list = ready): every scene approved, rendered and unchanged since."""
    rkey = render_key(quality, source)
    sp = projects.screenplay(settings, project["id"], sb["screenplay_version"]) or {}
    scenes = {sc["seq"]: sc for sc in sp.get("scenes") or []}
    cast = {c["name"].lower(): c for c in characters.list_characters(settings, project["universe"])}
    size = scenerender.SIZES[quality][sb["settings"].get("aspect", "9:16")]
    problems = []
    if not sb["frames"]:
        return ["The storyboard has no scenes"]
    for f in sb["frames"]:
        seq = f["seq"]
        info = (f.get("render") or {}).get(rkey) or {}
        if source != "real" and not f.get("approved"):
            problems.append(f"Scene {seq}: approve its picture first")
        elif seq not in scenes:
            problems.append(f"Scene {seq} is not in the screenplay")
        elif not info.get("file") or not (scenerender.cache_dir(settings, project["id"]) / info["file"]).is_file():
            problems.append(f"Scene {seq}: render it in {quality} quality first" if source != "real"
                            else f"Scene {seq}: its AI video shots are not all accepted and cut yet")
        else:
            parts, _ = scenerender.spoken_parts(scenes[seq], cast, project["lang"], project.get("genre") or "")
            silent = None if parts else max(scenerender.MIN_SCENE, min(scenerender.MAX_SILENT, float(scenes[seq].get("duration_s") or 5)))
            extra = {"picture_key": info["picture_key"]} if info.get("picture_key") else {}
            if scenerender.scene_key(f | {"silent_seconds": silent} | extra, parts, size, settings) != info.get("key"):
                problems.append(f"Scene {seq} changed after it was rendered: render it again")
    return problems


# ------------------------------------------------------------------ title and credits
def _esc(text: str) -> str:
    return " ".join(str(text).replace("\\", "/").replace("{", "(").replace("}", ")").split())


def _lines(text: str, width_px: int, fs: int) -> list[str]:
    return cap.wrap(_esc(text), cap.default_width(text, width_px, fs)) or [""]


def _ass(size: tuple[int, int], font: str, styles: dict[str, tuple[int, str, bool]], text: str, seconds: float) -> str:
    w, h = size
    head = (f"[Script Info]\nScriptType: v4.00+\nPlayResX: {w}\nPlayResY: {h}\nWrapStyle: 2\nScaledBorderAndShadow: yes\n\n"
            "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, "
            "Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, "
            "MarginR, MarginV, Encoding\n")
    for name, (fs, colour, bold) in styles.items():
        head += (f"Style: {name},{font},{fs},{colour},&H00FFFFFF,&H00000000,&H80000000,{-1 if bold else 0},0,0,0,100,100,0,0,1,"
                 f"{max(2, fs // 16)},1,5,{int(w * 0.07)},{int(w * 0.07)},0,1\n")
    cs = int(round(seconds * 100))
    end = f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"
    return head + ("\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
                   f"Dialogue: 0,0:00:00.00,{end},{next(iter(styles))},,0,0,0,,{text}\n")


def card_seconds(story_s: float, credit_lines: int) -> tuple[float, float]:
    """(title, credits) seconds: the full length, but in proportion for a film shorter than a minute."""
    full = max(CREDITS_MIN_S, credit_lines * CREDITS_PER_LINE)
    if story_s >= SHORT_FILM_S:
        return TITLE_S, round(full, 2)
    return round(max(2.5, min(TITLE_S, story_s * 0.12)), 2), round(min(full, max(4.0, story_s * 0.2)), 2)


def title_text(project: dict, sp: dict, size: tuple[int, int]) -> tuple[str, dict]:
    w = size[0]
    big, small = round(w * 0.075), round(w * 0.042)
    data = sp.get("data") or {}
    main = project["title"]
    english = str(data.get("title") or "").strip()
    if data.get("title_km") and not any("\u1780" <= ch <= "\u17ff" for ch in main):
        main, english = data["title_km"], main  # a Khmer film opens with a Khmer title, the English one below it
    text = r"\N".join(_lines(main, int(w * 0.86), big))
    if english and english.lower() != main.lower():
        text += r"\N{\rSub}" + r"\N".join(_lines(english, int(w * 0.86), small))
    return text, {"Title": (big, "&H00FFFFFF", True), "Sub": (small, "&H0000D4FF", False)}


def credit_rows(settings: Settings, project: dict, sp: dict, sb: dict, music_credit: str | None, ambience: bool,
                video_models: list[str] | None = None) -> list[tuple[str, str]]:
    """(label, value) rows of the end credits, in the project language; honest about every source."""
    lab = LABELS.get(project["lang"], LABELS["en"])
    rows: list[tuple[str, str]] = [("", project["title"])]
    llm = str((sp.get("data") or {}).get("_llm") or sp.get("source") or "").strip()
    story = lab["ai_story"].format(src=llm) if llm else ""
    if any(sc.get("edited") for sc in sp.get("scenes") or []):
        story = f"{story} · {lab['edited']}" if story else lab["edited"]
    if story:
        rows.append((lab["story"], story))
    rows.append((lab["cast"], ""))
    speakers = {str(d.get("character") or "").lower() for sc in sp.get("scenes") or [] for d in sc.get("dialogue") or []}
    for c in characters.list_characters(settings, project["universe"]):
        if c["kind"] == "narrator" or c["name"].lower() in speakers:
            voice = c.get("voice") or {}
            v = voice.get("voice_id") or ""
            vname = v.split("-")[-1].replace("Neural", "") if v else "default"
            who = lab["narrator"] if c["kind"] == "narrator" else c["name"]
            rows.append(("", f"{who} · VoxCPM2" if voice.get("preset_id") else f"{who} · {vname} (Edge TTS)"))
    sources = {str(f.get("image_source") or "") for f in sb["frames"]}
    # short model names ("LCM_Dreamshaper_v7", not "SimianLuo/LCM_Dreamshaper_v7"): long tokens cannot wrap
    ai = sorted({(s.split("(", 1)[1].rstrip(")") if "(" in s else s).split("/")[-1] for s in sources if s.startswith("ai_image")})
    if video_models:
        rows.append((lab["pictures"], lab["ai_video"].format(src=", ".join(video_models))))
    else:
        rows.append((lab["pictures"], lab["ai_pictures"].format(src=", ".join(ai)) if ai else lab["other_pictures"]))
    rows.append((lab["music"], music_credit or lab["no_music"]))
    if ambience:
        rows.append((lab["ambience"], lab["amb_value"]))
    rows.append(("", lab["made"]))
    return rows


def credits_text(rows: list[tuple[str, str]], size: tuple[int, int]) -> tuple[str, dict, int]:
    w, h = size
    fs = round(w * 0.042)
    out: list[str] = []
    for i, (label, value) in enumerate(rows):
        if out and (label or i == len(rows) - 1):
            out.append("")  # a blank line before every section and before the closing line
        if label:
            out.append(r"{\rHead}" + r"\N".join(_lines(label, int(w * 0.86), fs)))
        if value:
            out.append(r"{\rLine}" + r"\N".join(_lines(value, int(w * 0.86), fs)))
    n = sum(x.count(r"\N") + 1 for x in out)
    while n * fs * 1.5 > h * 0.86 and fs > 14:  # shrink to fit one static page
        fs -= 2
    return r"\N".join(out), {"Line": (fs, "&H00FFFFFF", False), "Head": (fs, "&H0000D4FF", True)}, n


def _card(ctx, ass_text: str, seconds: float, size: tuple[int, int], out: Path, background: Path | None) -> None:  # type: ignore[no-untyped-def]
    """A silent card clip with the same codecs as the scene clips (so they join without re-encoding)."""
    w, h = size
    work = out.parent
    (work / f"{out.stem}.ass").write_text(ass_text, encoding="utf-8")
    sub = f"ass={out.stem}.ass"
    if ctx.settings.fonts_dir:
        sub += f":fontsdir={filter_escape(Path(ctx.settings.fonts_dir).as_posix())}"
    if background:
        src = ["-loop", "1", "-framerate", "30", "-i", background]
        bg = f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},boxblur=12:2,eq=brightness=-0.28,format=yuv420p,"
    else:
        src = ["-f", "lavfi", "-i", f"color=c=0x0b0b10:s={w}x{h}:r=30"]
        bg = ""
    vf = f"{bg}fade=t=in:st=0:d={FADE},fade=t=out:st={seconds - FADE:.3f}:d={FADE},{sub}"
    ctx.ffmpeg([*src, "-f", "lavfi", "-i", f"anullsrc=r={AUDIO_RATE}:cl=stereo", "-map", "0:v", "-map", "1:a", "-vf", vf,
                "-t", f"{seconds:.3f}", *video_encode_args(), *audio_encode_args(), *mp4_args(), out.name], cwd=work)


# ------------------------------------------------------------------ audio beds and subtitles
def _bed(ctx, kind: str, seconds: float, out: Path) -> None:  # type: ignore[no-untyped-def]
    graph = (AMBIENCE[kind] if kind else "anullsrc=r=48000:cl=stereo") + \
        f",aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,afade=t=in:d={FADE},afade=t=out:st={max(0.0, seconds - FADE):.3f}:d={FADE}[out]"
    ctx.ffmpeg(["-filter_complex", graph, "-map", "[out]", "-t", f"{seconds:.3f}", "-c:a", "pcm_s16le", out])


def _music(ctx, choice: str, project: dict, sp: dict) -> tuple[Path | None, str | None]:  # type: ignore[no-untyped-def]
    if choice == "none":
        return None, None
    if choice == "auto" or choice in music.TRACKS:
        tid = choice if choice in music.TRACKS else music.track_for_mood(
            " ".join([project.get("genre") or "", "story"] + [str(sc.get("mood") or "") for sc in sp.get("scenes") or []]))
        asset = music.ensure_track(ctx.settings, tid)
    else:
        asset, _ = ctx.asset_path(choice, "audio")
    _, path = ctx.asset_path(asset["id"], "audio")
    name = str(asset.get("original_name") or asset.get("filename") or "music").rsplit(".", 1)[0]
    return path, f"{name} — {asset.get('license') or 'licence not recorded'}"


def _director_audio(ctx, pid: str, version: int, i: int, first_scene: int, n_scenes: int, sb: dict, seconds: float,  # type: ignore[no-untyped-def]
                    out: Path) -> Path:
    """AI Sound Director audio for clip ``i``: opening music (title), the scene mix, ending music (credits)."""
    from ..sound import director

    k = i - first_scene
    if 0 <= k < n_scenes:
        seq = int(sb["frames"][k]["seq"])
        f = director.scene_mix_for(ctx.settings, pid, version, seq, seconds)
        if not f:
            raise ProviderError(f"Scene {seq} has no sound design for its current clip: run the AI Sound Director first")
        src = f
    else:
        src = director.movie_music(ctx.settings, pid, version, "opening" if k < 0 else "ending", seconds, 7 if k < 0 else 11)
    ctx.ffmpeg(["-i", src, "-af", f"aformat=sample_fmts=s16:sample_rates=48000:channel_layouts=stereo,apad,atrim=0:{seconds:.3f}",
                "-c:a", "pcm_s16le", out])
    return out


def measure_loudness(path: Path) -> dict:
    p = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-i", str(path), "-vn", "-af", "ebur128=peak=true", "-f", "null", "-"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600)
    summary = p.stderr[p.stderr.rfind("Summary:"):] if "Summary:" in p.stderr else ""
    lufs = re.search(r"I:\s+(-?[\d.]+) LUFS", summary)
    peak = re.search(r"Peak:\s+(-?[\d.]+|-inf) dBFS", summary)
    return {"lufs": float(lufs.group(1)) if lufs else None,
            "true_peak": float(peak.group(1)) if peak and peak.group(1) != "-inf" else None}


# ------------------------------------------------------------------ job
def run(ctx) -> tuple[list[str], dict]:  # type: ignore[no-untyped-def]
    """Worker job 'movie_assemble': params {project_id, version, quality, music, music_volume, ducking, ambience,
    ambience_volume, titles, credits}."""
    s = ctx.settings
    pr = ctx.params
    pid, version = pr["project_id"], int(pr["version"])
    quality = pr.get("quality") or "preview"
    source = "real" if pr.get("source") == "real" else "stills"
    rkey = render_key(quality, source)
    p = projects.get(s, pid)
    sb = storyboard.get(s, pid, version)
    if not p or not sb:
        raise ProviderError("Storyboard not found")
    if problems := check_ready(s, p, sb, quality, source):
        raise ProviderError("; ".join(problems[:6]))
    sp = projects.screenplay(s, pid, sb["screenplay_version"]) or {}
    scenes = {sc["seq"]: sc for sc in sp.get("scenes") or []}
    cast = {c["name"].lower(): c for c in characters.list_characters(s, p["universe"])}
    aspect = sb["settings"].get("aspect", "9:16")
    size = scenerender.SIZES[quality][aspect]
    work = ctx.work
    storyboard.save(s, pid, version, status="assembling")
    try:
        # 1. title and credits cards
        ctx.progress(5, "Title and credits")
        director_sound = pr.get("sound") == "director"  # AI Sound Director scene mixes (stems + QC) instead of beds
        music_path, music_credit = (None, "TUFU AI Sound Director — original synthesised score, ambience and effects") if director_sound             else _music(ctx, str(pr.get("music") or "auto"), p, sp)
        models = sorted({m for f in sb["frames"] for m in ((f.get("render") or {}).get(rkey) or {}).get("models") or []})             if source == "real" else []
        use_amb = bool(pr.get("ambience", True))
        clips: list[Path] = []
        title_s = 0.0
        title_len, _ = card_seconds(sum(float(f["render"][rkey].get("duration") or 0) for f in sb["frames"]), 0)
        if pr.get("titles", True):
            text, styles = title_text(p, sp, size)
            first = storyboard.frames_dir(s, pid) / str(sb["frames"][0].get("image") or "-")
            _card(ctx, _ass(size, s.caption_font, styles, text, title_len), title_len, size, work / "title.mp4",
                  first if first.is_file() else None)
            clips.append(work / "title.mp4")
            title_s = title_len
        cache = scenerender.cache_dir(s, pid)
        scene_clips = [cache / f["render"][rkey]["file"] for f in sb["frames"]]
        clips += scene_clips
        credits_s = 0.0
        if pr.get("credits", True):
            rows = credit_rows(s, p, sp, sb, music_credit, use_amb, models)
            text, styles, n = credits_text(rows, size)
            _, credits_s = card_seconds(sum(float(f["render"][rkey].get("duration") or 0) for f in sb["frames"]), n)
            _card(ctx, _ass(size, s.caption_font, styles, text, credits_s), credits_s, size, work / "credits.mp4", None)
            clips.append(work / "credits.mp4")

        # 2. join the picture + speech without re-encoding
        ctx.check()
        ctx.progress(25, "Joining title, scenes and credits")
        lst = work / "movie.txt"
        lst.write_text("".join(f"file '{c.as_posix()}'\n" for c in clips), encoding="utf-8")
        joined = work / "joined.mp4"
        ctx.ffmpeg(["-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", joined])
        durations = [float(media_info(c).duration or 0) for c in clips]
        total = round(sum(durations), 3)

        # 3. ambience beds (one per scene; silence on the cards) and subtitles on the movie timeline
        ctx.progress(40, "Ambience and subtitles")
        offsets, t = [], 0.0
        for d in durations:
            offsets.append(t)
            t += d
        first_scene = 1 if title_s else 0
        beds: list[Path] = []
        kinds: dict[int, str] = {}
        sub_km: list[cap.Cue] = []
        sub_en: list[cap.Cue] = []
        fs = round(min(size) * 0.055)
        for i in range(len(clips)):
            k = i - first_scene
            is_scene = 0 <= k < len(scene_clips)
            kind = ""
            if is_scene:
                sc = scenes[sb["frames"][k]["seq"]]
                kind = ambience_for(sc) if use_amb else ""
                kinds[sc["seq"]] = kind
                for english, target in ((False, sub_km), (True, sub_en)):
                    for cue in scenerender.scene_cues(s, sc, cast, p["lang"], size[0], fs, english=english, genre=p.get("genre") or ""):
                        target.append(cap.Cue(round(cue.start + offsets[i], 3), round(min(cue.end, durations[i]) + offsets[i], 3), cue.text))
            bed = work / f"bed{i:03d}.wav"
            if director_sound:
                bed = _director_audio(ctx, pid, version, i, first_scene, len(scene_clips), sb, durations[i], bed)
            else:
                _bed(ctx, kind, durations[i], bed)
            beds.append(bed)
        blst = work / "beds.txt"
        blst.write_text("".join(f"file '{b.as_posix()}'\n" for b in beds), encoding="utf-8")
        amb = work / "ambience.wav"
        ctx.ffmpeg(["-f", "concat", "-safe", "0", "-i", blst, "-c", "copy", amb])
        mdir = scenerender.movie_dir(s, pid)
        subs: dict[str, str] = {}
        sub_lang = p["lang"] if p["lang"] in ("km", "en") else "km"
        sub_files: list[tuple[Path, str]] = []
        for lang, cues in ((sub_lang, sub_km), ("en", sub_en)):
            if not cues or (lang == "en" and sub_lang == "en"):
                continue
            srt = mdir / movie_name(version, rkey, f"{lang}.srt")
            srt.write_text(cap.to_srt(cues), encoding="utf-8")
            (mdir / movie_name(version, rkey, f"{lang}.vtt")).write_text(cap.to_vtt(cues), encoding="utf-8")
            subs[lang] = srt.name
            sub_files.append((srt, {"km": "khm", "en": "eng"}[lang]))

        # 4. final mix: speech + (music + ambience, ducked under speech), loudness-normalised; picture copied
        ctx.check()
        ctx.progress(60, "Mixing music, ambience and voices")
        mv = min(1.0, max(0.0, float(pr.get("music_volume", 0.22))))
        av = min(1.5, max(0.0, float(pr.get("ambience_volume", 0.6))))
        args: list[object] = ["-i", joined, "-i", amb]
        fc = [f"[0:a]{AUDIO_NORM}[speech]", f"[1:a]{AUDIO_NORM},volume={av:.3f}[amb]"]
        bed_label = "amb"
        if director_sound:  # the scene mixes already hold dialogue, music, ambience and effects
            fc = [f"[1:a]{AUDIO_NORM}[mix]"]
        elif music_path:
            args += ["-stream_loop", "-1", "-i", music_path]
            fc.append(f"[2:a]{AUDIO_NORM},volume={mv:.3f},atrim=0:{total:.3f},asetpts=N/SR/TB,afade=t=in:d=2,"
                      f"afade=t=out:st={max(0.0, total - 3):.3f}:d=3[mus]")
            fc.append("[mus][amb]amix=inputs=2:duration=first:normalize=0[bed]")
            bed_label = "bed"
        if director_sound:
            pass
        elif pr.get("ducking", True):
            fc.append("[speech]asplit=2[sp][sc]")
            fc.append(f"[{bed_label}][sc]{SIDECHAIN}[duck]")
            fc.append("[sp][duck]amix=inputs=2:duration=first:normalize=0[mix]")
        else:
            fc.append(f"[speech][{bed_label}]amix=inputs=2:duration=first:normalize=0[mix]")
        fc.append(f"[mix]loudnorm=I={TARGET_LUFS}:TP={TARGET_TP}:LRA=11,aresample={AUDIO_RATE},atrim=0:{total:.3f}[aout]")
        sub_in = 3 if music_path else 2  # inputs: 0 joined, 1 ambience, 2 music (when used), then subtitle files
        for srt, _ in sub_files:
            args += ["-i", srt]
        maps: list[object] = ["-map", "0:v", "-map", "[aout]"]
        meta: list[object] = []
        for j, (_, code) in enumerate(sub_files):
            maps += ["-map", f"{sub_in + j}:s"]
            meta += [f"-metadata:s:s:{j}", f"language={code}"]
        out = mdir / movie_name(version, rkey)
        tmp = out.with_suffix(".part.mp4")
        ctx.ffmpeg([*args, "-filter_complex", ";".join(fc), *maps, "-c:v", "copy", *audio_encode_args(),
                    *(["-c:s", "mov_text", *meta] if sub_files else []), "-t", f"{total:.3f}", *mp4_args(), tmp])
        info = media_info(tmp)
        if not info.has_audio or (info.width, info.height) != size or abs(float(info.duration or 0) - total) > 1.0:
            tmp.unlink(missing_ok=True)
            raise ProviderError("The assembled movie failed its check (size, audio or length)")
        tmp.replace(out)
        ctx.progress(90, "Measuring loudness")
        loud = measure_loudness(out)
        result = {"file": out.name, "quality": quality, "duration": round(float(info.duration or 0), 2), "size": list(size),
                  "scenes": len(scene_clips), "title_seconds": title_s, "credits_seconds": credits_s,
                  "music": music_credit, "music_volume": mv, "ducking": bool(pr.get("ducking", True)),
                  "ambience": kinds if use_amb else {}, "ambience_volume": av, "subtitles": subs,
                  "lufs": loud["lufs"], "true_peak": loud["true_peak"], "at": time.time(), "sound": "director" if director_sound else "beds",
                  "source": source, "video_models": models,
                  # for movie QC and repair: where each scene sits on the movie timeline, and the settings used
                  "timeline": [{"seq": sb["frames"][k]["seq"], "start": round(offsets[k + first_scene], 3),
                                "end": round(offsets[k + first_scene] + durations[k + first_scene], 3)} for k in range(len(scene_clips))],
                  "params": {k: v for k, v in pr.items() if k not in ("project_id", "version")},
                  "label": ("movie: generated AI video shots (motion-checked), voices, captions, music and ambience; no lip sync"
                            if source == "real" else
                            "movie: animated stills with camera moves, voices, captions, music and ambience (not AI video)")}
        if source == "real":
            synced = [f["seq"] for f in sb["frames"] if f["render"][rkey].get("lip_sync") == "MuseTalk"]
            if synced:
                result["lip_sync_scenes"] = synced
                result["label"] = result["label"].replace("no lip sync", f"MuseTalk on {len(synced)} scenes, review required")
        for old in mdir.glob(f"{out.stem}-*"):  # trailer, posters and reels cut from the previous version no longer match
            old.unlink(missing_ok=True)
        storyboard.save(s, pid, version, movie=(sb.get("movie") or {}) | {rkey: result})
        from . import review

        review.invalidate(s, pid, version, rkey, "the movie was made again")
    finally:
        storyboard.save(s, pid, version, status="ready")
    return [], {"project_id": pid, "version": version, "movie": result}
