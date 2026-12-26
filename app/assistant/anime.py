"""Review-only episode dubbing. Never infer voice consent from video ownership."""
import json
import math
import shutil
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, Any, Literal, Self

from pydantic import BaseModel, Field, StrictBool, model_validator

from .. import voices
from ..config import Settings
from ..context import JobContext
from ..heavy import heavy
from ..media import captions, khmer_dict
from ..media.ffmpeg import FFmpegError, media_info, probe, run
from ..providers import ProviderError, voxcpm
from ..voiceclean import client
from .translate import wrong_letters
from .movie_dubbing import checkpoint, fingerprint, pronunciation, render_memory, spoken
from . import scene_sound, turns
from .timing import MAX_TEMPO, SHORTEST_S, arrange, paced
from .voice_director import Delivery, control

Asset = Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]
RUN_OVER_S = 0.5
EDGE_FASTER = 20  # percent the online voice may speak faster by itself, before the finished recording is sped up
SLOW_SAMPLE = 0.92  # the owner found 0.7 too slow
TURN_TAKES = 5  # recordings of a whole turn, as long as a line in it sounds like somebody else or is far too long
MEASURED = 3  # raise it when a turn is measured in another way: kept recordings are then measured once more, and only bad ones made again
TOO_LONG = 12  # a line without a place in the film weighs as much as a voice that is an octave off
TAKES = 3  # attempts for a cloned line that does not stop after its words
CHUNK_S = 30
ANCHOR = "សួស្តី ខ្ញុំរីករាយណាស់ដែលបានជួបអ្នកនៅថ្ងៃនេះ។ តោះ យើងអង្គុយនិយាយគ្នាលេងមួយភ្លែតសិន មុនពេលមេឃងងឹត។"
SPEECH_DB = -21.0  # level of the words of a take, before the mix
CONTEXT_S = 1


MAX_EPISODE_LINES = 5000


class Extract(BaseModel):
    asset_id: Asset
    authorized: StrictBool
    permission_project: Asset | None = None  # the film project whose saved permission is used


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


LEAD_IN = "ស្តាប់ខ្ញុំនិយាយសិន។"  # "Listen to me first." Spoken before a very short line and cut off again
LEAD_SYLLABLES = 5  # lines up to this length
Way = Literal["", "alone", "after", "whole"]  # how the local voice is asked; "" = the best known way for the length
SAMPLE_SYLLABLES = 6  # an accepted take this short serves every line of the character with the same words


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
    voice: Literal["Sreymom", "Piseth"] | None = None  # a stock voice speaks only when it was chosen
    rate: int = Field(default=0, ge=-30, le=30)
    delivery: Delivery | None = None
    says: dict[Annotated[str, Field(max_length=80)], Annotated[str, Field(max_length=80)]] = Field(default_factory=dict, max_length=100)  # the character's own readings
    room: float = Field(default=0, exclude=True)  # silence after the line that speech may use; see give_room
    turn: tuple[str, ...] = Field(default=(), exclude=True)  # what the person says in one go, this line being number ``part``; see turns.py
    part: int = Field(default=0, exclude=True)
    turn_room: tuple[float, ...] = Field(default=(), exclude=True)  # the longest recording that finds a place, for every line of the turn
    slow: bool = Field(default=False, exclude=True)  # the words are over long before the lips; see turns.give_turns
    turn_emotion: str = Field(default="", exclude=True)

    @property
    def seconds(self) -> float:
        return self.end - self.start + self.room


def give_room(lines: list[Line], until: float = math.inf) -> None:
    """Khmer often needs a little longer than the original. A line may run into the pause behind it, never into the next line."""
    ordered = sorted(lines, key=lambda x: x.start)
    for line, after in zip(ordered, [*(x.start for x in ordered[1:]), math.inf]):
        line.room = max(0.0, min(max(RUN_OVER_S, SHORTEST_S - (line.end - line.start)), after - 0.1 - line.end, until - line.end))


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


def anchor_file(settings: Settings, spec: voices.VoiceSpec) -> Path:
    return settings.data_dir / "dubbing" / "designed" / f"{fingerprint('anchor-v1', spec.design, spec.seed, spec.cfg, spec.steps, ANCHOR)}.wav"


def anchored(settings: Settings, spec: voices.VoiceSpec, check: Callable[[], None] | None = None) -> voices.VoiceSpec:
    """A designed voice speaks one sentence once, and every line is made from that recording.

    A description alone gave another person for each line (likeness of ten lines to each other 0.34). No real person is copied."""
    if spec.engine != "voxcpm" or spec.ref_path or not spec.design.strip():
        return spec
    saved = anchor_file(settings, spec)
    root = saved.parent
    if not saved.is_file():
        root.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=root) as folder:
            first = voices.narrate(settings, replace(spec, emotion=""), ANCHOR, "km", Path(folder) / "first.wav", check).path
            done = Path(folder) / "anchor.wav"
            run(["-i", first, "-ac", 1, "-ar", 16000, "-c:a", "pcm_s16le", done], check=check, timeout=60)
            done.replace(saved)
    return replace(spec, design="", ref_path=saved)


def slower(settings: Settings, spec: voices.VoiceSpec, check: Callable[[], None] | None = None) -> voices.VoiceSpec:
    """The same designed voice, speaking calmer. The model hardly follows "speaking slowly", but it copies the pace of its sample."""
    if not spec.ref_path or spec.ref_path.parent != settings.data_dir / "dubbing" / "designed":
        return spec  # no further copies of a recording of a real person
    saved = spec.ref_path.with_name(f"{spec.ref_path.stem}-pace{round(SLOW_SAMPLE * 100)}.wav")
    if not saved.is_file() or saved.stat().st_mtime_ns < spec.ref_path.stat().st_mtime_ns:
        with TemporaryDirectory(dir=saved.parent) as folder:
            done = Path(folder) / "slow.wav"
            run(["-i", spec.ref_path, "-af", f"atempo={SLOW_SAMPLE}", "-ac", 1, "-ar", 16000, "-c:a", "pcm_s16le", done], check=check, timeout=60)
            done.replace(saved)
    return replace(spec, ref_path=saved)


def runaway(text: str, seconds: float, lang: str) -> bool:
    """The voice model sometimes goes on after a very short line: "Tired?" became 10 s of sounds."""
    return lang == "km" and seconds > 1.0 + 0.45 * khmer_dict.syllables(text)


def tidy(take: Path, target: Path, check: Callable[[], None] | None = None) -> Path:
    """Cut the silence round the words and bring all voices to one speech level.

    Edge adds about 0.25 s before and 0.8 s after a sentence, so a short line started late and was refused as too long."""
    import numpy as np

    raw = target.with_suffix(".s16")
    run(["-i", take, "-vn", "-ac", 1, "-ar", 16000, "-f", "s16le", raw], check=check, timeout=120)
    sound = np.fromfile(raw, dtype="<i2").astype(np.float32) / 32768
    raw.unlink()
    frames = sound[: len(sound) // 160 * 160].reshape(-1, 160)
    if not len(frames) or abs(sound).max() < 0.003:
        return take  # silent: the quality check reports it
    level = 10 * np.log10((frames**2).mean(axis=1) + 1e-9)
    heard = np.flatnonzero(level > level.max() - 35)
    start, end = max(0.0, heard[0] / 100 - 0.04), min(len(sound) / 16000, (heard[-1] + 1) / 100 + 0.08)
    speech = level[level > level.max() - 25]
    change = SPEECH_DB - float(10 * np.log10((10 ** (speech / 10)).mean()))
    change = max(-12.0, min(12.0, change, -2.0 - float(20 * np.log10(abs(sound).max()))))
    codec = ["-c:a", "pcm_s16le"] if target.suffix == ".wav" else ["-q:a", 2]
    run(["-i", take, "-vn", "-af", f"atrim={start:.3f}:{end:.3f},asetpts=PTS-STARTPTS,volume={change:.2f}dB", *codec, target], check=check, timeout=120)
    return target


def behind_lead(take: Path, syllables: int) -> float | None:
    """Where the line begins behind the lead-in: the longest silence that leaves a believable length. None when there is no clear one."""
    import numpy as np

    from ..voiceclean import measure

    level = scene_sound.levels(measure.load(take))
    quiet = level < level.max(initial=-90.0) - 32
    heard = np.flatnonzero(~quiet)
    if not len(heard):
        return None
    edges = np.flatnonzero(np.diff(np.r_[0, quiet.astype(int), 0]))
    gaps = [(b - a, (a + b) / 200) for a, b in zip(edges[::2], edges[1::2], strict=True) if b - a >= 12 and a > heard[0] + 40 and b <= heard[-1]
            and max(0.12, 0.06 * syllables) <= (heard[-1] - b) / 100 <= 0.6 + 0.4 * syllables]
    return max(gaps)[1] if gaps else None


def usual_way(spec: voices.VoiceSpec, syllables: int) -> Way:
    """Six very short lines of two voices, alone and behind a lead-in: the deep voice went from 3.8 to 0.2 semitones off its own pitch and from
    73 to 92 % understood; the high voice was steady before, and understood less (78 to 61 %). So only a deep voice gets it unasked."""
    from . import take_check

    if spec.engine != "voxcpm" or not spec.ref_path or syllables > LEAD_SYLLABLES:
        return "alone"
    hz = take_check.height(str(spec.ref_path), spec.ref_path.stat().st_mtime_ns)
    return "after" if hz and hz < take_check.WOMAN_LINE else "alone"


def _turn_key(ctx: JobContext, spec: voices.VoiceSpec, line: Line) -> tuple[voices.VoiceSpec, str, str]:
    spec = replace(spec, emotion=line.turn_emotion)
    words = turns.joined([spoken(ctx, pronunciation(x, line.says)) for x in line.turn])
    return spec, words, fingerprint("turn-v2", line.character_id, line.character_generation, repr(spec), words)


def _turn_changed(ctx: JobContext, spec: voices.VoiceSpec, line: Line, root: Path, saved: Path) -> bool:
    """The recording of the whole turn was not measured yet or was made again, so a line cut out of it before is not up to date."""
    key = _turn_key(ctx, spec, line)[2]
    whole, places = root / f"{key}.turn.wav", checkpoint(ctx, "turntake", key) if ctx.params.get("project_id") else None
    if not places or not places["cuts"]:
        return False
    return places.get("measured") != MEASURED or whole.is_file() and whole.stat().st_mtime_ns > saved.stat().st_mtime_ns


def _spoken_in_turn(ctx: JobContext, spec: voices.VoiceSpec, line: Line, root: Path) -> Path | None:
    """This line out of a recording in which the person says all lines of the moment. None: speak it alone."""
    from ..voiceclean import measure

    spec, words, key = _turn_key(ctx, spec, line)
    whole, places = root / f"{key}.turn.wav", checkpoint(ctx, "turntake", key) if ctx.params.get("project_id") else None
    kept = bool(places and places["cuts"] and whole.is_file())
    if not places or places["cuts"] and (not kept or places.get("measured") != MEASURED):
        from . import take_check
        from .dub_quality import strong

        usual = take_check.height(str(spec.ref_path), spec.ref_path.stat().st_mtime_ns) if spec.ref_path else None

        def elsewhere(heard, cuts: list) -> tuple[float, float]:
            """Lines that sound like somebody else, and what is wrong with the turn as a whole: its height, or a line without a place in the film."""
            # In one recording of a man three of five lines had the height of a woman, and a woman was six semitones too high for a whole scene.
            heights = [take_check.sound(heard[int(a * 16000) : int(b * 16000)])["hz"] for a, b in cuts]
            return (sum(take_check.away(usual, x, strong(line)) for x in heights),
                    take_check.turn_away(usual, heights) + TOO_LONG * len(turns.too_long(cuts, line.turn_room)))

        fewest: float | None = None
        first, stop = 0, TURN_TAKES
        if kept:  # made before everything below was measured: measured again, and only a bad recording is replaced
            sound = ctx.work / "turn-level.wav"
            ctx.ffmpeg(["-i", whole, "-ac", 1, "-ar", 16000, "-c:a", "pcm_s16le", sound])
            lines_off, whole_off = elsewhere(measure.load(sound), places["cuts"])
            fewest, first = lines_off + whole_off, places.get("tries", 1)
            if "tries" in places:  # its lines were tried often enough; only the newer faults ask for more
                stop = max(TURN_TAKES, first + 3) if whole_off else 0
            places = places | {"off": round(fewest, 1), "tries": first}
        else:
            places = {"cuts": None}
        for attempt in range(first, stop if fewest != 0 else 0):
            if attempt >= TAKES and fewest is None:
                break  # it cannot be cut: the lines are spoken alone
            now = replace(spec, seed=((spec.seed or 0) + 1009 * attempt) % 2147483647)
            made = voices.narrate(ctx.settings, now, words, "km", ctx.work / f"turn-{key[:16]}.wav", ctx.check, whole=True).path
            sound = ctx.work / "turn-level.wav"
            ctx.ffmpeg(["-i", made, "-ac", 1, "-ar", 16000, "-c:a", "pcm_s16le", sound])
            heard = measure.load(sound)
            if not (cuts := turns.cut(scene_sound.levels(heard), line.turn)):
                continue
            off = sum(elsewhere(heard, cuts))
            if fewest is None or off < fewest:
                fewest = off
                shutil.copyfile(made, whole.with_suffix(".part"))
                whole.with_suffix(".part").replace(whole)
                places = {"cuts": cuts, "off": round(off, 1), "tries": attempt + 1}
            if not off:
                break
        if places["cuts"]:
            places = places | {"measured": MEASURED}
        if ctx.params.get("project_id"):
            checkpoint(ctx, "turntake", key, places)
    if not places["cuts"]:
        return None
    a, b = places["cuts"][line.part]
    piece = ctx.work / f"piece-{key[:16]}-{line.part}.wav"
    ctx.ffmpeg(["-i", whole, "-af", f"atrim={max(0.0, a - turns.EDGE_S[0]):.3f}:{b + turns.EDGE_S[1]:.3f},asetpts=PTS-STARTPTS", "-c:a", "pcm_s16le", piece])
    return piece


def in_turn(line: Line, target: Path, way: Way = "") -> bool:
    """The first take of a line comes from the whole turn. Another attempt is spoken alone."""
    return len(line.turn) > 1 and not way and not (target.stem.startswith("quality-") and not target.stem.endswith("-0"))


def checkpoint_take(ctx: JobContext, spec: voices.VoiceSpec, text: str, target: Path, line: Line | None = None, lang: str = "km", way: Way = "") -> Path:
    """The take of a line. An online voice says a line that is too long again, a little faster, when that is enough to fit."""
    take = _take(ctx, spec, text, target, line, lang, way)
    if spec.engine != "edge" or not line or not line.cue_id or "end" not in line.model_fields_set:  # the Translator fits its speech itself
        return take
    need = media_info(take).duration / line.seconds
    if not MAX_TEMPO < need <= MAX_TEMPO * (1 + EDGE_FASTER / 100):
        return take
    faster = min(EDGE_FASTER, math.ceil((need / 1.05 - 1) * 100))
    return _take(ctx, replace(spec, rate=min(50, spec.rate + faster)), text, target, line, lang)


def sample_key(line: Line, text: str) -> str:
    """The same words of the same voice. A line changes its key when its voice, its text or a reading changes."""
    return fingerprint("sample-v1", line.character_id, line.preset or line.voice, line.character_generation, pronunciation(text, line.says).strip())


def approved(ctx: JobContext, line: Line | None, text: str) -> Path | None:
    """The take a person accepted for this line, or for the same short words of this character elsewhere in the film.

    Short answers are the hardest words of the local voice, so a good one is used again. "Speak again" asks for a new one."""
    pid = getattr(ctx, "params", {}).get("project_id")
    if not pid or not line or line.recording:
        return None
    sample = checkpoint(ctx, "sample", sample_key(line, text))
    if not sample or (sample["generation"] < line.generation if sample["cue"] == line.cue_id else khmer_dict.syllables(text) > SAMPLE_SYLLABLES):
        return None
    path = ctx.settings.data_dir / "dubbing" / pid / "takes" / Path(sample["file"]).name
    return path if path.is_file() else None


def _take(ctx: JobContext, spec: voices.VoiceSpec, text: str, target: Path, line: Line | None, lang: str, way: Way = "") -> Path:
    """Reuse a complete take only after the caller has resolved current voice permission."""
    ctx.check()
    pid = getattr(ctx, "params", {}).get("project_id")
    # The first quality attempt is the ordinary take. Only a second attempt needs another recording of the same words.
    again = target.stem.startswith("quality-") and not target.stem.endswith("-0")
    slot = (line.cue_id, line.character_id, line.generation, line.character_generation, "again" if again else "main") if line and line.cue_id else target.stem
    if not again and line and lang == "km" and (sample := approved(ctx, line, text)):
        return sample
    spec = anchored(ctx.settings, spec, ctx.check)
    if line and line.slow:
        spec = slower(ctx.settings, spec, ctx.check)
    asked = way
    text = spoken(ctx, pronunciation(text, line.says) if line and line.says else text)
    dictionary_text = text
    if pid:
        from ..lexicon import spoken_for

        dictionary_text = spoken_for(ctx.settings, text, lang)[0]
    syllables = khmer_dict.syllables(dictionary_text) if lang == "km" else 0
    if spec.engine != "voxcpm" or lang != "km":
        way = "alone"
    elif not way:
        way = usual_way(spec, syllables)
    together = bool(line and spec.engine == "voxcpm" and lang == "km" and in_turn(line, target, asked))
    identity = fingerprint("tidy-v2", slot, repr(spec), text, dictionary_text, *([] if way == "alone" else [way, LEAD_IN]),
                           *(["turn-v2", line.turn, line.part, line.turn_emotion] if together and line else []))
    if pid:
        checkpoint(ctx, "take", identity)
    root = ctx.settings.data_dir / "dubbing" / pid / "takes" if pid else ctx.dir / "episode-takes"
    root.mkdir(parents=True, exist_ok=True)
    saved = root / (identity + (".wav" if spec.engine == "voxcpm" else ".mp3"))
    if saved.is_file() and not (together and line and _turn_changed(ctx, spec, line, root, saved)):
        try:
            info = media_info(saved)
            if info.has_audio and info.duration > 0 and (saved.with_suffix(".kept").exists() or not _off(spec, saved)):
                return saved
        except FFmpegError:
            pass
    if together and line and (piece := _spoken_in_turn(ctx, spec, line, root)):
        done = tidy(piece, ctx.work / f"tidy-{identity[:16]}-turn{saved.suffix}", ctx.check)
        if not runaway(dictionary_text, media_info(done).duration, lang):
            shutil.copyfile(done, saved.with_suffix(".part"))
            saved.with_suffix(".part").replace(saved)
            saved.with_suffix(".kept").touch()  # its pitch follows the sentence it stands in
            checkpoint(ctx, "take", identity, {"file": saved.name, "cue": line.cue_id, "turn": True})
            return saved
    best: tuple[float, Path] | None = None
    for attempt in range(TAKES):
        now = replace(spec, seed=((spec.seed or 0) + 1009 * attempt) % 2147483647) if attempt else spec
        lead = way == "after" and attempt < TAKES - 1  # when the line cannot be told from the lead-in, it is spoken alone
        words = f"{LEAD_IN} {text}" if lead else text
        generated = voices.narrate(ctx.settings, now, words, lang, target, ctx.check, **({"whole": True} if lead or way == "whole" else {})).path
        if generated.parent != ctx.work:
            return generated
        if lead:
            begin = behind_lead(generated, syllables)
            if begin is None:
                generated.unlink(missing_ok=True)
                continue
            part = generated.with_name(f"part-{generated.name}")
            ctx.ffmpeg(["-i", generated, "-af", f"atrim=start={begin:.3f},asetpts=PTS-STARTPTS", "-c:a", "pcm_s16le", part])
            part.replace(generated)
        done = tidy(generated, ctx.work / f"tidy-{identity[:16]}-{attempt}{saved.suffix}", ctx.check)
        generated.unlink(missing_ok=True)
        if spec.engine == "voxcpm" and runaway(dictionary_text, media_info(done).duration, lang):
            continue
        # The model sometimes speaks a line of a man like a woman. Another seed is tried and the nearest take is kept.
        off = _off(spec, done)
        if best is None or off < best[0]:
            best = (off, done)
        if not off:
            break
    if best is None:
        raise ProviderError("The voice did not stop after the words of this line. Use a slightly longer sentence or a recording.")
    shutil.copyfile(best[1], saved.with_suffix(".part"))
    saved.with_suffix(".part").replace(saved)
    if best[0]:
        saved.with_suffix(".kept").touch()  # tried often enough; the quality report names it
    for path in ctx.work.glob(f"tidy-{identity[:16]}-*"):
        path.unlink()
    checkpoint(ctx, "take", identity, {"file": saved.name, "cue": line.cue_id if line else None})
    return saved


def _off(spec: voices.VoiceSpec, take: Path) -> float:
    """Semitones a take is too far from the voice it is spoken with; 0 when it is near enough or cannot be measured."""
    from . import take_check

    if spec.engine != "voxcpm" or not spec.ref_path:
        return 0.0
    return take_check.strays(*(take_check.height(str(x), x.stat().st_mtime_ns) for x in (spec.ref_path, take)))


def seated(ctx: JobContext, take: Path, place: scene_sound.Place, pause: list[tuple[float, float]] | None = None) -> Path:
    """The take with the loudness and the room of its scene, and with longer pauses (where, how long). Kept for the next render of a project."""
    import numpy as np

    pid = ctx.params.get("project_id")
    root = ctx.settings.data_dir / "dubbing" / pid / "placed" if pid else ctx.work
    root.mkdir(parents=True, exist_ok=True)
    done = root / f"{fingerprint('placed-v2', str(take), take.stat().st_mtime_ns, repr(place), *(pause or []))}.wav"
    if done.is_file():
        return done
    raw = ctx.work / "take.f32le"
    ctx.ffmpeg(["-i", take, "-vn", "-ac", 1, "-ar", 48000, "-f", "f32le", raw])
    sound = np.fromfile(raw, dtype="<f4")
    for at, longer in reversed(pause or []):  # from the end, so the earlier places stay where they are
        sound = scene_sound.wait(sound, at, longer, 48000)
    sound = scene_sound.put(sound, place, 48000)
    if place.pan:
        sound = scene_sound.stereo(sound, place.pan)
    sound.tofile(raw)
    part = done.with_suffix(".part.wav")
    ctx.ffmpeg(["-f", "f32le", "-ar", 48000, "-ac", sound.ndim, "-i", raw, "-c:a", "pcm_f32le", part])
    part.replace(done)
    return done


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


def level_change(film: dict, dub: dict) -> float:
    """dB that bring the Khmer track to the loudness of the film. Bounded, so the limiter never has to work hard."""
    there, here = film.get("lufs"), dub.get("lufs")
    if there is None or here is None or min(there, here) < -50:
        return 0.0
    return max(-6.0, min(6.0, max(-24.0, min(-14.0, there)) - here))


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


def place_lines(ordered: list[tuple[int, Line]], seconds: dict[int, float], until: float) -> tuple[list[Line], list[float]]:
    """The lines at the time they are spoken, and their speed. A line that cannot fit stops the film: it is never left out or cut."""
    places = arrange([(x.start, x.end, seconds.get(n)) for n, x in ordered], until, [x.character_id or x.speaker for _, x in ordered],
                     [paced(x) for _, x in ordered])
    late = [n for (n, _), place in zip(ordered, places) if place is None]
    if late:
        names = ", ".join(map(str, late[:20])) + (" …" if len(late) > 20 else "")
        raise ProviderError(f"Shorten line {names} or extend its time. The voice is too long for the picture, also {MAX_TEMPO}x faster.")
    placed = []
    for (n, line), place in zip(ordered, places):
        assert place
        spoken_end = place.start + seconds.get(n, 0) / place.tempo
        placed.append(line.model_copy(update={"start": place.start, "end": max(line.end, min(spoken_end, until))}))
    for i, (line, after) in enumerate(zip(placed, placed[1:])):  # the subtitle leaves when the next one comes, unless both were there at once
        if ordered[i][1].end <= ordered[i + 1][1].start and line.end > after.start > line.start:
            line.end = after.start
    return placed, [place.tempo for place in places if place]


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
    volume: float = Field(default=1.0, ge=0, le=1)  # share of the level the music and effects have in the film
    in_scene: StrictBool = True  # voices follow the loudness and the room of the original ones; needs the separated dialogue
    container: Literal["mp4", "mkv"] = "mp4"
    audio_index: int = Field(default=0, ge=0, le=63)
    lines: list[Line] = Field(min_length=1, max_length=MAX_EPISODE_LINES)
    # One episode of a longer film. Line times stay those of the film.
    window: tuple[float, float] | None = None
    pictures: int = Field(default=0, ge=0)
    file_name: str = Field(default="review", pattern="^[A-Za-z0-9_-]{1,80}$")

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


def separate(ctx: JobContext, src: Path, duration: float, audio_index: int, voice: Path | None = None, share: tuple[float, float] = (51, 80),
             window: tuple[float, float] | None = None) -> Path:
    """Music and effects without the dialogue. ``voice`` also receives the dialogue alone (16 kHz mono) for speaker analysis.

    A saved project keeps both, so the final mix does not separate the film a second time.
    ``window``: only this part of the film is separated and returned. ``duration`` stays that of the film."""
    s = ctx.settings
    if not (client.status(s).get("demucs") or {}).get("present"):
        raise ProviderError("Demucs weights unavailable. Supply a music and effects track.")
    root = s.data_dir / "voiceclean"
    root.mkdir(exist_ok=True)
    pid = getattr(ctx, "params", {}).get("project_id")
    beds, spoken_parts = [], []
    with heavy(s, "Episode separation", check=ctx.check, uses="voiceclean"), TemporaryDirectory(dir=root) as folder:
        wd = Path(folder)
        paths = {k: client.rel(s, wd / f"{k}.wav") for k in ("path", "vocals", "rest")}
        film = wd / "film.wav"
        starts = [x for x in range(0, max(1, int(duration + 0.95)), CHUNK_S) if not window or window[0] - CHUNK_S < x < window[1]]
        for done, start in enumerate(starts):
            ctx.progress(share[0] + (share[1] - share[0]) * done / len(starts), f"Demucs · {start}s")
            bed, speech = f"bed-{start}.flac", f"voice-{start}.flac"
            key = fingerprint("demucs-v3", str(src), src.stat().st_mtime_ns, audio_index, start)
            store = s.data_dir / "dubbing" / str(pid) / "background"
            kept = [(store / f"{key}.flac", bed), (store / f"{key}.voice.flac", speech)]
            record = checkpoint(ctx, "background", key) if pid else None
            if record and all(p.is_file() and p.stat().st_size == n for (p, _), n in zip(kept, record["sizes"], strict=True)):
                for path, name in kept:
                    shutil.copyfile(path, ctx.work / name)
            else:
                # The model hears a little more than it returns: a cut in the middle of a word leaves speech in the music.
                lead = min(start, CONTEXT_S)
                if not film.exists():
                    # A seek in AAC lands one frame off: every later chunk was 21 ms late. PCM is cut to the sample.
                    ctx.ffmpeg(["-i", src, "-map", f"0:a:{audio_index}", "-ar", 44100, "-ac", 2, "-c:a", "pcm_s16le", "-rf64", "auto", film])
                ctx.ffmpeg(["-ss", start - lead, "-i", film, "-t", CHUNK_S + lead + CONTEXT_S, "-ar", 44100, "-ac", 2, wd / "path.wav"])
                client.call(s, "/separate", paths)
                trim = f"atrim=start_sample={lead * 44100}:end_sample={(lead + CHUNK_S) * 44100}"
                ctx.ffmpeg(["-i", wd / "rest.wav", "-af", trim, bed])
                ctx.ffmpeg(["-i", wd / "vocals.wav", "-af", trim, "-ac", 1, "-ar", 16000, speech])
                if pid:
                    store.mkdir(exist_ok=True, parents=True)
                    for path, name in kept:
                        temporary = path.with_suffix(".part")
                        shutil.copyfile(ctx.work / name, temporary)
                        temporary.replace(path)
                    checkpoint(ctx, "background", key, {"sizes": [p.stat().st_size for p, _ in kept]})
            beds.append(bed)
            spoken_parts.append(speech)
    whole = ctx.work / "bed.flac"

    def cut(rate: int) -> list[str]:
        """Both tracks start at the window. A voice track that starts earlier puts the actors' words into the pauses of the dub."""
        if not window:
            return []
        first = round((window[0] - starts[0]) * rate)
        return ["-af", f"atrim=start_sample={first}:end_sample={first + round((window[1] - window[0]) * rate)},asetpts=PTS-STARTPTS"]

    # Stream copy retains the first chunk's FLAC sample count. Rebuild it for the full track.
    full = window[1] - window[0] if window else duration
    _join(ctx, beds, [*cut(44100), "-c:a", "flac"], whole, full)
    if voice:
        _join(ctx, spoken_parts, [*cut(16000), "-c:a", "pcm_s16le"], voice, full)
    return whole


def _join(ctx: JobContext, names: list[str], options: list, target: Path, seconds: float) -> None:
    """Parts saved by another FFmpeg version can have larger FLAC blocks. The decoder then drops them without failing, so the length is checked."""
    listing = target.with_suffix(".txt")
    listing.write_text("\n".join(f"file '{x}'" for x in names), encoding="ascii")
    ctx.ffmpeg(["-f", "concat", "-i", listing, *options, target])
    if media_info(target).duration >= seconds - 0.5:
        return
    for name in names:
        same = ctx.work / f"same-{name}"
        ctx.ffmpeg(["-i", name, "-c:a", "flac", "-frame_size", 4096, same])
        same.replace(ctx.work / name)
    ctx.ffmpeg(["-f", "concat", "-i", listing, *options, target])
    if media_info(target).duration < seconds - 0.5:
        raise ProviderError("The separated sound is shorter than the film. Start the separation again.")


def wordless(spans: list[tuple[float, float]], duration: float) -> list[tuple[float, float]]:
    """Stretches of at least a second without any speech, a little away from it: laughs, sighs and gasps are mostly in short pauses."""
    found, end = [], 0.0
    for start, stop in [*sorted(spans), (duration, duration)]:
        a, b = end + (0.3 if end else 0.0), start - (0.3 if start < duration else 0.0)
        if b - a >= 1:
            found.append((round(a, 2), round(b, 2)))
        end = max(end, stop)
    return found


def keep_film_sound(ctx: JobContext, bed: Path, src: Path, audio_index: int, parts: list[tuple[float, float]], hushed: list[tuple[float, float]] | None = None) -> Path:
    """Separation takes singing, laughter and gasps for dialogue and removes them. Where nobody speaks the film keeps its own sound.
    ``hushed``: where a trace of an actor is left in the separated music; it is 12 dB quieter there."""
    import numpy as np

    fade, rate = 0.06, 400
    # A film has hundreds of pauses, so the share of the film's own sound is a slow signal and not a formula.
    share = np.zeros(int((media_info(bed).duration + 2) * rate), dtype="<f4")
    for a, b in parts:
        at = np.arange(int(a * rate), min(len(share), int(b * rate) + 1))
        share[at] = np.clip(np.minimum(at / rate - a, b - at / rate) / fade, 0, 1)
    curves = {"film": share, "bed": 1 - share}
    for a, b in hushed or []:
        at = np.arange(max(0, int((a - fade) * rate)), min(len(share), int((b + fade) * rate) + 1))
        curves["bed"][at] *= 1 - 0.75 * np.clip(np.minimum(at / rate - a + fade, b + fade - at / rate) / fade, 0, 1)
    for name, curve in curves.items():
        curve.astype("<f4").tofile(ctx.work / f"share-{name}.f32le")
    step = "aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo"
    curve_step = "aresample=48000,pan=stereo|c0=c0|c1=c0,aformat=sample_fmts=fltp"
    graph = (f"[0:a]{step}[a];[1:a:{audio_index}]{step}[b];[2:a]{curve_step}[x];[3:a]{curve_step}[y];"
             "[a][x]amultiply[c];[b][y]amultiply[d];[c][d]amix=inputs=2:duration=first:normalize=0[out]")
    target = ctx.work / "bed-film.flac"
    raw = [x for name in curves.keys() for x in ("-f", "f32le", "-ar", rate, "-ac", 1, "-i", ctx.work / f"share-{name}.f32le")]
    ctx.ffmpeg(["-i", bed, "-i", src, *raw[8:], *raw[:8], "-filter_complex", graph, "-map", "[out]", "-c:a", "flac", target])
    return target


def pauses_like(ctx: JobContext, ordered: list[tuple[int, Line]], spans: list[tuple[float, float]], checked: dict[int, tuple[Path, float]], said: dict[int, float],
                tempos: list[float], film: Any) -> dict[int, list[tuple[float, float]]]:
    """Khmer sentences that end long before the lips wait where the actor waits. Line number -> where in the take, and how much longer, for every pause."""
    out = {}
    for k, ((number, line), (a, b), tempo) in enumerate(zip(ordered, spans, tempos, strict=True)):
        following = min((x.start for _, x in ordered[k + 1 :]), default=b)
        spare = min(b, following - 0.05) - (line.start + said[number] / tempo)
        if line.recording or spare < scene_sound.SPARE:
            continue
        ctx.check()
        wav = ctx.work / "pause.wav"
        ctx.ffmpeg(["-i", checked[number][0], "-vn", "-ac", 1, "-ar", scene_sound.SR, "-c:a", "pcm_s16le", wav])
        found = scene_sound.rests(scene_sound.levels(scene_sound.read(wav)), film[int(a * 100) : int(b * 100)], spare, turns.commas(line.text))
        if found:
            out[number] = [(at, round(longer * tempo, 3)) for at, longer in found]
    return out


def loudest(path: Path) -> dict:
    """Highest sample of a finished track and how many samples are cut off. The file on disk is read, because encoding can lift a peak again."""
    import subprocess

    import numpy as np

    top, cut = 0.0, 0
    with subprocess.Popen(["ffmpeg", "-v", "error", "-i", str(path), "-f", "f32le", "-"], stdout=subprocess.PIPE) as p:
        assert p.stdout
        while raw := p.stdout.read(1 << 22):
            x = np.abs(np.frombuffer(raw[: len(raw) // 4 * 4], "<f4"))
            top, cut = max(top, float(x.max(initial=0))), cut + int((x >= 0.9999).sum())
    return {"peak_db": round(20 * math.log10(max(top, 1e-5)), 1), "clipped": cut}


def picture_sum(path: Path) -> str:
    import subprocess

    return subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-map", "0:V:0", "-c", "copy", "-f", "md5", "-"], capture_output=True, text=True, check=True).stdout.strip()


def give_way(ctx: JobContext, bed: Path, track: Path, spans: list[tuple[float, float]], volume: float) -> tuple[Path, list[float]]:
    """The background, a little quieter just under the lines it would cover. Returns the track and the dB for every line."""
    import numpy as np

    heard = []
    for name, source in (("voice", ["-f", "f32le", "-ar", "48000", "-ac", "2", "-i", track]), ("music", ["-i", bed])):
        ctx.ffmpeg([*source, "-ac", 1, "-ar", scene_sound.SR, "-c:a", "pcm_s16le", ctx.work / f"level-{name}.wav"])
        heard.append(scene_sound.read(ctx.work / f"level-{name}.wav"))
    lower = scene_sound.ducking(heard[0], heard[1] * volume, spans)
    if not any(lower):
        return bed, lower
    rate, fade = 400, 0.18
    curve = np.zeros(int((media_info(bed).duration + 2) * rate), dtype="<f4")
    for (a, b), db in zip(spans, lower, strict=True):
        if db:
            at = np.arange(max(0, int((a - fade) * rate)), min(len(curve), int((b + fade) * rate)))
            curve[at] = np.maximum(curve[at], db * np.clip(np.minimum(at / rate - a + fade, b + fade - at / rate) / fade, 0, 1))
    (10 ** (-curve / 20)).astype("<f4").tofile(ctx.work / "way.f32le")
    target = ctx.work / "bed-way.flac"
    ctx.ffmpeg(["-i", bed, "-f", "f32le", "-ar", rate, "-ac", 1, "-i", ctx.work / "way.f32le", "-filter_complex",
                "[0:a]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo[a];[1:a]aresample=48000,pan=stereo|c0=c0|c1=c0,aformat=sample_fmts=fltp[g];[a][g]amultiply[out]",
                "-map", "[out]", "-c:a", "flac", target])
    return target, lower


def render(ctx: JobContext) -> tuple[list[str], dict]:
    import numpy as np

    from ..sound.mixer import CEILING_DB, gain, loudness

    from .devmode import check_render

    ep = Episode.model_validate(ctx.params)
    check_render(ctx)
    film = src = ctx.asset_path(ep.asset_id, "video")[1]
    if ep.window:
        from .episodes import clip

        src = clip(ctx, film, ep.window, ep.pictures, ep.audio_index)
        ep.audio_index = 0
    info = media_info(src)
    duration = info.duration
    if ep.window:
        begin, finish = ep.window
        for line in ep.lines:
            line.start, line.end = max(0.0, line.start - begin), min(line.end, finish) - begin
    if not info.width or not info.height or not info.has_audio:
        raise ProviderError("Select a video with an audio track")
    give_room(ep.lines, duration)
    if ctx.settings.dub_whole_turns:
        turns.give_turns(ep.lines)
    ordered = sorted(enumerate(ep.lines, 1), key=lambda pair: pair[1].start)
    lines = [line for _, line in ordered]
    if lines[-1].start >= duration or any(line.end > duration + 0.01 for line in lines):
        raise ProviderError("Dialogue extends beyond the video")
    # Reject unusable takes before spending time on background separation.
    recordings: dict[str, tuple[Path, float]] = {}
    for _, line in ordered:
        ctx.check()
        if line.recording:
            if line.recording not in recordings:
                path = ctx.asset_path(line.recording, "audio")[1]
                recordings[line.recording] = path, media_info(path).duration
    if not ep.quality:
        place_lines(ordered, {n: recordings[x.recording][1] for n, x in ordered if x.recording}, duration)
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
    if bed and ep.window:
        part = ctx.work / "bed-window.flac"
        ctx.ffmpeg(["-ss", ep.window[0], "-i", bed, "-t", duration, "-vn", "-c:a", "flac", part])
        bed = part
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
    for n, (number, line) in enumerate(ordered, 1):
        if number in checked:
            continue
        ctx.progress(5 + 25 * n / len(lines), f"Dialogue {n}/{len(lines)}")
        if line.recording:
            checked[number] = recordings[line.recording]
            continue
        path = checkpoint_take(ctx, line_voice(ctx.settings, line, ep.online_voice), line.text, ctx.work / f"line-{n}.mp3", line)
        checked[number] = path, media_info(path).duration
        if ep.project_id:
            from .movie_director import record_take

            record_take(ctx, line, render_memory(ctx)["terms"], checked[number][1])
    said = {number: seconds for number, (_, seconds) in checked.items()}
    original_spans = [(x.start, max(x.start + 0.1, x.end)) for x in lines]
    lines, tempos = place_lines(ordered, said, duration)
    ordered = [(number, line) for (number, _), line in zip(ordered, lines)]
    track = ctx.work / "dialogue.f32le"
    track.write_bytes(b"")
    overlaps = []
    own_sound: list[tuple[float, float]] = []
    last_end = 0.0
    cuts = render_memory(ctx).get("cuts") if ep.project_id else None
    scenes = scene_ranges(lines, [x - ep.window[0] for x in cuts or [] if x > ep.window[0]] if ep.window else cuts)
    seats: list[scene_sound.Place] = []
    waits: dict[int, list[tuple[float, float]]] = {}
    if ep.demucs:
        stem_file = ctx.work / "dialogue-original.wav"
        with ctx.stage(41 if ep.quality else 30, 60):
            if ep.window:
                bed = separate(ctx, film, media_info(film).duration, ctx.params["audio_index"], stem_file, (0, 100), (ep.window[0], ep.window[0] + duration))
            else:
                bed = separate(ctx, src, duration, ep.audio_index, stem_file, (0, 100))
        if abs(media_info(bed).duration - duration) > 0.25:
            raise ProviderError("Separated background must match the episode length within 250 ms")
        from .dub_quality import missing_dialogue

        stem = scene_sound.read(stem_file)
        if ep.in_scene:
            sides = ctx.work / "film-sides.s16"
            ctx.ffmpeg(["-i", src, "-map", original, "-ac", 2, "-ar", scene_sound.SR, "-f", "s16le", sides])
            both = np.memmap(sides, dtype="<i2", mode="r").reshape(-1, 2)
            seats = scene_sound.places(stem, original_spans, scenes, [x.character_id or x.speaker for x in lines], both)
            del both
        speech = original_spans + [(x["start"], x["end"]) for x in missing_dialogue(ctx, lines, ep.window)]
        kept_whole = wordless([(x.start, x.end) for x in lines] + speech, duration)
        own_sound = scene_sound.join(kept_whole, scene_sound.pauses(scene_sound.levels(stem), speech))
        music = bed
        if own_sound:
            ctx.progress(61, "Keeping songs, laughter and the sound of the room")
            bed = keep_film_sound(ctx, bed, src, ep.audio_index, own_sound)
        if ep.in_scene:
            waits = pauses_like(ctx, ordered, original_spans, checked, said, tempos, scene_sound.levels(stem))
    for scene_number, (offset, stop) in enumerate(scenes, 1):
        origin = round(lines[offset].start * 1000)
        inputs, filters = [], []
        for i, (number, line) in enumerate(ordered[offset:stop]):
            n = offset + i + 1
            start_pct = 63 if ep.demucs else 68 if ep.quality else 30
            ctx.progress(start_pct + (80 - start_pct) * n / len(lines), f"Scene {scene_number}/{len(scenes)} · Dialogue {n}/{len(lines)}")
            if line.start < last_end:
                overlaps.append(number)
            last_end = max(last_end, line.end)
            take = checked[number][0]
            if seats and not line.recording and (number in waits or not seats[n - 1].plain):
                take = seated(ctx, take, seats[n - 1], waits.get(number))
            inputs.extend(["-i", take])
            filters.append(f"[{i}:a]aresample=48000,atempo={tempos[offset + i]:.6f},adelay={round(line.start * 1000) - origin}:all=1[v{i}]")
        labels = "".join(f"[v{k}]" for k in range(len(filters)))
        filters.append(f"{labels}amix=inputs={len(filters)}:normalize=0[a]")
        scene = ctx.work / f"group-{offset}.f32le"
        render_scene(ctx, inputs, filters, scene, track, origin)

    ctx.progress(82, "Mixing dialogue")
    said_at = [(x.start, x.start + (said[number] + sum(x[1] for x in waits.get(number, []))) / tempo) for (number, x), tempo in zip(ordered, tempos, strict=True)]
    lowered: list[float] = []
    if ep.demucs and ep.in_scene and bed:
        bed, lowered = give_way(ctx, bed, track, said_at, ep.volume)
    groups = ["-f", "f32le", "-ar", "48000", "-ac", "2", "-i", track]
    pad = f"aformat=channel_layouts=stereo,apad=whole_dur={duration},atrim=end={duration}"
    # The words end inside the film (place_lines); the room and the fade behind the last one may not make the track longer.
    chain = f"[0:a]apad=whole_dur={duration},atrim=end={duration},volume=LEVELdB"
    if bed:
        groups.extend(["-i", bed])
        # The film's own balance: music and effects keep their level and are not lowered under the voices.
        chain += f"[v];[1:a]volume={ep.volume},{pad}[b];[v][b]amix=inputs=2:normalize=0"
    audio = ctx.out / "khmer.m4a"

    def encode(level: float) -> None:
        ctx.ffmpeg([*groups, "-filter_complex", f"{chain.replace('LEVEL', format(level, '.2f'))},alimiter=limit={gain(CEILING_DB)}:level=false:attack=2[a]",
                    "-map", "[a]", "-c:a", "aac", "-aac_coder", "fast", "-b:a", "192k", audio])

    encode(0)
    change = 0.0
    sound: dict = {}
    if bed:  # voices have one fixed level; they then follow the film, which may be much louder
        change = level_change(loudness(original_file), loudness(audio))
        if abs(change) >= 1:
            encode(change)
    if ep.demucs:  # measured in the finished file, not assumed from the steps before

        def heard_in(source: Path, name: str) -> Any:
            ctx.ffmpeg(["-i", source, "-ac", 1, "-ar", scene_sound.SR, "-c:a", "pcm_s16le", ctx.work / f"check-{name}.wav"])
            return scene_sound.read(ctx.work / f"check-{name}.wav")

        def faults(x: dict) -> int:
            return len(x["quieter"]) + 2 * len(x["leaks"])

        film_track = heard_in(original_file, "film")
        # A line ends for this check where its voice ends, not where its subtitle does.
        checks = scene_sound.check(heard_in(audio, "dub"), film_track, stem, said_at, own_sound, kept_whole)
        before = faults(checks)
        hushed: list[tuple[float, float]] = []
        for turn in range(2):  # a hole or a word of an actor is repaired at its place; the rest of the track stays as it is
            better = scene_sound.repaired(own_sound, checks, stem, said_at, duration)
            quiet = scene_sound.join(hushed, scene_sound.traces(own_sound, checks))
            if not faults(checks) or better == own_sound and quiet == hushed:
                break
            ctx.progress(88 + 2 * turn, "Repairing the background")
            shutil.copyfile(audio, ctx.work / "mix-before.m4a")
            fixed = keep_film_sound(ctx, music, src, ep.audio_index, better, quiet)
            if any(lowered):
                fixed, _ = give_way(ctx, fixed, track, said_at, ep.volume)
            groups[-1] = fixed
            encode(change if abs(change) >= 1 else 0)
            now = scene_sound.check(heard_in(audio, "dub"), film_track, stem, said_at, better, kept_whole)
            if faults(now) >= faults(checks) or len(now["leaks"]) > len(checks["leaks"]):  # never one fault for another
                shutil.copyfile(ctx.work / "mix-before.m4a", audio)
                break
            checks, own_sound, hushed = now, better, quiet
        sound |= checks | {"faults_before_repair": before}
    sound |= loudest(audio)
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
    video = ctx.out / f"{ep.file_name}.{ep.container}"
    extra = ["-movflags", "+faststart"] if ep.container == "mp4" else []
    ctx.ffmpeg(["-i", src, "-i", audio, "-map", "0:V:0", "-map", "1:a:0", "-map", original, "-c", "copy",
                "-metadata:s:a:0", "language=khm", "-disposition:a:0", "default", "-disposition:a:1", "0", *extra, video])
    if abs(media_info(audio).duration - duration) > 0.1 or len([x for x in probe(video)["streams"] if x["codec_type"] == "audio"]) != 2:
        raise ProviderError("Check audio duration and track count")
    picture_same = picture_sum(src) == picture_sum(video)
    if report:
        report |= {"sound": sound, "picture_same": picture_same}
        (ctx.out / "quality.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    if ep.window:
        from .episodes import cover

        extras += cover(ctx, video, duration)
    checkpoint(ctx, "export", fingerprint(ctx.id), {"job": ctx.id, "file": video.name})
    for saved in (ctx.dir / "episode-takes").glob("*"):
        if saved.suffix in {".wav", ".mp3"} and len(saved.stem) == 64:
            saved.unlink(missing_ok=True)
    return [video.name, audio.name, "original.m4a", *subtitles, *extras], {
        **({"quality": report, "rendered": True} if ep.quality else {}),
        "sound": sound, "picture_same": picture_same, "requires_review": True, "scene_count": len(scenes), "overlapping_lines": overlaps, "background": "demucs" if ep.demucs else "supplied" if bed else "none",
        "speakers": sorted({x.speaker for x in lines}), "duration": duration, "film_sound": own_sound,
        "scene_voice": {"lines": sum(not x.plain for x in seats), "rooms": sorted({x.room for x in seats}), "pauses": len(waits), "far": sum(x.far >= 0.3 for x in seats), "beside": sum(bool(x.pan) for x in seats),
                        "toned": sum(max(map(abs, x.tone)) >= 0.5 for x in seats), "music_gives_way": sum(x >= 0.5 for x in lowered)},
    }
