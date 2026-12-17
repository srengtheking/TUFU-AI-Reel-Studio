"""Generative AI video: provider registry, free-only policy, quotas, cache and the generation loop.

Safety rules enforced here (not in the UI):
* FREE_ONLY (default) refuses every model whose cost class is not ``free`` (no trials, promotional credits or
  paid tiers);
* free providers with a published allowance (e.g. Hugging Face ZeroGPU minutes) are tracked locally; a provider
  whose allowance is used up is skipped, and when every permitted provider is out of quota the job pauses
  (QuotaPaused) until the earliest reset instead of failing;
* with FREE_ONLY off, a paid request also needs ``approve_cost`` from the user, a known estimate and enough
  room in DAILY_AI_BUDGET_USD (default 0 = nothing paid ever runs);
* VIDEO_DAILY_LIMIT caps requests per provider per day (app time zone) to protect free quotas;
* identical requests are served from the cache (no second API call);
* a job that is interrupted after submitting resumes polling the same remote task instead of paying /
  spending quota twice.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import time
import uuid
from collections.abc import Callable
from contextlib import nullcontext
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from .. import vault
from ..config import Settings
from ..db import immediate, session
from ..providers import ProviderError
from . import quota
from .base import FREE, FREE_TRIAL, PAID, UNKNOWN, ModelInfo, NotSent, ProviderBusy, QuotaExhausted, VideoProvider, VideoRequest
from .comfyui_video import ComfyUIVideo
from .hfspace import HFSpaceVideo
from .kaggle_nb import KaggleVideo

# Cloud adapters (Zhipu CogVideoX-Flash, Agnes) were removed at the user's request on 2026-12-06.
# Auto order: the user's own ComfyUI server (no quota), free Hugging Face ZeroGPU Spaces, then Kaggle notebooks
# (slowest: the model downloads on every run).
PROVIDERS: dict[str, type[VideoProvider]] = {"comfyui": ComfyUIVideo, "hfspace": HFSpaceVideo, "kaggle": KaggleVideo}
COST_RANK = {FREE: 0, FREE_TRIAL: 1, PAID: 2, UNKNOWN: 3}
# Provider busy at submit (429/503, queue full): resubmit with backoff for up to this long
BUSY_WAIT_S = 15 * 60
BUSY_DELAYS = (20, 40, 60, 120)

__all__ = ["PROVIDERS", "VideoRequest", "PolicyError", "QuotaPaused", "status", "choose", "generate", "policy", "today"]


class PolicyError(ProviderError):
    """Refused before any API call (free-only, budget, daily limit, disabled provider, used-up free quota)."""


class QuotaPaused(PolicyError):
    """Every permitted free provider is out of quota: pause the job until ``resume_at`` (epoch seconds)."""

    def __init__(self, msg: str, resume_at: float):
        super().__init__(msg)
        self.resume_at = resume_at


def provider(settings: Settings, name: str) -> VideoProvider:
    cls = PROVIDERS.get(name)
    if not cls:
        raise ProviderError(f"Unknown video provider '{name}'")
    return cls(settings)


def today(settings: Settings) -> str:
    try:
        tz = ZoneInfo(settings.app_timezone)
    except Exception:  # noqa: BLE001 - bad tz name: fall back to UTC rather than crash
        tz = ZoneInfo("UTC")
    return datetime.now(tz).strftime("%Y-%m-%d")


# ------------------------------------------------------------------ provider state / usage
def enabled(settings: Settings, name: str) -> bool:
    with session(settings) as c:
        row = c.execute("SELECT enabled FROM provider_state WHERE provider=?", (name,)).fetchone()
    return bool(row["enabled"]) if row else True


def set_enabled(settings: Settings, name: str, on: bool) -> None:
    provider(settings, name)
    with session(settings) as c:
        c.execute("INSERT INTO provider_state (provider, enabled) VALUES (?, ?) "
                  "ON CONFLICT(provider) DO UPDATE SET enabled=excluded.enabled", (name, 1 if on else 0))


def _state(settings: Settings, name: str) -> dict:
    with session(settings) as c:
        row = c.execute("SELECT * FROM provider_state WHERE provider=?", (name,)).fetchone()
    return dict(row) if row else {"enabled": 1, "last_ok_at": None, "last_error": "", "last_error_at": None}


def _mark(settings: Settings, name: str, *, ok: bool, error: str = "") -> None:
    now = time.time()
    with session(settings) as c:
        c.execute("INSERT OR IGNORE INTO provider_state (provider, enabled) VALUES (?, 1)", (name,))
        if ok:
            c.execute("UPDATE provider_state SET last_ok_at=? WHERE provider=?", (now, name))
        else:
            c.execute("UPDATE provider_state SET last_error=?, last_error_at=? WHERE provider=?",
                      (vault.redact(settings, error)[:500], now, name))


def tomorrow(settings: Settings) -> float:
    """Just after the next midnight in the studio's time zone, when the daily counters start again."""
    try:
        tz = ZoneInfo(settings.app_timezone)
    except Exception:  # noqa: BLE001
        tz = ZoneInfo("UTC")
    now = datetime.now(tz)
    return (now.replace(hour=0, minute=1, second=0, microsecond=0) + timedelta(days=1)).timestamp()


def usage(settings: Settings, name: str, day: str | None = None) -> dict:
    with session(settings) as c:
        row = c.execute("SELECT requests, cost_usd FROM provider_usage WHERE provider=? AND day=?",
                        (name, day or today(settings))).fetchone()
    return {"requests": row["requests"] if row else 0, "cost_usd": row["cost_usd"] if row else 0.0}


def spent_today(settings: Settings) -> float:
    with session(settings) as c:
        return float(c.execute("SELECT COALESCE(SUM(cost_usd), 0) FROM provider_usage WHERE day=?",
                               (today(settings),)).fetchone()[0])


def _reserve(settings: Settings, name: str, cost: float) -> str:
    """Count a request before it is sent (atomic), so concurrent jobs cannot exceed the limits. Returns the day counted."""
    day = today(settings)
    with session(settings) as c, immediate(c):
        row = c.execute("SELECT requests FROM provider_usage WHERE provider=? AND day=?", (name, day)).fetchone()
        n = row["requests"] if row else 0
        if settings.video_daily_limit and n >= settings.video_daily_limit:
            err = PolicyError(f"Daily AI video limit reached for {name} ({n}/{settings.video_daily_limit}, VIDEO_DAILY_LIMIT). "
                              "Try again tomorrow or raise the limit.")
            err.reset_at = tomorrow(settings)  # type: ignore[attr-defined]  # a job pauses until then and goes on by itself
            raise err
        if cost > 0:
            spent = float(c.execute("SELECT COALESCE(SUM(cost_usd), 0) FROM provider_usage WHERE day=?", (day,)).fetchone()[0])
            if spent + cost > settings.daily_ai_budget_usd + 1e-9:
                raise PolicyError(f"Daily AI budget exceeded: ${spent:.2f} spent + ${cost:.2f} > DAILY_AI_BUDGET_USD "
                                  f"${settings.daily_ai_budget_usd:.2f}")
        c.execute("INSERT INTO provider_usage (provider, day, requests, cost_usd) VALUES (?, ?, 1, ?) "
                  "ON CONFLICT(provider, day) DO UPDATE SET requests=requests+1, cost_usd=cost_usd+excluded.cost_usd",
                  (name, day, cost))
    return day


def _unreserve(settings: Settings, name: str, day: str, cost: float) -> None:
    """Give back a reservation whose request never reached the provider."""
    with session(settings) as c:
        c.execute("UPDATE provider_usage SET requests=MAX(0, requests-1), cost_usd=MAX(0, cost_usd-?) WHERE provider=? AND day=?",
                  (cost, name, day))


# ------------------------------------------------------------------ policy
def policy(settings: Settings, prov: VideoProvider, m: ModelInfo, req: VideoRequest, approve_cost: bool) -> float:
    """Raise PolicyError if this request must not be sent. Returns the cost estimate (USD)."""
    if not settings.video_generation_enabled:
        raise PolicyError("AI video generation is disabled (VIDEO_GENERATION_ENABLED=false)")
    if not enabled(settings, prov.name):
        raise PolicyError(f"{prov.label} is disabled on the AI Providers page")
    ok, why = prov.configured()
    if not ok:
        raise PolicyError(why)
    if req.mode not in m.modes:
        what = {"image": "image-to-video", "reference": "a character reference picture"}.get(req.mode, "text-to-video")
        raise PolicyError(f"{m.label} does not support {what}. {m.image_note}".strip())
    est = prov.estimate_usd(dataclasses.replace(req, model=m.id))
    if m.cost_class == FREE:
        quota.check(settings, prov.name, prov.label, prov.quota())
        return 0.0
    if m.cost_class == FREE_TRIAL and settings.free_only:
        raise PolicyError(f"{m.label} is a trial / promotional offer, not a permanent free tier. FREE_ONLY=true blocks it; "
                          "nothing was sent.")
    if m.cost_class == FREE_TRIAL:
        return 0.0
    if settings.free_only:
        raise PolicyError(f"{m.label} is not free ({m.price_note or 'pricing unverified'}). FREE_ONLY=true blocks it; "
                          "nothing was sent.")
    if m.cost_class == UNKNOWN or est is None:
        raise PolicyError(f"{m.label}: the cost cannot be estimated, so it is not sent automatically.")
    if not approve_cost:
        raise PolicyError(f"{m.label} costs about ${est:.3f}. Approve the cost explicitly to send it.")
    return est


def describe_model(m: ModelInfo) -> dict:
    return {"id": m.id, "label": m.label, "cost_class": m.cost_class, "modes": m.modes, "aspects": m.aspects,
            "durations": m.durations, "resolutions": m.resolutions, "supports_seed": m.supports_seed,
            "supports_negative": m.supports_negative, "price_note": m.price_note, "image_note": m.image_note,
            "usd_per_second": m.usd_per_second}


def status(settings: Settings) -> list[dict]:
    out = []
    for name in PROVIDERS:
        p = provider(settings, name)
        ok, why = p.configured()
        st = _state(settings, name)
        models = [describe_model(m) for m in p.models()]
        allowed = [m["id"] for m in models if m["cost_class"] == FREE or not settings.free_only]
        q = p.quota()
        out.append({
            "name": name, "label": p.label, "docs_url": p.docs_url, "configured": ok, "reason": why,
            "key_name": p.key_name, "key_source": vault.source(settings, p.key_name) if p.key_name else "",
            "enabled": bool(st["enabled"]), "models": models, "allowed_models": allowed,
            "usage_today": usage(settings, name), "daily_limit": settings.video_daily_limit,
            "last_ok_at": st.get("last_ok_at"), "last_error": st.get("last_error") or "",
            "last_error_at": st.get("last_error_at"), "license": p.license_note,
            "quota": (q.label if q else "No published free allowance; the studio counts requests per day (VIDEO_DAILY_LIMIT)."),
            "quota_state": quota.state(settings, name, q), "kind": getattr(p, "kind", "api"),
            "local_only": getattr(p, "local_only", False),
            "ready": ok and bool(st["enabled"]) and bool(allowed) and settings.video_generation_enabled,
        })
    return out


def choose(settings: Settings, req: VideoRequest, name: str = "auto", model: str = "",
           approve_cost: bool = False) -> list[tuple[VideoProvider, ModelInfo]]:
    """Candidates in priority order that pass the policy; raises PolicyError with every reason if none do."""
    if name != "auto" and name not in PROVIDERS:
        raise PolicyError(f"Unknown or removed AI video provider '{name}'. Available: {', '.join(PROVIDERS) or 'none'}")
    names = list(PROVIDERS) if name == "auto" else [name]
    if name == "auto" and settings.video_provider in PROVIDERS:
        names.remove(settings.video_provider)
        names.insert(0, settings.video_provider)
    cands, reasons, resets = [], [], []
    for n in names:
        p = provider(settings, n)
        for m in p.models():
            if model and m.id != model:
                continue
            if req.aspect not in m.aspects:
                reasons.append(f"{m.label}: aspect {req.aspect} not supported")
                continue
            try:
                policy(settings, p, m, req, approve_cost)
            except PolicyError as e:
                reasons.append(str(e))
                if getattr(e, "reset_at", None):
                    resets.append(e.reset_at)  # type: ignore[attr-defined]
                continue
            cands.append((p, m))
    if not cands and resets:
        when = min(resets)
        raise QuotaPaused("All permitted free AI video quotas are used up until about "
                          f"{quota.fmt_time(settings, when)}. " + " | ".join(dict.fromkeys(reasons))[:1200], when)
    if not cands:
        raise PolicyError("No AI video provider can take this request: " + " | ".join(dict.fromkeys(reasons))[:1500])
    if name == "auto":
        pref = {n: i for i, n in enumerate(names)}
        cands.sort(key=lambda pm: (COST_RANK[pm[1].cost_class], pref[pm[0].name]))
    return cands


# ------------------------------------------------------------------ generation
def cache_key(prov: str, model: str, req: VideoRequest) -> str:
    raw = json.dumps({"p": prov, "m": model, "r": req.cache_dict()}, sort_keys=True)
    return hashlib.sha256(raw.encode()).hexdigest()


def _row(settings: Settings, sql: str, args: tuple) -> dict | None:
    with session(settings) as c:
        r = c.execute(sql, args).fetchone()
    return dict(r) if r else None


def _update(settings: Settings, gid: str, **fields) -> None:
    fields["updated_at"] = time.time()
    cols = ", ".join(f"{k}=?" for k in fields)
    with session(settings) as c:
        c.execute(f"UPDATE video_generations SET {cols} WHERE id=?", (*fields.values(), gid))


def list_generations(settings: Settings, limit: int = 50) -> list[dict]:
    with session(settings) as c:
        rows = c.execute("SELECT * FROM video_generations ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) | {"params": json.loads(r["params"] or "{}")} for r in rows]


def generate(
    settings: Settings,
    req: VideoRequest,
    work: Path,
    *,
    provider_name: str = "auto",
    model: str = "",
    approve_cost: bool = False,
    job_id: str | None = None,
    progress: Callable[[float, str], None] | None = None,
    check: Callable[[], None] | None = None,
    poll_interval: float = 5.0,
    timeout_s: float | None = None,
    busy_wait_s: float = BUSY_WAIT_S,
) -> tuple[dict, dict]:
    """Generate (or reuse) one AI video clip and store it in the media library. Returns (asset, info)."""
    from ..repository import AssetRepo

    prog = progress or (lambda f, m: None)
    assets = AssetRepo(settings)

    # 1. resume a task this job already submitted (worker restart) instead of submitting again
    if job_id:
        prev = _row(settings, "SELECT * FROM video_generations WHERE job_id=? AND status IN ('submitted','running') "
                    "AND remote_id!='' ORDER BY created_at DESC LIMIT 1", (job_id,))
        if prev and prev["provider"] in PROVIDERS:
            p = provider(settings, prev["provider"])
            if p.resumable:
                prog(0.1, f"Resuming {p.label} task {prev['remote_id']}")
                with _local_turn(settings, p, check):
                    return _wait_and_store(settings, p, prev, work, prog, check, poll_interval, timeout_s or p.timeout_s(), assets)
            # live session tasks (e.g. a Gradio queue job) do not survive a restart: submit again
            _update(settings, prev["id"], status="failed", error="Interrupted by a restart; submitted again", finished_at=time.time())

    notes: list[str] = []
    resets: list[float] = []
    sent = False  # did any provider really get the request?
    down: set[str] = set()  # providers that could not be reached: do not try their other models
    for p, m in choose(settings, req, provider_name, model, approve_cost):
        if p.name in down:
            continue
        key = cache_key(p.name, m.id, req)
        hit = _row(settings, "SELECT * FROM video_generations WHERE cache_key=? AND status='succeeded' AND asset_id IS NOT NULL "
                   "ORDER BY finished_at DESC LIMIT 1", (key,))
        if hit and assets.get(hit["asset_id"]):
            prog(1.0, "Reused an identical earlier generation (no API call)")
            return assets.get(hit["asset_id"]), {"generation_id": hit["id"], "provider": p.name, "model": m.id,
                                                 "cached": True, "cost_usd": 0.0, "notes": notes}
        with _local_turn(settings, p, check):
            est = policy(settings, p, m, req, approve_cost)
            gid = uuid.uuid4().hex
            now = time.time()
            with session(settings) as c:
                c.execute("INSERT INTO video_generations (id, job_id, provider, model, mode, prompt, params, source_asset_id, cache_key, "
                          "status, cost_usd_est, license, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?, 'pending', ?, ?, ?, ?)",
                          (gid, job_id, p.name, m.id, req.mode, req.prompt, json.dumps(req.cache_dict()), None, key, est,
                           p.license_note, now, now))
            day = ""
            try:
                est = policy(settings, p, m, req, approve_cost)  # again: an earlier attempt may have used up the quota
                day = _reserve(settings, p.name, est)
                prog(0.02, f"Submitting to {p.label} ({m.label})")
                req.model = m.id
                remote = _submit_with_retry(p, req, prog, check, busy_wait_s)
            except ProviderError as e:
                refused = isinstance(e, (PolicyError, NotSent))
                sent = sent or not refused
                if isinstance(e, NotSent):
                    _unreserve(settings, p.name, day, est)
                    if e.unreachable:
                        down.add(p.name)
                if isinstance(e, QuotaExhausted):
                    resets.append(quota.mark_exhausted(settings, p.name, e.reset_at, str(e), p.quota()))
                elif getattr(e, "reset_at", None):
                    resets.append(e.reset_at)  # type: ignore[attr-defined]
                msg = vault.redact(settings, str(e))
                _update(settings, gid, status="failed", error=msg, finished_at=time.time())
                if not isinstance(e, PolicyError):
                    _mark(settings, p.name, ok=False, error=msg)
                notes.append(f"{p.label}: {msg}")
                if isinstance(e, NotSent) and not e.unreachable and not model:
                    continue  # model files missing: another model of this provider may be installed
                if provider_name != "auto":
                    if resets:
                        raise QuotaPaused(f"{p.label}: free quota used up. {msg}", resets[-1]) from e
                    raise (PolicyError if refused else ProviderError)(msg) from e
                continue  # auto mode: try the next verified provider (nothing was generated or charged)
            _update(settings, gid, status="running", remote_id=remote, cost_usd=est)
            row = _row(settings, "SELECT * FROM video_generations WHERE id=?", (gid,))
            try:
                asset, info = _wait_and_store(settings, p, row, work, prog, check, poll_interval, timeout_s or p.timeout_s(), assets)  # type: ignore[arg-type]
            except QuotaExhausted as e:
                resets.append(quota.mark_exhausted(settings, p.name, e.reset_at, str(e), p.quota()))
                notes.append(f"{p.label}: {vault.redact(settings, str(e))}")
                if provider_name != "auto":
                    raise QuotaPaused(f"{p.label}: free quota used up. {e}", resets[-1]) from e
                continue
            info["notes"] = notes + info.get("notes", [])
            return asset, info
    if resets:
        when = min(resets)
        raise QuotaPaused("All permitted free AI video quotas are used up until about "
                          f"{quota.fmt_time(settings, when)}. " + " | ".join(notes)[:1200], when)
    # nothing was sent anywhere: a refusal, so callers stop instead of repeating it for every shot
    raise (ProviderError if sent else PolicyError)("Every AI video provider failed: " + " | ".join(notes))


def _local_turn(settings: Settings, p: VideoProvider, check):  # type: ignore[no-untyped-def]
    """A clip made by ComfyUI on this PC is a heavy AI task like any other; an online provider uses nothing here."""
    from ..heavy import heavy
    from ..providers import comfyui

    if p.name == "comfyui" and comfyui.is_local(settings):
        return heavy(settings, "ComfyUI video clip", check=check, uses="comfyui")
    return nullcontext()


def _submit_with_retry(p: VideoProvider, req: VideoRequest, prog, check, busy_wait_s: float) -> str:
    """Submit; while the provider says it is busy (nothing started), wait with backoff and resubmit. Cancellable."""
    t0 = time.monotonic()
    n = 0
    while True:
        try:
            return p.submit(req)
        except ProviderBusy as e:
            delay = BUSY_DELAYS[min(n, len(BUSY_DELAYS) - 1)]
            if time.monotonic() - t0 + delay > busy_wait_s:
                raise ProviderError(f"{p.label} stayed busy for {busy_wait_s / 60:.0f} min: {e}") from e
            n += 1
            prog(0.02, f"{p.label} is busy ({str(e)[:100]}); retry {n} in {delay} s")
            waited = 0.0
            while waited < delay:
                if check:
                    check()
                step = min(5.0, delay - waited)
                time.sleep(step)
                waited += step


def _wait_and_store(settings: Settings, p: VideoProvider, row: dict, work: Path, prog, check, poll_interval: float,
                    timeout_s: float, assets) -> tuple[dict, dict]:
    t0 = time.monotonic()
    try:
        return _wait_and_store_inner(settings, p, row, work, prog, check, poll_interval, timeout_s, assets, t0)
    finally:
        # wall-clock time of the remote run is an upper bound of the free GPU time it used
        quota.consume(settings, p.name, p.quota(), time.monotonic() - t0)


def _ensure_mp4(settings: Settings, path: Path, check) -> None:  # type: ignore[no-untyped-def]
    """Providers may return WebM/VP9 (ComfyUI templates do); the library and downloads need a real H.264 MP4."""
    from ..media.ffmpeg import FFmpegError, is_h264_mp4, to_h264_mp4

    try:
        if is_h264_mp4(path):
            return
    except FFmpegError:
        return  # unreadable file: the upload validation rejects it with a clear message
    tmp = path.with_suffix(".h264.mp4")
    try:
        to_h264_mp4(path, tmp, threads=settings.ffmpeg_threads, check=check)
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def _wait_and_store_inner(settings: Settings, p: VideoProvider, row: dict, work: Path, prog, check, poll_interval: float,
                          timeout_s: float, assets, t0: float) -> tuple[dict, dict]:
    from ..assets import ingest_file
    from ..media.ffmpeg import Cancelled, FFmpegError

    gid, remote, model = row["id"], row["remote_id"], row["model"]
    created = row.get("created_at") or time.time()
    last_err = ""
    while True:
        try:
            if check:
                check()
        except Cancelled:
            p.cancel(remote)
            _update(settings, gid, status="cancelled", error="Cancelled by user", finished_at=time.time())
            raise
        try:
            st = p.poll(remote, model)
        except QuotaExhausted as e:
            _update(settings, gid, status="failed", error=vault.redact(settings, str(e)), finished_at=time.time())
            raise
        if st.state == "succeeded":
            break
        if st.state == "failed":
            msg = vault.redact(settings, st.error or "generation failed")
            _update(settings, gid, status="failed", error=msg, finished_at=time.time())
            _mark(settings, p.name, ok=False, error=msg)
            raise ProviderError(msg)
        last_err = st.error or last_err
        elapsed = time.monotonic() - t0
        if elapsed > timeout_s:
            msg = f"{p.label} did not finish within {timeout_s / 60:.0f} min (task {remote})"
            _update(settings, gid, status="failed", error=msg, finished_at=time.time())
            raise ProviderError(msg)
        frac = st.progress if st.progress is not None else min(0.9, (time.time() - created) / 240)
        prog(0.05 + 0.8 * frac, f"{p.label}: {st.state}" + (f" ({int(frac * 100)}%)" if st.progress is not None else "")
             + (f" - {last_err[:80]}" if last_err and st.error else ""))
        time.sleep(poll_interval)
    prog(0.88, "Downloading the generated video")
    work.mkdir(parents=True, exist_ok=True)
    dest = work / f"aivideo-{gid}.mp4"
    try:
        p.fetch(st, dest, check=check)
        _ensure_mp4(settings, dest, check)
        asset = assets.find_by_origin(f"aivideo:{p.name}:{remote}") or ingest_file(
            dest, settings, original_name=f"ai-video-{p.name}-{gid[:8]}.mp4",
            source=f"AI video: {p.label} ({model})", license=p.license_note, origin=f"aivideo:{p.name}:{remote}",
            attribution=f"AI-generated video, {p.label} ({model})", tags=(row.get("prompt") or "")[:300], expect={"video"})
    except Cancelled:
        _update(settings, gid, status="cancelled", error="Cancelled by user", finished_at=time.time())
        raise
    except FFmpegError as e:
        msg = f"The generated video could not be converted to MP4: {str(e)[:300]}"
        _update(settings, gid, status="failed", error=vault.redact(settings, msg), finished_at=time.time())
        raise ProviderError(msg) from e
    except ProviderError as e:
        _update(settings, gid, status="failed", error=vault.redact(settings, f"download/validation failed: {e}"), finished_at=time.time())
        raise
    except ValueError as e:  # UploadError from validation (corrupt / unsupported output)
        _update(settings, gid, status="failed", error=f"output rejected: {e}", finished_at=time.time())
        raise ProviderError(f"The provider returned an unusable video: {e}") from e
    _update(settings, gid, status="succeeded", asset_id=asset["id"], finished_at=time.time())
    _mark(settings, p.name, ok=True)
    prog(1.0, "AI video ready")
    return asset, {"generation_id": gid, "provider": p.name, "provider_label": p.label, "model": model, "remote_id": remote,
                   "cached": False, "cost_usd": row.get("cost_usd") or 0.0, "duration": asset.get("duration"),
                   "seconds_taken": round(time.time() - created, 1)}
