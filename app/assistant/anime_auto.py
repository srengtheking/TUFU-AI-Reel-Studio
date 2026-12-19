"""Prepare editable episode dialogue. No references, voice synthesis or rendering."""
from dataclasses import replace
from pathlib import Path

from pydantic import Field, StrictBool

from .. import khmer_quality
from ..context import JobContext
from ..media import captions
from ..media.ffmpeg import FFmpegError, media_info, probe
from ..providers import ProviderError, transcribe
from . import episode_voices
from .anime import MAX_EPISODE_LINES, Extract
from .translate import wrong_letters


class AutoDialogue(Extract):
    audio_index: int = Field(default=0, ge=0, le=63)
    translate: StrictBool = False
    speech_only: StrictBool = False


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
    for offset in range(0, len(lines), 12):
        ctx.progress(57 + 42 * offset / len(lines), f"Drafting Khmer {offset + 1}/{len(lines)}")
        batch = lines[offset:offset + 12]
        inputs = [{"source": x["source"], "who": x["speaker"], "seconds": x["end"] - x["start"], "emotion": x["emotion"]} for x in batch]
        history = "\n".join(f"{x['speaker']}: {x['text']}" for x in lines[max(0, offset - 4):offset] if x["text"])
        try:
            texts, issues = khmer_quality.polish_lines(settings, inputs, history, translate=True)
        except ProviderError:
            break  # Keep the local transcript and any completed batches.
        rejected = {issue["line"] for issue in issues}
        if len(texts) != len(batch) or not all(texts):
            continue  # polish_lines skips its judge when a batch is incomplete
        for i, text in enumerate(texts):
            if i not in rejected and len(text) <= 500 and any("ក" <= c <= "អ" for c in text) and not wrong_letters(text, "km"):
                batch[i]["text"] = text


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
    if duration > 7200:
        raise ProviderError("Select an episode up to two hours long")
    language = audio[req.audio_index].get("tags", {}).get("language", "")
    ctx.progress(2, "Reading episode subtitles")
    cues = [] if req.speech_only else _subtitles(ctx, src, streams, language)
    source = "subtitles" if cues else "whisper"
    if not cues:
        ctx.progress(6, "Transcribing selected audio")
        wav = ctx.work / "speech.wav"
        ctx.ffmpeg(["-i", src, "-map", f"0:a:{req.audio_index}", "-vn", "-ac", 1, "-ar", 16000, "-c:a", "pcm_s16le", wav])
        transcript = transcribe.transcribe(replace(ctx.settings, whisper_allow_download=False), wav, None,
                                           progress=lambda p: ctx.progress(7 + 30 * p, "Transcribing dialogue"), check=ctx.check,
                                           use_dictionary=False)
        cues = transcript["segments"]
    lines = []
    for cue in cues:
        text = " ".join(cue["text"].split())
        start, end = max(0, cue["start"]), min(duration, cue["end"])
        if text and end > start:
            if len(text) > 1000:
                raise ProviderError("Dialogue exceeds 1,000 characters in a single cue. Split the source subtitles.")
            lines.append({"start": start, "end": end, "source": text, "text": "", "emotion": ""})
    if not lines:
        raise ProviderError("No dialogue found. Check the selected audio track or supply subtitles.")
    if len(lines) > MAX_EPISODE_LINES:
        raise ProviderError(f"Found {len(lines)} lines. Split the video into sections of up to {MAX_EPISODE_LINES} lines.")
    lines.sort(key=lambda x: x["start"])
    request = episode_voices.SourceVoices(asset_id=req.asset_id, authorized=True, audio_index=req.audio_index,
                                          turns=[episode_voices.Turn(start=x["start"], end=x["end"]) for x in lines])
    try:
        with ctx.stage(38, 56):
            _, result = episode_voices.run(ctx, request, emotions=True)
    except (ProviderError, FFmpegError):
        result = {"method": "unavailable", "labels": {}}
    uncertain = []
    for i, line in enumerate(lines):
        label = result["labels"].get(str(i))
        if not label:
            uncertain.append(i + 1)
        line["speaker"] = f"S{label}" if label else f"?{i + 1}"
        line["voice"] = "Piseth" if label and label % 2 == 0 else "Sreymom"
        line["emotion"] = result.get("emotions", {}).get(i, "")
    if req.translate:
        _translate(ctx, lines)
    return [], {"lines": lines, "source": source, "method": result["method"], "uncertain": uncertain,
                "missing": sum(not x["text"] for x in lines), "title": Path(asset["original_name"]).stem[:120],
                "requires_review": True}
