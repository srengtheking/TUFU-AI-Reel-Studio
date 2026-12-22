"""Review takes in model-sized passes. No take or report authorizes publishing."""
import json
import math
import re
import shutil
import unicodedata
from dataclasses import dataclass, replace
from difflib import SequenceMatcher
from pathlib import Path
from tempfile import TemporaryDirectory

from .. import khmer_quality, lexicon, voices
from ..context import JobContext
from ..db import session
from ..heavy import heavy
from ..media.ffmpeg import FFmpegError, media_info
from ..providers import ProviderError, transcribe
from ..voiceclean import client
from ..voiceclean.autoclone import SIMILARITY_REF
from .anime import MAX_TEMPO, Episode, Line, anchored, checkpoint_take, line_voice
from .line_review import OriginalCue, review
from .movie_dubbing import checkpoint, fingerprint, render_memory, spoken as movie_spoken
from .translate import wrong_letters

MAX_REWRITES = 3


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

    def rank(self) -> tuple:
        # A missing score never outranks a usable measured take.
        return (not self.problem, self.cosine if self.cosine is not None else -2, -self.speed)

    def summary(self) -> dict:
        return {"seconds": round(self.seconds, 3), "speed": round(self.speed, 4), "problem": self.problem,
                "cosine": self.cosine, "rate": self.rate, "seed": self.seed, "text": self.text}


def _compact(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFC", text) if unicodedata.category(c)[0] in "LMN")


def _shorter(ctx: JobContext, ep: Episode, line: Line, first: Take) -> str:
    settings = replace(ctx.settings, khmer_local_fallback=False)
    if not khmer_quality.can_judge(settings):
        return ""
    cue = {"source": line.source.strip() or line.text, "draft": line.text, "who": line.speaker, "emotion": line.emotion,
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


def _measure(ctx: JobContext, take: Take, line: Line) -> None:
    if take.path is None:
        take.problem = "synthesis"
        return
    take.seconds = media_info(take.path).duration
    take.speed = max(1.0, take.seconds / line.seconds)
    if take.speed > MAX_TEMPO:
        take.problem = "long"
        return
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


def missing_dialogue(ctx: JobContext, lines: list[Line]) -> list[dict]:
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
    for start, end, text in sorted(spans):
        if not any(min(x.end, end) - max(x.start, start) > 0.1 for x in lines):
            found.append({"start": round(start, 2), "end": round(end, 2), "text": " ".join(text.split())[:300]})
    return found


def _listen(ctx: JobContext, rows: list[dict], chosen: dict[int, Take]) -> None:
    settings = replace(ctx.settings, whisper_allow_download=False)
    if not transcribe.status(settings).get("ready"):
        return
    wav = ctx.work / "listen.wav"
    for i, row in enumerate(rows):
        ctx.progress(80 + 19 * i / len(rows), f"Checking pronunciation {i + 1}/{len(rows)}")
        take = chosen[row["number"]]
        if take.problem or not take.path or take.seconds > 30:
            continue
        key = fingerprint(str(take.path), take.path.stat().st_mtime_ns, settings.whisper_model_km, settings.whisper_model)
        record = checkpoint(ctx, "listen", key)
        if record is None:
            try:
                ctx.ffmpeg(["-i", take.path, "-vn", "-ac", 1, "-ar", 16000, "-c:a", "pcm_s16le", wav])
                result = transcribe.transcribe(settings, wav, "km", check=ctx.check, use_dictionary=False)
            except (FFmpegError, ProviderError):
                break
            heard = " ".join(s["text"] for s in result["segments"])[:1000]
            record = {"heard": heard, "whisper": result.get("model")}
            checkpoint(ctx, "listen", key, record)
        row.update(record)
        heard = record["heard"]
        match = SequenceMatcher(None, _compact(row["spoken"]), _compact(heard), autojunk=False).ratio()
        row["text_match"] = round(match, 3)
        if match < .7:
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

    attempts: dict[int, list[Take]] = {i: [] for i in lines}
    pending = list(lines)
    rewrites = 0
    for attempt in range(2):
        for pos, i in enumerate(pending):
            ctx.progress(10 + 35 * attempt + 25 * pos / len(pending), f"Line {i} · take {attempt + 1}")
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
                        spec = replace(spec, seed=((spec.seed or 0) + 1) % 2147483647)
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
                _measure(ctx, take, line)
            except FFmpegError:
                take.problem = "unreadable"
            attempts[i].append(take)

        for pos, i in enumerate(pending):
            ctx.progress(35 + 35 * attempt + 10 * pos / len(pending), f"Comparing line {i}")
            take = attempts[i][-1]
            if (i in specs and specs[i].ref_path and not take.problem and 1 <= take.seconds <= 30
                    and (status.get("speaker_model") or {}).get("present")):
                take.cosine = _identity(ctx, specs[i].ref_path, take.path)
        pending = [i for i in pending if i in specs and (attempts[i][-1].problem or
                   (attempts[i][-1].cosine is not None and attempts[i][-1].cosine < SIMILARITY_REF))]
        if not pending:
            break

    chosen = {i: max(group, key=Take.rank) for i, group in attempts.items()}
    rows = []
    for i, x in lines.items():
        take = chosen[i]
        if ep.project_id and not x.recording and take.text == x.text:
            from .movie_director import record_take

            # The scene list compares with the saved line, not with an emotion estimated during this check.
            record_take(ctx, asked[i], render_memory(ctx)["terms"], take.seconds, "" if take.problem == "long" else take.problem)
        flags = [take.problem] if take.problem else []
        if take.cosine is not None and take.cosine < SIMILARITY_REF:
            flags.append("similarity")
        if take.text != x.text:
            flags.append("rewritten")
        if khmer_quality.rules(take.text, khmer_quality.film_names(render_memory(ctx)["terms"]) if ep.project_id else ())["issues"]:
            flags.append("wording")
        spoken = take.text if x.recording else lexicon.to_spoken(movie_spoken(ctx, take.text), vocab)[0]
        rows.append({"number": i, "speaker": x.speaker, "emotion": x.emotion, "original": x.text, "text": take.text, "spoken": spoken,
                     "flags": flags, "selected": attempts[i].index(take) + 1, "attempts": [t.summary() for t in attempts[i]]})
        x.text = take.text
    _listen(ctx, rows, chosen)
    ready = {i: (t.path, t.seconds) for i, t in chosen.items() if t.path and not t.problem}
    report = {"requires_review": True, "blocked": len(lines) - len(ready), "retried": sum(len(a) > 1 for a in attempts.values()),
              "rewrite_requests": rewrites, "missing": missing_dialogue(ctx, ep.lines)[:200], "lines": rows}
    (ctx.out / "quality.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return ready, report
