"""Per-job execution context: progress reporting, cancellation, timeouts and paths."""

from __future__ import annotations

import time
from contextlib import contextmanager
from pathlib import Path
from typing import Callable, Iterator, Sequence

from .config import Settings
from .media import ffmpeg
from .media.ffmpeg import Cancelled
from .repository import AssetRepo, JobRepo


DUBBING_KINDS = ("anime_dub", "anime_auto", "translate", "dub_director", "dub_voices", "dub_cast", "dub_times", "dub_people", "episode_plan", "episode_cut", "episode_text", "episode_look")


class TimedOut(Cancelled):
    pass


class DubbingPaused(Cancelled):
    """Return the job to its existing queue slot until resumed."""


class WorkerShutdown(Cancelled):
    """The worker is stopping (e.g. container restart); the job is re-queued, not failed."""


class JobContext:
    def __init__(self, job: dict, settings: Settings, repo: JobRepo | None = None, stop_event=None):  # type: ignore[no-untyped-def]
        self.job = job
        self.id: str = job["id"]
        self.params: dict = job.get("params", {})
        self.settings = settings
        self.repo = repo or JobRepo(settings)
        self.assets = AssetRepo(settings)
        self.dir: Path = settings.jobs_dir / self.id
        self.work = self.dir / "work"
        self.out = self.dir / "out"
        self.work.mkdir(parents=True, exist_ok=True)
        self.out.mkdir(parents=True, exist_ok=True)
        self.deadline = time.monotonic() + settings.job_timeout_s
        self._last_poll = 0.0
        self._last_progress = (0.0, -1)
        self.stop_event = stop_event
        self._range = (0.0, 100.0)  # nested stages map their 0-100 % into this window
        self.timings: list[dict] = []  # wall-clock seconds per ffmpeg step (reported in job results)

    def _map(self, pct: float) -> float:
        lo, hi = self._range
        return lo + (hi - lo) * max(0.0, min(100.0, pct)) / 100

    @contextmanager
    def stage(self, lo: float, hi: float) -> Iterator[None]:
        """Run a sub-pipeline whose own 0-100 % progress is reported as lo..hi % of this job."""
        prev = self._range
        self._range = (self._map(lo), self._map(hi))
        try:
            yield
        finally:
            self._range = prev

    def check(self) -> None:
        now = time.monotonic()
        if self.stop_event is not None and self.stop_event.is_set():
            raise WorkerShutdown("Worker is shutting down")
        if now > self.deadline:
            raise TimedOut(f"Job exceeded the {self.settings.job_timeout_s}s timeout")
        if now - self._last_poll >= 1.0:
            self._last_poll = now
            if self.repo.is_cancel_requested(self.id):
                raise Cancelled("Cancelled by user")
            if self.params.get("project_id") and self.job.get("kind") in DUBBING_KINDS:
                if self.repo.dubbing_paused(self.id):
                    raise DubbingPaused("Paused by user")

    def waiting(self, task: str, seconds: float) -> None:
        """Called while this job waits for another AI task: waiting is not working time, so the deadline moves along."""
        self.deadline += seconds
        self.repo.progress(self.id, max(0, self._last_progress[1]), f"Waiting for its turn: {task} is running")
        self.check()

    def restart_deadline(self) -> None:
        """A job of several long steps (one AI clip after another) has the job timeout for each step, not for all together."""
        self.deadline = time.monotonic() + self.settings.job_timeout_s

    def progress(self, pct: float, message: str) -> None:
        pct = self._map(pct)
        now = time.monotonic()
        last_t, last_p = self._last_progress
        if int(pct) != last_p or now - last_t > 2:
            self._last_progress = (now, int(pct))
            self.repo.progress(self.id, int(pct), message)
        self.check()

    def span(self, lo: float, hi: float, message: str) -> Callable[[float], None]:
        def cb(frac: float) -> None:
            pct = self._map(lo + (hi - lo) * frac)
            now = time.monotonic()
            if now - self._last_progress[0] > 1.0:
                self._last_progress = (now, int(pct))
                self.repo.progress(self.id, int(pct), message)

        return cb

    @contextmanager
    def timed(self, step: str) -> Iterator[None]:
        """Record the wall time of a pipeline stage in ``self.timings`` (shown in job results)."""
        t0 = time.monotonic()
        try:
            yield
        finally:
            self.timings.append({"step": step, "seconds": round(time.monotonic() - t0, 2)})

    def ffmpeg(
        self,
        args: Sequence[object],
        *,
        expected: float | None = None,
        lo: float = 0,
        hi: float = 0,
        message: str = "",
        cwd: Path | None = None,
    ) -> None:
        t0 = time.monotonic()
        ffmpeg.run(
            args,
            cwd=cwd or self.work,
            threads=self.settings.ffmpeg_threads,
            check=self.check,
            progress=self.span(lo, hi, message) if expected and hi > lo else None,
            expected=expected,
            timeout=max(30.0, self.deadline - time.monotonic()),
        )
        self.timings.append({"step": Path(str(args[-1])).name if args else "ffmpeg", "seconds": round(time.monotonic() - t0, 2)})

    def asset_path(self, asset_id: str, expect: str | None = None) -> tuple[dict, Path]:
        a = self.assets.get(asset_id)
        if not a:
            raise ValueError(f"Asset {asset_id} not found (it may have been deleted)")
        if expect and a["kind"] != expect:
            raise ValueError(f"Asset {asset_id} is {a['kind']}, expected {expect}")
        base = self.settings.assets_dir / asset_id
        render = base / "render.jpg"
        path = (
            render if a["kind"] == "image" and render.exists() else base / a["filename"]
        )
        if not path.exists():
            raise ValueError(f"Asset file for {asset_id} is missing")
        return a, path
