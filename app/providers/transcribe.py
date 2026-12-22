"""Optional local transcription with faster-whisper (CPU int8 by default).

The package and the model are both opt-in: install ``requirements-ml.txt`` and set WHISPER_MODEL.
Model weights are only downloaded when WHISPER_ALLOW_DOWNLOAD=true; otherwise a model must already
exist in data/models.
"""

from __future__ import annotations

import logging
import re
from dataclasses import replace
from pathlib import Path
from typing import Callable

from ..config import Settings
from . import ProviderError

log = logging.getLogger(__name__)

_model_cache: dict[str, object] = {}


def unload(settings: Settings) -> bool:
    """Free the Whisper models held by this process."""
    had = bool(_model_cache)
    _model_cache.clear()
    return had


def status(settings: Settings) -> dict:
    info: dict = {
        "model": settings.whisper_model or None,
        "khmer_model": settings.whisper_model_km or None,
        "khmer_model_local": bool(
            settings.whisper_model_km
            and (settings.models_dir / settings.whisper_model_km).is_dir()
        ),
        "installed": False,
        "enabled": bool(settings.whisper_model),
    }
    try:
        import faster_whisper  # noqa: F401

        info["installed"] = True
    except ImportError:
        info["reason"] = (
            "faster-whisper not installed (pip install -r requirements-ml.txt or build with INSTALL_ML=true)"
        )
        return info
    if not settings.whisper_model:
        info["reason"] = "Set WHISPER_MODEL (e.g. base, small) to enable transcription"
    else:
        local = _local_model_dir(settings)
        info["downloaded"] = local is not None
        info["allow_download"] = settings.whisper_allow_download
        if local is None and not settings.whisper_allow_download:
            broken = any(
                settings.models_dir.glob(
                    f"models--Systran--faster-whisper-{settings.whisper_model}/snapshots/*/config.json"
                )
            )
            info["reason"] = (
                "Model folder is incomplete (model.bin is missing). Run: python scripts/repair_model_links.py"
                if broken
                else "Model not present in data/models and WHISPER_ALLOW_DOWNLOAD is false"
            )
    info["ready"] = (
        info["installed"]
        and info["enabled"]
        and (info.get("downloaded") or settings.whisper_allow_download)
    )
    return info


def _local_model_dir(settings: Settings) -> Path | None:
    name = settings.whisper_model
    for cand in (
        settings.models_dir / f"faster-whisper-{name}",
        settings.models_dir / name,
    ):
        if (cand / "model.bin").exists():
            return cand
    # Hugging Face cache layout (download_root=models_dir, or an older models_dir/hub).
    for root in (settings.models_dir, settings.models_dir / "hub"):
        if root.exists():
            for p in root.glob(
                f"models--Systran--faster-whisper-{name}/snapshots/*/model.bin"
            ):
                return p.parent
    return None


def installed_models(settings: Settings) -> list[str]:
    """Only expose known local CTranslate2 models, never paths from a client."""
    if not settings.whisper_model:
        return []
    models = []
    for name in ("tiny", "base", "small", "medium", "large-v2", "large-v3", "turbo"):
        folder = _local_model_dir(replace(settings, whisper_model=name))
        if folder and (folder / "config.json").is_file():
            models.append(name)
    km = settings.whisper_model_km
    if (
        km
        and (settings.models_dir / km / "model.bin").is_file()
        and (settings.models_dir / km / "config.json").is_file()
    ):
        models.append("khmer")
    return models


def select_model(settings: Settings, name: str, lang: str) -> Settings:
    if not name:
        return settings
    if name not in installed_models(settings):
        raise ProviderError("Select an installed Whisper model")
    if name == "khmer" and lang != "km":
        raise ProviderError("Select Khmer as the spoken language for the Khmer model")
    return replace(
        settings,
        whisper_model=settings.whisper_model_km if name == "khmer" else name,
        whisper_model_km=settings.whisper_model_km if name == "khmer" else "",
        whisper_allow_download=False,
    )


def _load(settings: Settings, name: str):  # type: ignore[no-untyped-def]
    """Load (and cache) a faster-whisper model by size name, local folder, or Hugging Face repo id."""
    from faster_whisper import WhisperModel

    key = f"{name}|{settings.whisper_device}|{settings.whisper_compute_type}"
    model = _model_cache.get(key)
    if model is None:
        if Path(name).is_dir():
            src = name
        elif "/" in name:  # Hugging Face repo id with a CTranslate2 model
            src = name
        else:
            local = (
                _local_model_dir(settings) if name == settings.whisper_model else None
            )
            src = str(local) if local else name

        def build(device: str, compute: str):  # type: ignore[no-untyped-def]
            return WhisperModel(
                src,
                device=device,
                compute_type=compute,
                download_root=str(settings.models_dir),
                local_files_only=not settings.whisper_allow_download,
            )

        try:
            model = build(settings.whisper_device, settings.whisper_compute_type)
        except (
            Exception
        ) as e:  # noqa: BLE001 - missing files / bad format / CUDA libraries missing
            if settings.whisper_device != "cpu" and settings.cpu_fallback:
                log.warning(
                    "Whisper on %s failed (%s); falling back to CPU int8",
                    settings.whisper_device,
                    str(e)[:160],
                )
                try:
                    model = build("cpu", "int8")
                except Exception as e2:  # noqa: BLE001
                    raise ProviderError(
                        f"Cannot load Whisper model '{name}': {e2.__class__.__name__}: {str(e2)[:160]}"
                    ) from e2
            else:
                raise ProviderError(
                    f"Cannot load Whisper model '{name}': {e.__class__.__name__}: {str(e)[:160]}"
                ) from e
        _model_cache[key] = model
    return model


def _read_wav16k(path: Path):  # type: ignore[no-untyped-def]
    import wave

    import numpy as np

    with wave.open(str(path), "rb") as w:
        if w.getframerate() != 16000 or w.getnchannels() != 1 or w.getsampwidth() != 2:
            raise ProviderError("Transcription expects 16 kHz mono 16-bit WAV")
        data = w.readframes(w.getnframes())
    return np.frombuffer(data, dtype=np.int16).astype(np.float32) / 32768.0


def subtitle_segments(segments):
    from types import SimpleNamespace

    for segment in segments:
        if not getattr(segment, "words", None):
            yield segment
            continue
        group = []
        for word in segment.words:
            if group and (
                word.end - group[0].start > 6
                or len(("".join(w.word for w in group) + word.word).strip()) > 80
            ):
                yield SimpleNamespace(
                    start=group[0].start,
                    end=group[-1].end,
                    text="".join(w.word for w in group),
                )
                group = []
            group.append(word)
            if (
                word.word.rstrip().endswith(tuple(".!?,;:។!?"))
                and word.end > group[0].start
            ):
                yield SimpleNamespace(
                    start=group[0].start,
                    end=word.end,
                    text="".join(w.word for w in group),
                )
                group = []
        if group:
            yield SimpleNamespace(
                start=group[0].start,
                end=group[-1].end,
                text="".join(w.word for w in group),
            )


def transcribe(
    settings: Settings,
    audio: Path,
    lang: str | None,
    progress: Callable[[float], None] | None = None,
    check: Callable[[], None] | None = None,
    *,
    use_dictionary: bool = True,
    subtitle_timing: bool = False,
) -> dict:
    from ..heavy import heavy

    with heavy(settings, "Whisper transcription", check=check, uses="whisper"):
        return _transcribe(
            settings,
            audio,
            lang,
            progress,
            check,
            use_dictionary=use_dictionary,
            subtitle_timing=subtitle_timing,
        )


# Whisper then writes simplified characters and punctuation, which shows where a sentence and often a speaker ends.
HINTS = {"zh": "以下是普通话的对白，使用简体中文和标点符号。"}
CLAUSE_END = (".", "!", "?", "…", "。", "！", "？", "។", ",", ";", ":", "，", "、", "；", "：", "﹑")


# Whisper learned these from video credits. It writes them over music and silence.
CREDITS = re.compile(r"点赞.{0,8}订阅|點贊.{0,8}訂閱|订阅.{0,8}(转发|打赏)|明镜与点点|字幕\s*(by|志愿者|製作|制作)|subtitles? by|amara\.org|thanks for watching", re.I)


def real_lines(lines: list[dict], hint: str = "") -> list[dict]:
    """Without text the recognizer made up: its own hint, video credits, and one word stuttered many times a second.

    The places stay in the list of speech without words, so a person can listen to them.
    """
    plain = re.compile(r"[\W_]+")
    told = plain.sub("", hint)
    out: list[dict] = []
    last = ("", 0.0)
    for line in lines:
        text = plain.sub("", line["text"])
        run = max((n for n in range(len(text) + 1) if any(text[i : i + n] in told for i in range(len(text) - n + 1))), default=0) if told else 0
        if not text or CREDITS.search(line["text"]) or run >= 5:
            continue
        stutter = text == last[0] and line["end"] - line["start"] < 0.25 and line["start"] - last[1] < 0.25
        last = (text, line["end"])
        if not stutter:
            out.append(line)
    return out


def utterances(
    words: list[tuple[float, float, str]],
    pause: float = 0.6,
    longest: float = 7.0,
    chars: int = 90,
) -> list[dict]:
    """Dialogue lines from timed words: a line ends at a pause, at the end of a sentence, or at a comma when it gets long."""
    out: list[dict] = []
    group: list[tuple[float, float, str]] = []

    def close(n: int) -> None:
        nonlocal group
        done, group = group[:n], group[n:]
        text = " ".join("".join(w[2] for w in done).split())
        if text:
            out.append(
                {
                    "start": round(float(done[0][0]), 2),  # numpy times would make later results impossible to save
                    "end": round(float(max(done[-1][1], done[0][0] + 0.1)), 2),
                    "text": text,
                    "parts": clauses(done),
                }
            )

    def clauses(done: list[tuple[float, float, str]]) -> list[list]:
        """Where somebody else may have started to speak without a pause. See anime_auto.cut_clauses."""
        parts: list[list] = []
        fresh = True
        for a, b, word in done:
            if fresh:
                parts.append([round(float(a), 2), round(float(b), 2), word])
            else:
                parts[-1][1] = round(float(b), 2)
                parts[-1][2] += word
            fresh = word.rstrip().endswith(CLAUSE_END)
        return [[a, b, " ".join(t.split())] for a, b, t in parts]

    for word in words:
        if group and word[0] - group[-1][1] > pause:
            close(len(group))
        if group and (
            word[1] - group[0][0] > longest
            or sum(len(w[2]) for w in group) + len(word[2]) > chars
        ):
            commas = [
                i + 1
                for i, w in enumerate(group)
                if w[2].rstrip().endswith((",", ";", ":", "，", "、"))
            ]
            close(commas[-1] if commas else len(group))
        group.append(word)
        if word[2].rstrip().endswith(
            (".", "!", "?", "…", "。", "！", "？", "។")
        ) and not word[2].rstrip().endswith("..."):
            close(len(group))
    if group:
        close(len(group))
    return out


def _speech_windows(
    spans: list[list[float]], gap: float = 1.5, longest: float = 25.0
) -> list[list[float]]:
    windows: list[list[float]] = []
    for a, b in spans:
        if windows and a - windows[-1][1] < gap and b - windows[-1][0] < longest:
            windows[-1][1] = b
        else:
            windows.append([a, b])
    return windows


def dialogue(
    settings: Settings,
    mix: Path,
    voice: Path | None = None,
    lang: str | None = None,
    progress: Callable[[float], None] | None = None,
    check: Callable[[], None] | None = None,
    saved: Callable[[str, dict | None], dict | None] | None = None,
) -> dict:
    """Film dialogue with word-exact times. Both files are 16 kHz mono; ``voice`` is the separated dialogue.

    Speech is found on the separated voice, and each speech window is decoded on its own. On a real film the ordinary call gave one
    line 87 s of length and lost lines after music. ``saved(key, record)`` keeps finished ten-minute blocks across a restart.
    """
    import wave

    import numpy as np

    from .. import languages
    from ..heavy import heavy

    st = status(settings)
    if not st.get("ready"):
        raise ProviderError(
            f"Transcription unavailable: {st.get('reason', 'not configured')}"
        )

    def read(path: Path, a: float, b: float):  # type: ignore[no-untyped-def]
        with wave.open(str(path), "rb") as w:
            if (
                w.getframerate() != 16000
                or w.getnchannels() != 1
                or w.getsampwidth() != 2
            ):
                raise ProviderError("Transcription expects 16 kHz mono 16-bit WAV")
            w.setpos(min(w.getnframes(), round(a * 16000)))
            return (
                np.frombuffer(w.readframes(round((b - a) * 16000)), dtype="<i2").astype(
                    np.float32
                )
                / 32768
            )

    with wave.open(str(mix), "rb") as w:
        total = w.getnframes() / 16000
    segments: list[dict] = []
    speech: list[list[float]] = []
    pos = 0.0
    km_ref = _km_model_ref(settings)
    with heavy(settings, "Whisper film dialogue", check=check, uses="whisper"):
        while pos < total:
            end = min(total, pos + 600)
            key = f"{round(pos, 2)}|{lang or ''}|{settings.whisper_model}|{bool(voice)}|parts2"
            record = saved(key, None) if saved else None
            if record is None:
                sound = read(mix, pos, end)
                if voice:
                    clean = read(voice, pos, end)
                    n = min(len(clean), len(sound))
                    # A little of the original keeps the recognizer calm where the separation bites into a word.
                    sound = 0.8 * clean[:n] + 0.2 * sound[:n]
                    sound = sound.astype(np.float32)
                    listen = clean[:n]
                else:
                    listen = sound
                spans = _dialogue_spans(listen)
                windows = _speech_windows(spans)
                following = end
                if (
                    end < total
                    and len(windows) > 1
                    and windows[-1][1] > end - pos - 0.5
                ):
                    following = (
                        pos + windows.pop()[0]
                    )  # speech crosses the block: the next block hears it whole
                    spans = [x for x in spans if pos + x[0] < following]
                model = _load(settings, settings.whisper_model)
                heard = lang
                if not heard and windows:
                    sample = np.concatenate(
                        [sound[int(a * 16000) : int(b * 16000)] for a, b in windows]
                    )[: 30 * 16000]
                    heard = model.detect_language(sample)[0]  # type: ignore[attr-defined]
                if languages.is_disabled(heard):
                    raise ProviderError(
                        "Thai speech detected: Thai transcription and translation are not supported by TUFU AI Studio "
                        "(application language policy). Use a video in Khmer, English or another supported language."
                    )
                found: list[dict] = []
                if heard == "km" and km_ref:
                    for seg in _khmer_segments(
                        _load(settings, km_ref), sound, settings.whisper_km_chunk
                    ):
                        if check:
                            check()
                        if text := khmer_unspace(seg.text.strip()):
                            found.append(
                                {
                                    "start": round(seg.start, 2),
                                    "end": round(seg.end, 2),
                                    "text": text,
                                }
                            )
                else:
                    for a, b in windows:
                        if check:
                            check()
                        parts, _ = model.transcribe(
                            sound[int(a * 16000) : int(b * 16000)],
                            language=heard,
                            vad_filter=False,  # type: ignore[attr-defined]
                            word_timestamps=True,
                            condition_on_previous_text=False,
                            initial_prompt=HINTS.get(heard),
                        )
                        timed = [
                            (a + w.start, a + w.end, w.word)
                            for p in parts
                            if not (p.no_speech_prob > 0.8 and p.avg_logprob < -0.8)
                            for w in p.words or []
                        ]
                        found += real_lines(utterances(timed), HINTS.get(heard, ""))
                        if progress:
                            progress(min(1.0, (pos + b) / total))
                record = {
                    "segments": found,
                    "speech": spans,
                    "next": following,
                    "language": heard,
                }
                if saved:
                    saved(key, record)
            lang = lang or record["language"]
            segments += [
                x
                | {"start": round(x["start"] + pos, 2), "end": round(x["end"] + pos, 2)}
                | {"parts": [[round(a + pos, 2), round(b + pos, 2), t] for a, b, t in x.get("parts", [])]}
                for x in record["segments"]
            ]
            speech += [
                [round(a + pos, 2), round(b + pos, 2)] for a, b in record["speech"]
            ]
            pos = record["next"]
    return {
        "language": lang,
        "segments": segments,
        "speech": speech,
        "model": settings.whisper_model,
        "notes": [],
    }


def _dialogue_spans(samples) -> list[list[float]]:  # type: ignore[no-untyped-def]
    """Also short and quiet speech: a missed shout costs more than an extra window."""
    from faster_whisper.vad import VadOptions, get_speech_timestamps

    found = get_speech_timestamps(
        samples,
        VadOptions(
            threshold=0.35,
            min_silence_duration_ms=300,
            speech_pad_ms=150,
            min_speech_duration_ms=120,
        ),
    )
    return [[round(x["start"] / 16000, 3), round(x["end"] / 16000, 3)] for x in found]


def _transcribe(
    settings: Settings,
    audio: Path,
    lang: str | None,
    progress: Callable[[float], None] | None = None,
    check: Callable[[], None] | None = None,
    *,
    use_dictionary: bool = True,
    subtitle_timing: bool = False,
) -> dict:
    st = status(settings)
    if not st.get("ready"):
        raise ProviderError(
            f"Transcription unavailable: {st.get('reason', 'not configured')}"
        )
    # Decode the 16 kHz mono WAV ourselves: avoids PyAV version incompatibilities inside faster-whisper.
    samples = _read_wav16k(audio)
    from .. import lexicon

    hint = (
        {"initial_prompt": p}
        if use_dictionary and (p := lexicon.whisper_prompt(settings, lang))
        else {}
    )
    km_ref = _km_model_ref(settings)
    if lang == "km" and km_ref:
        segments, info, detected = (
            None,
            None,
            "km",
        )  # user chose Khmer: skip the general model
    else:
        model = _load(settings, settings.whisper_model)
        segments, info = model.transcribe(samples, language=lang or None, vad_filter=True, word_timestamps=subtitle_timing, **hint)  # type: ignore[attr-defined]
        detected = getattr(info, "language", lang)
    from .. import languages

    if languages.is_disabled(detected) or languages.is_disabled(lang):
        raise ProviderError(
            "Thai speech detected: Thai transcription and translation are not supported by TUFU AI Studio "
            "(application language policy). Use a video in Khmer, English or another supported language."
        )
    used_model = settings.whisper_model
    if detected == "km" and km_ref:
        # A Khmer fine-tuned Whisper (CTranslate2 format) writes Khmer script; the general model romanises.
        # ``segments`` from the first call is lazy, so detection cost nothing extra. The fine-tune spends
        # roughly one token per byte of Khmer, so 30 s windows hit Whisper's 448-token limit and the text
        # is cut off; 6 s windows were best in our benchmark (CER 0.18 vs 0.73 at 30 s).
        # No vocabulary prompt here either: a prompt takes tokens from that window. Dictionary corrections below still apply.
        segments, info = (
            _khmer_segments(
                _load(settings, km_ref), samples, settings.whisper_km_chunk
            ),
            None,
        )
        used_model = settings.whisper_model_km
    out = []
    fixes = 0
    vocab = (
        lexicon.entries(settings, detected)
        if use_dictionary and detected in lexicon.LANGS
        else []
    )
    total = max(1.0, len(samples) / 16000)
    for seg in subtitle_segments(segments) if subtitle_timing else segments:
        if check:
            check()
        text = seg.text.strip()
        if used_model == settings.whisper_model_km and used_model:
            text = khmer_unspace(text)
        if vocab:
            text, hits = lexicon.correct(text, vocab)
            fixes += len(hits)
        out.append(
            {
                "start": round(seg.start, 2),
                "end": round(seg.end, 2),
                "text": text,
            }
        )
        if progress:
            progress(min(1.0, seg.end / total))
    notes: list[str] = []
    if fixes:
        notes.append(f"Your dictionary corrected {fixes} word(s) in the transcript.")
    from ..textcheck import loops

    looped = [x for x in out if loops(x["text"])]
    if looped:
        at = ", ".join(
            f"{int(x['start'] // 60)}:{int(x['start'] % 60):02d}" for x in looped[:5]
        )
        notes.append(
            f"Repeated syllables at {at}: the recognizer looped there (often at the end of a clip). Check and edit those lines."
        )
    if used_model and used_model == settings.whisper_model_km:
        notes.append(
            f"Khmer transcript from '{used_model}'. In our tests about 1 in 5 characters was wrong on clean synthetic "
            "speech and about 1 in 3 on real read speech (similar-sounding spellings, names, numbers): review it in "
            "Language check, add recurring names to your dictionary, or paste the correct script to keep the timing."
        )
    if detected == "km" and out and khmer_ratio(" ".join(x["text"] for x in out)) < 0.5:
        notes.append(
            f"Whisper '{used_model}' returned Khmer speech mostly without Khmer script "
            "(romanized or unrelated text). Edit the transcript before using it as captions. "
            "(Whisper base and small were tested on Khmer and neither produced Khmer script.)"
        )
    return {"language": detected, "segments": out, "notes": notes, "model": used_model}


def _speech_spans(samples) -> list[tuple[float, float]]:  # type: ignore[no-untyped-def]
    """Start/end seconds of speech (the voice detector that comes with faster-whisper)."""
    from faster_whisper.vad import VadOptions, get_speech_timestamps

    found = get_speech_timestamps(
        samples, VadOptions(min_silence_duration_ms=500, speech_pad_ms=200)
    )
    return [(x["start"] / 16000, x["end"] / 16000) for x in found]


def khmer_windows(samples, spans: list[tuple[float, float]], longest: float, shortest: float = 3.0):  # type: ignore[no-untyped-def]
    """Pieces of at most ``longest`` seconds that start and end in pauses: speech spans close together are joined, long ones are cut
    at their quietest moment. Fixed 6 s windows cut words in two and sent the model into repetition loops.
    """
    import numpy as np

    hop = 320  # 20 ms
    shortest = min(shortest, longest / 2)
    out: list[tuple[float, float]] = []
    for a, b in spans:
        while b - a > longest:
            lo, hi = int((a + shortest) * 16000), int((a + longest) * 16000)
            part = samples[lo:hi]
            n = len(part) // hop
            power = (part[: n * hop].reshape(n, hop) ** 2).mean(axis=1)
            cut = (
                a
                + shortest
                + (int(np.argmin(np.convolve(power, np.ones(5) / 5, "same"))) + 0.5)
                * hop
                / 16000
            )
            out.append((a, cut))
            a = cut
        if out and b - out[-1][0] <= longest and a - out[-1][1] < 1.0:
            out[-1] = (out[-1][0], b)
        else:
            out.append((a, b))
    return out


def _khmer_segments(model, samples, longest: int):  # type: ignore[no-untyped-def]
    """Decode Khmer window by window, each on its own: text carried over from the window before spreads its mistakes. A window that
    still loops is decoded again in smaller pieces. Measured on real speech: see docs/PRODUCTION_ACCEPTANCE.md.
    """
    from types import SimpleNamespace

    from ..textcheck import loops

    def decode(a: float, b: float) -> str:
        found, _ = model.transcribe(
            samples[int(a * 16000) : int(b * 16000)],
            language="km",
            vad_filter=False,
            word_timestamps=False,
            condition_on_previous_text=False,
            chunk_length=longest,
        )
        return " ".join(x.text.strip() for x in found).strip()

    for a, b in khmer_windows(samples, _speech_spans(samples), float(longest)):
        text = decode(a, b)
        if b - a > 2 and loops(khmer_unspace(text)):
            parts = [
                (x, y, decode(x, y))
                for x, y in khmer_windows(samples, [(a, b)], (b - a) * 0.6, 1.0)
            ]
            if not any(loops(khmer_unspace(p[2])) for p in parts):
                yield from (
                    SimpleNamespace(start=x, end=y, text=p) for x, y, p in parts if p
                )
                continue
        if text:
            yield SimpleNamespace(start=a, end=b, text=text)


def _km_model_ref(settings: Settings) -> str:
    """WHISPER_MODEL_KM as a loadable reference: a folder under data/models, a path, or a HF repo id."""
    name = settings.whisper_model_km
    if not name:
        return ""
    local = settings.models_dir / name
    return str(local) if local.is_dir() else name


_KM = "[ក-៿᧠-᧿]"


def khmer_unspace(text: str) -> str:
    """Khmer is written without spaces between words. Word-spaced model output becomes zero-width
    spaces (invisible, but still line-break points for captions)."""
    import re

    # U+FFFD appears when a character's bytes are split across two decoding windows; drop it.
    text = text.replace("�", "")
    return re.sub(rf"(?<={_KM}) +(?={_KM})", "​", text)


def khmer_ratio(text: str) -> float:
    """Share of letters that are in the Khmer Unicode block (U+1780-U+17FF, U+19E0-U+19FF)."""

    def is_km(c: str) -> bool:
        return 0x1780 <= ord(c) <= 0x17FF or 0x19E0 <= ord(c) <= 0x19FF

    letters = [c for c in text if c.isalpha() or is_km(c)]
    if not letters:
        return 0.0
    km = sum(1 for c in letters if is_km(c))
    return km / len(letters)
