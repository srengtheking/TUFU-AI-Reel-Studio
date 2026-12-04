"""Durable job worker. Runs embedded in the API process (WORKER_MODE=embedded) or standalone:

python -m app.worker
"""

from __future__ import annotations

import logging
import os
import shutil
import signal
import socket
import threading
import time
import traceback
import uuid

from pydantic import ValidationError

from .config import Settings, get_settings
from .context import JobContext, TimedOut, WorkerShutdown
from .db import migrate
from .media.ffmpeg import Cancelled
from .providers import ProviderError
from .repository import JobRepo
from .schemas import AnalyzeRequest, LongRenderRequest, StoryRenderRequest

log = logging.getLogger("tufu.worker")


def handle(ctx: JobContext) -> tuple[list[str], dict]:
    kind = ctx.job["kind"]
    if kind == "story":
        from .media.render import render_story

        params = dict(ctx.params)
        if "storyboard" not in params and "storyboard_request" in params:
            # Legacy API path: generate the storyboard inside the worker (may call Ollama)
            from .providers import script
            from .schemas import StoryboardRequest

            ctx.progress(1, "Writing script")
            sb = script.generate(
                ctx.settings,
                StoryboardRequest.model_validate(params.pop("storyboard_request")),
            )
            params["storyboard"] = sb.model_dump()
        return render_story(ctx, StoryRenderRequest.model_validate(params))
    if kind == "long":
        from .media.long import render_long

        return render_long(ctx, LongRenderRequest.model_validate(ctx.params))
    if kind == "analyze":
        from .media.long import analyze

        return analyze(ctx, AnalyzeRequest.model_validate(ctx.params))
    if kind == "auto":
        from .autoreel import run
        from .schemas import AutoReelRequest

        return run(ctx, AutoReelRequest.model_validate(ctx.params))
    if kind == "visuals":
        from .schemas import AutoVisualsRequest
        from .visuals import auto_visuals

        req = AutoVisualsRequest.model_validate(ctx.params)
        sb, report = auto_visuals(ctx.settings, req.storyboard, req.options, req.aspect,
                                  progress=lambda f, m: ctx.progress(2 + f * 96, m), check=ctx.check)
        return [], {"storyboard": sb.model_dump(), "visuals": report}
    if kind == "aiimage":
        from .assets import ingest_file
        from .providers import comfyui
        from .schemas import AIImageRequest

        req = AIImageRequest.model_validate(ctx.params)
        gen = {"9:16": (576, 1024), "1:1": (768, 768), "16:9": (1024, 576)}[req.aspect]
        ctx.progress(2, "Sending prompt to ComfyUI")
        path, info = comfyui.generate(ctx.settings, req.prompt, ctx.work, size=gen, seed=req.seed, steps=req.steps,
                                      cfg=req.cfg, progress=ctx.span(5, 95, "Generating AI image"), check=ctx.check)
        existing = ctx.assets.find_by_origin(f"comfyui:{info['cache_key']}")
        asset = existing or ingest_file(
            path, ctx.settings, original_name=f"ai-{info['cache_key'][:12]}.png",
            source=f"AI-generated with ComfyUI ({info['checkpoint']}, seed {info['seed']})",
            license=f"AI-generated image; check the licence of model '{info['checkpoint']}'",
            origin=f"comfyui:{info['cache_key']}", tags=req.prompt[:300], expect={"image"})
        return [], {"asset": asset, "generation": info}
    raise ValueError(f"Unknown job kind: {kind}")


class Worker:
    def __init__(self, settings: Settings | None = None, worker_id: str | None = None):
        self.s = settings or get_settings()
        self.repo = JobRepo(self.s)
        self.id = (
            worker_id or f"{socket.gethostname()}-{os.getpid()}-{uuid.uuid4().hex[:6]}"
        )
        self.stop = threading.Event()
        self.current: str | None = None
        self.last_loop = 0.0

    def run_once(self) -> bool:
        """Claim and process one job. Returns True if a job was processed."""
        self.repo.recover_stale(self.s.heartbeat_stale_s)
        job = self.repo.claim_next(self.id)
        if not job:
            return False
        self.process(job)
        return True

    def process(self, job: dict) -> None:
        self.current = job["id"]
        beat_stop = threading.Event()

        def beat() -> None:
            while not beat_stop.wait(5):
                self.repo.heartbeat(job["id"], self.id)

        hb = threading.Thread(target=beat, daemon=True)
        hb.start()
        ctx = JobContext(job, self.s, self.repo, stop_event=self.stop)
        log.info(
            "job %s (%s) started attempt %s", job["id"], job["kind"], job["attempts"]
        )
        try:
            outputs, result = handle(ctx)
            self.repo.finish(job["id"], outputs, result)
            shutil.rmtree(ctx.work, ignore_errors=True)  # keep only final outputs
            log.info("job %s done: %s", job["id"], outputs)
        except WorkerShutdown:
            self.repo.requeue(job["id"])
            shutil.rmtree(ctx.work, ignore_errors=True)
            log.info("job %s re-queued because the worker is stopping", job["id"])
        except TimedOut as e:
            self.repo.fail(job["id"], str(e))
        except Cancelled:
            self.repo.fail(job["id"], "Cancelled by user", status="cancelled")
            shutil.rmtree(ctx.dir, ignore_errors=True)
        except (ProviderError, ValueError, ValidationError) as e:
            self.repo.fail(job["id"], str(e))
        except Exception as e:  # noqa: BLE001 - report any failure on the job
            log.exception("job %s failed", job["id"])
            self.repo.fail(job["id"], f"{e}\n\n{traceback.format_exc(limit=3)}")
        finally:
            beat_stop.set()
            self.current = None

    def cleanup(self) -> None:
        """Remove stale temp uploads and, if configured, old failed/cancelled job folders."""
        cutoff = time.time() - 6 * 3600
        for p in self.s.tmp_dir.glob("up-*"):
            try:
                if p.stat().st_mtime < cutoff:
                    p.unlink()
            except OSError:
                pass
        if self.s.retention_days > 0:
            old = time.time() - self.s.retention_days * 86400
            for status in ("failed", "cancelled"):
                jobs, _ = self.repo.list(limit=500, status=status)
                for j in jobs:
                    if (j["finished_at"] or 0) < old:
                        shutil.rmtree(
                            self.s.jobs_dir / j["id"] / "work", ignore_errors=True
                        )

    def run_forever(self, poll: float = 1.0) -> None:
        log.info("worker %s started", self.id)
        last_cleanup = 0.0
        while not self.stop.is_set():
            self.last_loop = time.time()
            try:
                (self.s.data_dir / "worker.alive").write_text(
                    f"{time.time()}\n{self.id}\n{self.current or ''}"
                )
                if time.time() - last_cleanup > 3600:
                    self.cleanup()
                    last_cleanup = time.time()
                if not self.run_once():
                    self.stop.wait(poll)
            except Exception:  # noqa: BLE001 - keep the worker alive
                log.exception("worker loop error")
                self.stop.wait(5)
        log.info("worker %s stopped", self.id)


def main() -> None:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    s = get_settings()
    migrate(s)
    w = Worker(s)
    signal.signal(signal.SIGTERM, lambda *_: w.stop.set())
    signal.signal(signal.SIGINT, lambda *_: w.stop.set())
    w.run_forever()


if __name__ == "__main__":
    main()
