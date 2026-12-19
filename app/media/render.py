"""Storyboard renderer for Text→Reel and Image→Reel.

Pipeline: narration (per scene) → scene clips (animated stills / trimmed video / procedural template)
→ one final pass that joins scenes with transitions, burns ASS captions, overlays a logo and mixes
voice + music (with optional ducking) into an H.264/AAC faststart MP4.
"""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from functools import partial
from pathlib import Path
from typing import Callable

from ..context import JobContext
from ..providers import ProviderError, voxcpm
from ..providers.visual import render_template
from ..schemas import RenderOptions, Scene, StoryRenderRequest
from . import captions as cap
from .ffmpeg import FPS, audio_encode_args, media_info, mp4_args, speech_end, video_encode_args

INTERMEDIATE = [
    "-c:v",
    "libx264",
    "-preset",
    "ultrafast",
    "-crf",
    "16",
    "-pix_fmt",
    "yuv420p",
    "-r",
    str(FPS),
]
AUDIO_NORM = "aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo"


def frames(seconds: float) -> int:
    return max(1, round(seconds * FPS))


def cover(w: int, h: int) -> str:
    return f"scale={w}:{h}:force_original_aspect_ratio=increase:flags=lanczos,crop={w}:{h},setsar=1"


def framing(w: int, h: int, sc: Scene | None = None) -> str:
    """The scene's own rotation, fit and crop, filling ``w`` x ``h``. Without edits this is exactly ``cover``."""
    if sc is None:
        return cover(w, h)
    pre = {90: "transpose=1,", 180: "hflip,vflip,", 270: "transpose=2,"}.get(sc.rotate, "")
    if sc.fit == "contain":
        return (f"{pre}scale={w}:{h}:force_original_aspect_ratio=decrease:force_divisible_by=2:flags=lanczos,"
                f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1")
    if sc.zoom == 1.0 and not sc.pan_x and not sc.pan_y:
        return pre + cover(w, h)
    zw, zh = round(w * sc.zoom / 2) * 2, round(h * sc.zoom / 2) * 2
    x, y = f"(iw-ow)*{0.5 + sc.pan_x / 2:.4f}", f"(ih-oh)*{0.5 + sc.pan_y / 2:.4f}"
    return f"{pre}scale={zw}:{zh}:force_original_aspect_ratio=increase:flags=lanczos,crop={w}:{h}:{x}:{y},setsar=1"


def motion_expr(motion: str, n: int) -> tuple[str, str, str]:
    N = max(1, n - 1)
    center_x, center_y = "(iw-iw/zoom)/2", "(ih-ih/zoom)/2"
    if motion == "zoom_in":
        return f"1+0.15*on/{N}", center_x, center_y
    if motion == "zoom_out":
        return f"1.15-0.15*on/{N}", center_x, center_y
    if motion == "pan_right":
        return "1.15", f"(iw-iw/zoom)*on/{N}", center_y
    if motion == "pan_left":
        return "1.15", f"(iw-iw/zoom)*(1-on/{N})", center_y
    if motion == "pan_down":
        return "1.15", center_x, f"(ih-ih/zoom)*on/{N}"
    if motion == "pan_up":
        return "1.15", center_x, f"(ih-ih/zoom)*(1-on/{N})"
    if (
        motion == "ken_burns"
    ):  # slow zoom in while drifting from top-left towards centre (eased)
        e = f"(0.5-0.5*cos(PI*on/{N}))"
        return (
            f"1.05+0.17*{e}",
            f"(iw-iw/zoom)*(0.25+0.25*{e})",
            f"(ih-ih/zoom)*(0.2+0.3*{e})",
        )
    if motion == "dolly":  # eased push-in with a slight rise
        e = f"(0.5-0.5*cos(PI*on/{N}))"
        return f"1+0.22*{e}", center_x, f"(ih-ih/zoom)*(0.55-0.15*{e})"
    return "1", "0", "0"


AUTO_MOTIONS = ["zoom_in", "pan_right", "ken_burns", "zoom_out", "pan_left", "pan_up"]


def _rgb_grade(curves: list[list[float]], matrix: list[list[float]]) -> str:
    """RGB look as per-channel cubic curves (lutrgb: a 256-entry table per channel) then a 3x3 colour matrix."""

    def expr(c: list[float]) -> str:
        a, b, k, d = c
        x = "(val/255)"
        return f"clip(255*({a}*{x}*{x}*{x}+{b}*{x}*{x}+{k}*{x}+{d}),0,255)"  # quoted: commas need no escaping

    r, g, b = (expr(c) for c in curves)
    m = ":".join(f"{o}{i}={matrix['rgb'.index(o)]['rgb'.index(i)]}" for o in "rgb" for i in "rgb")
    return f"format=rgb24,lutrgb=r='{r}':g='{g}':b='{b}',colorchannelmixer={m},format=yuv420p"


# Colour grades. The tints were defined with FFmpeg's colorbalance, which measured ~0.4 s per second of
# 1080x1920 video (most of the final pass). They are now curves + a colour matrix fitted to colorbalance's
# output on real frames and the whole colour cube (mean error ~1/255; scripts/fit_grades.py, PROGRESS.md),
# about 4-5x cheaper.
GRADE_FIT = {"cinematic": {"curves": [[-0.29501, 0.33475, 0.99499, -0.019], [0.0, -0.0, 1.0, 0.0], [-0.05054, 0.14229, 0.83021, 0.03503]], "matrix": [[0.95958, 0.01912, 0.03804], [0.0, 1.0, -0.0], [-0.03644, -0.02325, 1.05859]]}, "warm": {"curves": [[0.07216, -0.04797, 0.93355, 0.04393], [-0.07605, 0.14437, 0.91149, 0.01735], [-0.22087, 0.31598, 0.9319, -0.02459]], "matrix": [[1.03108, -0.0166, -0.02501], [-0.00489, 1.00902, -0.006], [0.02571, 0.01421, 0.96206]]}, "cool": {"curves": [[-0.25336, 0.34671, 0.91656, -0.02046], [0.0, -0.0, 1.0, 0.0], [0.01348, 0.02315, 0.9012, 0.0506]], "matrix": [[0.98059, 0.00711, 0.01835], [-0.0, 1.0, -0.0], [-0.03418, -0.01936, 1.04823]]}}
GRADES = {
    "cinematic": "eq=contrast=1.08:saturation=0.9:gamma=0.97," + _rgb_grade(**GRADE_FIT["cinematic"]),
    "warm": _rgb_grade(**GRADE_FIT["warm"]) + ",eq=saturation=1.08",
    "cool": _rgb_grade(**GRADE_FIT["cool"]) + ",eq=saturation=0.95",
    "vivid": "eq=contrast=1.06:saturation=1.3",
    "bw": "hue=s=0,eq=contrast=1.12",
    "vintage": "curves=preset=vintage,eq=saturation=0.85",
}
LEGACY_GRADES = {  # the original definitions, kept for comparison tests
    "cinematic": "eq=contrast=1.08:saturation=0.9:gamma=0.97,colorbalance=rs=-0.04:bs=0.05:rh=0.05:bh=-0.04",
    "warm": "colorbalance=rs=0.06:gs=0.02:bs=-0.05:rm=0.04:bm=-0.04,eq=saturation=1.08",
    "cool": "colorbalance=rs=-0.05:bs=0.07:rm=-0.03:bm=0.05,eq=saturation=0.95",
}


def effects_chain(effects, size: tuple[int, int], *, grade: bool = True) -> str:  # type: ignore[no-untyped-def]
    """FFmpeg filters for colour grade / vignette / grain / letterbox ("" when nothing is enabled).

    ``grade=False`` leaves the grade out: the story renderer grades each scene clip instead (once per still).
    """
    w, h = size
    f: list[str] = []
    if grade and effects.grade in GRADES:
        f.append(GRADES[effects.grade])
    if effects.vignette:
        f.append("vignette=angle=PI/5")
    if effects.grain:
        f.append("noise=alls=7:allf=t")
    if getattr(effects, "flicker", False):
        f.append("eq=brightness='0.018*sin(2*PI*t*1.7)+0.01*sin(2*PI*t*5.3)':eval=frame")
    if effects.letterbox:
        bar = int(h * 0.045)
        f.append(
            f"drawbox=x=0:y=0:w={w}:h={bar}:color=black:t=fill,drawbox=x=0:y={h - bar}:w={w}:h={bar}:color=black:t=fill"
        )
    return ",".join(f)


def progress_bar_graph(src: str, dst: str, size: tuple[int, int], total: float, color: str) -> str:
    """Filtergraph snippet: a bar along the bottom edge sliding in from the left, full at the end of the video.

    (drawbox cannot animate its size over time, so a solid-colour strip is overlaid at a time-based x.)
    """
    w, h = size
    bh = max(6, round(h * 0.006))
    c = "0x" + color.lstrip("#")
    return (
        f"color=c={c}:s={w}x{bh}:r={FPS}:d={total:.3f},format=yuv420p[pbar];"  # YUV strip: no RGB conversion
        f"[{src}][pbar]overlay=x='-w+w*min(t/{total:.3f},1)':y=H-h:eval=frame:format=yuv420[{dst}]"
    )


EXPORT_CRF = {"high": 17, "standard": 20, "small": 25}


def image_clip(
    ctx: JobContext,
    src: Path,
    seconds: float,
    motion: str,
    size: tuple[int, int],
    out: Path,
    grade: str = "",
    sc: Scene | None = None,
) -> None:
    w, h = size
    n = frames(seconds)
    if motion == "parallax":
        return parallax_clip(ctx, src, n, size, out, grade)
    z, x, y = motion_expr(motion, n)
    sw, sh = w * 2, h * 2  # oversample to reduce zoompan jitter
    # the grade runs before zoompan, i.e. once on the still instead of on every output frame
    pre = f"{grade}," if grade else ""
    vf = f"{pre}{framing(sw, sh, sc)},zoompan=z='{z}':x='{x}':y='{y}':d={n}:s={w}x{h}:fps={FPS},setsar=1,format=yuv420p"
    ctx.ffmpeg(["-i", src, "-vf", vf, "-frames:v", n, "-an", *INTERMEDIATE, out])


def parallax_mask(work: Path, size: tuple[int, int]) -> Path:
    """Soft elliptical foreground mask (centre / lower-centre, where subjects usually are)."""
    from PIL import Image, ImageDraw, ImageFilter

    w, h = size
    path = work / f"parallax-mask-{w}x{h}.png"
    if not path.exists():
        work.mkdir(parents=True, exist_ok=True)
        im = Image.new("L", (w, h), 0)
        ImageDraw.Draw(im).ellipse((w * 0.12, h * 0.2, w * 0.88, h * 0.98), fill=255)
        im.filter(ImageFilter.GaussianBlur(min(w, h) * 0.08)).save(path)
    return path


def parallax_clip(ctx: JobContext, src: Path, n: int, size: tuple[int, int], out: Path, grade: str = "") -> None:
    """Pseudo-parallax (2.5D) from one still: a blurred background drifts one way while a masked, slowly
    zooming foreground drifts the other. An effect on a still image, not generative motion."""
    w, h = size
    N = max(1, n - 1)
    e = f"(0.5-0.5*cos(PI*on/{N}))"
    pre = f"{grade}," if grade else ""
    bw, bh = w * 3 // 2, h * 3 // 2
    graph = (
        f"[0:v]{pre}split[a][b];"
        f"[a]{cover(bw, bh)},gblur=sigma=4,zoompan=z='1.12':x='(iw-iw/zoom)*(0.2+0.6*{e})':y='(ih-ih/zoom)/2':d={n}:s={w}x{h}:fps={FPS}[bg];"
        f"[b]{cover(w * 2, h * 2)},zoompan=z='1.06+0.08*{e}':x='(iw-iw/zoom)*(0.6-0.2*{e})':y='(ih-ih/zoom)*0.5':d={n}:s={w}x{h}:fps={FPS},"
        f"format=yuva420p[fg0];[1:v]format=gray,scale={w}:{h},fps={FPS}[m];[fg0][m]alphamerge[fg];"
        f"[bg][fg]overlay=0:0:format=auto,setsar=1,format=yuv420p[v]"
    )
    mask = parallax_mask(ctx.work, size)
    ctx.ffmpeg(["-i", src, "-loop", "1", "-i", mask, "-filter_complex", graph, "-map", "[v]", "-frames:v", n, "-an",
                *INTERMEDIATE, out])


def video_clip(
    ctx: JobContext,
    src: Path,
    seconds: float,
    trim_start: float,
    size: tuple[int, int],
    out: Path,
    grade: str = "",
    sc: Scene | None = None,
) -> None:
    w, h = size
    n = frames(seconds)
    speed = sc.speed if sc else 1.0
    fast = "" if speed == 1.0 else f"setpts=(PTS-STARTPTS)/{speed:g},"
    view = framing(w, h, sc)
    post = f",{grade}" if grade else ""
    src_dur, src_px = _clip_info(src)
    keeps_sound = bool(sc and sc.clip_volume > 0)  # sound cannot follow a backwards picture
    if speed == 1.0 and not keeps_sound and 0 < src_dur - trim_start < seconds - 0.05 and src_dur - trim_start <= 8 and 0 < src_px <= 1280 * 1280:
        # short, small clip (e.g. a 2-5 s AI video) under a longer scene: play forward then backward (boomerang)
        # instead of jumping back to the first frame. Buffered at the clip's own size (<= ~0.4 GB), scaled after.
        clip_frames = max(1, int((src_dur - trim_start) * FPS))
        vf = (f"fps={FPS},split[f][b];[b]reverse[r];[f][r]concat=n=2:v=1:a=0,"
              f"loop=loop=-1:size={2 * clip_frames}:start=0,{view}{post},format=yuv420p")
        ctx.ffmpeg(["-ss", f"{trim_start:.3f}", "-i", src, "-an", "-vf", vf, "-frames:v", n, *INTERMEDIATE, out])
        return
    ctx.ffmpeg(
        [
            "-stream_loop",
            "-1",
            "-ss",
            f"{trim_start:.3f}",
            "-i",
            src,
            "-an",
            "-vf",
            f"{fast}{view}{post},fps={FPS},format=yuv420p",
            "-frames:v",
            n,
            *INTERMEDIATE,
            out,
        ]
    )


def _clip_info(path: Path) -> tuple[float, int]:
    """(duration, width*height) or (0, 0) when unknown."""
    from .ffmpeg import media_info

    try:
        i = media_info(path)
        return float(i.duration or 0), int((i.width or 0) * (i.height or 0))
    except Exception:  # noqa: BLE001 - unknown: keep the plain loop
        return 0.0, 0


def run_parallel(
    ctx: JobContext, tasks: list[Callable[[], None]], workers: int, done: Callable[[int], None] | None = None
) -> None:
    """Run independent ffmpeg steps on a few threads; the first failure (or cancellation) is raised."""
    if workers <= 1 or len(tasks) <= 1:
        for k, t in enumerate(tasks):
            t()
            if done:
                done(k + 1)
        return
    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="clip") as pool:
        futures = [pool.submit(t) for t in tasks]
        try:
            for k, f in enumerate(as_completed(futures)):
                f.result()
                if done:
                    done(k + 1)
        except BaseException:
            for f in futures:
                f.cancel()
            raise


def caption_font_size(opts: RenderOptions) -> int:
    w, h = opts.size
    return opts.captions.font_size or round(min(w, h) * 0.062)


def build_cues(
    scenes: list[Scene],
    starts: list[float],
    durs: list[float],
    sentences: list[list[tuple[float, float, str]]],
    voice_durs: list[float | None],
    opts: RenderOptions,
    words: list[list[tuple[float, float, str]]] | None = None,
) -> tuple[list[cap.Cue], list[cap.Cue]]:
    w, _ = opts.size
    fs = caption_font_size(opts)
    cues: list[cap.Cue] = []
    overlays: list[cap.Cue] = []
    for i, s in enumerate(scenes):
        st, d = starts[i], durs[i]
        if s.overlay_text.strip():
            overlays.append(
                cap.Cue(st + 0.15, st + max(0.5, d - 0.15), s.overlay_text.strip())
            )
        if s.caption_cues:
            for c in s.caption_cues:
                if c.start < d:
                    cues.append(cap.Cue(st + c.start, st + min(d, c.end), c.text))
            continue
        text = s.narration.strip()
        if not text:
            continue
        width = opts.captions.max_chars or cap.default_width(text, w, fs)
        scene_words = [
            (st + a, st + min(b, d), t)
            for a, b, t in (words[i] if words else [])
            if a < d
        ]
        if scene_words:  # word/phrase-timed cues from the TTS service
            cues += cap.cues_from_words(scene_words, width, st + d - 0.05)
            continue
        usable = [x for x in sentences[i] if x[2].strip() and x[0] < d]
        if usable:
            for a, b, t in usable:
                cues += cap.chunk_cues(t.strip(), st + a, st + min(b, d), width)
        else:
            end = voice_durs[i] if voice_durs[i] else d - 0.2
            cues += cap.chunk_cues(
                text, st + 0.1, st + max(0.6, min(end, d - 0.05)), width
            )
    # remove overlaps (keeps cues readable if boundaries overlap)
    cues.sort(key=lambda c: c.start)
    for a, b in zip(cues, cues[1:]):
        if a.end > b.start:
            a.end = b.start
    return [c for c in cues if c.end - c.start >= 0.05], overlays


FIT_PAUSE = 0.45  # pause after each scene's narration when pacing="fit_voice"
FIT_END_HOLD = 0.6  # extra hold on the last narrated scene
FIT_MIN_SCENE = 1.8  # shortest scene, so a visual is on screen long enough to register


def render_story(ctx: JobContext, req: StoryRenderRequest) -> tuple[list[str], dict]:
    sb, opts, s = req.storyboard, req.options, ctx.settings
    scenes = sb.scenes
    W, H = opts.size
    T = opts.transition_seconds
    n = len(scenes)
    durs = [sc.duration for sc in scenes]
    voice_files: list[Path | None] = [None] * n
    voice_durs: list[float | None] = [None] * n
    sentences: list[list[tuple[float, float, str]]] = [[] for _ in range(n)]
    words: list[list[tuple[float, float, str]]] = [[] for _ in range(n)]
    upload_voice: Path | None = None
    providers_used: dict[str, str] = {"script": sb.source, "voice": opts.voice.provider}

    # 1. narration
    voice_notes: list[str] = []
    voice_info: dict = {}
    if opts.voice.provider in ("edge", "voxcpm", "piper"):
        from .. import voices

        vo = opts.voice
        spec = voices.resolve(
            s,
            provider=vo.provider,
            lang=sb.lang,
            voice=vo.voice,
            rate=vo.rate,
            preset_id=vo.preset_id,
            design=vo.design,
            emotion=vo.emotion,
        )
        narrated = [i for i, sc in enumerate(scenes) if sc.narration.strip()]
        if spec.engine == "voxcpm" and vo.fallback:
            st = voxcpm.status(s)
            if not st.get("ready"):
                voice_notes.append(
                    f"VoxCPM2 unavailable ({st.get('reason', 'not ready')}); used Edge TTS instead."
                )
                spec = voices.edge_fallback(spec, sb.lang, vo.voice, vo.rate)
        if spec.engine == "piper" and vo.fallback:
            from ..providers import piper as piper_tts

            try:
                piper_tts.resolve_voice(s, vo.voice, sb.lang)
            except ProviderError as e:
                voice_notes.append(f"Piper unavailable ({e}); used Edge TTS instead.")
                spec = voices.edge_fallback(spec, sb.lang, "", vo.rate)

        def narrate_all(spec: voices.VoiceSpec) -> None:
            for k, i in enumerate(narrated):
                ctx.progress(
                    3 + 30 * k / max(1, len(narrated)),
                    f"Generating narration {k + 1}/{len(narrated)} ({ {'voxcpm': 'VoxCPM2', 'piper': 'Piper'}.get(spec.engine, 'Edge TTS')})",
                )
                res = voices.narrate(
                    s,
                    spec,
                    scenes[i].narration,
                    sb.lang,
                    ctx.work / f"voice{i}",
                    check=ctx.check,
                )
                voice_files[i], voice_durs[i], sentences[i] = (
                    res.path,
                    res.duration,
                    res.sentences,
                )
                words[i] = list(getattr(res, "words", []) or [])

        try:
            with ctx.timed("narration"):
                narrate_all(spec)
        except ProviderError as e:
            if spec.engine not in ("voxcpm", "piper") or not vo.fallback:
                raise
            voice_notes.append(
                f"{'VoxCPM2' if spec.engine == 'voxcpm' else 'Piper'} failed ({str(e)[:160]}); the whole video uses Edge TTS instead."
            )
            spec = voices.edge_fallback(spec, sb.lang, vo.voice if spec.engine == "voxcpm" else "", vo.rate)
            narrate_all(spec)
        fit = opts.pacing == "fit_voice"
        for k, i in enumerate(narrated):
            speech = float(voice_durs[i] or 0)
            if fit:
                if voice_files[i] and speech:
                    # ignore the TTS file's trailing silence, but never cut before the provider's last word timing
                    timed = max((float(x[1]) for x in sentences[i] or []), default=0.0)
                    speech = min(speech, max(speech_end(Path(voice_files[i]), speech), timed))
                # speech + a breath (+ a longer hold on the final scene so the reel doesn't end mid-word)
                tail = FIT_PAUSE + (FIT_END_HOLD if k == len(narrated) - 1 else 0.0)
                durs[i] = max(FIT_MIN_SCENE, speech + tail)
            else:
                durs[i] = max(durs[i], speech + 0.35)
        if fit:
            providers_used["pacing"] = "fit_voice"
        providers_used["voice"] = spec.label()
        if spec.engine == "voxcpm":
            voice_info = {
                "engine": "VoxCPM2 (OpenBMB, Apache-2.0)",
                "ai_generated_voice": True,
                "design": spec.design,
                "emotion": spec.emotion,
                "preset": spec.preset_name or None,
                "cloned_from_asset": spec.ref_asset_id,
                "consent": spec.consent or None,
            }
    elif opts.voice.provider == "upload":
        if not opts.voice.audio_asset_id:
            raise ValueError("Choose a narration audio file or another voice option")
        a, upload_voice = ctx.asset_path(opts.voice.audio_asset_id, "audio")
        need = float(a["duration"] or 0) + 0.3
        if need > sum(durs):
            factor = need / sum(durs)
            durs = [d * factor for d in durs]
    durs = [frames(d) / FPS for d in durs]
    if T >= min(durs):
        T = max(0.1, round(min(durs) / 3, 2))
    trans = ["cut"] + [sc.transition for sc in scenes[1:]]
    ext = [T if i < n - 1 and trans[i + 1] != "cut" else 0.0 for i in range(n)]
    starts = [sum(durs[:i]) for i in range(n)]
    total = sum(durs)
    if total > 900:
        raise ValueError(
            f"Total duration {total:.0f}s exceeds the 15 minute limit; shorten the script"
        )

    # 2. scene clips (graded here; rendered in parallel, each ffmpeg with its own threads)
    grade = GRADES.get(opts.effects.grade, "")
    clips: list[Path] = []
    clip_sound: dict[int, Path] = {}  # scenes whose source video keeps its own sound
    tasks: list[Callable[[], None]] = []
    for i, sc in enumerate(scenes):
        ctx.check()
        length = durs[i] + ext[i]
        clip = ctx.work / f"clip{i}.mp4"
        if sc.asset_id:
            a, path = ctx.asset_path(sc.asset_id)
            kind = a["kind"]
        else:
            name = sc.template or "midnight"
            path = render_template(
                name,
                (W, H),
                ctx.work / f"template{i}.jpg",
                seed=i,
                brand=(opts.brand.primary, opts.brand.accent),
            )
            kind = "image"
        if kind == "image":
            tasks.append(partial(image_clip, ctx, path, length, sc.motion, (W, H), clip, grade, sc))
        elif kind == "video":
            tasks.append(partial(video_clip, ctx, path, length, sc.trim_start, (W, H), clip, grade, sc))
            if sc.clip_volume > 0 and a.get("has_audio"):
                clip_sound[i] = path
        else:
            raise ValueError(f"Scene {i + 1}: audio files cannot be used as visuals")
        clips.append(clip)
    run_parallel(ctx, tasks, s.render_parallel, lambda k: ctx.progress(35 + 35 * k / n, f"Rendering scenes ({k}/{n} done)"))

    # 3. captions
    ctx.progress(72, "Preparing captions")
    cues, overlays = build_cues(
        scenes, starts, durs, sentences, voice_durs, opts, words
    )
    if upload_voice is not None:
        pass  # narration timing is approximate for uploaded audio (proportional by scene)
    fs = caption_font_size(opts)
    co = opts.captions
    burn_cues = cues if co.enabled else []
    ass_needed = bool(burn_cues or overlays or opts.brand.watermark_text)
    if ass_needed:
        (ctx.work / "captions.ass").write_text(
            cap.to_ass(
                burn_cues,
                (W, H),
                font=s.caption_font,
                font_size=fs,
                style=co.style,
                position=co.position,
                color=co.color,
                outline_color=co.outline_color,
                highlight_color=co.highlight_color,
                watermark=opts.brand.watermark_text,
                watermark_pos=opts.brand.position,
                overlays=overlays,
                animation=co.animation,
            ),
            encoding="utf-8",
        )

    # 4. final pass
    inputs: list[object] = []
    for c in clips:
        inputs += ["-i", c.name]
    idx = len(clips)
    fc: list[str] = []
    for i in range(n):
        fc.append(f"[{i}:v]settb=AVTB,setpts=PTS-STARTPTS,format=yuv420p[v{i}]")
    acc, acc_len = "v0", durs[0] + ext[0]
    for k in range(1, n):
        L = durs[k] + ext[k]
        if trans[k] == "cut":
            fc.append(f"[{acc}][v{k}]concat=n=2:v=1:a=0[j{k}]")
            acc_len += L
        else:
            off = acc_len - T
            fc.append(
                f"[{acc}][v{k}]xfade=transition={trans[k]}:duration={T:.3f}:offset={off:.3f}[j{k}]"
            )
            acc_len = off + L
        acc = f"j{k}"
    vlast = acc
    fx = effects_chain(opts.effects, (W, H), grade=False)  # grade already applied per scene clip
    if fx:
        fc.append(f"[{vlast}]{fx}[vfx]")
        vlast = "vfx"
    if ass_needed:
        fc.append(f"[{vlast}]{ass_filter(s)}[vsub]")
        vlast = "vsub"
    if opts.effects.progress_bar and total > 0:
        fc.append(progress_bar_graph(vlast, "vpb", (W, H), total, opts.brand.accent))
        vlast = "vpb"
    if opts.brand.logo_asset_id:
        _, logo = ctx.asset_path(opts.brand.logo_asset_id, "image")
        inputs += ["-i", logo]
        lw = int(min(W, H) * 0.18)
        m = int(min(W, H) * 0.04)
        pos = {
            "top-left": (f"{m}", f"{m}"),
            "top-right": (f"W-w-{m}", f"{m}"),
            "bottom-left": (f"{m}", f"H-h-{m}"),
            "bottom-right": (f"W-w-{m}", f"H-h-{m}"),
        }[opts.brand.position]
        fc.append(f"[{idx}:v]scale={lw}:-1,format=rgba,colorchannelmixer=aa=0.85[logo]")
        fc.append(f"[{vlast}][logo]overlay={pos[0]}:{pos[1]}:format=auto[vlogo]")
        vlast = "vlogo"
        idx += 1
    fc.append(f"[{vlast}]fps={FPS},scale=out_range=tv,format=yuv420p[vout]")

    voice_label = None
    if opts.voice.provider in ("edge", "voxcpm", "piper") and any(voice_files):
        parts = []
        for i in range(n):
            if voice_files[i]:
                inputs += ["-i", voice_files[i].name]  # type: ignore[union-attr]
                fc.append(
                    f"[{idx}:a]{AUDIO_NORM},apad,atrim=0:{durs[i]:.3f},asetpts=N/SR/TB[a{i}]"
                )
                idx += 1
            else:
                fc.append(
                    f"anullsrc=r=48000:cl=stereo,atrim=0:{durs[i]:.3f},aformat=sample_fmts=fltp[a{i}]"
                )
            parts.append(f"[a{i}]")
        fc.append(f"{''.join(parts)}concat=n={n}:v=0:a=1[voice]")
        voice_label = "voice"
    elif upload_voice is not None:
        inputs += ["-i", upload_voice]
        fc.append(
            f"[{idx}:a]{AUDIO_NORM},apad,atrim=0:{total:.3f},asetpts=N/SR/TB[voice]"
        )
        idx += 1
        voice_label = "voice"
    alast = voice_label
    mo = opts.music
    if mo.asset_id:
        _, music = ctx.asset_path(mo.asset_id, "audio")
        inputs += ["-stream_loop", "-1", "-i", music]
        fo = min(mo.fade_out, total / 2)
        chain = f"[{idx}:a]{AUDIO_NORM},volume={mo.volume:.3f},atrim=0:{total:.3f},asetpts=N/SR/TB"
        if mo.fade_in > 0:
            chain += f",afade=t=in:d={min(mo.fade_in, total / 2):.2f}"
        if fo > 0:
            chain += f",afade=t=out:st={total - fo:.3f}:d={fo:.2f}"
        fc.append(chain + "[music]")
        idx += 1
        if voice_label:
            if mo.ducking:
                fc.append("[voice]asplit=2[vmix][vsc]")
                fc.append(
                    "[music][vsc]sidechaincompress=threshold=0.03:ratio=10:attack=15:release=400[duck]"
                )
                fc.append("[vmix][duck]amix=inputs=2:duration=first:normalize=0[mix]")
            else:
                fc.append("[voice][music]amix=inputs=2:duration=first:normalize=0[mix]")
            alast = "mix"
        else:
            alast = "music"
    extra: list[str] = []
    for i, path in clip_sound.items():
        sc = scenes[i]
        inputs += ["-stream_loop", "-1", "-ss", f"{sc.trim_start:.3f}", "-i", path]
        tempo = "" if sc.speed == 1.0 else "atempo=0.5,atempo=%g," % (sc.speed / 0.5) if sc.speed < 0.5 else f"atempo={sc.speed:g},"
        fade = min(0.05, durs[i] / 4)  # no click at the cut
        fc.append(f"[{idx}:a:0]{AUDIO_NORM},{tempo}volume={sc.clip_volume:.3f},atrim=0:{durs[i]:.3f},asetpts=N/SR/TB,"
                  f"afade=t=in:d={fade:.3f},afade=t=out:st={durs[i] - fade:.3f}:d={fade:.3f},adelay={round(starts[i] * 1000)}:all=1[clip{i}]")
        extra.append(f"[clip{i}]")
        idx += 1
    for k, fx_clip in enumerate(opts.sfx):
        if fx_clip.start >= total:
            continue
        _, path = ctx.asset_path(fx_clip.asset_id, "audio")
        inputs += ["-i", path]
        fc.append(f"[{idx}:a:0]{AUDIO_NORM},volume={fx_clip.volume:.3f},adelay={round(fx_clip.start * 1000)}:all=1[sfx{k}]")
        extra.append(f"[sfx{k}]")
        idx += 1
    if extra:
        if not alast:
            fc.append(f"anullsrc=r=48000:cl=stereo,atrim=0:{total:.3f},aformat=sample_fmts=fltp[silence]")
            alast = "silence"
        fc.append(f"[{alast}]apad,atrim=0:{total:.3f}[base]")
        fc.append(f"[base]{''.join(extra)}amix=inputs={len(extra) + 1}:duration=first:normalize=0[full]")
        alast = "full"
    if alast:
        fc.append(f"[{alast}]alimiter=limit=0.95,atrim=0:{total:.3f}[aout]")

    out_name = "reel.mp4"
    args = [*inputs, "-filter_complex", ";".join(fc), "-map", "[vout]"]
    args += ["-map", "[aout]", *audio_encode_args()] if alast else ["-an"]
    args += [
        "-t",
        f"{total:.3f}",
        *video_encode_args(
            crf=EXPORT_CRF[opts.export] if opts.quality == "final" else 24
        ),
        *mp4_args(),
        str(ctx.out / out_name),
    ]
    ctx.progress(75, "Encoding final video")
    ctx.ffmpeg(args, expected=total, lo=75, hi=97, message="Encoding final video")

    # 5. sidecars + verification
    outputs = [out_name]
    if cues:
        cap.write_caption_files(cues, ctx.out)
        outputs += ["captions.srt", "captions.vtt"]
    script_text = "\n\n".join(sc.narration for sc in scenes if sc.narration.strip())
    if script_text:
        (ctx.out / "script.txt").write_text(script_text, encoding="utf-8")
        outputs.append("script.txt")
    (ctx.out / "storyboard.json").write_text(
        json.dumps(sb.model_dump(), ensure_ascii=False, indent=2), encoding="utf-8"
    )
    outputs.append("storyboard.json")
    verify = verify_output(ctx.out / out_name, (W, H), total, expect_audio=bool(alast))
    timeline = [
        {
            "id": sc.id,
            "start": round(starts[i], 3),
            "duration": round(durs[i], 3),
            "transition": trans[i],
        }
        for i, sc in enumerate(scenes)
    ]
    assets_used = sorted(
        {sc.asset_id for sc in scenes if sc.asset_id}
        | {
            x
            for x in (
                opts.voice.audio_asset_id if opts.voice.provider == "upload" else None,
                mo.asset_id,
                opts.brand.logo_asset_id,
                *[x.asset_id for x in opts.sfx],
            )
            if x
        }
    )
    licenses = []
    for aid in assets_used:
        a = ctx.assets.get(aid)
        if a:
            licenses.append(
                {
                    "asset_id": aid,
                    "name": a["original_name"],
                    "source": a["source"],
                    "license": a["license"],
                    "attribution": a.get("attribution", ""),
                    "origin": a.get("origin", ""),
                }
            )
    meta = {
        "title": req.title or sb.title,
        "lang": sb.lang,
        "mode": req.mode,
        "aspect": opts.aspect,
        "quality": opts.quality,
        "duration": verify["duration"],
        "providers": providers_used,
        "visuals": _visual_labels(scenes, ctx),
        "assets": licenses,
        "caption_timing": _timing_label(opts, sentences, scenes, words),
        "scheduled_for": req.scheduled_for,
        "notes": req.notes,
    }
    if voice_info:
        meta["voice"] = voice_info  # AI-generated voice: label it where you publish
    if voice_notes:
        meta["voice_notes"] = voice_notes
    (ctx.out / "metadata.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    outputs.append("metadata.json")
    credits = [x["attribution"] for x in licenses if x.get("attribution")]
    if credits:
        lines = [
            "Media credits for this video (include where the platform allows):",
            "",
            *credits,
            "",
        ]
        (ctx.out / "CREDITS.txt").write_text("\n".join(lines), encoding="utf-8")
        outputs.append("CREDITS.txt")
    return outputs, {
        "verify": verify,
        "timings": ctx.timings,
        "timeline": timeline,
        "metadata": meta,
        "notes": voice_notes,
        "cues": [{"start": c.start, "end": c.end, "text": c.text} for c in cues],
    }


def visual_label(asset: dict | None, motion: str, template: str | None = None) -> str:
    """Honest description of a scene visual: who made it and whether motion is real or a pan/zoom."""
    if asset is None:
        return f"procedural template '{template or 'midnight'}' (not AI-generated)"
    origin = (asset.get("origin") or "").split(":")[0]
    still = f"animated still: {motion}"
    from ..providers.stock import PROVIDERS as STOCK_PROVIDERS

    if origin in STOCK_PROVIDERS:
        what = (
            "stock video clip" if asset["kind"] == "video" else f"stock photo ({still})"
        )
        return f"{what} from {origin.capitalize()}, {asset.get('license', '')}".strip()
    if origin == "comfyui":
        return f"AI-generated image via ComfyUI ({still}; motion is not generative)"
    if origin == "imagegen":
        return f"AI-generated image via local model ({still}; motion is not generative)"
    if origin == "aivideo":
        prov = (asset.get("origin") or "").split(":")[1:2]
        return f"AI-generated video ({prov[0] if prov else 'provider'}; generative motion)"
    if origin == "builtin":
        return "built-in generated asset"
    return (
        "uploaded video clip"
        if asset["kind"] == "video"
        else f"uploaded image ({still})"
    )


def _visual_labels(scenes: list[Scene], ctx: JobContext) -> list[str]:
    return [
        visual_label(
            ctx.assets.get(sc.asset_id) if sc.asset_id else None, sc.motion, sc.template
        )
        for sc in scenes
    ]


def _timing_label(
    opts: RenderOptions,
    sentences: list[list],
    scenes: list[Scene],
    words: list[list] | None = None,
) -> str:
    if any(sc.caption_cues for sc in scenes):
        return "manual cues"
    spoken = opts.voice.provider in ("edge", "voxcpm", "piper")
    if spoken and words and any(words):  # Edge TTS, also after a VoxCPM2 -> Edge fallback
        return "Edge TTS word/phrase boundaries (cues and karaoke follow the voice)"
    if opts.voice.provider == "piper" and any(sentences):
        return "per-sentence Piper audio lengths (chunks within a sentence are proportional)"
    if opts.voice.provider == "voxcpm" and any(sentences):
        return "per-sentence VoxCPM2 audio lengths (chunks within a sentence are proportional)"
    if opts.voice.provider == "edge" and any(sentences):
        return (
            "Edge TTS sentence boundaries (chunks within a sentence are proportional)"
        )
    if opts.voice.provider == "edge":
        return "per-scene narration duration (proportional)"
    return "approximate (proportional to text length per scene)"


def ass_filter(settings) -> str:  # type: ignore[no-untyped-def]
    f = "ass=captions.ass"
    if settings.fonts_dir:
        f += f":fontsdir={filter_escape(Path(settings.fonts_dir).as_posix())}"
    return f


def filter_escape(value: str) -> str:
    """Escape a value for use inside an ffmpeg filtergraph option (handles Windows drive colons)."""
    v = value.replace("\\", "/").replace("'", r"'\\\''").replace(":", r"\:")
    return f"'{v}'"


def verify_output(
    path: Path,
    size: tuple[int, int],
    expected: float,
    expect_audio: bool,
    tolerance: float = 0.25,
    expected_codec: str = "h264",
) -> dict:
    info = media_info(path)
    problems = []
    if (info.width, info.height) != size:
        problems.append(f"size {info.width}x{info.height} != {size[0]}x{size[1]}")
    if info.vcodec != expected_codec:
        problems.append(f"video codec {info.vcodec}")
    if expect_audio and info.acodec != "aac":
        problems.append(f"audio codec {info.acodec}")
    if not expect_audio and info.has_audio:
        problems.append("unexpected audio stream")
    if abs(info.duration - expected) > tolerance:
        problems.append(f"duration {info.duration:.2f}s != expected {expected:.2f}s")
    if problems:
        raise RuntimeError("Output verification failed: " + "; ".join(problems))
    return {
        "width": info.width,
        "height": info.height,
        "duration": round(info.duration, 3),
        "vcodec": info.vcodec,
        "acodec": info.acodec,
        "has_audio": info.has_audio,
        "expected_duration": round(expected, 3),
    }
