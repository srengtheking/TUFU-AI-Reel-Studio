"""The movie workflow chain: Master Agent → AI Movie Director → video generation → film editor (finished movie) →
quality inspector → trailer, posters and reels → the owner's Telegram review → publishing (only with a separate
publishing approval).

Each step is an existing job (``real_video``, ``movie_assemble``, ``movie_qc``, ``movie_promo``) or an existing
review request; this module only decides, from stored evidence, which one comes next and starts it. It is called from
the worker's background loop, so it survives restarts and never runs a step twice. A failed job, a failed quality
check or a missing input stops the chain with the reason (the owner continues it); it never skips a step, never
replaces generated video with stills, and never publishes: publishing a movie piece is a separate owner request that
goes through the normal publishing approval (``app/moviestudio/publishing.py``).

Every decision is written to the Master Agent's decision log (agent ``movie_director``), and stops / owner actions
are sent as notifications (in-app + Telegram)."""

from __future__ import annotations

import logging
import time

from ..config import Settings
from ..repository import JobRepo
from . import production

log = logging.getLogger(__name__)

QUALITIES = ("preview", "final")
ACTIVE = ("queued", "running", "paused")
# default options for the steps the chain starts (the same defaults as the Movie Studio panels)
ASSEMBLE = {"music": "auto", "music_volume": 0.22, "ducking": True, "ambience": True, "ambience_volume": 0.6, "titles": True,
            "credits": True}
PROMO = {"trailer_seconds": 30, "reels": 3, "posters": True}


def cfg(pr: dict) -> dict:
    return dict((pr.get("settings") or {}).get("chain") or {})


def _save(settings: Settings, pr: dict, **changes: object) -> dict:
    c = cfg(pr) | changes
    production.save(settings, pr["id"], settings=pr["settings"] | {"chain": c})
    pr["settings"] = pr["settings"] | {"chain": c}
    return c


def configure(settings: Settings, prod_id: str, *, on: bool, quality: str = "preview", actor: str = "owner") -> dict:
    """Switch the automatic chain on or off. Switching on also clears a stop (the owner has looked at the reason)."""
    if quality not in QUALITIES:
        raise ValueError("quality must be preview or final")
    pr = production.get(settings, prod_id)
    if not pr:
        raise ValueError("Production not found")
    seen = {}
    if on:  # a job that was paused or failed before this moment is known to the owner: it must not stop the workflow again
        last = JobRepo(settings).get((cfg(pr).get("jobs") or {}).get(cfg(pr).get("last", ""), ""))
        if last and last["status"] in ("failed", "cancelled"):
            seen[f"seen_{last['id']}"] = True
    c = _save(settings, pr, on=on, quality=quality, stopped="", by=actor, at=time.time(), **seen)
    _decide(settings, pr, "chain_on" if on else "chain_off", f"Automatic workflow {'on' if on else 'off'} ({quality}) by {actor}")
    return c


def _decide(settings: Settings, pr: dict, action: str, summary: str, detail: dict | None = None) -> None:
    try:
        from .. import master

        master.decide(settings, "movie_director", action, summary, {"production_id": pr["id"]} | (detail or {}), item_id=pr["id"])
    except Exception:  # noqa: BLE001 - the audit log never blocks the workflow
        log.exception("could not log the movie director decision")


def _notify(settings: Settings, pr: dict, key: str, level: str, title: str, body: str) -> None:
    try:
        from .. import master

        master.notify(settings, f"movie:{pr['id']}:{key}", level, title, body, "#/director")
    except Exception:  # noqa: BLE001
        log.exception("could not notify")


def _stop(settings: Settings, pr: dict, step: str, reason: str) -> dict:
    c = _save(settings, pr, stopped=reason, stopped_step=step, stopped_at=time.time())
    _decide(settings, pr, "stopped", f"{step}: {reason}")
    _notify(settings, pr, f"stop:{step}:{int(time.time() // 3600)}", "warn", f"Movie workflow stopped at {step}", reason)
    return c


def _movie_busy(settings: Settings, project_id: str) -> str:
    from ..moviestudio import storyboard

    repo = JobRepo(settings)
    for v in storyboard.versions(settings, project_id):
        j = repo.get(v["job_id"]) if v["job_id"] else None
        if j and j["status"] in ACTIVE:
            return j["id"]
    return ""


def _start_job(settings: Settings, pr: dict, step: str, kind: str, params: dict, title: str) -> str:
    from ..moviestudio import storyboard

    pid, version = pr["project_id"], pr["storyboard_version"]
    job = JobRepo(settings).create(kind, {"project_id": pid, "version": version} | params, title=title)
    storyboard.save(settings, pid, version, job_id=job["id"])
    jobs = cfg(pr).get("jobs") or {}
    _save(settings, pr, jobs=jobs | {step: job["id"]}, last=step)
    _decide(settings, pr, step, f"Started {title}", {"job_id": job["id"]})
    return job["id"]


def status(settings: Settings, pr: dict) -> dict:
    """Where the chain stands (read-only): the next step and why it waits."""
    step, why = plan(settings, pr)
    c = cfg(pr)
    return {"on": bool(c.get("on")), "quality": c.get("quality", "preview"), "stopped": c.get("stopped", ""),
            "stopped_step": c.get("stopped_step", ""), "next": step, "why": why, "jobs": c.get("jobs") or {}}


def _prep_plan(settings: Settings, pr: dict) -> tuple[str, str]:
    """A production without a storyboard: screenplay → character sheets → storyboard (drawn) → shot plan."""
    from ..moviestudio import characters, projects, storyboard

    p = projects.get(settings, pr["project_id"])
    if not p:
        return "stop", "the movie project was removed"
    if busy := _movie_busy(settings, pr["project_id"]):
        return "wait", f"storyboard job {busy[:8]} is running"
    sp = projects.screenplay(settings, pr["project_id"])
    if not sp or sp["status"] == "failed":
        return "screenplay", "write the screenplay"
    if sp["status"] != "ready":
        return "wait", f"screenplay v{sp['version']} is {sp['status']}"
    if not sp.get("scenes"):
        return "stop", "the screenplay has no scenes"
    cast = [c for c in characters.list_characters(settings, p["universe"]) if c.get("kind") != "narrator"]
    if (not cast or any(not (c.get("reference") or {}).get("image") for c in cast)) and "refs" not in (cfg(pr).get("jobs") or {}):
        return "refs", "draw the character reference sheets"
    sbs = [v for v in storyboard.versions(settings, pr["project_id"]) if v["screenplay_version"] == sp["version"]]
    if not sbs:
        return "storyboard", "make and draw the storyboard"
    return "plan", f"direct the shots of storyboard v{sbs[0]['version']}"


def plan(settings: Settings, pr: dict) -> tuple[str, str]:
    """(next step, reason). Steps: generate, movie, qc, promo, review, approved; or wait/stop."""
    from ..moviestudio import assembly, projects, review, storyboard

    c = cfg(pr)
    quality = c.get("quality", "preview")
    rkey = assembly.render_key(quality, "real")
    repo = JobRepo(settings)
    for st, jid in (c.get("jobs") or {}).items():
        j = repo.get(jid) if jid else None
        if j and j["status"] in ACTIVE:
            return "wait", f"{st} job {jid[:8]} is {j['status']}"
    if pr.get("job_id"):
        j = repo.get(pr["job_id"])
        if j and j["status"] in ACTIVE:
            return "wait", "shots are being generated"
    if pr["status"] == "preparing":
        return _prep_plan(settings, pr)
    if pr["status"] == "held":
        return "wait", "held: " + str(((pr.get("result") or {}).get("hold") or {}).get("reason") or "needs the owner")
    if pr["status"] != "cut_ready":
        done = sum(sh["status"] in production.DONE_SHOTS for sh in pr["shots"])
        review_n = sum(sh["status"] == "needs_owner_review" for sh in pr["shots"])
        if review_n:
            return "wait", f"{review_n} shot(s) need your review"
        return "generate", f"{done}/{len(pr['shots'])} shots accepted"
    p = projects.get(settings, pr["project_id"])
    sb = storyboard.get(settings, pr["project_id"], pr["storyboard_version"])
    if not p or not sb:
        return "stop", "the movie project or storyboard was removed"
    movie = (sb.get("movie") or {}).get(rkey) or {}
    cut_at = float((pr.get("result") or {}).get("scenes_at") or 0)
    if not movie or float(movie.get("at") or 0) < cut_at:
        return "movie", "finish the movie from the accepted shots" + (" (shots changed since the last cut)" if movie else "")
    qc = movie.get("qc") or {}
    if not qc or float(qc.get("at") or 0) < float(movie.get("at") or 0):
        return "qc", "quality check of the finished movie"
    if qc.get("status") == "fail":
        return "stop", "the movie failed its quality check: " + "; ".join(qc.get("owner_actions") or [])[:300]
    if not movie.get("promo"):
        return "promo", "cut the trailer, posters and reels"
    have = review.state(settings, pr["project_id"], pr["storyboard_version"], rkey)
    todo = [x["piece"] for x in review.pieces(movie) if have.get(x["piece"], {}).get("status") not in (review.WAITING, review.APPROVED)]
    if todo:
        return "review", "send " + ", ".join(todo) + " for your review"
    waiting = [k for k, v in have.items() if v.get("status") == review.WAITING]
    if waiting:
        return "wait", "waiting for your decision on Telegram: " + ", ".join(waiting)
    return "approved", "every piece is approved; publishing needs a separate publishing request and approval"


def advance(settings: Settings, prod_id: str) -> str:
    """Do at most one step for this production. Returns what happened."""
    from ..moviestudio import assembly, projects, review, storyboard

    pr = production.get(settings, prod_id)
    if not pr or not cfg(pr).get("on") or cfg(pr).get("stopped"):
        return "off"
    c = cfg(pr)
    quality = c.get("quality", "preview")
    # a job the chain started that failed stops the chain (no blind retries)
    repo = JobRepo(settings)
    last = c.get("last", "")
    lj = repo.get((c.get("jobs") or {}).get(last, "")) if last else None
    if lj and lj["status"] in ("failed", "cancelled") and not c.get(f"seen_{lj['id']}"):
        _save(settings, pr, **{f"seen_{lj['id']}": True})
        _stop(settings, pr, last, f"the {last} job {lj['status']}: {(lj.get('error') or '')[:300]}")
        return "stopped"
    step, why = plan(settings, pr)
    if step in ("wait", "approved"):
        if step == "approved" and not c.get("announced_approved"):
            _save(settings, pr, announced_approved=True)
            _decide(settings, pr, "approved", why)
        return step
    if step == "stop":
        _stop(settings, pr, "check", why)
        return "stopped"
    title = (projects.get(settings, pr["project_id"]) or {}).get("title") or pr["title"]
    version = pr["storyboard_version"]
    if step in ("screenplay", "refs", "storyboard", "plan"):
        return _prepare(settings, pr, step, title)
    if step == "generate":
        # planned shots to make, or every shot finished but not cut yet (a run with nothing to generate only cuts)
        if any(sh["status"] == "planned" for sh in pr["shots"]) or pr["status"] == "shots_ready":
            if pr["mode"] not in production.GENERATIVE:
                _stop(settings, pr, "generate", "this production mode does not generate video")
                return "stopped"
            job = repo.create("real_video", {"production_id": pr["id"], "quality": quality}, title=f"Real video: {pr['title'][:60]}")
            production.save(settings, pr["id"], job_id=job["id"], status="planned")
            _save(settings, pr, jobs=(c.get("jobs") or {}) | {"generate": job["id"]}, last="generate")
            _decide(settings, pr, "generate", f"Started generating the shots of {title}", {"job_id": job["id"]})
            return "generate"
        return "wait"
    if busy := _movie_busy(settings, pr["project_id"]):
        return f"wait ({busy[:8]})"
    p = projects.get(settings, pr["project_id"])
    sb = storyboard.get(settings, pr["project_id"], version)
    if step == "movie":
        if problems := assembly.check_ready(settings, p, sb, quality, "real"):
            _stop(settings, pr, "movie", "; ".join(problems[:4]))
            return "stopped"
        _start_job(settings, pr, "movie", "movie_assemble", {"quality": quality, "source": "real"} | ASSEMBLE,
                   f"Movie ({quality}, AI video) v{version}: {title}")
    elif step == "qc":
        _start_job(settings, pr, "qc", "movie_qc", {"quality": quality, "source": "real", "repair": True}, f"Movie QC ({quality}) v{version}: {title}")
    elif step == "promo":
        _start_job(settings, pr, "promo", "movie_promo", {"quality": quality, "source": "real"} | PROMO,
                   f"Trailer and reels ({quality}) v{version}: {title}")
    elif step == "review":
        rkey = assembly.render_key(quality, "real")
        movie = ((sb.get("movie") or {}).get(rkey)) or {}
        have = review.state(settings, pr["project_id"], version, rkey)
        names = [x["piece"] for x in review.pieces(movie) if have.get(x["piece"], {}).get("status") not in (review.WAITING, review.APPROVED)]
        try:
            out = review.request(settings, pr["project_id"], version, rkey, names, actor="movie_director")
        except Exception as e:  # noqa: BLE001 - ApprovalError (QC, missing file)
            _stop(settings, pr, "review", str(e)[:300])
            return "stopped"
        _save(settings, pr, last="review", sent_at=time.time())
        _decide(settings, pr, "review", f"Sent {', '.join(names)} of {title} for the owner's review", {"telegram": out["telegram"]})
        _notify(settings, pr, f"review:{int(time.time())}", "info", f"{title}: ready for your review",
                f"{len(names)} piece(s) sent" + (" to Telegram" if out["telegram"] else "; open AI Movie Director"))
    return step


def _prepare(settings: Settings, pr: dict, step: str, title: str) -> str:
    from ..moviestudio import characters, projects, storyboard
    from . import moviedirector

    repo = JobRepo(settings)
    p = projects.get(settings, pr["project_id"]) or {}
    jobs = cfg(pr).get("jobs") or {}
    if step == "screenplay":
        if "screenplay" in jobs:  # written once already and it failed: the owner looks at it
            return _stop(settings, pr, "screenplay", "the screenplay could not be written; see Movie Studio") and "stopped"
        v = projects.new_screenplay(settings, p["id"])
        job = repo.create("screenplay", {"project_id": p["id"], "version": v}, title=f"Screenplay: {title}")
        projects.set_job(settings, p["id"], v, job["id"])
        _save(settings, pr, jobs=jobs | {"screenplay": job["id"]}, last="screenplay")
        _decide(settings, pr, "screenplay", f"Started writing the screenplay of {title}", {"job_id": job["id"]})
    elif step == "refs":
        characters.sync(settings, p["universe"], p["lang"], p["style"])
        job = repo.create("character_refs", {"universe": p["universe"], "project_id": p["id"]}, title=f"Character sheets: {title}")
        _save(settings, pr, jobs=jobs | {"refs": job["id"]}, last="refs")
        _decide(settings, pr, "refs", f"Started the character reference sheets of {title}", {"job_id": job["id"]})
    elif step == "storyboard":
        try:
            sb = storyboard.create(settings, p["id"], pr["settings"].get("aspect", "9:16"))
        except ValueError as e:
            _stop(settings, pr, "storyboard", str(e))
            return "stopped"
        prq = pr | {"storyboard_version": sb["version"]}
        _start_job(settings, prq, "storyboard", "storyboard", {}, f"Storyboard v{sb['version']}: {title}")
    elif step == "plan":
        sp = projects.screenplay(settings, p["id"]) or {}
        v = next(x["version"] for x in storyboard.versions(settings, p["id"]) if x["screenplay_version"] == sp.get("version"))
        d = pr["settings"]["director"]
        try:
            production.plan_from_storyboard(settings, pr["id"], v)
            moviedirector.direct(settings, pr["id"], d.get("genre") or "", d.get("mode") or "auto")
        except ValueError as e:
            _stop(settings, pr, "plan", str(e))
            return "stopped"
        fresh = production.get(settings, pr["id"]) or pr
        production.save(settings, pr["id"], title=f"{pr['title']} (v{v})")
        n = len(fresh["shots"])
        _decide(settings, pr, "plan", f"Directed {n} shots of storyboard v{v} ({fresh['settings']['director']['genre_label']})")
        if cfg(fresh).get("hold_after_plan"):
            _save(settings, fresh, on=False, prepare=False)
            _notify(settings, fresh, "planned", "info", f"{title}: the directed plan is ready",
                    f"{n} shots. Review the plan, then press Start or switch the automatic workflow on.")
        else:
            _save(settings, fresh, prepare=False)
    return step


def tick(settings: Settings) -> dict:
    """Advance every directed production whose automatic workflow is on (one step each)."""
    out: dict = {}
    for pr in production.list_all(settings, 100):
        if (pr.get("settings") or {}).get("director") and cfg(pr).get("on") and not cfg(pr).get("stopped"):
            try:
                out[pr["id"]] = advance(settings, pr["id"])
            except Exception as e:  # noqa: BLE001 - one production never blocks the others
                log.exception("movie workflow step failed for %s", pr["id"])
                pr = production.get(settings, pr["id"]) or pr
                _stop(settings, pr, "error", str(e)[:300])
                out[pr["id"]] = "stopped"
    return out
