"""Review takes in model-sized passes. No take or report authorizes publishing."""
import json
import math
import re
import shutil
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from difflib import SequenceMatcher
from pathlib import Path
from tempfile import TemporaryDirectory

from .. import khmer_quality, lexicon, voices
from ..config import Settings
from ..context import JobContext
from ..db import session
from ..heavy import heavy
from ..media import khmer_dict
from ..media.ffmpeg import FFmpegError, media_info
from ..providers import ProviderError, transcribe
from ..voiceclean import client, measure
from ..voiceclean.autoclone import SIMILARITY_REF
from . import take_check
from .anime import Episode, Line, anchored, checkpoint_take, line_voice
from .dub_review import grade, totals
from .line_review import OriginalCue, review
from .movie_dubbing import checkpoint, fingerprint, render_memory, spoken as movie_spoken
from .timing import MAX_TEMPO, arrange
from .translate import wrong_letters

ATTEMPTS = 3
MAX_REWRITES = 3
MAX_REPAIRS = 24  # second takes for unclear words in one copy
UNCLEAR = 0.7
NEAR = 4  # a long take can push out a line this many places away


@dataclass
class Take:
    text: str
    path: Path | None = None
    seconds: float = 0
    speed: float = 0
    problem: str = ""
    cosine: float | None = None
    rate: int | None = None
    seed: int | None = None
    facts: dict = field(default_factory=dict)
    syllables: int = 0

    def flags(self) -> list[str]:
        return take_check.flags(self.facts, self.seconds, self.syllables, self.speed)

    @property
    def rough(self) -> int:
        """Heard faults of the sound itself. A fast take is not one: another seed says the same words in about the same time."""
        return len({"distorted", "flat", "register", "unsteady"} & set(self.flags()))

    def rank(self) -> tuple:
        # A missing score never outranks a usable measured take.
        return (not self.problem, -self.rough, self.cosine if self.cosine is not None else -2, -max(1.0, self.speed))

    def summary(self) -> dict:
        return {"seconds": round(self.seconds, 3), "speed": round(self.speed, 4), "problem": self.problem,
                "cosine": self.cosine, "moves": self.facts.get("moves"), "rate": self.rate, "seed": self.seed, "text": self.text}


def _strange(take: Take) -> bool:
    """Not the voice of the character, or a broken recording. The same words with another seed mostly are."""
    return bool(take.rough) or take.cosine is not None and take.cosine < SIMILARITY_REF


def _compact(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFC", text) if unicodedata.category(c)[0] in "LMN")


def _shorter(ctx: JobContext, ep: Episode, line: Line, first: Take) -> str:
    settings = replace(ctx.settings, khmer_local_fallback=False)
    if not khmer_quality.can_judge(settings):
        return ""
    cue = {"source": line.source.strip() or line.text, "draft": line.text, "who": line.speaker, "emotion": line.delivery.emotion if line.delivery else line.emotion,
           "seconds": line.seconds, "measured_seconds": first.seconds, "character_notes": ep.character_notes.get(line.speaker.strip(), "")}
    try:
        texts, issues = khmer_quality.polish_lines(settings, [cue], translate=True, names=khmer_quality.film_names(render_memory(ctx)["terms"]) if ep.project_id else ())
    except ProviderError:
        return ""
    text = texts[0]
    if issues or wrong_letters(text, "km") or not re.search("[ក-អ]", text) or len(_compact(text)) >= len(_compact(line.text)):
        return ""
    if re.findall(r"\d+", line.text) != re.findall(r"\d+", text):
        return ""
    return text


def strong(line: Line) -> bool:
    """A feeling that really raises or lowers a voice."""
    x = line.delivery
    return bool(x) and (x.emotion in ("angry", "surprised", "excited", "fearful", "sad") and x.intensity >= 0.6 or bool({"shouting", "whispering", "crying"} & set(x.styles)))


def _measure(ctx: JobContext, take: Take, line: Line, voice_hz: float | None = None) -> None:
    if take.path is None:
        take.problem = "synthesis"
        return
    take.seconds = media_info(take.path).duration
    take.speed = max(1.0, take.seconds / line.seconds)
    # Decode in FFmpeg and keep only the peak value. Long supplied recordings stay on disk.
    import wave

    import numpy as np

    sample = ctx.work / "level.wav"
    ctx.ffmpeg(["-i", take.path, "-vn", "-ac", 1, "-ar", 16000, "-c:a", "pcm_s16le", sample])
    with wave.open(str(sample), "rb") as stream:
        peak = 0
        while data := stream.readframes(16000):
            ctx.check()
            peak = max(peak, int(np.abs(np.frombuffer(data, dtype="<i2").astype(np.int32)).max()))
            if peak > 32:
                break
    if peak <= 32:
        take.problem = "silent"
    elif take.seconds <= 30 and not line.recording:
        take.facts = take_check.sound(measure.load(sample)) | {"voice_hz": voice_hz, "strong": strong(line)}
        take.syllables = khmer_dict.syllables(take.text)


def _place(lines: dict[int, Line], takes: dict[int, Take], until: float) -> None:
    """Whether a take fits depends on its neighbours, so the whole film is placed at once."""
    order = sorted(lines, key=lambda i: lines[i].start)
    playable = {i: t for i, t in takes.items() if t.path and t.problem in ("", "long")}
    places = arrange([(lines[i].start, lines[i].end, playable[i].seconds if i in playable else None) for i in order], until, [lines[i].character_id or lines[i].speaker for i in order])
    for i, place in zip(order, places, strict=True):
        if take := playable.get(i):
            take.problem = "" if place else "long"
            take.speed = place.tempo if place else max(take.speed, MAX_TEMPO + 0.001)


def _best(group: list[Take]) -> Take:
    """Of takes that were too long the shortest, otherwise the best one."""
    spoken = [t for t in group if t.path and t.problem in ("", "long")]
    if any(t.problem for t in spoken):
        return min(spoken, key=lambda t: t.seconds)
    return max(group, key=Take.rank)


def _settle(lines: dict[int, Line], attempts: dict[int, list[Take]], until: float, spare: Callable[[int], Take | None] | None = None) -> dict[int, Take]:
    """The takes that go into the film. The best one of each line, as long as all of them fit together.

    The line without a place is often not the one that takes too long, so its neighbours are tried as well. Only complete takes
    are exchanged: nothing is cut. ``spare`` gives one more complete take of a line, asked for only when something does not fit."""
    order = sorted(lines, key=lambda i: lines[i].start)

    def late(takes: dict[int, Take]) -> list[int]:
        copies = {i: replace(t) for i, t in takes.items()}
        _place(lines, copies, until)
        return [i for i in order if copies[i].problem == "long"]

    chosen = {i: max(group, key=Take.rank) for i, group in attempts.items()}
    unplaced = late(chosen)
    asked: set[int] = set()
    for i in list(unplaced):
        at = order.index(i)
        near = sorted(order[max(0, at - NEAR) : at + NEAR + 1], key=lambda n: abs(order.index(n) - at))
        shortest = dict(chosen)
        for n in near:
            if i not in unplaced:
                break
            if spare and n not in asked:
                asked.add(n)
                if other := spare(n):
                    attempts[n].append(other)
            options = [t for t in attempts[n] if t.path and t.problem in ("", "long") and t.seconds < chosen[n].seconds]
            for take in sorted(options, key=lambda t: -(t.cosine or 0)):
                trial = chosen | {n: take}
                if len(now := late(trial)) < len(unplaced):
                    chosen, unplaced = trial, now
                    break
            shortest[n] = min([chosen[n], *options], key=lambda t: t.seconds)
        if i in unplaced and len(now := late(chosen | {n: shortest[n] for n in near})) < len(unplaced):
            chosen, unplaced = chosen | {n: shortest[n] for n in near}, now
    _place(lines, chosen, until)  # together, exactly as the film will be mixed
    return chosen


def _source(ctx: JobContext, src: Path, ep: Episode, line: Line, take: Path | None = None) -> dict:
    cue = OriginalCue(asset_id=ep.asset_id, authorized=ep.authorized, start=line.start, end=line.end,
                      audio_index=ep.audio_index, analyze=take is None)
    try:
        return review(ctx.settings, src, cue, take)[1]
    except (FFmpegError, ProviderError):
        return {}


def _identity(ctx: JobContext, ref: Path, take: Path) -> float | None:
    """Likeness of a take to the character's own authorized reference, never to the film's actor: that is another person."""
    root = ctx.settings.data_dir / "voiceclean"
    root.mkdir(exist_ok=True)
    try:
        with TemporaryDirectory(dir=root) as directory:
            paths = {}
            for name, source in (("a", ref), ("b", take)):
                paths[name] = client.rel(ctx.settings, Path(shutil.copyfile(source, Path(directory) / (name + source.suffix))))
            with heavy(ctx.settings, "Compare character voice", check=ctx.check, uses="voiceclean"):
                score = float(client.call(ctx.settings, "/similarity", paths)["cosine"])
    except (OSError, ProviderError, KeyError, TypeError, ValueError):
        return None
    return round(score, 3) if math.isfinite(score) and -1 <= score <= 1 else None


def missing_dialogue(ctx: JobContext, lines: list[Line], window: tuple[float, float] | None = None) -> list[dict]:
    """Speech of the last analysis that no line covers: never transcribed, or removed since. The owner decides what belongs in the dub."""
    pid = getattr(ctx, "params", {}).get("project_id")
    if not pid:
        return []
    with session(ctx.settings) as db:
        row = db.execute("SELECT payload FROM dub_checkpoints WHERE project=? AND stage='transcript' ORDER BY updated DESC LIMIT 1", (pid,)).fetchone()
    if not row:
        return []
    record = json.loads(row[0])
    spans = [(c["start"], c["end"], c.get("text", "")) for c in record.get("cues") or []] + [(a, b, "") for a, b in record.get("unheard") or []]
    found = []
    if window:  # the lines are counted from the start of the episode
        spans = [(max(a, window[0]) - window[0], min(b, window[1]) - window[0], text) for a, b, text in spans if a < window[1] and b > window[0]]
    for start, end, text in sorted(spans):
        if not any(min(x.end, end) - max(x.start, start) > 0.1 for x in lines):
            found.append({"start": round(start, 2), "end": round(end, 2), "text": " ".join(text.split())[:300]})
    return found


def _hear(ctx: JobContext, settings: Settings, take: Take, row: dict) -> tuple[dict, float]:
    """What speech recognition understands, and how much of it is the text of the line."""
    assert take.path
    key = fingerprint(str(take.path), take.path.stat().st_mtime_ns, settings.whisper_model_km, settings.whisper_model)
    record = checkpoint(ctx, "listen", key)
    if record is None:
        wav = ctx.work / "listen.wav"
        ctx.ffmpeg(["-i", take.path, "-vn", "-ac", 1, "-ar", 16000, "-c:a", "pcm_s16le", wav])
        result = transcribe.transcribe(settings, wav, "km", check=ctx.check, use_dictionary=False)
        record = {"heard": " ".join(s["text"] for s in result["segments"])[:1000], "whisper": result.get("model")}
        checkpoint(ctx, "listen", key, record)
    return record, SequenceMatcher(None, _compact(row["spoken"]), _compact(record["heard"]), autojunk=False).ratio()


def _listen(ctx: JobContext, rows: list[dict], chosen: dict[int, Take], again: Callable[[int], Take | None] | None = None) -> None:
    """``again`` speaks a line once more with the same voice. The new take replaces the old one only when its words are clearly easier to
    recognise. Single words are left alone: speech recognition guesses at them, so a second take would prove nothing."""
    settings = replace(ctx.settings, whisper_allow_download=False)
    if not transcribe.status(settings).get("ready"):
        return
    spare = MAX_REPAIRS
    for i, row in enumerate(rows):
        ctx.progress(80 + 19 * i / len(rows), f"Checking pronunciation {i + 1}/{len(rows)}")
        take = chosen[row["number"]]
        if take.problem or not take.path or take.seconds > 30:
            continue
        try:
            record, match = _hear(ctx, settings, take, row)
            if match < UNCLEAR and again and spare and len(row["attempts"]) == 1 and len(_compact(row["spoken"])) >= 16:
                spare -= 1
                if other := again(row["number"]):
                    row["attempts"].append(other.summary())
                    heard, better = _hear(ctx, settings, other, row)
                    if better >= UNCLEAR and better > match + 0.1:
                        chosen[row["number"]] = other
                        record, match = heard, better
                        row["selected"] = 2
        except (FFmpegError, ProviderError):
            break
        row.update(record)
        row["text_match"] = round(match, 3)
        if match < UNCLEAR:
            row["flags"].append("pronunciation")


def prepare(ctx: JobContext, ep: Episode, src: Path, recordings: dict[str, tuple[Path, float]]) -> tuple[dict[int, tuple[Path, float]], dict]:
    """Keep editor numbering even when cues are out of order. Mutate only this job's validated episode copy."""
    lines = dict(enumerate(ep.lines, 1))
    asked = {i: x.model_copy() for i, x in lines.items()}
    vocab = lexicon.entries(ctx.settings, "km")
    status = client.status(ctx.settings) if ctx.settings.voice_cleaner_enabled and any(x.preset for x in ep.lines) else {}
    from .episode_voices import Turn, eligible

    windows = [Turn(start=x.start, end=x.end) for x in ep.lines]
    solo = {i + 1 for i in eligible(windows, "") if windows[i].end - windows[i].start <= 30}
    specs: dict[int, voices.VoiceSpec] = {}
    for i, x in lines.items():
        ctx.progress(10 * (i - 1) / len(lines), f"Checking delivery {i}/{len(lines)}")
        if x.recording:
            continue
        if x.preset and not x.emotion.strip() and not x.delivery and i in solo and (status.get("emotion_model") or {}).get("present"):
            label = _source(ctx, src, ep, x).get("X-Delivery")
            if label and label != "unknown":
                x.emotion = label
        # Before any second attempt: another seed may change the take, never the person.
        specs[i] = anchored(ctx.settings, line_voice(ctx.settings, x, ep.online_voice), ctx.check)

    heights: dict[Path, float | None] = {}

    def voice_hz(spec: voices.VoiceSpec | None) -> float | None:
        if not spec or not spec.ref_path:
            return None
        if spec.ref_path not in heights:
            heights[spec.ref_path] = take_check.sound(measure.load(spec.ref_path))["hz"]
        return heights[spec.ref_path]

    duration = media_info(src).duration
    attempts: dict[int, list[Take]] = {i: [] for i in lines}
    pending = list(lines)
    rewrites = 0
    for attempt in range(ATTEMPTS):
        for pos, i in enumerate(pending):
            ctx.progress(10 + 23 * attempt + 15 * pos / len(pending), f"Line {i} · take {attempt + 1}")
            line = lines[i]
            take = Take(line.text)
            if line.recording:
                take.path = recordings[line.recording][0]
            else:
                spec = specs[i]
                if attempt:
                    first = attempts[i][0]
                    if ep.allow_shortening and rewrites < MAX_REWRITES and first.problem == "long":
                        rewrites += 1
                        take.text = _shorter(ctx, ep, line, first) or line.text
                    if spec.engine == "voxcpm":
                        spec = replace(spec, seed=((spec.seed or 0) + attempt) % 2147483647)
                    elif take.text == line.text and first.problem == "long":
                        spec = replace(spec, rate=min(30, math.ceil((100 + spec.rate) * first.speed) - 100))
                take.rate = spec.rate if spec.engine == "edge" else None
                take.seed = spec.seed
                try:
                    target = ctx.work / f"quality-{i}-{attempt}.mp3"
                    take.path = checkpoint_take(ctx, spec, take.text, target, line)
                except (ProviderError, FFmpegError):
                    take.problem = "synthesis"
            try:
                _measure(ctx, take, line, voice_hz(specs.get(i)))
            except FFmpegError:
                take.problem = "unreadable"
            attempts[i].append(take)

        _place(lines, {i: _best(group) for i, group in attempts.items()}, duration)
        for pos, i in enumerate(pending):
            ctx.progress(25 + 23 * attempt + 8 * pos / len(pending), f"Comparing line {i}")
            take = attempts[i][-1]
            if (i in specs and specs[i].ref_path and not take.problem and 1 <= take.seconds <= 30
                    and (status.get("speaker_model") or {}).get("present")):
                take.cosine = _identity(ctx, specs[i].ref_path, take.path)
        # A third attempt for a local voice that is still not the character's, or still too long: the length of its takes varies (0.9 to 1.4 s for two words).
        pending = [i for i in pending if i in specs and (specs[i].engine == "voxcpm" and (_strange(max(attempts[i], key=Take.rank)) or _best(attempts[i]).problem == "long")
                                                        or not attempt and attempts[i][-1].problem)]
        if not pending:
            break

    plain: dict[int, Take] = {}
    calmer: dict[int, Line] = {}

    def measured(i: int) -> Take | None:
        """The take without the emotion estimated here: the one whose length the scene list and the voices job have checked.
        A line whose acting was chosen is tried without it: a feeling makes it longer, and a calm line is better than a lost word."""
        if i not in specs:
            return None
        calm = asked[i]
        if asked[i].emotion == lines[i].emotion:
            if not asked[i].delivery or specs[i].engine != "voxcpm":
                return None
            calm = asked[i].model_copy(update={"delivery": None, "emotion": ""})
        spec = anchored(ctx.settings, line_voice(ctx.settings, calm, ep.online_voice), ctx.check)
        take = Take(asked[i].text, seed=spec.seed)
        try:
            take.path = checkpoint_take(ctx, spec, take.text, ctx.work / f"plain-{i}.mp3", calm)
            _measure(ctx, take, lines[i], voice_hz(spec))
        except (ProviderError, FFmpegError):
            return None
        if take.problem:
            return None
        if spec.ref_path and 1 <= take.seconds <= 30 and (status.get("speaker_model") or {}).get("present"):
            take.cosine = _identity(ctx, spec.ref_path, take.path)
        plain[i], calmer[i] = take, calm
        return take

    chosen = _settle(lines, attempts, duration, measured)
    for i, take in plain.items():
        if chosen[i] is take:
            lines[i].emotion, lines[i].delivery = calmer[i].emotion, calmer[i].delivery
            specs[i] = anchored(ctx.settings, line_voice(ctx.settings, calmer[i], ep.online_voice), ctx.check)
    rows = []
    for i, x in lines.items():
        take = chosen[i]
        if ep.project_id and take.text == x.text:
            from .movie_director import record_take

            # The scene list compares with the saved line, not with an emotion estimated during this check.
            record_take(ctx, asked[i], render_memory(ctx)["terms"], take.seconds, "" if take.problem == "long" else take.problem)
        flags = [take.problem] if take.problem else []
        flags += take.flags()
        if take.cosine is not None and take.cosine < SIMILARITY_REF:
            flags.append("similarity")
        if take.text != x.text:
            flags.append("rewritten")
        if khmer_quality.rules(take.text, khmer_quality.film_names(render_memory(ctx)["terms"]) if ep.project_id else ())["issues"]:
            flags.append("wording")
        spoken = take.text if x.recording else lexicon.to_spoken(movie_spoken(ctx, take.text), vocab)[0]
        rows.append({"number": i, "speaker": x.speaker, "emotion": x.delivery.emotion if x.delivery else x.emotion, "original": x.text, "text": take.text, "spoken": spoken,
                     "engine": specs[i].engine if i in specs else "recording", "voice": x.recording or x.preset or x.voice, "hz": take.facts.get("hz"), "voice_hz": take.facts.get("voice_hz"),
                     "flags": flags, "selected": attempts[i].index(take) + 1, "attempts": [t.summary() for t in attempts[i]]})
        x.text = take.text

    def again(i: int) -> Take | None:
        spec, line = specs.get(i), lines[i]
        if not spec or spec.engine != "voxcpm":
            return None  # online voices answer the same text with the same sound
        spec = replace(spec, seed=((spec.seed or 0) + 1) % 2147483647)
        other = Take(line.text, seed=spec.seed)
        try:
            other.path = checkpoint_take(ctx, spec, line.text, ctx.work / f"quality-{i}-clear.mp3", line)
            _measure(ctx, other, line, voice_hz(spec))
        except (ProviderError, FFmpegError):
            return None
        first = chosen[i]
        if other.problem or other.rough > first.rough:
            return None
        trial = {n: replace(t) for n, t in chosen.items()} | {i: other}
        _place(lines, trial, duration)
        if any(trial[n].problem and not t.problem for n, t in chosen.items()):  # it would push a neighbour out of its place
            return None
        if spec.ref_path and first.cosine is not None:
            other.cosine = _identity(ctx, spec.ref_path, other.path) if 1 <= other.seconds <= 30 else None
            if other.cosine is None or other.cosine < min(SIMILARITY_REF, first.cosine):
                return None
        return other

    _listen(ctx, rows, chosen, again)
    _place(lines, chosen, duration)
    ready = {i: (t.path, t.seconds) for i, t in chosen.items() if t.path and not t.problem}
    for row in rows:
        row["class"] = grade(row)
    report = {"requires_review": True, "blocked": len(lines) - len(ready), "retried": sum(len(r["attempts"]) > 1 for r in rows),
              "rewrite_requests": rewrites, "classes": totals(rows), "missing": missing_dialogue(ctx, ep.lines, ep.window)[:200], "lines": rows}
    (ctx.out / "quality.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return ready, report
