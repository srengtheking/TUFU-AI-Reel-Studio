"""Thin, safe wrappers around ffmpeg/ffprobe (argument arrays only, never a shell)."""

from __future__ import annotations

import json
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Sequence

FPS = 30
AUDIO_RATE = 48000


class FFmpegError(RuntimeError):
    pass


class Cancelled(Exception):
    """Raised when a job is cancelled or exceeds its timeout."""


def available() -> dict[str, str | None]:
    out: dict[str, str | None] = {}
    for tool in ("ffmpeg", "ffprobe"):
        path = shutil.which(tool)
        version = None
        if path:
            try:
                version = subprocess.run(
                    [tool, "-version"], capture_output=True, text=True, timeout=10
                ).stdout.split("\n", 1)[0]
            except (OSError, subprocess.SubprocessError):
                version = None
        out[tool] = version
    return out


def run(
    args: Sequence[object],
    *,
    cwd: Path | None = None,
    threads: int = 2,
    check: Callable[[], None] | None = None,
    progress: Callable[[float], None] | None = None,
    expected: float | None = None,
    timeout: float = 3600,
) -> None:
    """Run ffmpeg; ``check`` is polled to support cancellation (it should raise Cancelled)."""
    cmd = [
        "ffmpeg",
        "-hide_banner",
        "-nostdin",
        "-loglevel",
        "error",
        "-y",
        "-threads",
        str(threads),
    ]
    if progress and expected:
        cmd += ["-progress", "pipe:1", "-nostats"]
    cmd += [str(a) for a in args]
    proc = subprocess.Popen(
        cmd,
        cwd=str(cwd) if cwd else None,
        stdout=subprocess.PIPE if progress and expected else subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    start = time.monotonic()
    stderr_chunks: list[str] = []
    import threading

    def _drain_err() -> None:
        assert proc.stderr is not None
        for line in proc.stderr:
            stderr_chunks.append(line)
            if len(stderr_chunks) > 400:
                del stderr_chunks[:200]

    def _read_progress() -> None:
        assert proc.stdout is not None
        for line in proc.stdout:
            if line.startswith("out_time_us=") and expected:
                try:
                    us = int(line.split("=", 1)[1])
                    progress(max(0.0, min(1.0, us / 1e6 / expected)))  # type: ignore[misc]
                except ValueError:
                    pass

    threads_ = [threading.Thread(target=_drain_err, daemon=True)]
    if progress and expected:
        threads_.append(threading.Thread(target=_read_progress, daemon=True))
    for t in threads_:
        t.start()
    try:
        while proc.poll() is None:
            if check:
                check()
            if time.monotonic() - start > timeout:
                raise FFmpegError(f"ffmpeg timed out after {timeout:.0f}s")
            time.sleep(0.25)
    except BaseException:
        proc.kill()
        proc.wait()
        raise
    for t in threads_:
        t.join(timeout=5)
    if proc.returncode != 0:
        raise FFmpegError(
            "".join(stderr_chunks)[-2000:].strip()
            or f"ffmpeg exited with {proc.returncode}"
        )


def probe(path: Path) -> dict:
    try:
        p = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-print_format",
                "json",
                "-show_format",
                "-show_streams",
                str(path),
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
        )
    except subprocess.TimeoutExpired as e:
        raise FFmpegError("ffprobe timed out") from e
    if p.returncode != 0:
        raise FFmpegError(p.stderr.strip()[-500:] or "ffprobe failed")
    return json.loads(p.stdout or "{}")


@dataclass
class MediaInfo:
    duration: float
    width: int | None
    height: int | None
    has_video: bool
    has_audio: bool
    vcodec: str | None
    acodec: str | None
    rotation: int
    format_name: str
    frames: int | None = None

    @property
    def display_size(self) -> tuple[int | None, int | None]:
        if self.rotation in (90, 270, -90, -270):
            return self.height, self.width
        return self.width, self.height


def media_info(path: Path) -> MediaInfo:
    data = probe(path)
    streams = data.get("streams", [])
    v = next(
        (
            s
            for s in streams
            if s.get("codec_type") == "video"
            and not s.get("disposition", {}).get("attached_pic")
        ),
        None,
    )
    a = next((s for s in streams if s.get("codec_type") == "audio"), None)
    rotation = 0
    if v:
        tags = v.get("tags", {}) or {}
        if "rotate" in tags:
            rotation = int(float(tags["rotate"]))
        for sd in v.get("side_data_list", []) or []:
            if "rotation" in sd:
                rotation = int(float(sd["rotation"]))
    dur = 0.0
    for candidate in (
        data.get("format", {}).get("duration"),
        v and v.get("duration"),
        a and a.get("duration"),
    ):
        try:
            if candidate is not None:
                dur = float(candidate)
                break
        except (TypeError, ValueError):
            continue
    frames = None
    if v and v.get("nb_frames"):
        try:
            frames = int(v["nb_frames"])
        except ValueError:
            frames = None
    return MediaInfo(
        duration=dur,
        width=int(v["width"]) if v and v.get("width") else None,
        height=int(v["height"]) if v and v.get("height") else None,
        has_video=v is not None,
        has_audio=a is not None,
        vcodec=v.get("codec_name") if v else None,
        acodec=a.get("codec_name") if a else None,
        rotation=rotation % 360 if rotation else 0,
        format_name=data.get("format", {}).get("format_name", ""),
        frames=frames,
    )


def speech_end(path: Path, duration: float, *, noise_db: int = -40, timeout: float = 60) -> float:
    """Where the audible content of ``path`` ends: ``duration`` minus trailing silence.

    TTS files often carry 0.3-0.8 s of silence after the last word; scene pacing uses the real end.
    Falls back to ``duration`` if ffmpeg fails or finds no trailing silence.
    """
    cmd = ["ffmpeg", "-hide_banner", "-nostdin", "-i", str(path), "-map", "0:a:0",
           "-af", f"silencedetect=n={noise_db}dB:d=0.15", "-f", "null", "-"]
    try:
        err = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                             errors="replace", timeout=timeout).stderr
    except (OSError, subprocess.SubprocessError):
        return duration
    last_start: float | None = None
    last_end: float | None = None
    for line in err.splitlines():
        for key in ("silence_start:", "silence_end:"):
            if key in line:
                try:
                    val = float(line.rsplit(key, 1)[1].split()[0])
                except (ValueError, IndexError):
                    continue
                if key == "silence_start:":
                    last_start, last_end = val, None
                else:
                    last_end = val
    # trailing = the last silence never ended, or ended at end of file (ffmpeg reports EOF as silence_end)
    if last_start is None or last_start <= 0.2:
        return duration
    if last_end is not None and last_end < duration - 0.1:
        return duration
    return min(duration, last_start)


def video_encode_args(crf: int = 21, preset: str = "veryfast") -> list[str]:
    """H.264 yuv420p at FPS. NVIDIA NVENC is used only when the Hardware Manager verified a real test encode
    (NVENC_ENABLED=AUTO|true); otherwise libx264 (CPU)."""
    try:
        from .. import hardware
        from ..config import get_settings

        enc = hardware.encoder(get_settings())
    except Exception:  # noqa: BLE001 - encoder detection must never break rendering
        enc = "libx264"
    if enc == "h264_nvenc":
        return ["-c:v", "h264_nvenc", "-preset", "p5", "-rc", "vbr", "-cq", str(crf + 2), "-b:v", "0", "-profile:v", "high",
                "-pix_fmt", "yuv420p", "-r", str(FPS)]
    return [
        "-c:v",
        "libx264",
        "-preset",
        preset,
        "-crf",
        str(crf),
        "-pix_fmt",
        "yuv420p",
        "-r",
        str(FPS),
    ]


def audio_encode_args() -> list[str]:
    return ["-c:a", "aac", "-b:a", "160k", "-ar", str(AUDIO_RATE), "-ac", "2"]


def mp4_args() -> list[str]:
    return ["-movflags", "+faststart"]


def is_h264_mp4(path: Path) -> bool:
    data = probe(path)
    v = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), {})
    return ("mp4" in data.get("format", {}).get("format_name", "") and v.get("codec_name") == "h264"
            and v.get("pix_fmt") == "yuv420p")


def to_h264_mp4(src: Path, dest: Path, *, threads: int = 2, check: Callable[[], None] | None = None) -> None:
    """Re-encode a clip (e.g. ComfyUI's WebM/VP9) as H.264 yuv420p MP4. The source frame rate is kept: repeated
    frames would look like frozen motion to the motion check. CPU encoder, because the GPU may hold a video model."""
    run(["-i", src, "-map", "0:v:0", "-map", "0:a:0?", "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2", "-c:v", "libx264",
         "-preset", "medium", "-crf", "16", "-pix_fmt", "yuv420p", *audio_encode_args(), *mp4_args(), dest],
        threads=threads, check=check)
