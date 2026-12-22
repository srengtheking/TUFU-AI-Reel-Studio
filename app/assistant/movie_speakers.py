"""Bounded local speaker proposals. Labels, features and loudness are never proof of identity or permission."""

from __future__ import annotations

import math
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Protocol

import numpy as np

from ..context import JobContext
from ..heavy import heavy
from ..providers import ProviderError
from ..voiceclean import client, expressive, measure, pipeline
from .episode_voices import _emotions, pitch
from .movie_dubbing import Movie, checkpoint, fingerprint, load_memory, voice_links


class Provider(Protocol):
    method: str

    def features(
        self, ctx: JobContext, wav: Path, audio: np.ndarray, spans: list[dict]
    ) -> list[dict]: ...


class Ecapa:
    method = "ecapa"

    def features(
        self, ctx: JobContext, wav: Path, audio: np.ndarray, spans: list[dict]
    ) -> list[dict]:
        with heavy(
            ctx.settings, "Movie speaker features", check=ctx.check, uses="voiceclean"
        ):
            result = client.call(
                ctx.settings,
                "/speakers",
                {
                    "path": client.rel(ctx.settings, wav),
                    "method": "ecapa",
                    "segments": spans,
                    "include_embeddings": True,
                },
            )
        records = result["segments"]
        if any(
            x["end"] - x["start"] >= 1.01 and not x.get("embedding") for x in records
        ):
            raise ProviderError(
                "Update the local voice cleaner to return ECAPA features"
            )
        return records


class Pitch:
    method = "pitch"

    def features(
        self, ctx: JobContext, wav: Path, audio: np.ndarray, spans: list[dict]
    ) -> list[dict]:
        records = []
        for x in spans:
            ctx.check()
            hz = pitch(
                audio[round(x["start"] * measure.SR) : round(x["end"] * measure.SR)]
            )
            records.append(dict(x, pitch_hz=hz))
        return records


def acoustics(samples: np.ndarray) -> dict:
    """Lightweight proxies. Pauses and effort are measured independently of emotion labels."""
    if len(samples) < measure.SR // 2:
        return {}
    frames = np.lib.stride_tricks.sliding_window_view(samples, 1024)[::320]
    power = abs(np.fft.rfft(frames * np.hanning(1024))) ** 2
    freq = np.fft.rfftfreq(1024, 1 / measure.SR)
    loud = power.sum(axis=1) >= np.median(power.sum(axis=1))
    high = power[loud][:, freq >= 2000].sum()
    low = power[loud][:, (freq >= 100) & (freq < 1000)].sum()
    energy = measure.frames_db(samples)
    peaks = sum(
        energy[i] > max(energy[i - 2], energy[i + 2]) + 3
        and energy[i - 1] <= energy[i] > energy[i + 1]
        for i in range(2, len(energy) - 2)
    )
    stats = {
        "high_low_energy_db": round(
            float(10 * np.log10((high + 1e-12) / (low + 1e-12))), 1
        ),
        "onset_rate_per_s": round(float(peaks * measure.SR / len(samples)), 2),
    }
    # For whisper candidates use periodicity rather than absolute volume.
    corr = np.fft.irfft(power)
    stats["voiced_fraction"] = float(
        np.mean(corr[:, 40:221].max(axis=1) > 0.55 * corr[:, 0])
    )
    return stats


def windows(audio: np.ndarray) -> list[dict]:
    spans = []
    speech = measure.energy_vad(audio, min_speech=0.18, min_gap=0.18)
    if not speech and measure.db(audio) > -42 and len(audio) >= 0.5 * measure.SR:
        speech = [{"start": 0.0, "end": len(audio) / measure.SR}]
    for seg in speech:
        length = seg["end"] - seg["start"]
        count = max(1, int(length / 1.35))
        for i in range(count):
            a = round(seg["start"] + i * length / count, 3)
            b = round(seg["start"] + (i + 1) * length / count, 3)
            spans.append({"index": len(spans), "start": a, "end": b})
    return spans


class Registry:
    """Voice groups of the whole film. Known characters are seeded first, so they keep their identity after a new analysis."""

    def __init__(self, method: str, threshold: float = 0.45):
        self.method = method
        self.threshold = threshold
        self.centers: list[np.ndarray] = []
        self.counts: list[int] = []
        self.owners: list[str | None] = []

    def seed(self, vector: list[float], owner: str) -> None:
        if len(self.centers) < 256:
            self._add(np.asarray(vector, dtype=float), owner)

    def _add(self, vector: np.ndarray, owner: str | None = None) -> int:
        self.centers.append(vector)
        self.counts.append(1)
        self.owners.append(owner)
        return len(self.centers)

    def same(self, a: int, b: int) -> bool:
        return a == b or (
            self.owners[a] is not None and self.owners[a] == self.owners[b]
        )

    def label(self, index: int) -> int:
        """Several voice groups of one merged character share the first group's number."""
        return next(i for i in range(index + 1) if self.same(i, index)) + 1

    def match(self, feature: dict) -> tuple[int | None, float]:
        if self.method == "pitch":
            hz = feature.get("pitch_hz")
            if not hz or hz <= 0:
                return None, 0.0
            vector = np.array([math.log(hz)])
            scores = [1 - abs(float(x[0] - vector[0])) for x in self.centers]
            cutoff = 0.78
        else:
            vector = np.asarray(feature.get("embedding", []), dtype=float)
            if (
                vector.ndim != 1
                or not 1 <= len(vector) <= 512
                or not np.isfinite(vector).all()
                or not np.linalg.norm(vector)
            ):
                return None, 0.0
            vector /= np.linalg.norm(vector)
            scores = [
                float(x @ vector) if x.shape == vector.shape else -1
                for x in self.centers
            ]
            cutoff = 1 - self.threshold
        best = max(scores, default=-1)
        if best < cutoff:
            if len(self.centers) >= 256:
                return None, 0.0
            return self._add(vector), 0.0
        index = scores.index(best)
        if any(
            score > best - 0.06 and not self.same(i, index)
            for i, score in enumerate(scores)
        ):
            return None, 0.0
        if self.method != "pitch" and best >= 0.75:
            # A clear match refines the profile. A doubtful one must not pull it towards another voice.
            weight = min(self.counts[index], 50)
            center = self.centers[index] * weight + vector
            self.centers[index] = center / np.linalg.norm(center)
            self.counts[index] += 1
        return self.label(index), round(
            max(0.0, min(0.49 if self.method == "pitch" else 1.0, best)), 3
        )


def bridge(turns: list[dict]) -> None:
    """A short interjection without a usable voice sample, enclosed by one speaker, is proposed as that speaker's and stays in review."""
    for before, turn, after in zip(turns, turns[1:], turns[2:]):
        if (
            turn["label"] is None
            and before["label"] is not None
            and before["label"] == after["label"]
            and not before.get("inferred")
            and turn["end"] - turn["start"] < 1.01
            and turn["start"] - before["end"] <= 0.3
            and after["start"] - turn["end"] <= 0.3
        ):
            turn.update(label=before["label"], confidence=0.5, inferred=True)


def known_voices(ctx: JobContext, method: str) -> tuple[Movie | None, list[tuple]]:
    """Voice groups the owner has assigned to characters of the saved project, measured with the same method."""
    pid = ctx.params.get("project_id")
    if not pid:
        return None, []
    movie = load_memory(ctx.settings, pid)
    found = []
    for actor in movie.characters:
        for analysis, group in voice_links(actor):
            record = checkpoint(ctx, "centers", fingerprint(analysis))
            if record and record["method"] == method and group <= len(record["vectors"]):
                found.append((record["vectors"][group - 1], actor.id))
    return movie, found


def annotate(lines: list[dict], turns: list[dict]) -> dict:
    """Never divide subtitle text by guessed word positions. Keep all proposed turn boundaries for editing."""
    labels, emotions = {}, {}
    first = 0
    latest = 0.0
    for i, line in enumerate(lines):
        while first < len(turns) and turns[first]["end"] <= line["start"]:
            first += 1
        matches = []
        for j in range(first, len(turns)):
            t = turns[j]
            if t["start"] >= line["end"]:
                break
            matches.append(t)
        overlap = latest > line["start"] or (
            i + 1 < len(lines) and lines[i + 1]["start"] < line["end"]
        )
        latest = max(latest, line["end"])
        speakers = {x["label"] for x in matches}
        confidence = min((x["confidence"] for x in matches), default=0.0)
        if len(speakers) == 1 and None not in speakers and not overlap:
            labels[str(i)] = matches[0]["label"]
            emotions[i] = matches[0].get("emotion", "")
        else:
            confidence = 0.0
        line.update(
            confidence=confidence,
            review=confidence < 0.75,
            overlap=overlap,
            turns=matches[:32],
        )
    return {"labels": labels, "emotions": emotions}


def scan(
    ctx: JobContext, src: Path, track: int, duration: float, lines: list[dict]
) -> dict:
    s = ctx.settings
    status = (
        client.status(s)
        if s.voice_cleaner_enabled and s.voice_speaker_selection_enabled
        else {}
    )
    model = status.get("speaker_model") or {}
    provider: Provider = Ecapa() if model.get("present") else Pitch()
    registry = Registry(provider.method, float(model.get("threshold") or 0.45))
    movie, seeds = known_voices(ctx, provider.method)
    for vector, actor_id in seeds:
        registry.seed(vector, actor_id)
    root = s.data_dir / "voiceclean"
    root.mkdir(exist_ok=True)
    turns: list[dict] = []
    with TemporaryDirectory(dir=root) as directory:
        raw = Path(directory) / "chunk.pcm"
        wav = Path(directory) / "chunk.wav"
        for offset in range(0, math.ceil(duration), 60):
            ctx.progress(100 * offset / duration, f"Speaker analysis · {offset}s")
            ctx.check()
            key = fingerprint(
                "windows-v2",
                ctx.params["asset_id"],
                track,
                offset,
                provider.method,
                s.voice_emotion_model,
                s.voice_auto_emotion_detection,
            )
            record = checkpoint(ctx, "turn", key)
            if record is None:
                ctx.ffmpeg(
                    [
                        "-ss",
                        offset,
                        "-i",
                        src,
                        "-map",
                        f"0:a:{track}",
                        "-t",
                        60,
                        "-ac",
                        1,
                        "-ar",
                        measure.SR,
                        "-f",
                        "s16le",
                        raw,
                    ]
                )
                audio = np.fromfile(raw, dtype="<i2").astype(np.float32) / 32768
                spans = windows(audio)
                features = []
                if spans:
                    pipeline.write_wav(audio, measure.SR, wav)
                    features = provider.features(ctx, wav, audio, spans)
                    emotions = _emotions(ctx, wav, spans)
                    for x in features:
                        samples = audio[
                            round(x["start"] * measure.SR) : round(
                                x["end"] * measure.SR
                            )
                        ]
                        x["level_db"] = round(measure.db(samples), 1)
                        x["emotion"] = emotions.get(x["index"], "")
                        stats = acoustics(samples)
                        x["pace"] = stats.get("onset_rate_per_s")
                        x["style"] = expressive.control_for(
                            "auto", x["emotion"], expressive.styles_of(stats)["styles"]
                        )[:80]
                record = {"features": features}
                checkpoint(ctx, "turn", key, record)
            for x in record["features"]:
                label, confidence = registry.match(x)
                pause = (
                    max(0.0, offset + x["start"] - turns[-1]["end"]) if turns else 0.0
                )
                turns.append(
                    {
                        "pause": round(pause, 3),
                        "pace": x["pace"],
                        "style": x["style"],
                        "start": round(x["start"] + offset, 3),
                        "end": round(x["end"] + offset, 3),
                        "label": label,
                        "confidence": confidence,
                        "pitch_hz": x.get("pitch_hz"),
                        "level_db": x["level_db"],
                        "emotion": x["emotion"],
                    }
                )
    bridge(turns)
    # Keep biometric vectors private to the owner and out of general job responses.
    checkpoint(
        ctx,
        "centers",
        fingerprint(ctx.id),
        {"method": provider.method, "vectors": [v.tolist() for v in registry.centers]},
    )
    names = {c.id: c for c in movie.characters} if movie else {}
    heard = {t["label"] for t in turns}
    return {
        **annotate(lines, turns),
        "known": {
            registry.label(i): {"id": names[a].id, "name": names[a].name, "voice": names[a].voice}
            for i, a in enumerate(registry.owners)
            if a in names and registry.label(i) in heard
        },
        "method": provider.method,
        "turn_count": len(turns),
    }
