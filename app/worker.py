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

from fastapi import HTTPException
from pydantic import ValidationError

from .config import Settings, get_settings
from .context import DubbingPaused, JobContext, TimedOut, WorkerShutdown
from . import gemini_quota, heavy, owner, storage
from .videogen import QuotaPaused
from .realvideo.production import NeedsOwner
from .db import migrate
from .media.ffmpeg import Cancelled
from .providers import NoRoom, ProviderError, gemini
from .repository import JobRepo
from .schemas import AnalyzeRequest, LongRenderRequest, StoryRenderRequest

log = logging.getLogger("tufu.worker")


def permitted(settings: Settings, job: dict) -> None:
    """A film job without its project permission waits for the owner instead of failing. Resume looks again."""
    from .assistant import permissions

    try:
        permissions.check_job(settings, job["kind"], job.get("params") or {})
    except HTTPException as e:
        raise NeedsOwner(str(e.detail)) from e


def handle(ctx: JobContext) -> tuple[list[str], dict]:
    kind = ctx.job["kind"]
    if kind == "voice_auto_clone":
        from .voiceclean import autoclone

        return autoclone.run(ctx)
    if kind in ("voice_clean", "voice_clone_compare"):
        from .voiceclean import pipeline as voiceclean

        return (
            voiceclean.run(ctx)
            if kind == "voice_clean"
            else voiceclean.run_compare(ctx)
        )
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
    if kind == "reels":
        from .reels import run as run_reels
        from .schemas import ReelsRequest

        return run_reels(ctx, ReelsRequest.model_validate(ctx.params))
    if kind == "import":
        from .reels import ensure_asset
        from .schemas import ReelsRequest

        asset, info = ensure_asset(ctx, ReelsRequest.model_validate(ctx.params))
        return [], {"asset": asset, "import": info}
    if kind == "character_refs":
        from .moviestudio.characters import run_references

        return run_references(ctx)
    if kind == "screenplay":
        from .moviestudio.screenplay import run as run_screenplay

        return run_screenplay(ctx)
    if kind == "storyboard":
        from .moviestudio.storyboard import run_frames

        return run_frames(ctx)
    if kind == "scene_render":
        from .moviestudio.scenerender import run as run_scenes

        return run_scenes(ctx)
    if kind == "movie_qc":
        from .moviestudio.movieqc import run as run_movie_qc

        return run_movie_qc(ctx)
    if kind == "movie_promo":
        from .moviestudio.promo import run as run_movie_promo

        return run_movie_promo(ctx)
    if kind == "sound_design":
        from .sound import director as sound_director

        return sound_director.run(ctx)
    if kind == "movie_assemble":
        from .moviestudio.assembly import run as run_assembly

        return run_assembly(ctx)
    if kind == "real_video":
        from .realvideo.production import run as run_real

        return run_real(ctx)
    if kind == "movie":
        from .movie import run as run_movie
        from .schemas import MovieRequest

        return run_movie(ctx, MovieRequest.model_validate(ctx.params))
    if kind == "visuals":
        from .schemas import AutoVisualsRequest
        from .visuals import auto_visuals

        req = AutoVisualsRequest.model_validate(ctx.params)
        sb, report = auto_visuals(
            ctx.settings,
            req.storyboard,
            req.options,
            req.aspect,
            progress=lambda f, m: ctx.progress(2 + f * 96, m),
            check=ctx.check,
        )
        return [], {"storyboard": sb.model_dump(), "visuals": report}
    if kind == "aiimage":
        from .assets import ingest_file
        from .providers import aiimage
        from .schemas import AIImageRequest

        req = AIImageRequest.model_validate(ctx.params)
        st = aiimage.status(ctx.settings)
        ctx.progress(
            2,
            f"Generating AI image ({'ComfyUI' if st.get('backend') == 'comfyui' else 'local model'})",
        )
        path, info = aiimage.generate(
            ctx.settings,
            req.prompt,
            ctx.work,
            aspect=req.aspect,
            seed=req.seed,
            steps=req.steps,
            cfg=req.cfg,
            progress=ctx.span(5, 95, "Generating AI image"),
            check=ctx.check,
            st=st,
        )
        existing = ctx.assets.find_by_origin(info["origin"])
        asset = existing or ingest_file(
            path,
            ctx.settings,
            original_name=f"ai-{info['cache_key'][:12]}.png",
            source=info["source"],
            license=info["license"],
            origin=info["origin"],
            tags=req.prompt[:300],
            expect={"image"},
        )
        return [], {"asset": asset, "generation": info}
    if kind == "aivideo":
        return _aivideo(ctx)
    if kind == "translate":
        from .assistant.translate import run as run_translate

        return run_translate(ctx)
    if kind == "anime_auto":
        from .assistant.anime_auto import run as auto_dialogue

        return auto_dialogue(ctx)
    if kind == "anime_voices":
        from .assistant.episode_voices import run as episode_voices

        return episode_voices(ctx)
    if kind == "anime_tracks":
        from .assistant.anime import extract

        return extract(ctx)
    if kind == "anime_dub":
        from .assistant.anime import render

        return render(ctx)
    if kind == "dub_times":
        from .assistant import speech_times

        return speech_times.run_times(ctx)
    if kind == "dub_people":
        from .assistant import recognition

        return recognition.run_people(ctx)
    if kind == "dub_cast":
        from .assistant import voice_cast

        return voice_cast.run_cast(ctx)
    if kind in ("dub_director", "dub_voices"):
        from .assistant import movie_director

        return (
            movie_director.run_director
            if kind == "dub_director"
            else movie_director.run_voices
        )(ctx)
    if kind in ("episode_plan", "episode_cut", "episode_text"):
        from .assistant import episodes

        return {"episode_plan": episodes.run_plan, "episode_cut": episodes.run_cut, "episode_text": episodes.run_text}[kind](ctx)
    if kind == "episode_look":
        from .assistant.episode_look import run as episode_look

        return episode_look(ctx)
    if kind == "translate_draft":
        from .assistant.translate import run_draft

        return run_draft(ctx)
    if kind == "revision":
        from .assistant.hook import render_revision

        return render_revision(ctx)
    raise ValueError(f"Unknown job kind: {kind}")


def _aivideo(ctx: JobContext) -> tuple[list[str], dict]:
    """Generative AI video. A fallback (animated still / stock) runs only when the request chose one, and is labelled."""
    from . import videogen
    from .schemas import AIVideoRequest
    from .videogen.base import VideoRequest

    req = AIVideoRequest.model_validate(ctx.params)
    image_path, image_sha = None, ""
    if req.image_asset_id:
        a, image_path = ctx.asset_path(req.image_asset_id, expect="image")
        image_sha = a.get("sha256") or ""
    vreq = VideoRequest(
        mode=req.mode,
        prompt=req.prompt,
        model=req.model,
        negative_prompt=req.negative_prompt,
        duration=req.duration,
        aspect=req.aspect,
        resolution=req.resolution,
        style=req.style,
        camera=req.camera,
        motion=req.motion,
        seed=req.seed,
        quality=req.quality,
        steps=req.steps,
        cache=req.cache,
        scale=req.scale,
        image_path=image_path,
        image_sha=image_sha,
    )
    try:
        asset, info = videogen.generate(
            ctx.settings,
            vreq,
            ctx.work,
            provider_name=req.provider,
            model=req.model,
            approve_cost=req.approve_cost,
            job_id=ctx.job["id"],
            progress=lambda f, m: ctx.progress(2 + f * 96, m),
            check=ctx.check,
        )
    except ProviderError as e:
        if req.fallback == "none":
            raise
        return _aivideo_fallback(ctx, req, str(e))
    from .media.ffmpeg import is_h264_mp4, to_h264_mp4

    clip = ctx.settings.assets_dir / asset["id"] / asset["filename"]
    if is_h264_mp4(clip):
        shutil.copyfile(clip, ctx.out / "video.mp4")
    else:  # a reused clip stored as WebM before 2026-12-15
        to_h264_mp4(
            clip,
            ctx.out / "video.mp4",
            threads=ctx.settings.ffmpeg_threads,
            check=ctx.check,
        )
    return ["video.mp4"], {
        "asset": asset,
        "generation": info,
        "kind": "ai_video",
        "fallback_used": False,
        "label": f"AI-generated video ({info.get('provider_label') or info.get('provider')}, "
        f"{info.get('model')}; generative motion)",
    }


def _aivideo_fallback(ctx: JobContext, req, reason: str) -> tuple[list[str], dict]:  # type: ignore[no-untyped-def]
    """The explicitly selected non-generative fallback. Never labelled as AI video."""
    from .media.render import render_story
    from .schemas import (
        AutoVisualsOptions,
        CaptionOptions,
        RenderOptions,
        Scene,
        Storyboard,
        StoryRenderRequest,
        VoiceOptions,
    )
    from .visuals import auto_visuals

    motion = {
        "zoom_out": "zoom_out",
        "pan_left": "pan_left",
        "pan_right": "pan_right",
    }.get(req.camera, "zoom_in")
    scene = Scene(
        id="s1",
        narration="",
        visual_prompt=req.prompt[:1000],
        duration=float(req.duration),
        motion=motion,
        transition="cut",
        keywords=req.prompt[:200],
    )  # type: ignore[arg-type]
    if req.fallback == "animated_image" and req.image_asset_id:
        scene.asset_id = req.image_asset_id
        scene.visual_source = "upload"
        label = "Animated still image (pan/zoom), NOT generative AI video"
    else:
        source = "stock" if req.fallback == "stock" else "ai"
        ctx.progress(5, "AI video unavailable: finding a fallback visual")
        sb, _ = auto_visuals(
            ctx.settings,
            Storyboard(title=req.prompt[:200], scenes=[scene]),
            AutoVisualsOptions(
                source=source,
                media="video" if source == "stock" else "image",
                replace_existing=True,
            ),
            req.aspect,
            progress=lambda f, m: ctx.progress(5 + f * 40, m),
            check=ctx.check,
        )
        scene = sb.scenes[0]
        if not scene.asset_id:
            raise ProviderError(
                f"AI video failed ({reason}) and the {req.fallback} fallback found no visual either"
            )
        a = ctx.assets.get(scene.asset_id)
        if a and a["kind"] == "video":
            label = f"Stock footage ({scene.visual_source}), NOT AI-generated video"
        elif (scene.visual_source or "").startswith("ai"):
            label = "Local AI image animated with pan/zoom, NOT generative AI video"
        else:
            label = f"Still image ({scene.visual_source or 'library'}) animated with pan/zoom, NOT generative AI video"
    ctx.progress(50, "Rendering the fallback clip")
    files, result = render_story(
        ctx,
        StoryRenderRequest(
            mode="image",
            title=req.prompt[:200],
            storyboard=Storyboard(title=req.prompt[:200], scenes=[scene]),
            options=RenderOptions(
                aspect=req.aspect,
                voice=VoiceOptions(provider="none"),
                captions=CaptionOptions(enabled=False),
            ),
        ),
    )
    result.update(
        {
            "kind": "fallback",
            "fallback_used": req.fallback,
            "fallback_reason": reason,
            "label": label,
        }
    )
    return files, result


class Worker:
    def __init__(self, settings: Settings | None = None, worker_id: str | None = None, text_only: bool = False):
        self.s = settings or get_settings()
        self.repo = JobRepo(self.s)
        self.id = (
            worker_id or f"{socket.gethostname()}-{os.getpid()}-{uuid.uuid4().hex[:6]}"
        )
        self.text_only = text_only  # the second lane: never touches the models, the picture or the health file
        self.stop = threading.Event()
        self.current: str | None = None
        self.last_loop = 0.0

    def touch_alive(self) -> None:
        """Write data/worker.alive (read by /api/health, the supervisor and the Compose health check)."""
        if self.text_only:
            return
        try:
            (self.s.data_dir / "worker.alive").write_text(
                f"{time.time()}\n{self.id}\n{self.current or ''}"
            )
        except OSError:
            log.warning("could not write worker.alive", exc_info=True)

    def run_once(self) -> bool:
        """Claim and process one job. Returns True if a job was processed."""
        self.repo.recover_stale(self.s.heartbeat_stale_s)
        job = self.repo.claim_next(self.id, self.text_only)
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
                self.touch_alive()  # the main loop is blocked while a job runs; keep health checks green

        hb = threading.Thread(target=beat, daemon=True)
        hb.start()
        ctx = JobContext(job, self.s, self.repo, stop_event=self.stop)
        log.info(
            "job %s (%s) started attempt %s", job["id"], job["kind"], job["attempts"]
        )
        uid = job.get("studio_user_id")
        token = owner.actor.set(uid)
        try:
            if job["kind"] in storage.HEAVY_KINDS:
                storage.guard(
                    self.s, job["kind"]
                )  # low disk: pause and resume later instead of failing midway
            permitted(self.s, job)
            with heavy.patient(ctx.waiting):
                spent: dict = {}
                counting = gemini.usage.set(spent)
                book = gemini.ledger.set(gemini_quota.Ledger(self.s, int(ctx.params.get("gemini_limit") or 0)))
                try:
                    outputs, result = handle(ctx)
                finally:
                    gemini.usage.reset(counting)
                    gemini.ledger.reset(book)
                if spent:
                    result = (result or {}) | {"gemini_usage": spent}
            self.repo.finish(job["id"], outputs, result)
            shutil.rmtree(ctx.work, ignore_errors=True)  # keep only final outputs
            log.info("job %s done: %s", job["id"], outputs)
        except DubbingPaused:
            shutil.rmtree(ctx.work, ignore_errors=True)
            self.repo.pause(job["id"], self.repo.HOLD_UNTIL, "Paused by user")
        except WorkerShutdown:
            self.repo.requeue(job["id"])
            shutil.rmtree(ctx.work, ignore_errors=True)
            log.info("job %s re-queued because the worker is stopping", job["id"])
        except TimedOut as e:
            self.repo.fail(job["id"], str(e))
        except Cancelled:
            self.repo.fail(job["id"], "Cancelled by user", status="cancelled")
            shutil.rmtree(ctx.dir, ignore_errors=True)
        except QuotaPaused as e:
            from .videogen.quota import fmt_time

            when = fmt_time(self.s, e.resume_at)
            why = (
                "low disk space"
                if getattr(e, "kind", "") == "disk"
                else "free AI quotas are used up"
            )
            self.repo.pause(
                job["id"],
                e.resume_at,
                f"Paused: {why}; resumes automatically about {when}. {e}",
            )
            shutil.rmtree(ctx.work, ignore_errors=True)
            log.info("job %s paused until %s (free quotas used up)", job["id"], when)
        except NeedsOwner as e:
            # realistic video cannot continue without the owner: hold the job (Resume re-checks), never fall back
            self.repo.pause(
                job["id"], self.repo.HOLD_UNTIL, f"On hold — owner decision needed. {e}"
            )
            shutil.rmtree(ctx.work, ignore_errors=True)
            log.info("job %s held for the owner: %s", job["id"], e)
        except (ProviderError, NoRoom, ValueError, ValidationError) as e:
            self.repo.fail(job["id"], str(e))
        except Exception as e:  # noqa: BLE001 - report any failure on the job
            log.exception("job %s failed", job["id"])
            self.repo.fail(job["id"], f"{e}\n\n{traceback.format_exc(limit=3)}")
        finally:
            owner.actor.reset(token)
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

            approvals.tick(
                self.s
            )  # approval expiry/reminders, regenerated versions, publishing results
        except Exception:  # noqa: BLE001
            log.exception("approvals tick failed")
        try:
            from . import scheduler

            scheduler.tick(self.s)
        except Exception:  # noqa: BLE001
            log.exception("scheduler tick failed")
        try:
            from .assistant import production

            production.tick(self.s)  # daily episodes: starts the next step, never waits for one
        except Exception:  # noqa: BLE001
            log.exception("episode production tick failed")
        try:
            from . import supervisor

            if (
                time.time() - getattr(self, "_supervised", 0) >= 300
            ):  # every 5 minutes; a deep DB check once an hour
                self._supervised = time.time()
                deep = time.time() - getattr(self, "_deep_db", 0) >= 3600
                if deep:
                    self._deep_db = time.time()
                supervisor.check(self.s, deep_db=deep)
        except Exception:  # noqa: BLE001
            log.exception("supervisor check failed")
        try:
            from .realvideo import chain

            if (
                time.time() - getattr(self, "_movie_chain", 0) >= 30
            ):  # the movie workflow: one step per production
                self._movie_chain = time.time()
                chain.tick(self.s)
        except Exception:  # noqa: BLE001
            log.exception("movie workflow tick failed")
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

    def agent_once(self) -> None:
        """Master Agent daily workflow (off unless you started it). Has its own thread: its text AI waits for the heavy-AI lock,
        for example during a 20-minute video clip, and publishing must not wait with it.
        """
        try:
            from . import master

            with heavy.patient():
                master.tick(self.s)
        except Exception:  # noqa: BLE001
            log.exception("master agent tick failed")

    def _agent_loop(self, every: float = 10.0) -> None:
        while not self.stop.wait(every):
            self.agent_once()

    def _background_loop(self, every: float = 10.0) -> None:
        while not self.stop.wait(every):
            self.background_once()

    def _text_loop(self) -> None:
        lane = Worker(self.s, f"{self.id}-text", text_only=True)
        lane.stop = self.stop
        while not self.stop.wait(2):
            try:
                while not self.stop.is_set() and lane.run_once():
                    pass
            except Exception:  # noqa: BLE001 - keep the lane alive
                log.exception("text lane error")
                self.stop.wait(5)

    def run_forever(self, poll: float = 1.0) -> None:
        log.info("worker %s started", self.id)
        threading.Thread(
            target=self._background_loop, name="tufu-publisher", daemon=True
        ).start()
        threading.Thread(
            target=self._agent_loop, name="tufu-agent", daemon=True
        ).start()
        if self.s.worker_text_lane:
            threading.Thread(target=self._text_loop, name="tufu-text", daemon=True).start()
        last_cleanup = 0.0
        while not self.stop.is_set():
            self.last_loop = time.time()
            try:
                self.touch_alive()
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
