"""VoxCPM2 text-to-speech through the optional local service in ``services/voxcpm``.

The service wraps the official OpenBMB ``voxcpm`` package (Apache-2.0) and owns the 2B-parameter model;
the studio only talks HTTP to it, so the API/worker containers stay small and the model's RAM can be
freed (idle unload) without restarting the studio.

* Voice design / emotion: VoxCPM2 reads a parenthesised description at the start of the text,
  e.g. ``(warm young female voice, cheerful)Hello``.
* Cloning: a reference clip (library audio asset) is sent with the request. Presets that clone a
  voice must carry a recorded consent statement (checked by the API before saving).
* Timing: narration is synthesised one sentence at a time, so caption cues follow real sentence
  lengths. Each sentence is cached on disk by all parameters.
* Only one heavy model runs at a time (``app.heavy``); Ollama's models are unloaded first.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import shutil
import time
from collections.abc import Callable
from pathlib import Path

import httpx

from ..config import Settings
from . import NoRoom, ProviderError, native

log = logging.getLogger(__name__)
MODEL_ID = "openbmb/VoxCPM2"
RESTART_WAIT_S = 300.0  # for the Windows voice program to be there again
_worked: set[str] = set()  # Windows programs that have answered in this process
LICENSE = "VoxCPM2 (OpenBMB) Apache-2.0 — AI-generated voice"

# Emotion presets -> English control phrases (VoxCPM2 follows English descriptions best; used for any language)
EMOTIONS: dict[str, str] = {
    "neutral": "neutral, clear",
    "warm": "warm and friendly",
    "cheerful": "cheerful, upbeat",
    "excited": "excited, energetic, slightly faster",
    "calm": "calm, soothing, slow",
    "serious": "serious, authoritative",
    "sad": "sad, soft",
    "storytelling": "expressive storytelling",
    "news": "professional news anchor",
    "whisper": "whispering, intimate",
}


def control_text(design: str = "", emotion: str = "", style: str = "") -> str:
    parts = [
        p.strip().strip("()")
        for p in (design, EMOTIONS.get(emotion, emotion), style)
        if p and p.strip()
    ]
    return f"({', '.join(parts)})" if parts else ""


def gpu_url(settings: Settings) -> str:
    """The voice service running on Windows with the GPU (scripts\\start-local-ai.ps1 -Services voxcpm); "" = none to look for."""
    return native.gpu_url(settings.voxcpm_url, settings.voxcpm_gpu_url, 8100)


def base_url(settings: Settings) -> str:
    """Where speech is made now: the Windows GPU service while it is ready, otherwise VOXCPM_URL."""
    return native.choose(settings.voxcpm_url, gpu_url(settings), "model_present")


def status(settings: Settings, timeout: float = 2.0) -> dict:
    info: dict = {
        "enabled": bool(settings.voxcpm_url),
        "url": settings.voxcpm_url or None,
        "ready": False,
    }
    if not settings.voxcpm_url:
        info["reason"] = (
            "VoxCPM2 service not configured (set VOXCPM_URL and start: docker compose --profile voxcpm up -d)"
        )
        return info
    url = info["url"] = base_url(settings)
    try:
        r = httpx.get(url + "/health", timeout=timeout)
        r.raise_for_status()
        info.update(r.json())
        info["reachable"] = True
    except (httpx.HTTPError, ValueError) as e:
        info["reachable"] = False
        info["reason"] = (
            f"VoxCPM2 service not reachable at {url} ({type(e).__name__})"
        )
        return info
    if not info.get("model_present"):
        info["reason"] = (
            info.get("reason") or "VoxCPM2 model not downloaded (≈5 GB; see README)"
        )
    info["ready"] = bool(info.get("model_present"))
    return info


def _cache_dir(settings: Settings) -> Path:
    d = settings.cache_dir / "voxcpm"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _b64(path: Path | None) -> str | None:
    return base64.b64encode(path.read_bytes()).decode() if path else None


def synth_sentence(
    settings: Settings,
    text: str,
    *,
    control: str = "",
    ref: Path | None = None,
    ref_text: str = "",
    cfg: float | None = None,
    steps: int | None = None,
    seed: int | None = None,
    check: Callable[[], None] | None = None,
) -> tuple[Path, dict]:
    """One request to the service; returns (cached wav path, stats). Cached by every input."""
    cfg = settings.voxcpm_cfg if cfg is None else cfg
    steps = settings.voxcpm_steps if steps is None else steps
    ref_hash = hashlib.sha256(ref.read_bytes()).hexdigest() if ref else ""
    key = hashlib.sha256(
        json.dumps(
            [MODEL_ID, text, control, ref_hash, ref_text, cfg, steps, seed],
            ensure_ascii=False,
        ).encode()
    ).hexdigest()[:40]
    out = _cache_dir(settings) / f"{key}.wav"
    meta = out.with_suffix(".json")
    if out.exists() and meta.exists():
        return out, {**json.loads(meta.read_text(encoding="utf-8")), "cached": True}
    body = {
        "text": control + text,
        "cfg_value": cfg,
        "inference_timesteps": steps,
        "seed": seed,
        "reference_wav_b64": _b64(ref),
        # "ultimate cloning": the reference transcript enables continuation-based cloning.
        # VoxCPM2 does not combine a "(control)" instruction with prompt continuation (its own
        # CLI refuses the pair), so a controlled request clones from the reference audio only.
        "prompt_wav_b64": _b64(ref) if ref and ref_text and not control else None,
        "prompt_text": (ref_text or None) if not control else None,
    }
    _wait_for_program(settings, check)
    url = base_url(settings)
    gpu_error = ""
    try:
        r = _ask(settings, url, body, check)
        if r is None:  # the program ended in the middle; it is there again, or the container takes over
            url = base_url(settings)
            r = httpx.post(url + "/synthesize", json=body, timeout=settings.voxcpm_timeout)
        if r.status_code == 500 and url != settings.voxcpm_url:  # e.g. another program took the card's memory
            log.warning("GPU voice service failed (%s); using the CPU one", r.text[:200])
            native.failed(url)
            gpu_error = f"; before that the GPU service failed: {r.text[:200]}"
            r = httpx.post(settings.voxcpm_url + "/synthesize", json=body, timeout=settings.voxcpm_timeout)
    except httpx.TimeoutException as e:
        raise ProviderError(
            f"VoxCPM2 took longer than {settings.voxcpm_timeout} s for one sentence (CPU inference is slow). "
            "Use shorter sentences, fewer steps, or Edge TTS."
        ) from e
    except httpx.HTTPError as e:
        raise ProviderError(
            f"VoxCPM2 service unavailable ({type(e).__name__}: {str(e)[:120]}){gpu_error}"
        ) from e
    if r.status_code != 200 or not r.content.startswith(b"RIFF"):
        detail = (
            r.text[:200]
            if r.headers.get("content-type", "").startswith(
                ("application/json", "text")
            )
            else ""
        )
        raise ProviderError(f"VoxCPM2 failed (HTTP {r.status_code}) {detail}{gpu_error}".strip())
    stats = {
        k: float(r.headers[h])
        for k, h in (
            ("gen_s", "x-gen-seconds"),
            ("audio_s", "x-audio-seconds"),
            ("rss_mb", "x-rss-mb"),
            ("load_s", "x-load-seconds"),
        )
        if h in r.headers
    }
    tmp = out.with_suffix(".part")
    tmp.write_bytes(r.content)
    tmp.replace(out)
    meta.write_text(json.dumps(stats), encoding="utf-8")
    return out, {**stats, "cached": False}


def _wait_for_program(settings: Settings, check: Callable[[], None] | None) -> None:
    """The Windows voice program worked in this job and is gone: it is started again when the Windows helper runs, and the job waits for it.
    A program nobody has used here is not started."""
    from .. import heavy, hosthelper

    gpu = gpu_url(settings)
    if not gpu or gpu not in _worked or native.choose("", gpu, "model_present"):
        return
    log.warning("the Windows voice program does not answer any more")
    try:
        hosthelper.request(settings, "start", ["voxcpm"])
    except (hosthelper.HelperError, ValueError, OSError) as e:
        log.info("it is not started from here: %s", type(e).__name__)
    if not heavy.wait_until(settings, "The Windows voice program", lambda: bool(native.choose("", gpu, "model_present", max_age=2.0)), check, RESTART_WAIT_S):
        _worked.discard(gpu)  # from now on the container, when there is one


def _ask(settings: Settings, url: str, body: dict, check: Callable[[], None] | None) -> httpx.Response | None:
    """The answer of the service. While the PC is short of memory the other models leave and the job waits. None: the Windows program ended."""
    from .. import heavy

    found: list[httpx.Response] = []

    def answered() -> bool:
        r = httpx.post(url + "/synthesize", json=body, timeout=settings.voxcpm_timeout)
        if r.status_code == 503 and "free memory" in r.text:
            if not found:
                heavy.free_others(settings, "voxcpm")
            found[:] = [r]
            return False
        found[:] = [r]
        return True

    try:
        if not heavy.wait_until(settings, "Free memory", answered, check) and heavy.waits():
            raise NoRoom(f"{found[0].text[:200]} The job waited {heavy.ROOM_WAIT_S / 60:.0f} minutes. Start it again later: finished voices are kept.")
    except (httpx.ConnectError, httpx.RemoteProtocolError, httpx.ReadError):
        if url != gpu_url(settings) or url not in _worked:
            raise
        native.lost(url)
        _wait_for_program(settings, check)
        return None
    if url == gpu_url(settings) and found[0].status_code == 200:
        _worked.add(url)
    return found[0]


def _duration(path: Path) -> float:
    from ..media.ffmpeg import media_info

    return media_info(path).duration


def synthesize(
    settings: Settings,
    text: str,
    lang: str,
    path: Path,
    *,
    design: str = "",
    emotion: str = "",
    ref: Path | None = None,
    ref_text: str = "",
    cfg: float | None = None,
    steps: int | None = None,
    seed: int | None = None,
    check: Callable[[], None] | None = None,
    progress: Callable[[float], None] | None = None,
    whole: bool = False,
):  # type: ignore[no-untyped-def]  # -> tts.TTSResult
    """Narrate ``text`` (any length) into ``path`` (.wav). Sentence timing comes from per-sentence audio.

    ``whole``: a few short sentences in one breath, as one request. Alone, a very short one starts at a random pitch."""
    from ..heavy import heavy
    from ..media.captions import split_sentences
    from . import ollama
    from .tts import TTSResult

    if not settings.voxcpm_url:
        raise ProviderError(
            "VoxCPM2 is not configured (VOXCPM_URL is empty). Use Edge TTS or set up the service."
        )
    sentences = [text] if whole else split_sentences(text) or [text]
    control = control_text(design, emotion)
    pieces: list[Path] = []
    stats: list[dict] = []
    with heavy(settings, "VoxCPM2 speech synthesis", check=check, uses="voxcpm"):
        if settings.voxcpm_unload_ollama:
            ollama.unload_models(settings)
        if settings.voiceclean_url:  # the voice cleaner's models leave RAM before VoxCPM2 loads
            from ..voiceclean import client as voiceclean

            voiceclean.unload(settings)
        for i, sentence in enumerate(sentences):
            if check:
                check()
            p, st = synth_sentence(
                settings,
                sentence,
                control=control,
                ref=ref,
                ref_text=ref_text,
                cfg=cfg,
                steps=steps,
                seed=seed,
                check=check,
            )
            pieces.append(p)
            stats.append(st)
            if progress:
                progress((i + 1) / len(sentences))
    spans: list[tuple[float, float, str]] = []
    t = 0.0
    gap = 0.12  # short pause between sentences
    for p, sentence in zip(pieces, sentences):
        d = _duration(p)
        spans.append((t, t + d, sentence))
        t += d + gap
    _concat(pieces, path, gap)
    res = TTSResult(path, _duration(path), spans, [])
    res.stats = stats  # type: ignore[attr-defined]
    return res


def _concat(pieces: list[Path], out: Path, gap: float) -> None:
    if len(pieces) == 1:
        shutil.copyfile(pieces[0], out)
        return
    from ..media.ffmpeg import run

    args: list[object] = []
    for p in pieces:
        args += ["-i", str(p)]
    n = len(pieces)
    chains = "".join(
        f"[{i}:a]aresample=48000,aformat=channel_layouts=mono{',apad=pad_dur=%.2f' % gap if i < n - 1 else ''}[a{i}];"  # noqa: UP031
        for i in range(n)
    )
    graph = chains + "".join(f"[a{i}]" for i in range(n)) + f"concat=n={n}:v=0:a=1[out]"
    try:
        run(
            [
                *args,
                "-filter_complex",
                graph,
                "-map",
                "[out]",
                "-c:a",
                "pcm_s16le",
                str(out),
            ],
            timeout=300,
        )
    except Exception as e:  # noqa: BLE001
        raise ProviderError(f"Joining VoxCPM2 sentences failed: {str(e)[-200:]}") from e


def unload(settings: Settings) -> bool:
    return native.unload([settings.voxcpm_url, gpu_url(settings)])


def wait_ready(
    settings: Settings, seconds: float = 0
) -> dict:  # used by scripts/bench_voxcpm.py
    end = time.time() + seconds
    while True:
        st = status(settings)
        if st.get("reachable") or time.time() >= end:
            return st
        time.sleep(1)
