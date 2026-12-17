"""Realistic AI Video Studio API: model catalogue with honest verdicts, Cinematic Director plans, motion check,
productions (shot-by-shot generation with automatic repair and owner review)."""

from __future__ import annotations

from pathlib import Path as FsPath
from typing import Annotated

from fastapi import APIRouter, HTTPException, Path
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, StringConstraints

from .api import job_out
from .config import get_settings
from .realvideo import catalog, motionqc, production
from .repository import AssetRepo, JobRepo

router = APIRouter()
ID = Path(pattern=r"^[0-9a-f]{32}$")
SHOT = Path(pattern=r"^[a-z]\d{3}-\d{2}$")


def _prod(prod_id: str) -> dict:
    pr = production.get(get_settings(), prod_id)
    if not pr:
        raise HTTPException(404, "Production not found")
    return pr


def _busy(pr: dict) -> str:
    if pr.get("job_id"):
        j = JobRepo(get_settings()).get(pr["job_id"])
        if j and j["status"] in ("queued", "running"):
            return j["id"]
    return ""


@router.get("/api/realvideo/status")
def status() -> dict:
    """Settings that decide what the engine may do, and the hardware it runs on."""
    from .api_lipsync import online

    s = get_settings()
    rep = catalog.report(s)
    return {"default_mode": s.default_movie_mode, "modes": production.MODES,
            "require_generative_video": s.require_generative_video,
            "allow_static_image_fallback": s.allow_static_image_fallback,
            "allow_slideshow_fallback": s.allow_slideshow_fallback, "repair_attempts": s.video_repair_attempts,
            "free_only": s.free_only, "profile": rep["profile"], "profile_reason": rep["profile_reason"], "gpu": rep["gpu"],
            "providers": rep["providers"], "usable_now": rep["usable_now"], "usable_local": rep["usable_local"],
            "usable_remote": rep["usable_remote"],
            "lip_sync": "MuseTalk single-speaker clips" if online() else "not available: MuseTalk helper offline"}


@router.get("/api/realvideo/models")
def models() -> dict:
    return catalog.report(get_settings())


class PlanIn(BaseModel):
    project_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    version: int = Field(ge=1)
    clip_seconds: float = Field(default=5.0, ge=2, le=8)


@router.post("/api/realvideo/plan")
def plan(b: PlanIn) -> dict:
    """Cinematic Director shot list for a storyboard version (nothing is generated)."""
    try:
        summary, shots = production.movie_plan(get_settings(), b.project_id, b.version, b.clip_seconds)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(404, str(e)) from e
    return summary | {"shots": shots}


class QcIn(BaseModel):
    asset_id: str = Field(default="", pattern=r"^([0-9a-f]{32})?$")
    production_id: str = Field(default="", pattern=r"^([0-9a-f]{32})?$")
    file: str = Field(default="", max_length=120)


@router.post("/api/realvideo/qc")
def qc(b: QcIn) -> dict:
    """Motion check of a library video or of a production cut: generated motion, camera-only, layered or static."""
    s = get_settings()
    if b.asset_id:
        a = AssetRepo(s).get(b.asset_id)
        if not a or a["kind"] != "video":
            raise HTTPException(404, "Video not found in the media library")
        path = s.assets_dir / a["id"] / a["filename"]
    elif b.production_id and b.file:
        _prod(b.production_id)
        path = production.out_dir(s, b.production_id) / FsPath(b.file).name
    else:
        raise HTTPException(422, "Give asset_id, or production_id and file")
    if not path.is_file():
        raise HTTPException(404, "File not found")
    return motionqc.analyze(path) | {"accepted_verdicts": list(motionqc.ACCEPTED),
                                     "limits": "Proves that something other than the camera moves. Natural motion, faces, "
                                               "hands and identity still need a human look."}


class ProductionIn(BaseModel):
    source: str = Field(default="prompt", pattern=r"^(prompt|movie)$")
    mode: str = Field(default="", pattern=r"^(|REALISTIC_VIDEO|ANIMATED_VIDEO|HYBRID_VIDEO)$")
    title: str = Field(default="", max_length=200)
    prompt: str = Field(default="", max_length=1500)
    seconds: float = Field(default=5.0, ge=2, le=60)
    project_id: str = Field(default="", pattern=r"^([0-9a-f]{32})?$")
    version: int = Field(default=0, ge=0)
    aspect: str = Field(default="9:16", pattern=r"^(9:16|16:9|1:1)$")
    clip_seconds: float = Field(default=5.0, ge=2, le=8)
    provider: str = Field(default="auto", pattern=r"^[a-z0-9_]{1,30}$")
    style: str = Field(default="realistic", pattern=r"^(realistic|2d_animation|3d_animation|anime)$")
    # what each shot shows, in order ("" = the prompt's own subject); only for source=prompt
    subjects: list[Annotated[str, StringConstraints(max_length=300)]] = Field(default=[], max_length=12)
    gen_quality: str = Field(default="", pattern=r"^(|auto|fast|balanced|high)$")  # local video model, see videogen/quality.py
    start: bool = False


@router.get("/api/realvideo/productions")
def list_productions() -> list[dict]:
    return [_public(p) for p in production.list_all(get_settings())]


def _public(pr: dict) -> dict:
    counts: dict[str, int] = {}
    for sh in pr["shots"]:
        counts[sh["status"]] = counts.get(sh["status"], 0) + 1
    return pr | {"counts": counts, "busy_job": _busy(pr)}


@router.post("/api/realvideo/productions", status_code=201)
def create_production(b: ProductionIn) -> dict:
    s = get_settings()
    try:
        pr = production.create(s, source=b.source, mode=b.mode, title=b.title, prompt=b.prompt, seconds=b.seconds,
                               project_id=b.project_id, version=b.version, aspect=b.aspect, clip_seconds=b.clip_seconds,
                               provider=b.provider, style=b.style, subjects=b.subjects, gen_quality=b.gen_quality)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    except Exception as e:  # noqa: BLE001 - movie not found etc.
        raise HTTPException(404, str(e)) from e
    out = _public(pr)
    if b.start:
        out["job"] = start(pr["id"])
    return out


@router.get("/api/realvideo/productions/{prod_id}")
def get_production(prod_id: str = ID) -> dict:
    return _public(_prod(prod_id))


class StartIn(BaseModel):
    quality: str = Field(default="preview", pattern=r"^(preview|final)$")


@router.post("/api/realvideo/productions/{prod_id}/start", status_code=202)
def start(prod_id: str = ID, b: StartIn | None = None) -> dict:
    """Generate every planned shot (finished shots and identical requests are reused), then join them."""
    s = get_settings()
    pr = _prod(prod_id)
    if job := _busy(pr):
        raise HTTPException(409, f"This production already has a job ({job}); resume or cancel it")
    if pr["mode"] not in production.GENERATIVE and pr["mode"] != "HYBRID_VIDEO":
        raise HTTPException(422, "This production mode does not generate video")
    job = JobRepo(s).create("real_video", {"production_id": prod_id, "quality": (b or StartIn()).quality},
                            title=f"Real video: {pr['title'][:60]}")
    production.save(s, prod_id, job_id=job["id"], status="planned")
    return job_out(job)


class ReviewIn(BaseModel):
    action: str = Field(pattern=r"^(accept|retry|skip)$")
    attempt: int = Field(default=0, ge=0)
    note: str = Field(default="", max_length=300)


@router.post("/api/realvideo/productions/{prod_id}/shots/{shot_id}/review")
def review(b: ReviewIn, prod_id: str = ID, shot_id: str = SHOT) -> dict:
    """Owner decision on a shot after the automatic repairs: accept one attempt anyway, retry, or skip."""
    pr = _prod(prod_id)
    if _busy(pr):
        raise HTTPException(409, "Wait until the running job of this production is finished")
    try:
        return _public(production.owner_decision(get_settings(), prod_id, shot_id, b.action, b.attempt, b.note))
    except ValueError as e:
        raise HTTPException(422, str(e)) from e


@router.get("/api/realvideo/productions/{prod_id}/files/{name}")
def production_file(prod_id: str = ID, name: str = Path(pattern=r"^[A-Za-z0-9_.-]{1,120}$")) -> FileResponse:
    """Cuts and continuity frames of a production (only .mp4 / .png made by the engine)."""
    _prod(prod_id)
    path = production.out_dir(get_settings(), prod_id) / FsPath(name).name
    kinds = {".mp4": "video/mp4", ".png": "image/png"}
    if not path.is_file() or path.suffix.lower() not in kinds:
        raise HTTPException(404, "File not found")
    return FileResponse(path, media_type=kinds[path.suffix.lower()])
