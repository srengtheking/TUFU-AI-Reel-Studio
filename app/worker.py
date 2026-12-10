"""Durable job worker. Runs embedded in the API process (WORKER_MODE=embedded) or standalone:

python -m app.worker
"""

from __future__ import annotations

import logging
import os
import shutil
import signal
import socket
import sqlite3
import threading
import time
import traceback
import uuid

from pydantic import ValidationError

from .config import Settings, get_settings
from .context import ClaimLost, JobContext, TimedOut, WorkerShutdown
from . import storage
from .db import migrate
from .errors import classify
from .logging_setup import configure as configure_logging, log_context
from .job_handlers import handle
from .media.ffmpeg import Cancelled
from .providers import ProviderError
from .realvideo.production import NeedsOwner
from .repository import JobRepo
from .videogen import QuotaPaused

log = logging.getLogger("tufu.worker")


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
        with log_context(job_id=job["id"], feature=job["kind"]):  # job id + kind on every log line of this job
            self._process(job)

    def _process(self, job: dict) -> None:
        self.current = job["id"]
        jid = job["id"]
        # Fence every state write on the claim when this worker claimed the job, so a worker that was
        # presumed dead (and whose job was recovered and re-claimed) can no longer overwrite the new attempt.
        owner = self.id if job.get("worker_id") == self.id else None
        beat_stop = threading.Event()
        ctx = JobContext(job, self.s, self.repo, stop_event=self.stop)

        def beat() -> None:
            while not beat_stop.wait(5):
                try:
                    if not self.repo.heartbeat(jid, self.id) and owner:
                        ctx.claim_lost.set()
                    self._write_health()
                except (OSError, sqlite3.Error):
                    log.warning("job %s heartbeat update failed", jid)

        hb = threading.Thread(target=beat, name="tufu-job-heartbeat", daemon=True)
        hb.start()
        started = time.monotonic()
        log.info("job %s (%s) started attempt %s", jid, job["kind"], job["attempts"])

        def failed(error: str, exc: BaseException, status: str = "failed") -> None:
            category = classify(exc)
            if not self.repo.fail(jid, error, status=status, worker_id=owner, category=category):
                log.warning("job %s result discarded: claim lost (category=%s)", jid, category)
            log.info("job %s %s category=%s kind=%s attempt=%s duration_s=%.1f", jid, status, category, job["kind"],
                     job["attempts"], time.monotonic() - started)

        try:
            if job["kind"] in storage.HEAVY_KINDS:
                storage.guard(self.s, job["kind"])  # low disk: pause and resume later instead of failing midway
            outputs, result = handle(ctx)
            if self.repo.finish(jid, outputs, result, worker_id=owner):
                shutil.rmtree(ctx.work, ignore_errors=True)  # keep only final outputs
                log.info("job %s done kind=%s duration_s=%.1f outputs=%s", jid, job["kind"], time.monotonic() - started, outputs)
            else:
                log.warning("job %s finished but the claim was lost; result not recorded", jid)
        except ClaimLost:
            log.warning("job %s stopped: another worker owns it now", jid)
        except WorkerShutdown:
            self.repo.requeue(jid, worker_id=owner)
            shutil.rmtree(ctx.work, ignore_errors=True)
            log.info("job %s re-queued because the worker is stopping", jid)
        except TimedOut as e:
            failed(str(e), e)
        except Cancelled as e:
            failed("Cancelled by user", e, status="cancelled")
            shutil.rmtree(ctx.dir, ignore_errors=True)
        except QuotaPaused as e:
            from .videogen.quota import fmt_time

            when = fmt_time(self.s, e.resume_at)
            why = "low disk space" if getattr(e, "kind", "") == "disk" else "free AI quotas are used up"
            self.repo.pause(jid, e.resume_at, f"Paused: {why}; resumes automatically about {when}. {e}", worker_id=owner)
            shutil.rmtree(ctx.work, ignore_errors=True)
            log.info("job %s paused until %s (%s)", jid, when, why)
        except NeedsOwner as e:
            # realistic video cannot continue without the owner: hold the job (Resume re-checks), never fall back
            self.repo.pause(jid, self.repo.HOLD_UNTIL, f"On hold — owner decision needed. {e}", worker_id=owner)
            shutil.rmtree(ctx.work, ignore_errors=True)
            log.info("job %s held for the owner: %s", jid, e)
        except (ProviderError, ValueError, ValidationError) as e:
            failed(str(e), e)
        except Exception as e:  # noqa: BLE001 - report any failure on the job
            log.exception("job %s failed", jid)
            failed(f"{e}\n\n{traceback.format_exc(limit=3)}", e)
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

    def background_once(self) -> None:
        """Publishing uploads/status polls and the content scheduler (independent of render jobs)."""
        from .publish import service as publisher

        try:
            publisher.tick(self.s, self.id)
        except Exception:  # noqa: BLE001 - keep the loop alive
            log.exception("publisher tick failed")
        try:
            from . import approvals

            approvals.tick(self.s)  # approval expiry/reminders, regenerated versions, publishing results
        except Exception:  # noqa: BLE001
            log.exception("approvals tick failed")
        try:
            from . import scheduler

            scheduler.tick(self.s)
        except Exception:  # noqa: BLE001
            log.exception("scheduler tick failed")
        try:
            from . import supervisor

            if time.time() - getattr(self, "_supervised", 0) >= 300:  # every 5 minutes; a deep DB check once an hour
                self._supervised = time.time()
                deep = time.time() - getattr(self, "_deep_db", 0) >= 3600
                if deep:
                    self._deep_db = time.time()
                supervisor.check(self.s, deep_db=deep)
        except Exception:  # noqa: BLE001
            log.exception("supervisor check failed")
        try:
            from .realvideo import chain

            if time.time() - getattr(self, "_movie_chain", 0) >= 30:  # the movie workflow: one step per production
                self._movie_chain = time.time()
                chain.tick(self.s)
        except Exception:  # noqa: BLE001
            log.exception("movie workflow tick failed")
        try:
            from . import master

            master.tick(self.s)  # Master Agent daily workflow (off unless you started it)
        except Exception:  # noqa: BLE001
            log.exception("master agent tick failed")
        try:
            from .assistant import report

            report.tick(self.s)
        except Exception:  # noqa: BLE001
            log.exception("analytics/report tick failed")
        try:
            from .assistant import comments

            comments.tick(self.s)  # reads new comments only; never posts
        except Exception:  # noqa: BLE001
            log.exception("comments tick failed")

    def _background_loop(self, every: float = 10.0) -> None:
        while not self.stop.wait(every):
            self.background_once()

    def _write_health(self) -> None:
        (self.s.data_dir / "worker.alive").write_text(
            f"{time.time()}\n{self.id}\n{self.current or ''}"
        )

    def run_forever(self, poll: float = 1.0) -> None:
        log.info("worker %s started", self.id)
        threading.Thread(target=self._background_loop, name="tufu-publisher", daemon=True).start()
        last_cleanup = 0.0
        while not self.stop.is_set():
            self.last_loop = time.time()
            try:
                self._write_health()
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
    configure_logging("worker")
    s = get_settings()
    migrate(s)
    from .agent import apply_restore_hold

    apply_restore_hold(s)
    w = Worker(s)
    signal.signal(signal.SIGTERM, lambda *_: w.stop.set())
    signal.signal(signal.SIGINT, lambda *_: w.stop.set())
    w.run_forever()


if __name__ == "__main__":
    main()
