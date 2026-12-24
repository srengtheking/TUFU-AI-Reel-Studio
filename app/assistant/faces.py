"""Faces of a film: where they are, whether the mouth moves, and which of them are the same person.

YuNet finds faces, SFace gives each one a vector (both from the OpenCV Zoo, installed by the owner under ``data/models/faces``). Everything stays on
this computer. A visible face is not taken for the speaker: only a mouth that moves while somebody speaks is a hint, and it is weighed with the voice."""

from __future__ import annotations

import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np

from ..config import Settings
from ..providers import ProviderError

FPS = 12.5
WIDTH = 480
SMALLEST = 34  # pixels; a smaller mouth cannot be judged
PART_S = 60.0


@dataclass
class Track:
    """One face in one shot."""

    start: float
    boxes: list[tuple[int, int, int, int]] = field(default_factory=list)
    mouth: list[float] = field(default_factory=list)  # change of the mouth against the picture before, less that of the upper face
    vector: np.ndarray | None = None
    best: float = 0.0
    last: int = 0
    patch: np.ndarray | None = None
    shown: tuple[float, tuple[int, int, int, int]] = (0.0, (0, 0, 0, 0))  # time and place of the best picture

    @property
    def end(self) -> float:
        return self.start + len(self.mouth) / FPS

    @property
    def width(self) -> float:
        return float(np.median([b[2] for b in self.boxes]))

    def moving(self, a: float, b: float) -> float | None:
        """Mean mouth movement between two times. ``None``: the face is there for less than a third of them."""
        i, j = max(0, round((a - self.start) * FPS)), round((b - self.start) * FPS)
        part = self.mouth[i : max(i, j)]
        return float(np.mean(part)) if len(part) >= max(2, (b - a) * FPS / 3) else None


def models(settings: Settings) -> tuple[Path, Path]:
    root = settings.data_dir / "models" / "faces"
    found = root / "yunet.onnx", root / "sface.onnx"
    if not all(p.is_file() for p in found):
        raise ProviderError("The two face models are not installed (data/models/faces). See docs/ANIME_KHMER_DUBBING.md.")
    return found


def frames(video: Path, start: float, seconds: float, height: int):  # type: ignore[no-untyped-def]
    p = subprocess.Popen(["ffmpeg", "-v", "error", "-threads", "2", "-ss", f"{start:.3f}", "-t", f"{seconds:.3f}", "-i", str(video), "-map", "0:v:0", "-vf", f"fps={FPS},scale={WIDTH}:{height}", "-f", "rawvideo", "-pix_fmt", "bgr24", "-"],
                         stdout=subprocess.PIPE)
    assert p.stdout
    try:
        size = WIDTH * height * 3
        while len(raw := p.stdout.read(size)) == size:
            yield np.frombuffer(raw, np.uint8).reshape(height, WIDTH, 3)
        if p.wait():  # most often too little free memory; a part must never be missing without a word
            raise ProviderError("A part of the picture could not be read")
    finally:
        p.stdout.close()
        p.kill()
        p.wait()


def overlap(a: tuple[int, ...], b: tuple[int, ...]) -> float:
    w = min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0])
    h = min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1])
    return w * h / (a[2] * a[3] + b[2] * b[3] - w * h) if w > 0 and h > 0 else 0.0


def scan_part(paths: tuple[Path, Path], video: Path, start: float, seconds: float, height: int) -> list[Track]:
    finder = cv2.FaceDetectorYN.create(str(paths[0]), "", (WIDTH, height), 0.75, 0.3, 20)
    namer = cv2.FaceRecognizerSF.create(str(paths[1]), "")
    open_: list[Track] = []
    done: list[Track] = []
    small_before = None
    for n, frame in enumerate(frames(video, start, seconds, height)):
        small = cv2.resize(frame, (32, 32), interpolation=cv2.INTER_AREA).astype(np.int16)
        cut = small_before is not None and np.abs(small - small_before).mean() > 28
        small_before = small
        found = finder.detect(frame)[1]
        faces = [f for f in (found if found is not None else []) if f[2] >= SMALLEST]
        keep = []
        for t in [] if cut else open_:
            near = [(overlap(t.boxes[-1], tuple(map(int, f[:4]))), i) for i, f in enumerate(faces) if f is not None]
            hit = max(near, default=(0.0, -1))
            if hit[0] >= 0.3:
                _grow(t, faces[hit[1]], frame, namer, n)
                faces[hit[1]] = None
                keep.append(t)
            elif n - t.last <= 3:
                t.boxes.append(t.boxes[-1])
                t.mouth.append(0.0)
                keep.append(t)
        done += [t for t in open_ if t not in keep]
        open_ = keep
        for f in faces:
            if f is not None:
                t = Track(start + n / FPS)
                _grow(t, f, frame, namer, n)
                open_.append(t)
    out = [t for t in done + open_ if len(t.mouth) >= 4 and t.vector is not None]
    for t in out:
        t.patch = None
    return out


def _grow(t: Track, face: np.ndarray, frame: np.ndarray, namer, n: int) -> None:  # type: ignore[no-untyped-def]
    crop = namer.alignCrop(frame, face)
    grey = cv2.GaussianBlur(cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY), (3, 3), 0).astype(np.int16)
    move = 0.0
    if t.patch is not None:
        change = np.abs(grey - t.patch)
        light = 40 + float(grey.mean())
        move = max(0.0, float(change[76:110, 30:82].mean()) - 0.8 * float(change[34:70, 22:90].mean())) * 100 / light
    t.patch, t.last = grey, n
    t.boxes.append(tuple(int(v) for v in face[:4]))  # type: ignore[arg-type]
    t.mouth.append(move)
    x = face[4:14].reshape(5, 2)
    eyes = abs(x[1, 0] - x[0, 0]) / max(1.0, face[2])  # wide apart: seen from the front
    good = float(face[14] * min(1.0, face[2] / 90) * min(1.0, eyes / 0.35))
    if good > t.best * 1.1:
        v = namer.feature(crop).ravel()
        t.vector, t.best = v / (np.linalg.norm(v) or 1), good
        t.shown = t.start + (len(t.mouth) - 1) / FPS, t.boxes[-1]


def _patient(paths: tuple[Path, Path], video: Path, start: float, seconds: float, height: int) -> list[Track]:
    for wait in (3, 10, 30):
        try:
            return scan_part(paths, video, start, seconds, height)
        except ProviderError:
            time.sleep(wait)
    return scan_part(paths, video, start, seconds, height)


def scan(settings: Settings, video: Path, start: float, end: float, height: int, step=None, workers: int = 2) -> list[Track]:  # type: ignore[no-untyped-def]
    paths = models(settings)
    parts = list(np.arange(start, end, PART_S))
    out: list[Track] = []
    with ThreadPoolExecutor(workers) as pool:
        for i in range(0, len(parts), workers):
            for found in pool.map(lambda a: _patient(paths, video, float(a), min(PART_S, end - float(a)), height), parts[i : i + workers]):
                out += found
            if step:
                step(min(1.0, (i + workers) / len(parts)))
    return sorted(out, key=lambda t: t.start)
