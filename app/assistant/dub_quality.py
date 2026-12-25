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
from ..media.captions import split_sentences
from ..media.ffmpeg import FFmpegError, media_info
from ..providers import ProviderError, transcribe
from ..voiceclean import client, measure
from ..voiceclean.autoclone import SIMILARITY_REF
from . import anime, take_check, take_score
from .anime import Episode, Line, Way, anchored, approved, checkpoint_take, line_voice
from .dub_review import grade, totals
from .line_review import OriginalCue, review
from .movie_dubbing import checkpoint, fingerprint, pronunciation, render_memory, spoken as movie_spoken
from .timing import MAX_TEMPO, arrange, paced
from .translate import wrong_letters

ATTEMPTS = 3
MAX_REWRITES = 3
MAX_REPAIRS = 100  # lines spoken again in one copy: an episode of ten minutes has about 30 to 90 doubtful ones, worst first
EXTRA_TAKES = 2
MORE_TAKES = 2  # and so many again while no take is near the voice's own height: about one in three misses it, whichever way the model is asked
UNCLEAR = 0.7
LOST = 0.5  # a line out of a whole turn is spoken alone only when this little of it was understood; the owner's ear liked such lines better than their figures
SHORT_VOICE_S = 0.35  # a shorter sound does not show whose voice it is
PART_MISSING_S = 0.8  # speech beside a line for this long is another sentence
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
    match: float | None = None  # share of its words that speech recognition understood
    heard: dict = field(default_factory=dict)
    calm: bool = False  # spoken without the feeling of the line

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
                "cosine": self.cosine, "match": None if self.match is None else round(self.match, 3), "moves": self.facts.get("moves"), "rate": self.rate, "seed": self.seed, "text": self.text}


def _strange(take: Take) -> bool:
    """Not the voice of the character, or a broken recording. The same words with another seed mostly are."""
    return bool(take.rough) or take.cosine is not None and take.cosine < SIMILARITY_REF


def keeps_turn(take: Take) -> bool:
    """A line out of a whole turn stays although its figures are not the best, but not with lost words or in the height of somebody else."""
    return (take.match or 0) >= LOST and not take_check.away(take.facts.get("voice_hz"), take.facts.get("hz"), bool(take.facts.get("strong")))


def said_twice(text: str) -> str:
    """The sign ៗ written out: it repeats the word before it."""
    first, *rest = re.split(r"[\s\u200b]*ៗ", text)
    for part in rest:
        first += khmer_dict.last_word(first) + part
    return first


def understood(asked: str, heard: str) -> float:
    """Share of the letters speech recognition got right. "ស៊ុយៗ" and "ស៊ុយស៊ុយ" are the same words."""
    return SequenceMatcher(None, _compact(said_twice(asked)), _compact(said_twice(heard)), autojunk=False).ratio()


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
    places = arrange([(lines[i].start, lines[i].end, playable[i].seconds if i in playable else None) for i in order], until, [lines[i].character_id or lines[i].speaker for i in order],
                     [paced(lines[i]) for i in order])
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


def _long_enough(ctx: JobContext, take: Path) -> None:
    """A word of half a second is played on until 1.5 s are full: 18 such takes were nearer to their own voice than to another one in 95 of 100
    comparisons (longer takes: 99). Without a number the good short takes could never replace a bad long one."""
    seconds = media_info(take).duration
    if seconds < 1:
        more = take.with_name("more.wav")
        ctx.ffmpeg(["-i", take, "-af", f"apad=pad_dur=0.1,aloop=loop={math.ceil(1.5 / seconds)}:size=2000000", "-t", 1.6, "-c:a", "pcm_s16le", more])
        more.replace(take)


def _identity(ctx: JobContext, ref: Path, take: Path) -> float | None:
    """Likeness of a take to the character's own authorized reference, never to the film's actor: that is another person."""
    root = ctx.settings.data_dir / "voiceclean"
    root.mkdir(exist_ok=True)
    try:
        with TemporaryDirectory(dir=root) as directory:
            paths = {}
            for name, source in (("a", ref), ("b", take)):
                paths[name] = client.rel(ctx.settings, Path(shutil.copyfile(source, Path(directory) / (name + source.suffix))))
            _long_enough(ctx, Path(directory) / ("b" + take.suffix))
            with heavy(ctx.settings, "Compare character voice", check=ctx.check, uses="voiceclean"):
                score = float(client.call(ctx.settings, "/similarity", paths)["cosine"])
    except (OSError, ProviderError, KeyError, TypeError, ValueError):
        return None
    return round(score, 3) if math.isfinite(score) and -1 <= score <= 1 else None


def uncovered(start: float, end: float, taken: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """The parts of a stretch in which no line speaks. Shorter ones than PART_MISSING_S are the inexact edge of a time."""
    left, at = [], start
    for a, b in sorted(taken):
        if a > at:
            left.append((at, min(a, end)))
        at = max(at, b)
        if at >= end:
            break
    else:
        left.append((at, end))
    whole = [(start, end)]
    return left if left == whole else [(a, b) for a, b in left if b - a >= PART_MISSING_S]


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
        # A line whose times were made exact may begin after its old, wrong place. It is still the same line.
        if text and any(x.source == text and abs(x.start - start) < 1 for x in lines):
            continue
        near = [(x.start, x.end) for x in lines if min(x.end, end) - max(x.start, start) > 0.1]
        for a, b in uncovered(start, end, near):
            found.append({"start": round(a, 2), "end": round(b, 2), "text": " ".join(text.split())[:300], **({"partly": True} if near else {})})
    return found


def _hear(ctx: JobContext, settings: Settings, take: Take, row: dict) -> tuple[dict, float]:
    """What speech recognition understands, and how much of it is the text of the line."""
    assert take.path
    short = take.seconds < 1.5
    key = fingerprint(str(take.path), take.path.stat().st_mtime_ns, settings.whisper_model_km, settings.whisper_model, *(["padded"] if short else []))
    record = checkpoint(ctx, "listen", key)
    if record is None:
        wav = ctx.work / "listen.wav"
        # Without silence around it, a single word is often heard as another one (0.67 of the letters right, with silence 0.73).
        around = ["-af", "adelay=500:all=1,apad=pad_dur=0.5"] if short else []
        ctx.ffmpeg(["-i", take.path, "-vn", *around, "-ac", 1, "-ar", 16000, "-c:a", "pcm_s16le", wav])
        result = transcribe.transcribe(settings, wav, "km", check=ctx.check, use_dictionary=False)
        record = {"heard": " ".join(s["text"] for s in result["segments"])[:1000], "whisper": result.get("model")}
        checkpoint(ctx, "listen", key, record)
    return record, understood(row["spoken"], record["heard"])


def _listen(ctx: JobContext, rows: list[dict], takes: list[tuple[dict, Take]], share: tuple[float, float], say: str) -> bool:
    """Fills ``match`` and ``heard`` of every take. False when speech recognition is not there or stops working."""
    settings = replace(ctx.settings, whisper_allow_download=False)
    if not transcribe.status(settings).get("ready"):
        return False
    for i, (row, take) in enumerate(takes):
        ctx.progress(share[0] + (share[1] - share[0]) * i / len(takes), f"{say} {i + 1}/{len(takes)}")
        if take.problem or not take.path or take.seconds > 30 or take.match is not None:
            continue
        try:
            take.heard, take.match = _hear(ctx, settings, take, row)
        except (FFmpegError, ProviderError):
            return False
    return True


def _repair(ctx: JobContext, rows: list[dict], lines: dict[int, Line], attempts: dict[int, list[Take]], chosen: dict[int, Take], until: float,
            held: set[int], speak: Callable[[int, int], Take | None], identity: Callable[[int, Take], None]) -> dict:
    """Speaks the doubtful lines again with the same voice and keeps whatever is better on the whole and worse on no side.

    In passes, so that only one large model works at a time: all new takes, then the voices, then the words. A line whose new takes are worse keeps
    the take it had, and the report says so."""
    order = sorted(lines, key=lambda i: lines[i].start)
    row_of = {r["number"]: r for r in rows}

    def seen(takes: dict[int, Take]) -> tuple[dict[int, dict[str, float]], int]:
        """The doubts of every line as the film would be mixed, and how many lines have no place."""
        copies = {i: replace(t) for i, t in takes.items()}
        playable = [i for i in order if copies[i].path and copies[i].problem in ("", "long")]
        places = arrange([(lines[i].start, lines[i].end, copies[i].seconds if i in playable else None) for i in order], until, [lines[i].character_id or lines[i].speaker for i in order],
                     [paced(lines[i]) for i in order])
        found = {}
        for i, place in zip(order, places, strict=True):
            if i in playable and place:
                x = copies[i]
                found[i] = take_score.doubts(cosine=x.cosine, hz=x.facts.get("hz"), voice_hz=x.facts.get("voice_hz"), match=x.match, tempo=place.tempo, syllables=x.syllables,
                                             off_end=place.start + x.seconds / place.tempo - lines[i].end, rough=len({"distorted", "flat"} & set(x.flags())))
        return found, sum(place is None for i, place in zip(order, places, strict=True) if i in playable)

    now, lost = seen(chosen)
    before = {i: dict(x) for i, x in now.items()}
    open_lines = sorted((i for i, x in now.items() if take_score.doubtful(x) and not lines[i].recording and i not in held), key=lambda i: -take_score.total(now[i]))[:MAX_REPAIRS]
    fresh: list[tuple[int, Take]] = []
    for n, i in enumerate(open_lines):
        ctx.progress(86 + 6 * n / len(open_lines), f"Speaking doubtful lines again {n + 1}/{len(open_lines)}")
        # Earlier takes of this check that were not chosen take part as well; they cost nothing.
        fresh += [(i, t) for t in attempts[i] if t is not chosen[i] and t.path and t.text == chosen[i].text]
        for turn in range(EXTRA_TAKES + MORE_TAKES):
            if turn >= EXTRA_TAKES and any(take_score.in_voice(t.facts.get("hz"), t.facts.get("voice_hz")) for t in attempts[i] if not t.problem):
                break
            if take := speak(i, turn):
                attempts[i].append(take)
                fresh.append((i, take))
    for i, take in fresh:
        if take.cosine is None:
            identity(i, take)
    _listen(ctx, rows, [(row_of[i], t) for i, t in fresh], (93, 99), "Comparing takes")
    changed = set()
    for i in open_lines:
        best = None
        for take in (t for n, t in fresh if n == i):
            if take.problem not in ("", "long") or (take.match is None) != (chosen[i].match is None) or (take.cosine is None) and chosen[i].cosine is not None:
                continue  # never compared with a take that was measured better
            trial, missing = seen(chosen | {i: take})
            if missing > lost or i not in trial or not take_score.better(trial[i], now[i]):
                continue
            around = [n for n in trial if n != i and n in now]
            if any(take_score.total(trial[n]) > take_score.total(now[n]) + take_score.WORSE for n in around):
                continue  # it would spoil a neighbour
            if best is None or take_score.total(trial[i]) < take_score.total(best[1][i]):
                best = (take, trial, missing)
        if best:
            chosen[i], now, lost = best
            changed.add(i)
    for i, x in now.items():
        row_of[i]["doubts"] = {k: v for k, v in x.items() if v}
    return {"doubtful": len(open_lines), "improved": len(changed), "kept": len(open_lines) - len(changed), "new_takes": sum(1 for i, t in fresh),
            "lines": [{"number": i, "improved": i in changed, "before": round(take_score.total(before[i]), 2), "after": round(take_score.total(now[i]), 2)} for i in open_lines if i in now]}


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
    held = {i for i, x in lines.items() if approved(ctx, x, x.text)}  # a person accepted these takes: no measurement replaces them
    joined = {i for i, x in lines.items() if i in specs and anime.in_turn(x, Path(f"quality-{i}-0"))}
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
            if (i in specs and specs[i].ref_path and not take.problem and SHORT_VOICE_S <= take.seconds <= 30
                    and (status.get("speaker_model") or {}).get("present")):
                take.cosine = _identity(ctx, specs[i].ref_path, take.path)
        # A third attempt for a local voice that is still not the character's, or still too long: the length of its takes varies (0.9 to 1.4 s for two words).
        pending = [i for i in pending if i in specs and (specs[i].engine == "voxcpm" and (i not in held and i not in joined and _strange(max(attempts[i], key=Take.rank)) or _best(attempts[i]).problem == "long")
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
        if spec.ref_path and SHORT_VOICE_S <= take.seconds <= 30 and (status.get("speaker_model") or {}).get("present"):
            take.cosine = _identity(ctx, spec.ref_path, take.path)
        plain[i], calmer[i] = take, calm
        return take

    chosen = _settle(lines, attempts, duration, measured)
    for i, take in plain.items():
        if chosen[i] is take:
            lines[i].emotion, lines[i].delivery = calmer[i].emotion, calmer[i].delivery
            specs[i] = anchored(ctx.settings, line_voice(ctx.settings, calmer[i], ep.online_voice), ctx.check)
    written = {i: x.text for i, x in lines.items()}

    def notes(i: int, take: Take) -> list[str]:
        flags = [take.problem] if take.problem else []
        flags += take.flags()
        if take.cosine is not None and take.cosine < SIMILARITY_REF:
            flags.append("similarity")
        if take.text != written[i]:
            flags.append("rewritten")
        if khmer_quality.rules(take.text, khmer_quality.film_names(render_memory(ctx)["terms"]) if ep.project_id else ())["issues"]:
            flags.append("wording")
        return flags

    rows = []
    for i, x in lines.items():
        take = chosen[i]
        spoken = take.text if x.recording else lexicon.to_spoken(movie_spoken(ctx, pronunciation(take.text, x.says)), vocab)[0]
        rows.append({"number": i, "speaker": x.speaker, "emotion": x.delivery.emotion if x.delivery else x.emotion, "original": x.text, "text": take.text, "spoken": spoken,
                     "engine": specs[i].engine if i in specs else "recording", "voice": x.recording or x.preset or x.voice, "hz": take.facts.get("hz"), "voice_hz": take.facts.get("voice_hz"),
                     "flags": [], "selected": 1, "attempts": []})
        x.text = take.text

    def speak(i: int, turn: int) -> Take | None:
        spec, line = specs.get(i), lines[i]
        if not spec or spec.engine != "voxcpm":
            return None  # online voices answer the same text with the same sound
        # Asking for a feeling made one voice of a real film sound less like itself (likeness 0.67 without, 0.48 "angry") and changed little else.
        plain_line = line.model_copy(update={"delivery": None, "emotion": ""})
        plain_spec = anchored(ctx.settings, line_voice(ctx.settings, plain_line, ep.online_voice), ctx.check)
        calm = not turn and plain_spec.emotion != spec.emotion  # "neutral" asks for nothing: the same take again
        if calm:
            line, spec = plain_line, plain_spec
        else:
            spec = replace(spec, seed=((spec.seed or 0) + ATTEMPTS + turn) % 2147483647)
        # The other way of asking for the words, when there is one: a short line with or without a lead-in, several sentences in one breath.
        syllables = khmer_dict.syllables(line.text)
        way: Way = "whole" if len(split_sentences(line.text)) > 1 else ""
        if syllables <= anime.LEAD_SYLLABLES:
            way = "alone" if anime.usual_way(spec, syllables) == "after" else "after"
        other = Take(line.text, seed=spec.seed, calm=calm)
        try:
            other.path = checkpoint_take(ctx, spec, line.text, ctx.work / f"quality-{i}-{ATTEMPTS + turn}.mp3", line, way=way if turn == 1 else "")
            _measure(ctx, other, line, voice_hz(spec))
        except (ProviderError, FFmpegError):
            return None
        return other

    def identity(i: int, take: Take) -> None:
        if i in specs and specs[i].ref_path and take.path and not take.problem and SHORT_VOICE_S <= take.seconds <= 30 and (status.get("speaker_model") or {}).get("present"):
            take.cosine = _identity(ctx, specs[i].ref_path, take.path)

    repair = {}
    if _listen(ctx, rows, [(row, chosen[row["number"]]) for row in rows], (80, 86), "Checking pronunciation"):
        repair = _repair(ctx, rows, lines, attempts, chosen, duration, held | {i for i in joined if keeps_turn(chosen[i])}, speak, identity)
    _place(lines, chosen, duration)
    for row in rows:
        i = row["number"]
        take = chosen[i]
        row["flags"] = notes(i, take)
        if ep.project_id and take.path:
            row["take"] = take.path.name  # what "accept" keeps
        if i in held:
            row["approved"] = True
        if i in joined and take is attempts[i][0]:
            row["turn"] = len(lines[i].turn)
        if take.calm:  # the report names what was really spoken
            lines[i].emotion, lines[i].delivery, row["emotion"], row["calmed"] = "", None, "", True
        if ep.project_id and take.text == written[i]:
            from .movie_director import record_take

            # The scene list compares with the saved line, not with an emotion estimated during this check.
            record_take(ctx, asked[i], render_memory(ctx)["terms"], take.seconds, "" if take.problem == "long" else take.problem)
        row |= {"hz": take.facts.get("hz"), "voice_hz": take.facts.get("voice_hz"), "selected": next(n for n, x in enumerate(attempts[i], 1) if x is take),
                "attempts": [x.summary() for x in attempts[i]]}
        if take.match is not None:
            row |= take.heard | {"text_match": round(take.match, 3)}
            if take.match < UNCLEAR:
                row["flags"].append("pronunciation")
    ready = {i: (t.path, t.seconds) for i, t in chosen.items() if t.path and not t.problem}
    for row in rows:
        row["class"] = grade(row)
    report = {"requires_review": True, "blocked": len(lines) - len(ready), "retried": sum(len(r["attempts"]) > 1 for r in rows),
              "rewrite_requests": rewrites, "repair": repair, "classes": totals(rows), "missing": missing_dialogue(ctx, ep.lines, ep.window)[:200], "lines": rows}
    (ctx.out / "quality.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return ready, report
