"""Bounded local speaker proposals. Labels, features and loudness are never proof of identity or permission."""

from __future__ import annotations

import math
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Protocol

import numpy as np

from ..context import JobContext
from ..heavy import heavy
from ..media.ffmpeg import media_info
from ..providers import ProviderError
from ..voiceclean import client, expressive, measure, pipeline
from .diarize import cluster, unit
from .episode_voices import _emotions, pitch
from .movie_dubbing import Movie, checkpoint, fingerprint, load_memory, voice_links


PAD_S = 0.1  # a word needs its first and last sound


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
                    "min_seconds": 0.3,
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


def windows(audio: np.ndarray, lines: list[dict]) -> list[dict]:
    """The spoken pieces of these lines (seconds inside ``audio``). A long line is cut in its pauses, so a second speaker can show up."""
    spans: list[dict] = []
    for line in lines:
        a, b = line["start"], line["end"]
        pieces = [(a, b)]
        if b - a > 4:
            sound = audio[round(a * measure.SR) : round(b * measure.SR)]
            speech = measure.energy_vad(sound, min_speech=0.18, min_gap=0.25)
            pieces = [(a + x["start"], a + x["end"]) for x in speech] or pieces
        for start, end in pieces:
            count = max(1, math.ceil((end - start) / 4))
            for i in range(count):
                spans.append(
                    {
                        "index": len(spans),
                        "start": round(start + i * (end - start) / count, 3),
                        "end": round(start + (i + 1) * (end - start) / count, 3),
                    }
                )
    return spans


def by_pitch(turns: list[dict], known: list[tuple]) -> dict:
    """Without the speaker model only clearly different voice heights are told apart. Never sure enough to skip a person."""
    centers = [(float(v[0]), owner) for v, owner in known]
    labels: list[int | None] = []
    confidence = []
    for turn in turns:
        hz = turn.get("pitch_hz")
        if not hz or hz <= 0:
            labels.append(None)
            confidence.append(0.0)
            continue
        height = math.log(hz)
        near = min(range(len(centers)), key=lambda i: abs(centers[i][0] - height), default=None)
        if near is None or abs(centers[near][0] - height) > 0.22:
            near = len(centers)
            centers.append((height, None))
            confidence.append(0.0)
        else:
            confidence.append(round(0.49 * (1 - abs(centers[near][0] - height)), 3))
        owner = centers[near][1]
        labels.append(next(i for i, x in enumerate(centers) if i == near or (owner and x[1] == owner)) + 1)
    return {"labels": labels, "confidence": confidence, "centers": [[x] for x, _ in centers], "owners": [o for _, o in centers]}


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


def line_vectors(ctx: JobContext, movie: Movie) -> dict[str, tuple[np.ndarray, float]]:
    """The measured voice of every line and how many seconds of it were heard, from the saved speaker analysis."""
    turns: list[tuple[float, float, np.ndarray]] = []
    saved = checkpoint(ctx, "voices", "latest") or {}
    for offset, key in saved.get("pieces", []) if saved.get("method") == "ecapa" else []:
        for x in (checkpoint(ctx, "turn", key) or {}).get("features", []):
            if x.get("embedding"):
                turns.append((offset + x["start"], offset + x["end"], unit(np.asarray(x["embedding"], dtype=np.float64))))
    if not turns:
        return {}
    turns.sort(key=lambda t: t[0])
    starts, longest = np.array([t[0] for t in turns]), max(b - a for a, b, _ in turns)
    voice: dict[str, tuple[np.ndarray, float]] = {}
    for cue in movie.lines:
        parts = [(min(b, cue.end) - max(a, cue.start), v) for a, b, v in
                 turns[int(np.searchsorted(starts, cue.start - longest)) : int(np.searchsorted(starts, cue.end))] if min(b, cue.end) - max(a, cue.start) > 0.05]
        if parts:
            voice[cue.id] = unit(sum(w * v for w, v in parts)), sum(w for w, _ in parts)
    return voice


def exact_vectors(ctx: JobContext, movie: Movie, src: Path, window: tuple[float, float]) -> dict[str, tuple[np.ndarray, float]]:
    """The voice of every line, cut again from the separated dialogue with the present times of the lines.

    The first analysis cut with the subtitle times, which can be half a second off. Of a line with one word that is mostly the voice of a neighbour.
    Nothing is returned when the film was not separated or the speaker model is missing; the caller then keeps the saved vectors."""
    from . import scene_sound
    from .anime import separate

    cues = sorted((c for c in movie.lines if window[0] <= c.start < window[1]), key=lambda c: c.start)
    out: dict[str, tuple[np.ndarray, float]] = {}
    todo = []
    for c in cues:
        key = fingerprint("line-voice-v1", ctx.params["asset_id"], movie.audio_index, c.start, c.end)
        saved = checkpoint(ctx, "linevoice", key)
        if saved is None:
            todo.append((c, key))
        elif saved["vector"]:
            out[c.id] = np.asarray(saved["vector"], dtype=np.float64), c.end - c.start
    if not todo:
        return out
    if not (client.status(ctx.settings).get("speaker_model") or {}).get("present"):
        return out
    track = ctx.work / "line-voices.wav"
    try:
        separate(ctx, src, media_info(src).duration, movie.audio_index, track, (70, 71), window)
    except ProviderError:
        return out
    sound = scene_sound.read(track)
    root = ctx.settings.data_dir / "voiceclean"
    root.mkdir(exist_ok=True)
    provider = Ecapa()
    with TemporaryDirectory(dir=root) as directory:
        wav = Path(directory) / "lines.wav"
        for at in range(0, len(todo), 40):
            ctx.check()
            part = todo[at : at + 40]
            first = max(0.0, part[0][0].start - window[0] - PAD_S)
            last = min(len(sound) / measure.SR, max(c.end for c, _ in part) - window[0] + PAD_S)
            pipeline.write_wav(sound[round(first * measure.SR) : round(last * measure.SR)], measure.SR, wav)
            spans = [{"index": i, "start": round(max(0.0, c.start - window[0] - PAD_S - first), 3), "end": round(min(last, c.end - window[0] + PAD_S) - first, 3)} for i, (c, _) in enumerate(part)]
            try:
                found = {x["index"]: x.get("embedding") for x in provider.features(ctx, wav, sound, [s for s in spans if s["end"] - s["start"] >= 0.3])}
            except ProviderError:
                break  # the other lines keep the vectors of the first analysis
            for i, (c, key) in enumerate(part):
                vector = found.get(i)
                checkpoint(ctx, "linevoice", key, {"vector": [round(float(v), 5) for v in unit(np.asarray(vector, dtype=np.float64))] if vector else None})
                if vector:
                    out[c.id] = unit(np.asarray(vector, dtype=np.float64)), c.end - c.start
    return out


def line_voices(ctx: JobContext, movie: Movie) -> dict[str, tuple[str, float]]:
    """For every line the character whose certain lines sound most like it, with the lead over the next character.

    The line itself never counts for its own character. Lines that wait for a person teach nothing."""
    voice = line_vectors(ctx, movie)
    sums: dict[str, np.ndarray] = {}
    count: dict[str, int] = {}
    certain = {c.id for c in movie.lines if not c.review and c.id in voice and voice[c.id][1] > 0.6}
    for cue in movie.lines:
        if cue.id in certain:
            v, w = voice[cue.id]
            sums[cue.character] = sums.get(cue.character, 0) + v * w
            count[cue.character] = count.get(cue.character, 0) + 1
    out = {}
    for cue in movie.lines:
        if cue.id not in voice:
            continue
        v, w = voice[cue.id]
        near = []
        for who, total in sums.items():
            own = cue.id in certain and who == cue.character
            if count[who] - own > 0:
                near.append((float(v @ unit(total - v * w if own else total)), who))
        near.sort(reverse=True)
        if len(near) > 1:
            out[cue.id] = near[0][1], round(near[0][0] - near[1][0], 3)
    return out


def annotate(lines: list[dict], turns: list[dict]) -> dict:
    """Never divide subtitle text by guessed word positions. Keep all proposed turn boundaries for editing."""
    labels, emotions = {}, {}
    first = 0
    latest = 0.0
    order = sorted(range(len(lines)), key=lambda i: lines[i]["start"])
    for at, i in enumerate(order):
        line = lines[i]
        while first < len(turns) and turns[first]["end"] <= line["start"]:
            first += 1
        matches = []
        for j in range(first, len(turns)):
            t = turns[j]
            if t["start"] >= line["end"]:
                break
            matches.append(t)
        overlap = latest > line["start"] or (
            at + 1 < len(order) and lines[order[at + 1]]["start"] < line["end"]
        )
        latest = max(latest, line["end"])
        length: dict = {}
        for x in matches:
            heard = min(x["end"], line["end"]) - max(x["start"], line["start"])
            length[x["label"]] = length.get(x["label"], 0.0) + heard
        main = max(length, key=lambda k: length[k], default=None)
        confidence = 0.0
        if main is not None and not overlap and length[main] >= 0.7 * sum(length.values()):
            mine = [x for x in matches if x["label"] == main]
            confidence = min(x["confidence"] for x in mine)
            if len(length) > 1:
                confidence = min(confidence, 0.6)  # somebody else may speak in this line
            labels[str(i)] = main
            emotions[i] = max(mine, key=lambda x: x["end"] - x["start"]).get("emotion", "")
        line.update(
            confidence=confidence,
            review=confidence < 0.75,
            overlap=overlap,
            turns=matches[:32],
        )
    return {"labels": labels, "emotions": emotions}


def scan(
    ctx: JobContext,
    src: Path,
    track: int,
    duration: float,
    lines: list[dict],
    voice: Path | None = None,
) -> dict:
    """``voice``: the separated dialogue of the whole film (16 kHz mono). Without it the full mix is measured, which confuses voices more."""
    s = ctx.settings
    status = (
        client.status(s)
        if s.voice_cleaner_enabled and s.voice_speaker_selection_enabled
        else {}
    )
    model = status.get("speaker_model") or {}
    provider: Provider = Ecapa() if model.get("present") else Pitch()
    movie, seeds = known_voices(ctx, provider.method)
    root = s.data_dir / "voiceclean"
    root.mkdir(exist_ok=True)
    turns: list[dict] = []
    heard_in: list[list] = []  # which saved piece holds the voice vectors of which part of the film
    vectors: list[list[float] | None] = []
    ordered = sorted(lines, key=lambda x: x["start"])
    with TemporaryDirectory(dir=root) as directory:
        raw = Path(directory) / "chunk.pcm"
        wav = Path(directory) / "chunk.wav"
        for offset in range(0, math.ceil(duration), 60):
            ctx.progress(100 * offset / duration, f"Speaker analysis · {offset}s")
            ctx.check()
            here = [
                {"start": x["start"] - offset, "end": x["end"] - offset}
                for x in ordered
                if offset <= x["start"] < offset + 60
            ]
            if not here:
                continue
            key = fingerprint(
                "windows-v3",
                ctx.params["asset_id"],
                track,
                offset,
                provider.method,
                bool(voice),
                here,
                s.voice_emotion_model,
                s.voice_auto_emotion_detection,
            )
            record = checkpoint(ctx, "turn", key)
            if record is None:
                source = ["-i", voice] if voice else ["-i", src, "-map", f"0:a:{track}"]
                length = max(x["end"] for x in here)
                ctx.ffmpeg(
                    ["-ss", offset, *source, "-t", length, "-ac", 1, "-ar", measure.SR, "-f", "s16le", raw]
                )
                audio = np.fromfile(raw, dtype="<i2").astype(np.float32) / 32768
                spans = windows(audio, here)
                pipeline.write_wav(audio, measure.SR, wav)
                features = provider.features(ctx, wav, audio, spans)
                emotions = _emotions(ctx, wav, spans)
                for x in features:
                    samples = audio[
                        round(x["start"] * measure.SR) : round(x["end"] * measure.SR)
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
            heard_in.append([offset, key])
            for x in record["features"]:
                pause = (
                    max(0.0, offset + x["start"] - turns[-1]["end"]) if turns else 0.0
                )
                vectors.append(x.get("embedding"))
                turns.append(
                    {
                        "pause": round(pause, 3),
                        "pace": x["pace"],
                        "style": x["style"],
                        "start": round(x["start"] + offset, 3),
                        "end": round(x["end"] + offset, 3),
                        "pitch_hz": x.get("pitch_hz"),
                        "level_db": x["level_db"],
                        "emotion": x["emotion"],
                    }
                )
    if provider.method == "ecapa":
        found = cluster(vectors, [t["end"] - t["start"] for t in turns], seeds)
    else:
        found = by_pitch(turns, seeds)
    for turn, label, confidence in zip(
        turns, found["labels"], found["confidence"], strict=True
    ):
        turn.update(label=label, confidence=confidence)
    bridge(turns)
    # Keep biometric vectors private to the owner and out of general job responses.
    checkpoint(
        ctx,
        "centers",
        fingerprint(ctx.id),
        {"method": provider.method, "vectors": found["centers"]},
    )
    checkpoint(ctx, "voices", "latest", {"method": provider.method, "pieces": heard_in})
    names = {c.id: c for c in movie.characters} if movie else {}
    heard = {t["label"] for t in turns}
    return {
        **annotate(lines, turns),
        "known": {
            i: {"id": names[a].id, "name": names[a].name, "voice": names[a].voice}
            for i, a in enumerate(found["owners"], 1)
            if a in names and i in heard
        },
        "method": provider.method,
        "separated": bool(voice),
        "voices": len(heard - {None}),
        "turn_count": len(turns),
    }
