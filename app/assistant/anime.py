"""Review-only episode dubbing. Never infer voice consent from video ownership."""
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, Literal, Self

from pydantic import BaseModel, Field, StrictBool, model_validator

from .. import voices
from ..config import Settings
from ..context import JobContext
from ..heavy import heavy
from ..media import captions
from ..media.ffmpeg import FFmpegError, media_info, probe
from ..providers import ProviderError, voxcpm
from ..voiceclean import client
from .translate import wrong_letters
from .movie_dubbing import checkpoint, fingerprint, render_memory, spoken
from .voice_director import Delivery, control

Asset = Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]
MAX_TEMPO = 1.15


MAX_EPISODE_LINES = 5000


class Extract(BaseModel):
    asset_id: Asset
    authorized: StrictBool


def extract(ctx: JobContext) -> tuple[list[str], dict]:
    request = Extract.model_validate(ctx.params)
    if not request.authorized:
        raise ProviderError("Confirm processing rights")
    src = ctx.asset_path(request.asset_id, "video")[1]
    data = probe(src)
    tracks, files = [], []
    for stream in data["streams"]:
        ctx.check()
        kind, codec, index = stream["codec_type"], stream.get("codec_name"), stream["index"]
        tags = stream.get("tags", {})
        track = {"kind": kind, "codec": codec, "index": index, "language": tags.get("language", ""),
                 "title": tags.get("title", "")[:120], "start": stream.get("start_time")}
        tracks.append(track)
        if kind == "subtitle" and codec in {"ass", "ssa", "subrip", "webvtt", "mov_text", "text"} and len(files) < 8:
            name = f"track-{index}.srt"
            ctx.ffmpeg(["-i", src, "-map", f"0:{index}", "-c:s", "srt", ctx.out / name])
            path = ctx.out / name
            if path.stat().st_size > 2_000_000:
                raise ProviderError("Embedded subtitle track exceeds 2 MB")
            cues = captions.parse_subtitles(path.read_text(encoding="utf-8"))
            track.update(file=name, count=len(cues))
            files.append(name)
    return files, {"tracks": tracks, "duration": data["format"].get("duration")}


class Line(BaseModel):
    cue_id: Asset | None = None
    character_id: Asset | None = None
    generation: int = Field(default=0, ge=0)
    character_generation: int = Field(default=0, ge=0)
    speaker: str = Field(min_length=1, max_length=80)
    start: float = Field(ge=0, le=10800)
    end: float = Field(gt=0, le=10800)
    source: str = Field(default="", max_length=1000)
    text: str = Field(min_length=1, max_length=500)
    recording: Asset | None = None
    preset: Asset | None = None
    emotion: str = Field(default="", max_length=80)
    voice: Literal["Sreymom", "Piseth"] | None = "Sreymom"
    rate: int = Field(default=0, ge=-30, le=30)
    delivery: Delivery | None = None


class LinePreview(BaseModel):
    project_id: Asset | None = None
    line: Line
    authorized: StrictBool
    online_voice: StrictBool = False
    compare_asset: Asset | None = None
    audio_index: int = Field(default=0, ge=0, le=63)


def line_voice(settings: Settings, line: Line, online: bool) -> voices.VoiceSpec:
    if line.recording:
        raise ProviderError("Play the supplied recording directly")
    if not line.preset and not line.voice:
        raise ProviderError("Choose a character voice")
    if not line.preset and not (online and settings.edge_tts_enabled):
        raise ProviderError("Enable online speech or choose a local voice")
    acting = control(line.delivery, "voxcpm" if line.preset else "edge", line.emotion, line.rate)
    spec = voices.resolve(settings, provider="edge", lang="km", preset_id=line.preset,
                          emotion=acting.emotion, voice=f"km-KH-{line.voice}Neural", rate=acting.rate)
    if line.preset and spec.engine != "voxcpm":
        raise ProviderError("Choose a local VoxCPM2 preset")
    if spec.ref_path and not spec.consent.strip():
        raise ProviderError("Record voice authorization before cloning")
    return spec


def checkpoint_take(ctx: JobContext, spec: voices.VoiceSpec, text: str, target: Path, line: Line | None = None, lang: str = "km") -> Path:
    """Reuse a complete take only after the caller has resolved current voice permission."""
    ctx.check()
    pid = getattr(ctx, "params", {}).get("project_id")
    # The first quality attempt is the ordinary take. Only a second attempt needs another recording of the same words.
    again = target.stem.startswith("quality-") and not target.stem.endswith("-0")
    slot = (line.cue_id, line.character_id, line.generation, line.character_generation, "again" if again else "main") if line and line.cue_id else target.stem
    text = spoken(ctx, text)
    dictionary_text = text
    if pid:
        from ..lexicon import spoken_for

        dictionary_text = spoken_for(ctx.settings, text, lang)[0]
    identity = fingerprint(slot, repr(spec), text, dictionary_text)
    if pid:
        checkpoint(ctx, "take", identity)
    root = ctx.settings.data_dir / "dubbing" / pid / "takes" if pid else ctx.dir / "episode-takes"
    root.mkdir(parents=True, exist_ok=True)
    saved = root / (identity + (".wav" if spec.engine == "voxcpm" else ".mp3"))
    if saved.is_file():
        try:
            info = media_info(saved)
            if info.has_audio and info.duration > 0:
                return saved
        except FFmpegError:
            pass
    generated = voices.narrate(ctx.settings, spec, text, lang, target, ctx.check).path
    if generated.parent != ctx.work:
        return generated
    generated.replace(saved)
    checkpoint(ctx, "take", identity, {"file": saved.name, "cue": line.cue_id if line else None})
    return saved


def scene_ranges(lines: list[Line], cuts: list[float] | None = None) -> list[tuple[int, int]]:
    """Bound FFmpeg input count and delay buffers. Start a new group after a dialogue gap."""
    ranges = []
    first = 0
    end = 0.0
    boundaries = iter(cuts or [])
    cut = next(boundaries, None)
    for i, line in enumerate(lines):
        split = False
        while cut is not None and line.start >= cut:
            split = True
            cut = next(boundaries, None)
        if i and (split or i - first >= 20 or line.start - lines[first].start >= 30 or line.start - end >= 2):
            ranges.append((first, i))
            first = i
        end = max(end, line.end)
    if lines:
        ranges.append((first, len(lines)))
    return ranges


def mix_scene(track: Path, scene: Path, start_ms: int, ctx: JobContext) -> None:
    """Sum stereo float PCM into the timeline in one-second blocks, including overlapping scenes."""
    import numpy as np

    with track.open("r+b") as dest, scene.open("rb") as source:
        dest.seek(start_ms * 48 * 8)
        while block := source.read(48000 * 8):
            ctx.check()
            pos = dest.tell()
            prior = dest.read(len(block))
            if prior:
                samples = np.frombuffer(block, dtype="<f4").copy()
                samples[:len(prior) // 4] += np.frombuffer(prior, dtype="<f4")
                block = samples.tobytes()
            dest.seek(pos)
            dest.write(block)


def render_scene(ctx: JobContext, inputs: list, filters: list[str], scene: Path, track: Path, origin: int) -> None:
    """Both editors assemble the same timed, overlapping stereo scene format."""
    from ..storage import guard

    ctx.check()
    pid = ctx.params.get("project_id")
    key = ""
    cached = None
    if pid:
        guard(ctx.settings, "dubbing scene")
        files = [Path(path) for path in inputs[1::2]]
        key = fingerprint("stereo48-v1", origin, filters, [(str(p), p.stat().st_size, p.stat().st_mtime_ns) for p in files])
        record = checkpoint(ctx, "scene", key)
        cached = ctx.settings.data_dir / "dubbing" / pid / "scenes" / f"{key}.pcm"
        if record and cached.is_file() and cached.stat().st_size == record["bytes"]:
            mix_scene(track, cached, origin, ctx)
            return
    ctx.ffmpeg([*inputs, "-filter_complex", ";".join(filters), "-map", "[a]", "-ac", "2", "-ar", "48000", "-f", "f32le", scene])
    if cached:
        cached.parent.mkdir(exist_ok=True, parents=True)
        scene.replace(cached)
        checkpoint(ctx, "scene", key, {"bytes": cached.stat().st_size, "start_ms": origin, "job": ctx.id})
        scene = cached
    mix_scene(track, scene, origin, ctx)
    if not cached:
        scene.unlink()


def fit_speed(line: Line, seconds: float, number: int) -> float:
    tempo = max(1.0, seconds / (line.end - line.start))
    if tempo > MAX_TEMPO:
        raise ProviderError(f"Shorten line {number} or extend its time. Required speed {tempo:.3f}x exceeds {MAX_TEMPO}x.")
    return tempo


class Episode(BaseModel):
    project_id: Asset | None = None
    title: str = Field(min_length=1, max_length=120)
    authorized: StrictBool
    asset_id: Asset
    bed: Asset | None = None
    demucs: StrictBool = False
    online_voice: StrictBool = False
    quality: StrictBool = False
    allow_shortening: StrictBool = False
    character_notes: dict[str, Annotated[str, Field(max_length=240)]] = Field(default_factory=dict, max_length=MAX_EPISODE_LINES)
    volume: float = Field(default=0.65, ge=0, le=1)
    container: Literal["mp4", "mkv"] = "mp4"
    audio_index: int = Field(default=0, ge=0, le=63)
    lines: list[Line] = Field(min_length=1, max_length=MAX_EPISODE_LINES)

    @model_validator(mode="after")
    def check_episode(self) -> Self:
        if not self.authorized:
            raise ValueError("Confirm permission for all media and performances")
        if self.demucs and self.bed:
            raise ValueError("Choose either Demucs or a supplied background")
        for line in self.lines:
            if line.recording and line.preset:
                raise ValueError("Choose a recording or a voice preset")
            if not (line.recording or line.preset or (self.online_voice and line.voice)):
                raise ValueError("Supply recordings or explicitly enable online speech")
            if line.start >= line.end or not line.speaker.strip():
                raise ValueError("Check speaker and timing")
            if wrong_letters(line.text, "km") or not any("ក" <= c <= "អ" for c in line.text):
                raise ValueError("Enter Khmer dialogue")
        return self


def separate(ctx: JobContext, src: Path, duration: float, audio_index: int) -> Path:
    s = ctx.settings
    if not (client.status(s).get("demucs") or {}).get("present"):
        raise ProviderError("Demucs weights unavailable. Supply a music and effects track.")
    root = s.data_dir / "voiceclean"
    root.mkdir(exist_ok=True)
    chunks = []
    with heavy(s, "Episode separation", check=ctx.check, uses="voiceclean"), TemporaryDirectory(dir=root) as folder:
        wd = Path(folder)
        paths = {k: client.rel(s, wd / f"{k}.wav") for k in ("path", "vocals", "rest")}
        for start in range(0, int(duration + 0.999), 30):
            ctx.progress(51 + 29 * start / duration, f"Demucs · {start}s")
            name = f"bed-{start}.flac"
            pid = getattr(ctx, "params", {}).get("project_id")
            target = ctx.work / name
            if pid:
                import shutil

                key = fingerprint("demucs-v1", str(src), src.stat().st_mtime_ns, audio_index, start)
                record = checkpoint(ctx, "background", key)
                saved = s.data_dir / "dubbing" / pid / "background" / f"{key}.flac"
                if record and saved.is_file() and saved.stat().st_size == record["bytes"]:
                    shutil.copyfile(saved, target)
                    chunks.append(f"file '{name}'")
                    continue
            ctx.ffmpeg(["-ss", start, "-i", src, "-map", f"0:a:{audio_index}", "-t", 30, "-ar", 44100, "-ac", 2, wd / "path.wav"])
            client.call(s, "/separate", paths)
            ctx.ffmpeg(["-i", wd / "rest.wav", name])
            if pid:
                saved.parent.mkdir(exist_ok=True, parents=True)
                temporary = ctx.work / "bed-copy.part"
                shutil.copyfile(target, temporary)
                temporary.replace(saved)
                checkpoint(ctx, "background", key, {"bytes": saved.stat().st_size})
            chunks.append(f"file '{name}'")
    (ctx.work / "list.txt").write_text("\n".join(chunks), encoding="ascii")
    bed = ctx.work / "bed.flac"
    # Stream copy retains the first chunk's FLAC sample count. Rebuild it for the full track.
    ctx.ffmpeg(["-f", "concat", "-i", "list.txt", "-c:a", "flac", bed])
    return bed


def render(ctx: JobContext) -> tuple[list[str], dict]:
    from ..sound.mixer import CEILING_DB, gain

    ep = Episode.model_validate(ctx.params)
    src = ctx.asset_path(ep.asset_id, "video")[1]
    info = media_info(src)
    duration = info.duration
    if not info.width or not info.height or not info.has_audio:
        raise ProviderError("Select a video with an audio track")
    ordered = sorted(enumerate(ep.lines, 1), key=lambda pair: pair[1].start)
    lines = [line for _, line in ordered]
    if lines[-1].start >= duration or any(line.end > duration + 0.01 for line in lines):
        raise ProviderError("Dialogue extends beyond the video")
    # Reject unusable takes before spending time on background separation.
    recordings: dict[str, tuple[Path, float]] = {}
    for number, line in ordered:
        ctx.check()
        if line.recording:
            if line.recording not in recordings:
                path = ctx.asset_path(line.recording, "audio")[1]
                recordings[line.recording] = path, media_info(path).duration
            if not ep.quality:
                fit_speed(line, recordings[line.recording][1], number)
    if any(x.preset for x in lines) and not voxcpm.status(ctx.settings).get("model_present"):
        raise ProviderError("Start the local VoxCPM2 service with installed weights or supply recordings")
    ctx.progress(3, "Extracting original audio")
    original = f"0:a:{ep.audio_index}"
    original_file = ctx.out / "original.m4a"
    original_key = fingerprint(ctx.id, ep.asset_id, ep.audio_index, src.stat().st_mtime_ns)
    completed = checkpoint(ctx, "original", original_key)
    if not completed or not original_file.exists() or completed["bytes"] != original_file.stat().st_size:
        ctx.ffmpeg(["-i", src, "-map", original, "-c:a", "aac", original_file])
        checkpoint(ctx, "original", original_key, {"bytes": original_file.stat().st_size})
    bed = ctx.asset_path(ep.bed, "audio")[1] if ep.bed else None
    if bed and abs(media_info(bed).duration - duration) > 0.25:
        raise ProviderError("Background must match the episode length within 250 ms")

    checked: dict[int, tuple[Path, float]] = {}
    report: dict = {}
    extras = []
    if ep.quality:
        from .dub_quality import prepare

        with ctx.stage(4, 41 if ep.demucs else 68):
            checked, report = prepare(ctx, ep, src, recordings)
        extras.append("quality.json")
        checkpoint(ctx, "quality", fingerprint(ctx.id), {"job": ctx.id, "blocked": report["blocked"], "file": "quality.json", "report": report})
        if report["blocked"]:
            return extras, {"quality": report, "requires_review": True, "rendered": False}
    track = ctx.work / "dialogue.f32le"
    track.write_bytes(b"")
    overlaps = []
    last_end = 0.0
    scenes = scene_ranges(lines, render_memory(ctx).get("cuts") if ep.project_id else None)
    for scene_number, (offset, stop) in enumerate(scenes, 1):
        origin = round(lines[offset].start * 1000)
        inputs, filters = [], []
        for i, (number, line) in enumerate(ordered[offset:stop]):
            n = offset + i + 1
            start_pct = (41 if ep.demucs else 68) if ep.quality else 5
            ctx.progress(start_pct + ((49 if ep.demucs else 80) - start_pct) * n / len(lines), f"Scene {scene_number}/{len(scenes)} · Dialogue {n}/{len(lines)}")
            if line.start < last_end:
                overlaps.append(number)
            last_end = max(last_end, line.end)
            if ep.quality:
                path, seconds = checked[number]
            elif line.recording:
                path, seconds = recordings[line.recording]
            else:
                path = ctx.work / f"line-{n}.mp3"
                spec = line_voice(ctx.settings, line, ep.online_voice)
                path = checkpoint_take(ctx, spec, line.text, path, line)
                seconds = media_info(path).duration
                if ep.project_id:
                    from .movie_director import record_take

                    record_take(ctx, line, render_memory(ctx)["terms"], seconds)
            tempo = fit_speed(line, seconds, number)
            inputs.extend(["-i", path])
            filters.append(f"[{i}:a]aresample=48000,atempo={tempo:.6f},adelay={round(line.start * 1000) - origin}:all=1[v{i}]")
        labels = "".join(f"[v{k}]" for k in range(len(filters)))
        filters.append(f"{labels}amix=inputs={len(filters)}:normalize=0[a]")
        scene = ctx.work / f"group-{offset}.f32le"
        render_scene(ctx, inputs, filters, scene, track, origin)

    if ep.demucs:
        bed = separate(ctx, src, duration, ep.audio_index)
        if abs(media_info(bed).duration - duration) > 0.25:
            raise ProviderError("Separated background must match the episode length within 250 ms")
    ctx.progress(82, "Mixing dialogue")
    groups = ["-f", "f32le", "-ar", "48000", "-ac", "2", "-i", track]
    pad = f"aformat=channel_layouts=stereo,apad=whole_dur={duration},atrim=end={duration}"
    chain = f"[0:a]apad=whole_dur={duration}"
    if bed:
        groups.extend(["-i", bed])
        chain += f",asplit[v][key];[1:a]volume={ep.volume},{pad}[b];"
        chain += "[b][key]sidechaincompress=threshold=0.04:ratio=4:release=300[d];[v][d]amix=inputs=2:normalize=0"
    chain += f",alimiter=limit={gain(CEILING_DB)}:level=false:attack=2[a]"
    audio = ctx.out / "khmer.m4a"
    ctx.ffmpeg([*groups, "-filter_complex", chain, "-map", "[a]", "-c:a", "aac", "-aac_coder", "fast", "-b:a", "192k", audio])
    cues = [captions.Cue(x.start, x.end, x.text) for x in lines]
    (ctx.out / "khmer.srt").write_text(captions.to_srt(cues), encoding="utf-8")
    ass = captions.to_ass(cues, (info.width, info.height), font="Noto Sans Khmer", font_size=max(16, round(info.height / 20)))
    (ctx.out / "khmer.ass").write_text(ass, encoding="utf-8")
    subtitles = ["khmer.srt", "khmer.ass"]
    if all(x.source.strip() for x in lines):
        dual = [captions.Cue(x.start, x.end, x.source + "\n" + x.text) for x in lines]
        (ctx.out / "dual.srt").write_text(captions.to_srt(dual), encoding="utf-8")
        subtitles.append("dual.srt")
    ctx.progress(93, "Copying original video")
    video = ctx.out / f"review.{ep.container}"
    extra = ["-movflags", "+faststart"] if ep.container == "mp4" else []
    ctx.ffmpeg(["-i", src, "-i", audio, "-map", "0:V:0", "-map", "1:a:0", "-map", original, "-c", "copy",
                "-metadata:s:a:0", "language=khm", "-disposition:a:0", "default", "-disposition:a:1", "0", *extra, video])
    if abs(media_info(audio).duration - duration) > 0.1 or len([x for x in probe(video)["streams"] if x["codec_type"] == "audio"]) != 2:
        raise ProviderError("Check audio duration and track count")
    checkpoint(ctx, "export", fingerprint(ctx.id), {"job": ctx.id, "file": video.name})
    for saved in (ctx.dir / "episode-takes").glob("*"):
        if saved.suffix in {".wav", ".mp3"} and len(saved.stem) == 64:
            saved.unlink(missing_ok=True)
    return [video.name, audio.name, "original.m4a", *subtitles, *extras], {
        **({"quality": report, "rendered": True} if ep.quality else {}),
        "requires_review": True, "scene_count": len(scenes), "overlapping_lines": overlaps, "background": "demucs" if ep.demucs else "supplied" if bed else "none",
        "speakers": sorted({x.speaker for x in lines}), "duration": duration,
    }
