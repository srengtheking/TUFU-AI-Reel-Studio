"""What fits into a day on this PC, learned from finished work.

Video time is not proportional to length (a 2-second shot takes 8 minutes, a 5-second shot 15 to 17), so a shot is compared only with finished
shots of about the same length from the same kind of provider. Without such a shot the starting value below is used and labelled "starting
value". Your own checking time counts too: for reels it is the real limit."""

from __future__ import annotations

import json
import math
from statistics import median

from .config import Settings
from .db import session

# Measured 2026-12-16 on the owner's PC (RTX 2050 4 GB, 16 GB RAM), docs/PRODUCTION_ACCEPTANCE.md. Minutes.
START_SHOT = ((2.0, 8.0), (5.0, 16.0))  # (clip seconds, minutes) with the local Wan 2.1 1.3B
START = {"auto": 3.0, "screenplay": 8.0, "character_refs": 2.5, "storyboard": 7.0, "sound_design": 1.5, "movie_assemble": 1.0,
         "movie_promo": 0.7, "movie_qc": 0.3, "scene_render": 1.5}
REVIEW_MIN = {"reel": 4.0, "shot": 1.5, "film": 10.0}  # watching and deciding
TRIES = 1.3  # tries per accepted shot until there are enough of your own
DISK_GB = {"reel": 0.05, "shot": 0.02, "film": 0.4}
MIN_SAMPLES = 3


def _job_minutes(settings: Settings) -> dict[str, list[float]]:
    out: dict[str, list[float]] = {}
    with session(settings) as c:
        for r in c.execute("SELECT kind, finished_at - started_at AS s FROM jobs WHERE status='done' AND started_at IS NOT NULL AND finished_at IS NOT NULL "
                           "ORDER BY finished_at DESC LIMIT 400"):
            if r["s"] and r["s"] > 5:  # below: answered from the cache
                out.setdefault(r["kind"], []).append(r["s"] / 60)
    return {k: v[:20] for k, v in out.items()}


def _shots(settings: Settings) -> tuple[list[tuple[float, float]], float | None]:
    """((clip seconds, minutes) of local shots, tries per accepted shot)."""
    done, tries, accepted = [], 0, 0
    with session(settings) as c:
        rows = c.execute("SELECT shots FROM real_productions ORDER BY created_at DESC LIMIT 60").fetchall()
    for r in rows:
        for sh in json.loads(r["shots"] or "[]"):
            local = [a for a in sh.get("attempts") or [] if a.get("provider") == "comfyui"]
            done += [(float(a["duration"]), a["took_s"] / 60) for a in local if a.get("took_s") and a.get("duration")]
            if local and sh.get("accepted"):
                tries, accepted = tries + len(local), accepted + 1
    return done[:60], round(tries / accepted, 2) if accepted >= MIN_SAMPLES else None


def shot_minutes(settings: Settings, seconds: float) -> dict:
    samples = [m for s, m in _shots(settings)[0] if abs(s - seconds) <= 0.6]
    if len(samples) >= MIN_SAMPLES:
        return {"minutes": round(median(samples), 1), "basis": "measured", "samples": len(samples)}
    (s0, m0), (s1, m1) = START_SHOT
    m = m0 + (m1 - m0) * (min(max(seconds, s0), s1) - s0) / (s1 - s0)
    return {"minutes": round(m, 1), "basis": "starting value", "samples": len(samples)}


def step_minutes(settings: Settings, kind: str, jobs: dict[str, list[float]] | None = None) -> dict:
    v = (jobs if jobs is not None else _job_minutes(settings)).get(kind, [])
    if len(v) >= MIN_SAMPLES:
        return {"minutes": round(median(v), 1), "basis": "measured", "samples": len(v)}
    return {"minutes": START.get(kind, 2.0), "basis": "starting value", "samples": len(v)}


def film(settings: Settings, seconds: float, clip_seconds: float = 5.0) -> dict:
    """One AI film with ``seconds`` of generated scenes."""
    n = max(1, math.ceil(seconds / clip_seconds))
    shot, jobs = shot_minutes(settings, clip_seconds), _job_minutes(settings)
    tries = _shots(settings)[1] or TRIES
    steps = {k: step_minutes(settings, k, jobs) for k in ("screenplay", "character_refs", "storyboard", "sound_design", "movie_assemble", "movie_qc", "movie_promo")}
    video = n * shot["minutes"] * tries
    other = sum(s["minutes"] for s in steps.values())
    return {"kind": "film", "shots": n, "seconds": seconds, "clip_seconds": clip_seconds, "tries_per_shot": tries, "shot": shot, "steps": steps,
            "video_minutes": round(video), "other_minutes": round(other), "pc_minutes": round(video + other),
            "review_minutes": round(REVIEW_MIN["film"] + n * REVIEW_MIN["shot"]), "disk_gb": round(DISK_GB["film"] + n * tries * DISK_GB["shot"], 2)}


def reel(settings: Settings) -> dict:
    s = step_minutes(settings, "auto")
    return {"kind": "reel", "pc_minutes": s["minutes"], "basis": s["basis"], "samples": s["samples"], "review_minutes": REVIEW_MIN["reel"],
            "disk_gb": DISK_GB["reel"]}


def day(settings: Settings, reels: int = 3, films: int = 0, film_seconds: float = 15.0, clip_seconds: float = 5.0, hours: float = 10.0,
        review_minutes: float = 45.0) -> dict:
    """Does this fit? One heavy model runs at a time, so the times add up."""
    r, f = reel(settings), film(settings, film_seconds, clip_seconds)
    pc = reels * r["pc_minutes"] + films * f["pc_minutes"]
    you = reels * r["review_minutes"] + films * f["review_minutes"]
    disk = reels * r["disk_gb"] + films * f["disk_gb"]
    import shutil

    free = shutil.disk_usage(settings.data_dir).free / 1e9
    why = []
    if pc > hours * 60:
        why.append(f"the PC needs {pc / 60:.1f} h and has {hours:g} h")
    if you > review_minutes:
        why.append(f"your checking needs {you:.0f} min and you planned {review_minutes:g} min")
    if films * f["shots"] * f["tries_per_shot"] > settings.video_daily_limit > 0:
        why.append(f"{math.ceil(films * f['shots'] * f['tries_per_shot'])} video generations are more than VIDEO_DAILY_LIMIT={settings.video_daily_limit}")
    if settings.daily_video_limit and reels > settings.daily_video_limit:
        why.append(f"{reels} reels are more than DAILY_VIDEO_LIMIT={settings.daily_video_limit}")
    if free - disk < settings.min_free_disk_gb:
        why.append(f"only {free:.0f} GB are free on the disk")
    most = hours * 60 - reels * r["pc_minutes"]
    return {"fits": not why, "problems": why, "pc_minutes": round(pc), "review_minutes": round(you), "disk_gb": round(disk, 2), "disk_free_gb": round(free, 1),
            "reel": r, "film": f, "films_possible": max(0, int(most // f["pc_minutes"])) if most > 0 else 0,
            "note": "Estimates from finished work on this PC. 'starting value' = not enough finished work yet."}
