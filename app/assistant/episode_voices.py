"""Suggest speakers and prepare one explicitly authorized character reference at a time."""
import wave
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Self

import numpy as np
from pydantic import BaseModel, Field, StrictBool, model_validator

from ..assets import ingest_file
from ..context import JobContext
from ..heavy import heavy
from ..media.ffmpeg import media_info
from ..providers import ProviderError
from ..schemas import CONSENT_MIN
from ..voiceclean import client, expressive, measure, pipeline
from .anime import MAX_EPISODE_LINES, Asset


class Turn(BaseModel):
    start: float = Field(ge=0, le=10800)
    end: float = Field(gt=0, le=10800)
    speaker: str = Field(default="", max_length=80)


class SourceVoices(BaseModel):
    asset_id: Asset
    audio_index: int = Field(default=0, ge=0, le=63)
    authorized: StrictBool
    permission_project: Asset | None = None
    turns: list[Turn] = Field(min_length=1, max_length=MAX_EPISODE_LINES)
    character: str = Field(default="", max_length=80)
    consent: StrictBool = False
    statement: str = Field(default="", max_length=500)
    isolate: StrictBool = False

    @model_validator(mode="after")
    def validate_source(self) -> Self:
        if not self.authorized or any(t.end <= t.start for t in self.turns):
            raise ValueError("Confirm processing permission and check dialogue times")
        if self.character:
            if not self.consent or len(self.statement.strip()) < CONSENT_MIN:
                raise ValueError("Confirm this speaker's cloning permission and record the authorization")
            if not self.character.strip() or not any(t.speaker == self.character for t in self.turns):
                raise ValueError("Select a character assigned to dialogue")
        elif self.consent or self.isolate or self.statement:
            raise ValueError("Select a character before preparing a reference")
        return self


def eligible(turns: list[Turn], character: str) -> list[int]:
    order = sorted(range(len(turns)), key=lambda i: turns[i].start)
    latest = 0.0
    selected = []
    for pos, index in enumerate(order):
        turn = turns[index]
        clear = turn.start >= latest and (pos + 1 == len(order) or turn.end <= turns[order[pos + 1]].start)
        if clear and turn.end - turn.start >= 1 and (not character or turn.speaker == character):
            selected.append(index)
        latest = max(latest, turn.end)
    return sorted(selected)


def pitch(x: np.ndarray) -> float | None:
    """Median periodicity estimate for coarse grouping without a speaker model."""
    values = []
    for start in range(0, len(x) - 800, 800):
        frame = x[start:start + 800]
        if measure.db(frame) < -42:
            continue
        frame = frame - frame.mean()
        ac = np.correlate(frame, frame, "full")[799:]
        peaks = np.flatnonzero((ac[1:-1] > ac[:-2]) & (ac[1:-1] >= ac[2:])) + 1
        peaks = peaks[(peaks >= 40) & (peaks <= 220)]
        if peaks.size:
            lag = peaks[np.argmax(ac[peaks])]
            if ac[lag] > 0.55 * ac[0]:
                values.append(measure.SR / lag)
    return float(np.median(values)) if len(values) >= 4 else None


def groups(ctx: JobContext, wav: Path, spans: list[dict]) -> dict:
    s = ctx.settings
    svc = client.status(s) if s.voice_cleaner_enabled and s.voice_speaker_selection_enabled else {}
    if (svc.get("speaker_model") or {}).get("present") and len(spans) >= 2:
        with heavy(s, "Group episode dialogue", check=ctx.check, uses="voiceclean"):
            result = client.call(s, "/speakers", {"path": client.rel(s, wav), "segments": spans, "method": "ecapa"})
        return {"method": result["method"], "labels": {str(a["index"]): int(b["speaker"]) + 1
                for a, b in zip(spans, result["segments"], strict=True)}}
    centers: list[float] = []
    labels = {}
    with wave.open(str(wav), "rb") as samples:
        for span in spans:
            ctx.check()
            start = round(span["start"] * measure.SR)
            samples.setpos(start)
            data = samples.readframes(round(span["end"] * measure.SR) - start)
            hz = pitch(np.frombuffer(data, dtype="<i2").astype(np.float32) / 32768)
            if hz is None:
                continue
            closest = min(range(len(centers)), key=lambda j: abs(centers[j] - hz), default=None)
            if closest is None or abs(np.log(hz / centers[closest])) > 0.22:
                closest = len(centers)
                centers.append(hz)
            labels[str(span["index"])] = closest + 1
    return {"method": "pitch", "labels": labels}


def _emotions(ctx: JobContext, wav: Path, spans: list[dict]) -> dict[int, str]:
    s = ctx.settings
    if not (s.voice_cleaner_enabled and s.voice_auto_emotion_detection and (client.status(s).get("emotion_model") or {}).get("present")):
        return {}
    labels = {}
    try:
        with heavy(s, "Estimate dialogue emotions", check=ctx.check, uses="voiceclean"):
            for offset in range(0, len(spans), 24):
                ctx.check()
                batch = spans[offset:offset + 24]
                result = client.call(s, "/emotion", {"path": client.rel(s, wav), "segments": batch, "model": s.voice_emotion_model})
                by_start = {item["start"]: item["index"] for item in batch}
                for item in result["segments"]:
                    label, _ = expressive.label_of(item["scores"])
                    if label in expressive.EMOTION_CONTROL and item["start"] in by_start:
                        labels[by_start[item["start"]]] = label
    except (ProviderError, KeyError, TypeError, ValueError):
        pass  # Keep any completed estimates. Never invent a missing label.
    return labels


def run(ctx: JobContext, request: SourceVoices | None = None, *, emotions: bool = False) -> tuple[list[str], dict]:
    req = request or SourceVoices.model_validate(ctx.params)
    s = ctx.settings
    asset, src = ctx.asset_path(req.asset_id, "video")
    if max(t.end for t in req.turns) > media_info(src).duration + 0.05:
        raise ProviderError("Check dialogue times against the video duration")
    indices = eligible(req.turns, req.character)
    if not indices:
        raise ProviderError("Need non-overlapping speech turns of at least one second")
    if req.character and not s.voice_auto_clone_enabled:
        raise ProviderError("Automatic voice cloning is disabled")
    root = s.data_dir / "voiceclean"
    root.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=root) as directory:
        wd = Path(directory)
        raw = wd / "track.pcm"
        ctx.progress(5, "Reading selected audio track")
        ctx.ffmpeg(["-i", src, "-map", f"0:a:{req.audio_index}", "-ac", 1, "-ar", measure.SR, "-t", max(t.end for t in req.turns),
                    "-f", "s16le", raw])
        spans = []
        wav = wd / "turns.wav"
        pos = 0
        with raw.open("rb") as f, wave.open(str(wav), "wb") as out:
            out.setparams((1, 2, measure.SR, 0, "NONE", "not compressed"))
            for i in indices:
                ctx.check()
                t = req.turns[i]
                f.seek(2 * round(t.start * measure.SR))
                n = round(min(t.end - t.start, 10 if req.character else 3) * measure.SR)
                data = f.read(n * 2)
                x = np.frombuffer(data, dtype="<i2").astype(np.float32) / 32768
                if len(x) < measure.SR or measure.db(x) < -45 or np.count_nonzero(abs(x) >= .999) > 3:
                    continue
                spans.append({"index": i, "start": pos / measure.SR, "end": (pos + len(x)) / measure.SR})
                out.writeframesraw(data + bytes(2 * (measure.SR // 4)))
                pos += len(x) + measure.SR // 4
                if req.character and pos >= 60 * measure.SR:
                    break
        if not spans:
            raise ProviderError("No usable speech at these times. Check the selected track and dialogue boundaries.")
        ctx.progress(40, "Checking dialogue samples")
        if not req.character:
            if not emotions:
                return [], groups(ctx, wav, spans)
            try:
                result = groups(ctx, wav, spans)
            except ProviderError:
                result = {"method": "unavailable", "labels": {}}
            ctx.progress(65, "Estimating delivery")
            return [], {**result, "emotions": _emotions(ctx, wav, spans)}
        if req.isolate:
            if not s.voice_cleaner_enabled or not (client.status(s).get("demucs") or {}).get("present"):
                raise ProviderError("Install and start local Demucs or select already isolated dialogue")
            with heavy(s, "Separate character speech", check=ctx.check, uses="voiceclean"):
                client.call(s, "/separate", {"path": client.rel(s, wav), "vocals": client.rel(s, wd / "vocals.wav"),
                                             "rest": client.rel(s, wd / "rest.wav")})
            wav = wd / "vocals.wav"
        ctx.progress(65, "Selecting clean intervals")
        cleaned = wd / "clean.wav"
        ctx.ffmpeg(["-i", wav, "-af", "highpass=f=70,afftdn=nf=-25:tn=1", "-ar", measure.SR, "-ac", 1, cleaned])
        samples = measure.load(cleaned)
        # Estimate noise from real dialogue windows only. The inserted gaps are digital silence.
        levels = np.concatenate([measure.frames_db(samples[round(t["start"] * measure.SR):round(t["end"] * measure.SR)]) for t in spans])
        floor = float(np.percentile(levels, 10))
        candidates = []
        for seg in measure.energy_vad(samples):
            for span in spans:
                a, b = max(seg["start"], span["start"]), min(seg["end"], span["end"])
                segment = samples[round(a * measure.SR):round(b * measure.SR)]
                if b - a >= .65 and measure.db(segment) >= max(-45, floor + 12):
                    candidates.append({"start": a, "end": b, "index": span["index"]})
        selected, _ = pipeline.select(candidates, samples, floor, speaker=None, max_s=min(27, s.voice_ref_max_seconds), min_seg=.65)
        minimum = max(3, s.voice_ref_min_seconds)
        seconds = sum(x["end"] - x["start"] for x in selected)
        if seconds < minimum:
            raise ProviderError(f"Only {seconds:.1f}s of usable dialogue. Assign at least {minimum:g}s of clear solo speech to this character.")
        ref = ctx.work / "character.wav"
        joined = pipeline.join(samples, measure.SR, selected, True)
        pipeline.write_wav(joined[:30 * measure.SR], measure.SR, ref, ["-af", pipeline.LOUDNESS])
        check = measure.inspect(ref)
        if check["clipped_runs"] or check["speech_seconds"] < .8 * minimum or (check["snr_db"] is not None and check["snr_db"] < 12):
            raise ProviderError("Reference failed speech, clipping or noise checks. Pick cleaner solo lines.")
        ctx.check()
        saved = ingest_file(ref, s, original_name=f"{req.character} (episode reference).wav", source="voice-cleaner",
                            license=asset["license"], origin=f"episode:{req.asset_id}:audio:{req.audio_index}",
                            tags="voice-reference", expect={"audio"})
        return [], {"character": req.character, "reference": saved["id"], "duration": check["duration"],
                    "lines": sorted({x["index"] + 1 for x in selected}), "isolated": req.isolate, "requires_review": True}
