"""Prepare editable episode dialogue. No references, voice synthesis or rendering."""
import logging
from dataclasses import replace
from pathlib import Path

from pydantic import Field, StrictBool

from .. import khmer_quality
from ..context import JobContext
from ..media import captions
from ..media.ffmpeg import FFmpegError, media_info, probe
from ..providers import ProviderError, transcribe
from . import episode_voices
from .anime import MAX_EPISODE_LINES, Extract, separate
from .translate import wrong_letters
from .movie_dubbing import checkpoint, director, fingerprint, load_memory


log = logging.getLogger("tufu.dubbing")
EDGE = {"male": "Piseth", "female": "Sreymom"}  # voice names chosen by the owner in the other editor


class AutoDialogue(Extract):
    project_id: episode_voices.Asset | None = None
    audio_index: int = Field(default=0, ge=0, le=63)
    translate: StrictBool = False
    speech_only: StrictBool = False
    continuous: StrictBool = False
    share_memory: StrictBool = False
    subtitles: str = Field(default="", max_length=2_000_000)  # SRT or VTT checked by the owner; used instead of the film's own


def _subtitles(ctx: JobContext, src: Path, streams: list[dict], language: str) -> list[dict]:
    tracks = [s for s in streams if s["codec_type"] == "subtitle" and s["codec_name"] in {"ass", "ssa", "subrip", "webvtt", "mov_text", "text"}
              and s.get("tags", {}).get("language") not in ("th", "tha")]

    def priority(track: dict) -> tuple:
        lang = track.get("tags", {}).get("language")
        return (bool(track.get("disposition", {}).get("forced")), not (language and lang == language), lang not in ("eng", "en"))

    for stream in sorted(tracks, key=priority)[:8]:
        path = ctx.work / f"source-{stream['index']}.srt"
        try:
            ctx.ffmpeg(["-i", src, "-map", f"0:{stream['index']}", "-c:s", "srt", path])
            if path.stat().st_size > 2_000_000:
                continue
            cues = captions.parse_subtitles(path.read_text(encoding="utf-8"))
        except (FFmpegError, ValueError):
            continue
        if cues:
            return [{"start": c.start, "end": c.end, "text": c.text} for c in cues]
    return []


def _translate(ctx: JobContext, lines: list[dict]) -> None:
    settings = replace(ctx.settings, khmer_local_fallback=False)
    if not khmer_quality.can_judge(settings):
        return
    params = getattr(ctx, "params", {})
    movie = load_memory(settings, params["project_id"]) if params.get("share_memory") and params.get("project_id") else None
    names = khmer_quality.film_names(movie.glossary) if movie else ()
    for offset in range(0, len(lines), 12):
        ctx.progress(57 + 42 * offset / len(lines), f"Drafting Khmer {offset + 1}/{len(lines)}")
        batch = lines[offset:offset + 12]
        inputs = [{"source": x["source"], "who": x["speaker"], "seconds": x["end"] - x["start"], "emotion": x["emotion"]} for x in batch]
        history = "\n".join(f"{x['speaker']}: {x['text']}" for x in lines[max(0, offset - 4):offset] if x["text"])
        if movie:
            history = director(movie, inputs, batch[0]["start"], history)
        key = fingerprint("km-v3", inputs, history, offset)
        previous = checkpoint(ctx, "translation", key)
        if previous:
            for row, text in zip(batch, previous["texts"], strict=True):
                row["text"] = text
            continue
        try:
            texts, issues = khmer_quality.polish_lines(settings, inputs, history, translate=True, names=names)
        except ProviderError:
            break  # Keep the local transcript and any completed batches.
        rejected = {issue["line"] for issue in issues}
        if len(texts) != len(batch):
            continue
        for i, text in enumerate(texts):
            if i not in rejected and len(text) <= 500 and any("ក" <= c <= "អ" for c in text) and not wrong_letters(text, "km"):
                batch[i]["text"] = text
        if all(x["text"] for x in batch):
            checkpoint(ctx, "translation", key, {"texts": [x["text"] for x in batch]})


CLAUSE_S = 0.6  # a shorter clause says too little about its voice


def cut_clauses(lines: list[dict]) -> list[dict]:
    """In quick dialogue two people often stand in one heard line. Its clauses are measured apart; ``join_clauses`` puts them together again."""
    out = []
    for number, line in enumerate(lines):
        pieces: list[list] = []
        for a, b, text in line.pop("parts", None) or []:
            if pieces and (b - a < CLAUSE_S or pieces[-1][1] - pieces[-1][0] < CLAUSE_S):
                pieces[-1] = [pieces[-1][0], b, *pieces[-1][2:], text]
            else:
                pieces.append([a, b, text])
        if len(pieces) < 2:
            out.append(line | {"heard": number})
            continue
        for a, b, *texts in pieces:
            out.append(line | {"start": a, "end": b, "source": _sentence(texts), "heard": number})
    return out


def _sentence(texts: list[str]) -> str:
    """Chinese, Japanese and Khmer are written without a space between clauses."""
    out = ""
    for text in texts:
        out += ("" if not out or ord(text[0]) > 0x1700 else " ") + text
    return out


def join_clauses(lines: list[dict]) -> list[dict]:
    """Clauses of one heard line stay apart only when both voices are clear and different. A doubtful clause goes back and needs a person."""
    out: list[dict] = []
    for line in lines:
        for key, value in (("confidence", 0.0), ("turns", []), ("overlap", False)):  # no speaker analysis
            line.setdefault(key, value)
        last = out[-1] if out else None
        if not last or last["heard"] != line["heard"]:
            out.append(line)
            continue
        same = line.get("group") == last.get("group")
        if not same and min(line["confidence"], last["confidence"]) >= 0.75:
            out.append(line)
            continue
        main = max(last, line, key=lambda x: (x["confidence"] > 0, x["end"] - x["start"]))
        merged = {k: main[k] for k in main if k in ("speaker", "analysis_id", "group", "voice", "preset", "character_id", "emotion")}
        for k in ("speaker", "analysis_id", "group", "voice", "preset", "character_id", "emotion"):
            last.pop(k, None)
        confidence = main["confidence"] if same else min(main["confidence"], 0.6)
        last.update(merged, end=line["end"], source=_sentence([last["source"], line["source"]]), turns=[*last["turns"], *line["turns"]][:32],
                    confidence=confidence, review=confidence < 0.75, overlap=last["overlap"] or line["overlap"])
    for line in out:
        line.pop("heard", None)
    return out


def join_short(lines: list[dict]) -> list[dict]:
    """"Emo?" and "Emo!" of one speaker are one breath for a dubbing voice. Different or unknown speakers are never joined."""
    out: list[dict] = []
    for line in lines:
        for key, value in (("confidence", 0.0), ("turns", []), ("review", True)):
            line.setdefault(key, value)
        last = out[-1] if out else None
        if (last and line.get("group") and line.get("group") == last.get("group") and not last.get("overlap") and not line.get("overlap")
                and 0 <= line["start"] - last["end"] <= 0.5 and line["end"] - last["start"] <= 6
                and min(line["end"] - line["start"], last["end"] - last["start"]) < 1 and len(last["source"]) + len(line["source"]) < 120):
            last.update(end=line["end"], source=f"{last['source']} {line['source']}", turns=[*last["turns"], *line["turns"]][:32],
                        confidence=min(last["confidence"], line["confidence"]), review=last["review"] or line["review"],
                        emotion=last["emotion"] if last["end"] - last["start"] >= line["end"] - line["start"] else line["emotion"])
        else:
            out.append(line)
    return out


def steady(lines: list[dict]) -> None:
    """A guessed mood stays a suggestion in ``turns``; it does not become the mood of the line.

    Lines of another mood are recorded apart (turns.py), and 15 lines of one woman came from 10 recordings: the owner heard the voice change.
    Not empty: the render would guess a mood again for a line without one."""
    for line in lines:
        line["emotion"] = "neutral"


def _dialogue_voice(ctx: JobContext, src: Path, duration: float, track: int) -> Path | None:
    """The film's dialogue without music, when the local separation model is installed. The final mix reuses this work."""
    if not ctx.settings.voice_cleaner_enabled:
        return None
    voice = ctx.work / "voice.wav"
    try:
        separate(ctx, src, duration, track, voice, (0, 100))
    except (ProviderError, FFmpegError):
        return None
    return voice


def run(ctx: JobContext) -> tuple[list[str], dict]:
    req = AutoDialogue.model_validate(ctx.params)
    if not req.authorized:
        raise ProviderError("Confirm permission to process this episode")
    asset, src = ctx.asset_path(req.asset_id, "video")
    streams = probe(src)["streams"]
    audio = [s for s in streams if s["codec_type"] == "audio"]
    if req.audio_index >= len(audio):
        raise ProviderError("Choose an available audio track")
    duration = media_info(src).duration
    if duration > 10800:
        raise ProviderError("Select an episode up to three hours long")
    language = audio[req.audio_index].get("tags", {}).get("language", "")
    ctx.progress(2, "Reading episode subtitles")
    source_key = fingerprint("source-v1", req.asset_id, req.audio_index, req.speech_only, ctx.settings.whisper_model, *(["words-v4"] if req.continuous else []), *([req.subtitles] if req.subtitles.strip() else []))
    stored = checkpoint(ctx, "transcript", source_key)
    if stored:
        cues = stored["cues"]
    elif req.subtitles.strip():
        try:
            cues = [{"start": c.start, "end": c.end, "text": c.text} for c in captions.parse_subtitles(req.subtitles)]
        except ValueError as exc:
            raise ProviderError("The subtitles cannot be read. Use the SRT or VTT format.") from exc
        if not cues:
            raise ProviderError("The subtitles hold no lines. Use the SRT or VTT format.")
    else:
        cues = [] if req.speech_only else _subtitles(ctx, src, streams, language)
    source = stored["source"] if stored else "subtitles" if cues else "whisper"
    voice = None
    if req.continuous and req.project_id:
        with ctx.stage(3, 24):
            voice = _dialogue_voice(ctx, src, duration, req.audio_index)
    unheard: list[list[float]] = stored.get("unheard", []) if stored else []
    if not cues:
        ctx.progress(24 if voice else 6, "Transcribing selected audio")
        wav = ctx.work / "speech.wav"
        ctx.ffmpeg(["-i", src, "-map", f"0:a:{req.audio_index}", "-vn", "-ac", 1, "-ar", 16000, "-c:a", "pcm_s16le", wav])
        local = replace(ctx.settings, whisper_allow_download=False)
        first = 25 if voice else 7

        def heard(p: float) -> None:
            ctx.progress(first + (37 - first) * p, "Transcribing dialogue")

        if req.continuous:
            def saved(key: str, record: dict | None) -> dict | None:
                return checkpoint(ctx, "dialogue", fingerprint("v1", source_key, key), record)

            transcript = transcribe.dialogue(local, wav, voice, None, heard, ctx.check, saved)
            cues = transcript["segments"]
            # Speech without words: a missed line, or a voice-like sound. The owner listens; nothing is invented.
            unheard = [s for s in transcript["speech"] if s[1] - s[0] >= 0.6 and not any(c["start"] < s[1] and c["end"] > s[0] for c in cues)]
        else:
            transcript = transcribe.transcribe(local, wav, None, progress=heard, check=ctx.check, use_dictionary=False, subtitle_timing=True)
            cues = transcript["segments"]
    lines = []
    for cue in cues:
        text = " ".join(cue["text"].split())
        start, end = max(0, cue["start"]), min(duration, cue["end"])
        if text and end > start:
            if len(text) > 1000:
                raise ProviderError("Dialogue exceeds 1,000 characters in a single cue. Split the source subtitles.")
            lines.append({"start": start, "end": end, "source": text, "text": "", "emotion": "", **({"parts": cue["parts"]} if cue.get("parts") else {})})
    if not lines:
        raise ProviderError("No dialogue found. Check the selected audio track or supply subtitles.")
    if len(lines) > MAX_EPISODE_LINES:
        raise ProviderError(f"Found {len(lines)} lines. Split the video into sections of up to {MAX_EPISODE_LINES} lines.")
    if not stored:
        checkpoint(ctx, "transcript", source_key, {"cues": cues, "source": source, "unheard": unheard})
    lines.sort(key=lambda x: x["start"])
    if req.continuous and source == "whisper":
        lines = cut_clauses(lines)
    for line in lines:
        line.pop("parts", None)
    request = episode_voices.SourceVoices(asset_id=req.asset_id, authorized=True, audio_index=req.audio_index,
                                          turns=[episode_voices.Turn(start=x["start"], end=x["end"]) for x in lines])
    try:
        with ctx.stage(38, 56):
            if req.continuous:
                from .movie_speakers import scan
                result = scan(ctx, src, req.audio_index, duration, lines, voice)
            else:
                _, result = episode_voices.run(ctx, request, emotions=True)
    except (ProviderError, FFmpegError) as exc:
        log.warning("speaker analysis failed: %s", exc)
        result = {"method": "unavailable", "labels": {}, "error": str(exc)[:500]}
    for i, line in enumerate(lines):
        label = result["labels"].get(str(i))
        line["speaker"] = f"S{label}" if label else f"?{i + 1}"
        if req.continuous and req.project_id and label:
            line.update(analysis_id=ctx.id, group=label)
        line["voice"] = None
        if known := result.get("known", {}).get(label):
            # The owner cast this character earlier. A new analysis keeps the name and the assigned voice.
            line.update(speaker=known["name"], character_id=known["id"])
            chosen = known["voice"]
            line.update({"preset": chosen} if len(chosen) == 32 else {"voice": EDGE.get(chosen, chosen or None)})
        line["emotion"] = result.get("emotions", {}).get(i, "")
    if req.continuous and source == "whisper":
        lines = join_clauses(lines)
    if req.continuous:  # subtitles are cut into pieces too short for a voice as well
        lines = join_short(lines)
    for i, line in enumerate(lines, 1):
        if line["speaker"].startswith("?"):
            line["speaker"] = f"?{i}"
    uncertain = [i for i, x in enumerate(lines, 1) if x["speaker"].startswith("?") or x.get("review")]
    if req.translate:
        _translate(ctx, lines)  # the guessed mood is a hint for the words
    if req.continuous and req.project_id:
        steady(lines)
    return [], {"lines": lines, "source": source, "method": result["method"], "uncertain": uncertain,
                "missing": sum(not x["text"] for x in lines), "title": Path(asset["original_name"]).stem[:120],
                "known_characters": sorted({x["name"] for x in result.get("known", {}).values()}), "requires_review": True, "unheard": unheard[:200], "separated": bool(voice), "voices": result.get("voices"), "speaker_error": result.get("error", "")}
