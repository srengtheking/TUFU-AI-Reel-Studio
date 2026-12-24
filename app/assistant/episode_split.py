"""Where a film is cut into episodes. Every boundary is a keyframe, so the picture is copied and no frame is lost or repeated."""

from __future__ import annotations

import subprocess
from bisect import bisect_left
from pathlib import Path

import numpy as np
from pydantic import BaseModel, Field

from ..media.ffmpeg import FFmpegError

QUIET_S = 0.15  # a cut stays this far from speech
FIXED_SHIFT_S = 15.0  # "every 10 minutes" may move this much to a pause
SHORT_REST = (
    0.25  # a last piece shorter than this share of an episode joins the one before
)


class Facts(BaseModel):
    """Measured once per video."""

    duration: float
    keys: list[float]  # seconds of the keyframes
    packets: list[int]  # number of video packets before each keyframe
    total: int
    change: list[float] = Field(
        default_factory=list
    )  # how different the picture is from the keyframe before, 0-1
    dark: list[bool] = Field(default_factory=list)
    quiet: list[tuple[float, float]] = Field(
        default_factory=list
    )  # silence, for films without a dubbing project


class Cut(BaseModel):
    at: float
    index: int  # keyframe
    crosses: bool = False  # somebody is speaking here
    asked: float = 0


def keyframes(path: Path) -> tuple[list[float], list[int], int]:
    command = [
        "ffprobe",
        "-v",
        "error",
        "-select_streams",
        "v:0",
        "-show_entries",
        "packet=pts_time,flags",
        "-of",
        "csv=p=0",
        str(path),
    ]
    try:
        text = subprocess.run(
            command, capture_output=True, text=True, timeout=900, check=True
        ).stdout
    except (OSError, subprocess.SubprocessError) as exc:
        raise FFmpegError("Cannot read the pictures of this video") from exc
    keys, before, total = [], [], 0
    for row in text.splitlines():
        stamp, _, flags = row.partition(",")
        if "K" in flags and stamp not in ("", "N/A"):
            keys.append(round(float(stamp), 6))
            before.append(total)
        total += bool(stamp)
    if not keys:
        raise FFmpegError("This video has no point where it can be cut")
    return keys, before, total


def pictures(path: Path, count: int) -> tuple[list[float], list[bool]]:
    """Compare neighbouring keyframes in thumbnail size. Only keyframes are decoded, so a whole film takes seconds."""
    command = [
        "ffmpeg",
        "-nostdin",
        "-v",
        "error",
        "-skip_frame",
        "nokey",
        "-i",
        str(path),
        "-map",
        "0:V:0",
        "-fps_mode",
        "passthrough",
        "-vf",
        "scale=32:18,format=gray",
        "-f",
        "rawvideo",
        "-",
    ]
    try:
        raw = subprocess.run(
            command, capture_output=True, timeout=1800, check=True
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return [], []
    frames = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 32 * 18).astype(np.float32)
    if len(frames) != count:
        return [], []  # no safe assignment to the keyframes: the pauses decide alone
    change = np.zeros(count)
    change[1:] = np.clip(abs(np.diff(frames, axis=0)).mean(axis=1) / 64, 0, 1)
    return [round(float(x), 3) for x in change], [
        bool(x < 18) for x in frames.mean(axis=1)
    ]


def silences(text: str, duration: float) -> list[tuple[float, float]]:
    """The answer of FFmpeg's silencedetect."""
    out, begin = [], None
    for row in text.splitlines():
        if "silence_start:" in row:
            begin = max(0.0, float(row.split("silence_start:")[1].split()[0]))
        elif "silence_end:" in row and begin is not None:
            out.append(
                (
                    round(begin, 3),
                    round(float(row.split("silence_end:")[1].split()[0]), 3),
                )
            )
            begin = None
    if begin is not None:
        out.append((round(begin, 3), duration))
    return out


def speech_from(
    quiet: list[tuple[float, float]], duration: float
) -> list[tuple[float, float]]:
    busy, at = [], 0.0
    for a, b in sorted(quiet):
        if a > at:
            busy.append((at, a))
        at = max(at, b)
    if at < duration:
        busy.append((at, duration))
    return busy


class Splitter:
    def __init__(
        self,
        facts: Facts,
        speech: list[tuple[float, float]],
        scenes: list[float] | None = None,
    ) -> None:
        self.f = facts
        self.scenes = sorted(scenes or [])
        merged: list[list[float]] = []
        for a, b in sorted(speech):
            if merged and a <= merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], b)
            else:
                merged.append([a, b])
        self.speech = merged
        self.starts = [a for a, _ in merged]

    def pause(self, at: float) -> float:
        """Length of the pause round this moment. 0 while somebody speaks."""
        i = bisect_left(self.starts, at)
        before = self.speech[i - 1][1] if i else 0.0
        after = self.starts[i] if i < len(self.starts) else self.f.duration
        return (
            max(0.0, after - before)
            if before + QUIET_S <= at <= after - QUIET_S
            else 0.0
        )

    def nearest(self, at: float, low: float, high: float) -> int | None:
        keys = self.f.keys
        i = bisect_left(keys, at)
        near = [k for k in (i - 1, i) if 0 <= k < len(keys) and low < keys[k] < high]
        return min(near, key=lambda k: abs(keys[k] - at), default=None)

    def cut(self, index: int, asked: float) -> Cut:
        at = self.f.keys[index]
        return Cut(
            at=at, index=index, crosses=self.pause(at) == 0, asked=round(asked, 3)
        )

    def within(self, low: float, high: float) -> range:
        return range(bisect_left(self.f.keys, low), bisect_left(self.f.keys, high))

    def manual(self, times: list[float]) -> list[Cut]:
        out: list[Cut] = []
        for at in sorted(times):
            low = out[-1].at if out else 0.0
            index = self.nearest(at, low, self.f.duration)
            if index is not None:
                out.append(self.cut(index, at))
        return out

    def fixed(self, length: float) -> list[Cut]:
        out: list[Cut] = []
        n = 1
        while n * length < self.f.duration - SHORT_REST * length:
            asked, low = n * length, out[-1].at if out else 0.0
            n += 1
            reach = min(FIXED_SHIFT_S, length / 4)
            calm = [
                k
                for k in self.within(asked - reach, asked + reach)
                if self.f.keys[k] > low and self.pause(self.f.keys[k]) > 0
            ]
            index = min(calm, key=lambda k: abs(self.f.keys[k] - asked), default=None)
            if index is None:
                index = self.nearest(asked, low, self.f.duration)
            if index is not None:
                out.append(self.cut(index, asked))
        return out

    def smart(self, length: float) -> list[Cut]:
        """About equal episodes that end where a scene ends: a long pause, another picture, a scene of the project."""
        count = max(1, round(self.f.duration / length))
        out: list[Cut] = []
        at = 0.0
        for left in range(count, 1, -1):
            asked = at + (self.f.duration - at) / left
            reach = min(180.0, 0.35 * (asked - at))
            options = [
                k
                for k in self.within(asked - reach, asked + reach)
                if self.f.keys[k] > at
            ]
            index = max(
                options, key=lambda k: self.score(k, asked, reach), default=None
            )
            if index is None:
                index = self.nearest(asked, at, self.f.duration)
            if index is None:
                continue
            out.append(self.cut(index, asked))
            at = self.f.keys[index]
        return out

    def score(self, k: int, asked: float, reach: float) -> float:
        at, pause = self.f.keys[k], self.pause(self.f.keys[k])
        value = -1.2 * (abs(at - asked) / reach) ** 1.5
        if not pause:
            return value - 10  # only when nobody ever stops talking
        value += min(pause, 6.0) / 6
        if self.f.change:
            value += 0.8 * self.f.change[k] + 0.4 * self.f.dark[k]
        i = bisect_left(self.scenes, at)
        if any(abs(x - at) <= 3 for x in self.scenes[max(0, i - 1) : i + 1]):
            value += 0.5
        return value


def parts(facts: Facts, cuts: list[Cut]) -> list[tuple[float, float, int]]:
    """Start, end and number of pictures of each episode. Together they are exactly the film."""
    edges = [
        (0.0, 0),
        *((c.at, facts.packets[c.index]) for c in cuts),
        (facts.duration, facts.total),
    ]
    return [(a, b, m - n) for (a, n), (b, m) in zip(edges, edges[1:])]


def copy_part(
    source: Path,
    target: Path,
    start: float,
    end: float,
    pictures_: int,
    maps: list[str],
) -> list[object]:
    """FFmpeg arguments that copy one episode. The number of pictures is given, because a time alone may take one too many.

    The start is the exact time of the keyframe. A little later would hide that first picture in the player, a little earlier takes the group before.
    """
    seek = ["-ss", f"{start:.6f}"] if start else []
    return [
        *seek,
        "-i",
        source,
        "-t",
        f"{end - start:.6f}",
        *[x for m in maps for x in ("-map", m)],
        "-frames:v",
        pictures_,
        "-c",
        "copy",
        "-map_chapters",
        "-1",
        "-movflags",
        "+faststart",
        target,
    ]
