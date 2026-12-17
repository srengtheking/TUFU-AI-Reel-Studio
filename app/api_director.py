"""AI Movie Director API: directed realistic-video productions (vision, shot direction, edits, improvements,
regeneration of single shots or scenes, review, progress and the movie workflow). Generation itself is the existing
``real_video`` job; nothing here publishes anything."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Path
from pydantic import BaseModel, Field

from . import api_realvideo as rv
from .config import get_settings
from .realvideo import catalog, chain, moviedirector, production
from .repository import JobRepo

router = APIRouter()
ID = Path(pattern=r"^[0-9a-f]{32}$")
SHOT = Path(pattern=r"^[a-z]\d{3}-\d{2}$")


def _directed(prod_id: str) -> dict:
    pr = rv._prod(prod_id)
    if not moviedirector.is_directed(pr):
        raise HTTPException(404, "This production was not made by the AI Movie Director")
    return pr


def _idle(pr: dict) -> None:
    if rv._busy(pr):
        raise HTTPException(409, "Pause the director first (a generation job is running)")


def _view(pr: dict) -> dict:
    s = get_settings()
    out = rv._public(pr)
    try:
        out |= {"review": None if moviedirector.is_pending(pr) else moviedirector.review(s, pr),
                "pipeline": moviedirector.pipeline(s, pr), "workflow": chain.status(s, pr)}
    except ValueError as e:  # the movie project was removed
        out |= {"review": None, "pipeline": [], "problem": str(e)}
    return out | {"progress": moviedirector.progress(s, pr)}


@router.get("/api/director/options")
def options() -> dict:
    s = get_settings()
    rep = catalog.report(s)
    return {"modes": moviedirector.MODES, "styles": {k: v["label"] for k, v in moviedirector.GENRES.items()},
            "improve": moviedirector.IMPROVE, "emotions": list(moviedirector.DELIVERY), "shot_types": production.director.SHOT_TYPES,
            "default_movie_mode": s.default_movie_mode, "require_generative_video": s.require_generative_video,
            "allow_static_image_fallback": s.allow_static_image_fallback, "allow_slideshow_fallback": s.allow_slideshow_fallback,
            "repair_attempts": s.video_repair_attempts, "camera_control": moviedirector.CAMERA_CONTROL_NOTE,
            "profile": rep["profile"], "profile_reason": rep["profile_reason"], "gpu": rep["gpu"], "usable_now": rep["usable_now"]}


class DirectIn(BaseModel):
    project_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    version: int = Field(default=0, ge=0)  # 0 = latest storyboard; none yet = the workflow prepares it first
    genre: str = Field(default="", max_length=20)
    mode: str = Field(default="auto", pattern=r"^(auto|assisted|manual)$")
    aspect: str = Field(default="9:16", pattern=r"^(9:16|16:9|1:1)$")
    clip_seconds: float = Field(default=5.0, ge=2, le=8)
    provider: str = Field(default="auto", max_length=40)
    max_shots: int = Field(default=120, ge=1, le=300)
    gen_quality: str = Field(default="", pattern=r"^(|auto|fast|balanced|high)$")  # local video model; "" = official settings
    keep_look: bool = False  # give the local model the character's reference picture (close, not an exact face; slower)


@router.get("/api/director/productions")
def list_directed() -> list[dict]:
    return [rv._public(p) | {"progress": moviedirector.progress(get_settings(), p)}
            for p in production.list_all(get_settings(), 100) if moviedirector.is_directed(p)]


@router.post("/api/director/productions", status_code=201)
def direct(b: DirectIn) -> dict:
    """Read the story and screenplay, choose the vision and direct every shot. In automatic mode generation starts at
    once; in assisted/manual mode the plan waits for the owner's edits and 'Start directing'."""
    if b.genre and b.genre not in moviedirector.GENRES:
        raise HTTPException(422, f"Unknown style {b.genre}")
    try:
        pr = moviedirector.start(get_settings(), b.project_id, b.version, genre=b.genre, mode=b.mode, aspect=b.aspect,
                                 clip_seconds=b.clip_seconds, provider=b.provider, max_shots=b.max_shots, gen_quality=b.gen_quality,
                                 keep_look=b.keep_look)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    if moviedirector.is_pending(pr):  # no storyboard yet: the workflow writes it first (screenplay, sheets, storyboard)
        chain.advance(get_settings(), pr["id"])
        return _view(production.get(get_settings(), pr["id"]))  # type: ignore[arg-type]
    out = _view(pr)
    if b.mode == "auto":
        out["job"] = rv.start(pr["id"])
    return out


@router.get("/api/director/productions/{prod_id}")
def get_directed(prod_id: str = ID) -> dict:
    return _view(_directed(prod_id))


@router.post("/api/director/productions/{prod_id}/start", status_code=202)
def start_or_resume(prod_id: str = ID, b: rv.StartIn | None = None) -> dict:
    """Start (or resume) directing: only shots that are not accepted yet are generated."""
    _directed(prod_id)
    return rv.start(prod_id, b)


@router.post("/api/director/productions/{prod_id}/pause")
def pause(prod_id: str = ID) -> dict:
    """Stop after the current attempt; finished shots and every attempt are kept (resume continues from there)."""
    pr = _directed(prod_id)
    job = rv._busy(pr)
    if not job:
        raise HTTPException(409, "Nothing is running")
    JobRepo(get_settings()).request_cancel(job)
    return {"paused": True, "job_id": job}


class StyleIn(BaseModel):
    genre: str = Field(max_length=20)


@router.post("/api/director/productions/{prod_id}/style")
def style(b: StyleIn, prod_id: str = ID) -> dict:
    pr = _directed(prod_id)
    _idle(pr)
    try:
        return _view(moviedirector.change_style(get_settings(), prod_id, b.genre))
    except ValueError as e:
        raise HTTPException(422, str(e)) from e


class EditIn(BaseModel):
    changes: dict


@router.put("/api/director/productions/{prod_id}/shots/{shot_id}")
def edit(b: EditIn, prod_id: str = ID, shot_id: str = SHOT) -> dict:
    pr = _directed(prod_id)
    _idle(pr)
    try:
        return _view(moviedirector.edit_shot(get_settings(), prod_id, shot_id, b.changes))
    except (ValueError, KeyError, TypeError) as e:
        raise HTTPException(422, str(e)) from e


class TargetIn(BaseModel):
    aspect: str = Field(default="", max_length=20)
    scene: int | None = Field(default=None, ge=1)
    shot: str = Field(default="", pattern=r"^([a-z]\d{3}-\d{2})?$")


@router.post("/api/director/productions/{prod_id}/improve")
def improve(b: TargetIn, prod_id: str = ID) -> dict:
    pr = _directed(prod_id)
    _idle(pr)
    try:
        return _view(moviedirector.improve(get_settings(), prod_id, b.aspect, scene=b.scene, shot_id=b.shot))
    except ValueError as e:
        raise HTTPException(422, str(e)) from e


@router.post("/api/director/productions/{prod_id}/regenerate")
def regenerate(b: TargetIn, prod_id: str = ID) -> dict:
    """Generate one shot or one scene again (not the whole movie); start/resume afterwards."""
    pr = _directed(prod_id)
    _idle(pr)
    if not b.shot and b.scene is None:
        raise HTTPException(422, "Choose a shot or a scene")
    try:
        return _view(moviedirector.regenerate(get_settings(), prod_id, scene=b.scene, shot_id=b.shot))
    except ValueError as e:
        raise HTTPException(422, str(e)) from e


@router.post("/api/director/productions/{prod_id}/review")
def review_movie(prod_id: str = ID) -> dict:
    """Director review of the whole movie: objective checks (motion, subject, plan and measured continuity) and what is
    not assessed. The finished movie's QC runs from Movie Studio → Finish the movie → Check quality."""
    pr = _directed(prod_id)
    return moviedirector.review(get_settings(), pr)


class ChainIn(BaseModel):
    on: bool
    quality: str = Field(default="preview", pattern=r"^(preview|final)$")


@router.post("/api/director/productions/{prod_id}/workflow")
def workflow(b: ChainIn, prod_id: str = ID) -> dict:
    """Automatic workflow on/off: generate → finish the movie → QC → trailer, posters, reels → send for your review.
    It stops at any failure and never publishes. Switching it on again continues after a stop."""
    _directed(prod_id)
    s = get_settings()
    chain.configure(s, prod_id, on=b.on, quality=b.quality)
    if b.on:
        chain.advance(s, prod_id)
    return _view(production.get(s, prod_id))  # type: ignore[arg-type]


class PublishIn(BaseModel):
    account_ids: list[str] = Field(min_length=1, max_length=20)
    title: str = Field(min_length=1, max_length=300)
    description: str = Field(default="", max_length=5000)
    hashtags: str = Field(default="", max_length=1000)
    privacy: str = Field(default="", max_length=40)


@router.post("/api/movie-reviews/{rid}/publish", status_code=201)
def publish_piece(b: PublishIn, rid: str = Path(pattern=r"^[0-9a-f]{16}$")) -> dict:
    """Ask to publish an approved movie, trailer or reel. The posts wait for the separate publishing approval
    (Telegram / web per APPROVAL_CHANNEL); creative approval alone never publishes."""
    from .approvals import ApprovalError
    from .moviestudio import publishing

    try:
        return publishing.request_publish(get_settings(), rid, b.account_ids, title=b.title, description=b.description,
                                          hashtags=b.hashtags, privacy=b.privacy)
    except ApprovalError as e:
        raise HTTPException(409, str(e)) from e
