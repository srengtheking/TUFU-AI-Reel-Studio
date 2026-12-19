"""Measure and place Translator speech on fixed 48 kHz timeline boundaries."""
from __future__ import annotations

from dataclasses import dataclass

HZ = 48000
CAP = 1.25


@dataclass(frozen=True)
class Fit:
    speed: float
    length: float
    status: str


def plan(duration: float, slot: float, available: float) -> Fit:
    if min(duration, slot, available) <= 0:
        raise ValueError("Speech and subtitle intervals must be positive.")
    slot = min(slot, available)
    if duration <= slot:
        return Fit(1, slot, "fits")
    if duration <= slot * CAP:
        return Fit(duration / slot, slot, "sped up")
    if duration <= available * CAP:
        length = min(available, duration)
        speed = duration / length
        return Fit(speed, length, "sped up" if speed > 1 else "fits")
    return Fit(CAP, available, "too long")


def placement(index: int, start: float, speed: float, length: float | None = None) -> str:
    """Round absolute boundaries once so adjacent clips cannot share a sample."""
    offset = round(start * HZ)
    filters = [f"aresample={HZ}", "asetpts=PTS-STARTPTS"]
    if speed != 1:
        filters.append(f"atempo={speed:.9f}")
    if length is not None:
        samples = round((start + length) * HZ) - offset
        filters.extend(["apad", f"atrim=end_sample={samples}"])
    filters.append(f"adelay={offset}S:all=1")
    return f"[{index}:a]" + ",".join(filters) + f"[d{index}]"


def final_mix(inputs: str, count: int, duration: float) -> str:
    return (f"{inputs}amix=inputs={count}:duration=longest:normalize=0,loudnorm=I=-16:TP=-1.5:LRA=11,"
            f"aresample={HZ},apad,atrim=end_sample={round(duration * HZ)},asetpts=N/SR/TB[a]")
