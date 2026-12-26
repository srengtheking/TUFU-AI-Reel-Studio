"""HTTP API routes."""

from __future__ import annotations

import csv
import io
import re
import shutil
import time
import zipfile
from pathlib import Path
from typing import Iterator, get_args

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field, ValidationError

from . import assets as asset_svc
from . import music, presets
from .config import VERSION, get_settings
from .media import captions as cap
from .media import ffmpeg, khmer_words
from .providers import ProviderError, aiimage, llm, ollama, piper, script, stock, transcribe, tts, voxcpm
from .providers.visual import TEMPLATE_INFO
from .repository import AssetRepo, JobRepo, VoicePresetRepo
from .schemas import (
    AIImageRequest,
    AnalyzeRequest,
    Aspect,
    AutoReelRequest,
    MovieRequest,
    AutoVisualsRequest,
    BatchRequest,
    EffectOptions,
    Motion,
    StockImportRequest,
    StockSearchRequest,
    Transition,
    JobMetaUpdate,
    LongRenderRequest,
    RenderOptions,
    Storyboard,
    StoryboardRequest,
    StoryRenderRequest,
    TranscriptSegment,
    TTSPreviewRequest,
    VoicePresetIn,
    VoicePresetPatch,
    VoiceOptions,
)
from .validation import UploadError

router = APIRouter()
media_router = APIRouter()
_START = time.time()


def S():  # noqa: N802 - short accessor
    return get_settings()


@router.get("/api/lexicon/page")
def dictionary_page(q: str = Query("", max_length=300), offset: int = Query(0, ge=0),
                    limit: int = Query(100, ge=1, le=250), lang: str = Query("", max_length=8)) -> dict:
    from . import lexicon

    return lexicon.page(S(), q.strip(), offset, limit, lang)


def _err(e: Exception) -> HTTPException:
    if isinstance(e, UploadError):
        return HTTPException(e.status, str(e))
    if isinstance(e, ProviderError):
        return HTTPException(503, str(e))
    return HTTPException(400, str(e))


def job_out(job: dict) -> dict:
    out = {
        k: job[k]
        for k in (
            "id",
            "kind",
            "title",
            "status",
            "progress",
            "message",
            "error",
            "attempts",
            "created_at",
            "updated_at",
            "started_at",
            "finished_at",
            "scheduled_for",
            "notes",
        )
    }
    out["cancel_requested"] = job["cancel_requested"]
    nb = job.get("not_before")
    out["paused"] = bool(job["status"] == "queued" and nb and nb >= JobRepo.HOLD_UNTIL)
    out["not_before"] = nb if job["status"] == "queued" else None
    out["files"] = job["outputs"]
    out["outputs"] = (
        [
            f"/media/{job['id']}/{name}"
            for name in job["outputs"]
            if name.endswith(".mp4")
        ]
        if job["kind"] != "legacy"
        else [f"/media/{job['id']}/{n}" for n in job["outputs"]]
    )
    out["downloads"] = {name: f"/media/{job['id']}/{name}" for name in job["outputs"]}
    out["result"] = job["result"]
    p = job["params"]
    out["mode"] = p.get("mode") or ("long" if job["kind"] == "long" else job["kind"])
    out["params"] = p
    return out


# ------------------------------------------------------------------ health & capabilities
@router.get("/api/languages")
def supported_languages() -> dict:
    """Central supported-language rules (app.languages). Thai is not supported."""
    from . import languages

    return languages.public()


@router.get("/api/health")
def health() -> dict:
    s = S()
    tools = ffmpeg.available()
    alive_file = s.data_dir / "worker.alive"
    worker_age = None
    if alive_file.exists():
        try:
            worker_age = round(
                time.time() - float(alive_file.read_text().split("\n", 1)[0]), 1
            )
        except (ValueError, OSError):
            worker_age = None
    usage = shutil.disk_usage(s.data_dir)
    return {
        "status": "ok" if tools["ffmpeg"] and tools["ffprobe"] else "degraded",
        "version": VERSION,
        "uptime_s": round(time.time() - _START),
        "ffmpeg": tools,
        "worker": {
            "mode": s.worker_mode,
            "last_seen_s": worker_age,
            "alive": worker_age is not None and worker_age < 30,
        },
        "jobs": JobRepo(s).counts(),
        "disk": {
            "free_gb": round(usage.free / 1024**3, 1),
            "quota_gb": s.disk_quota_gb,
        },
    }


@router.get("/api/capabilities")
def capabilities() -> dict:
    s = S()
    try:
        import edge_tts  # noqa: F401

        edge_installed = True
    except ImportError:
        edge_installed = False
    return {
        "languages": ["en", "km"],
        "voices": tts.VOICES,
        "tts": {
            "edge": {
                "installed": edge_installed,
                "enabled": s.edge_tts_enabled,
                "online": True,
                "note": "Unofficial Microsoft Edge online voices; requires internet.",
            },
            "upload": {"enabled": True},
            "none": {"enabled": True},
            "piper": piper.status(s),
            "voxcpm": {**voxcpm.status(s, timeout=1.0), "emotions": list(voxcpm.EMOTIONS),
                       "note": "VoxCPM2 (OpenBMB, Apache-2.0): local CPU voice design / emotion / authorised cloning. Slow on CPU."},
            "offline_khmer": {
                "enabled": False,
                "note": "No offline Khmer TTS verified yet (VoxCPM2 lists Khmer; see PROGRESS.md for test status).",
            },
        },
        "ollama": ollama.status(s),
        "text_ai": llm.status(s),
        "transcription": transcribe.status(s),
        "templates": [{"id": k, "label": v} for k, v in TEMPLATE_INFO.items()],
        "transitions": [*[t for t in get_args(Transition) if t != "cut"], "cut"],
        "motions": list(get_args(Motion)),
        "caption_animations": list(cap.ANIMATIONS),
        "khmer_word_breaks": {"available": khmer_words.available(), "engine": khmer_words.info(),
                              "note": "Khmer captions break between dictionary words (ICU); without ICU a heuristic is used."},
        "grades": list(get_args(EffectOptions.model_fields["grade"].annotation)),
        "export": ["standard", "high", "small"],
        "stock": (stock_st := stock.status(s)),
        "comfyui": (ai_st := aiimage.status(s))["comfyui"],
        "ai_image": ai_st,
        "presets": presets.list_presets(),
        "music": music.list_tracks(s),
        "aspects": list(get_args(Aspect)),
        "limits": {
            "max_upload_mb": s.max_upload_mb,
            "max_images": s.max_images,
            "max_video_seconds": s.max_video_seconds,
        },
        "visual_providers": {
            "upload": True,
            "template": True,
            "stock": any(p["enabled"] for p in stock_st),
            "comfyui": bool(ai_st["comfyui"].get("reachable")),
            "ai": bool(ai_st.get("ready")),
        },
        "face_tracking": _cv2_available(),
        "ai_video": _ai_video_caps(s),
    }


def _ai_video_caps(s) -> dict:  # type: ignore[no-untyped-def]
    from . import videogen

    try:
        st = videogen.status(s)
    except Exception as e:  # noqa: BLE001 - capabilities must never fail because of one optional module
        return {"ready": False, "reason": f"status unavailable: {e.__class__.__name__}", "providers": []}
    return {"ready": any(p["ready"] for p in st), "free_only": s.free_only,
            "providers": [{"name": p["name"], "ready": p["ready"], "reason": p["reason"]} for p in st]}


def _cv2_available() -> bool:
    try:
        import cv2  # noqa: F401

        return True
    except ImportError:
        return False


# ------------------------------------------------------------------ assets
@router.post("/api/assets", status_code=201)
async def upload_asset(
    file: UploadFile = File(...),
    source: str = Form("user-upload"),
    license: str = Form("user-owned"),
    kind: str = Form(""),
) -> dict:
    s = S()
    expect = {kind} if kind in ("image", "video", "audio") else None
    try:
        asset_svc.check_quota(s, file.size or 0)
        return await asset_svc.ingest(
            file, s, expect=expect, source=source, license=license
        )
    except (UploadError, ValueError) as e:
        raise _err(e) from e


@router.get("/api/assets")
def list_assets(kind: str | None = None) -> list[dict]:
    return AssetRepo(S()).list(kind)


@router.get("/api/assets/{aid}")
def get_asset(aid: str) -> dict:
    a = AssetRepo(S()).get(aid)
    if not a:
        raise HTTPException(404, "Asset not found")
    return a


class AssetPatch(BaseModel):
    source: str | None = None
    license: str | None = None
    tags: str | None = None


@router.patch("/api/assets/{aid}")
def patch_asset(aid: str, body: AssetPatch) -> dict:
    repo = AssetRepo(S())
    a = repo.update_license(aid, body.source, body.license)
    if a and body.tags is not None:
        a = repo.update_tags(aid, body.tags)
    if not a:
        raise HTTPException(404, "Asset not found")
    return a


@router.delete("/api/assets/{aid}")
def delete_asset(aid: str) -> dict:
    s = S()
    used = VoicePresetRepo(s).using_asset(aid)
    if used:
        raise HTTPException(409, f"This audio is the reference of voice preset '{used[0]['name']}'; delete the preset first")
    if not AssetRepo(s).delete(aid):
        raise HTTPException(404, "Asset not found")
    asset_svc.delete_asset_files(s, aid)
    return {"deleted": aid}


def _asset_file(aid: str, name: str) -> Path:
    s = S()
    a = AssetRepo(s).get(aid)
    if not a:
        raise HTTPException(404, "Asset not found")
    p = (s.assets_dir / aid / (a["filename"] if name == "original" else name)).resolve()
    if not p.is_relative_to(s.assets_dir.resolve()) or not p.exists():
        raise HTTPException(404, "File not found")
    return p


@router.get("/api/assets/{aid}/thumbnail")
def asset_thumb(aid: str) -> FileResponse:
    return FileResponse(_asset_file(aid, "thumb.jpg"), media_type="image/jpeg")


@router.get("/api/assets/{aid}/content")
def asset_content(aid: str) -> FileResponse:
    """The user's own original file, served for in-app preview/trim (localhost only)."""
    a = AssetRepo(S()).get(aid)
    p = _asset_file(aid, "original")
    return FileResponse(
        p,
        media_type=(a or {}).get("mime") or None,
        headers={"Cache-Control": "private, max-age=3600"},
    )


# ------------------------------------------------------------------ AI helpers
@router.post("/api/storyboard")
def make_storyboard(req: StoryboardRequest) -> dict:
    try:
        return script.generate(S(), req).model_dump()
    except (ProviderError, ValueError) as e:
        raise _err(e) from e


@router.post("/api/tts/preview")
def tts_preview(req: TTSPreviewRequest) -> FileResponse:
    from . import voices

    s = S()
    try:
        spec = voices.resolve(s, provider=req.provider, lang=req.lang, voice=req.voice, rate=req.rate,
                              preset_id=req.preset_id, design=req.design, emotion=req.emotion, delivery=req.delivery)
        path = voices.preview(s, spec, req.text, req.lang)
    except ProviderError as e:
        raise _err(e) from e
    return FileResponse(path, media_type="audio/wav" if path.suffix == ".wav" else "audio/mpeg")


def _preset_out(p: dict) -> dict:
    return {**p, "cloned": bool(p.get("ref_asset_id"))}


@router.get("/api/voices/presets")
def list_voice_presets() -> list[dict]:
    return [_preset_out(p) for p in VoicePresetRepo(S()).list()]


@router.post("/api/voices/presets", status_code=201)
def create_voice_preset(req: VoicePresetIn) -> dict:
    s = S()
    data = req.model_dump(exclude={"consent", "consent_statement", "use_original_reference"})
    used = ""
    if req.ref_asset_id and not req.use_original_reference and s.voice_clone_use_clean_reference:
        from .voiceclean import pipeline as voiceclean

        for c in voiceclean.for_asset(s, req.ref_asset_id, limit=5):  # newest finished cleaning of this recording
            if c["status"] == "done" and c["ref_asset_id"] and c["result"].get("recommended") == "cleaned":
                data["ref_asset_id"], used = c["ref_asset_id"], c["id"]
                break
    if req.engine == "edge":
        data["edge_voice"] = tts.valid_voice(req.edge_voice, "km" if req.lang == "km" else "en")
    if req.ref_asset_id:
        a = AssetRepo(s).get(req.ref_asset_id)
        if not a or a["kind"] != "audio":
            raise HTTPException(400, "The reference must be an audio file from your media library")
        if float(a.get("duration") or 0) < 3:
            raise HTTPException(400, "The reference audio is too short; use 5-30 seconds of clean speech")
        data["consent"] = req.consent_statement.strip()
        data["consent_at"] = time.time()
    out = _preset_out(VoicePresetRepo(s).add(data))
    return out | {"reference": "cleaned" if used else "original", "cleaning_id": used or None}


@router.patch("/api/voices/presets/{pid}")
def update_voice_preset(pid: str, req: VoicePresetPatch) -> dict:
    repo = VoicePresetRepo(S())
    if not repo.get(pid):
        raise HTTPException(404, "Voice preset not found")
    return _preset_out(repo.update(pid, req.model_dump(exclude_none=True)))  # type: ignore[arg-type]


@router.delete("/api/voices/presets/{pid}")
def delete_voice_preset(pid: str) -> dict:
    if not VoicePresetRepo(S()).delete(pid):
        raise HTTPException(404, "Voice preset not found")
    return {"deleted": pid}


@router.get("/api/voices/status")
def voices_status() -> dict:
    from .heavy import holder

    s = S()
    return {"voxcpm": voxcpm.status(s), "heavy_task": holder(s) or None}


@router.get("/api/voices/piper")
def piper_voices(lang: str = "en") -> dict:
    """Installed Piper voices and the official catalog for a language prefix (en, de, ...)."""
    s = S()
    out = {**piper.status(s), "installed_voices": piper.installed(s), "catalog": [], "catalog_error": ""}
    try:
        out["catalog"] = piper.catalog_list(s, lang[:5])
    except ProviderError as e:
        out["catalog_error"] = str(e)
    return out


@router.post("/api/voices/piper/download")
def piper_download(body: dict) -> dict:
    """Download one official Piper voice (~60-80 MB) into data/models/piper."""
    key = str(body.get("key", ""))
    if not re.fullmatch(r"[A-Za-z]{2,3}_[A-Za-z]{2}-[A-Za-z0-9_]+-(x_low|low|medium|high)", key):
        raise HTTPException(400, "Invalid Piper voice key")
    try:
        return piper.download(S(), key)
    except ProviderError as e:
        raise _err(e) from e


@router.post("/api/voices/voxcpm/unload")
def voxcpm_unload() -> dict:
    return {"unloaded": voxcpm.unload(S())}


@router.post("/api/captions/parse")
async def parse_captions(
    file: UploadFile | None = File(None), text: str = Form("")
) -> list[dict]:
    content = text
    if file is not None:
        raw = await file.read(2 * 1024 * 1024 + 1)
        if len(raw) > 2 * 1024 * 1024:
            raise HTTPException(413, "Subtitle file too large")
        content = raw.decode("utf-8", errors="replace")
    try:
        return [c.__dict__ for c in cap.parse_subtitles(content)]
    except ValueError as e:
        raise _err(e) from e


@router.post("/api/captions/wrap")
def wrap_preview(body: dict) -> dict:
    text = str(body.get("text", ""))[:3000]
    width = int(body.get("width") or cap.default_width(text, 1080, 67))
    return {"width": width, "lines": cap.wrap(text, width), "khmer": cap.is_khmer(text)}


# ------------------------------------------------------------------ jobs
def _check_assets(ids: list[str | None]) -> None:
    """Every referenced asset must exist, and their combined size must fit the per-job limit."""
    s = S()
    repo = AssetRepo(s)
    total = 0
    for aid in {a for a in ids if a}:
        a = repo.get(aid)
        if not a:
            raise HTTPException(400, f"Asset {aid} not found")
        total += int(a["bytes"] or 0)
    if total > s.max_job_mb * 1024 * 1024:
        raise HTTPException(
            413, f"Media used by this job exceeds the {s.max_job_mb} MB per-job limit"
        )


def _story_assets(req: StoryRenderRequest) -> list[str | None]:
    o = req.options
    return [sc.asset_id for sc in req.storyboard.scenes] + [
        o.voice.audio_asset_id,
        o.music.asset_id,
        o.brand.logo_asset_id,
        *[x.asset_id for x in o.sfx],
    ]


def _enqueue_story(req: StoryRenderRequest) -> dict:
    _check_assets(_story_assets(req))
    if req.options.voice.provider == "upload" and not req.options.voice.audio_asset_id:
        raise HTTPException(
            400, "Upload narration audio or choose another voice option"
        )
    job = JobRepo(S()).create(
        "story",
        req.model_dump(),
        title=req.title or req.storyboard.title,
        scheduled_for=req.scheduled_for,
        notes=req.notes,
    )
    return job_out(job)


@router.post("/api/render/story", status_code=202)
def render_story(req: StoryRenderRequest) -> dict:
    return _enqueue_story(req)


@router.post("/api/render/long", status_code=202)
def render_long(req: LongRenderRequest) -> dict:
    _check_assets([req.video_asset_id, req.options.music.asset_id])
    a = AssetRepo(S()).get(req.video_asset_id)
    if a and a["kind"] != "video":
        raise HTTPException(400, "Selected asset is not a video")
    job = JobRepo(S()).create(
        "long",
        {**req.model_dump(), "mode": "long"},
        title=req.title or (a or {}).get("original_name", ""),
        scheduled_for=req.scheduled_for,
        notes=req.notes,
    )
    return job_out(job)


@router.post("/api/analyze", status_code=202)
def analyze(req: AnalyzeRequest) -> dict:
    if req.transcription_model:
        from .providers import ProviderError, transcribe

        try:
            transcribe.select_model(S(), req.transcription_model, req.lang)
        except ProviderError as exc:
            raise HTTPException(400, str(exc)) from exc
    a = AssetRepo(S()).get(req.video_asset_id)
    if not a or a["kind"] != "video":
        raise HTTPException(400, "Choose an uploaded video")
    from .assistant import movie_dubbing

    movie_dubbing.require_project(S(), req.permission_project, req.video_asset_id)
    return job_out(
        JobRepo(S()).create(
            "analyze", req.model_dump(), title=f"Analyze: {a['original_name']}"
        )
    )


# ------------------------------------------------------------------ visuals, AI images, one-click
@router.post("/api/stock/search")
def stock_search(req: StockSearchRequest) -> dict:
    s = S()
    if s.stock_safe_search and stock.EXPLICIT.search(req.query):
        raise HTTPException(400, "Search blocked by the safe-search filter (STOCK_SAFE_SEARCH)")
    try:
        items = stock.search(
            s, req.provider, req.query, req.kind, req.orientation, per_page=18
        )
    except ProviderError as e:
        raise _err(e) from e
    return {
        "items": [i.to_dict() for i in items],
        "provider": req.provider,
        "query": req.query,
    }


@router.post("/api/stock/import", status_code=201)
def stock_import(req: StockImportRequest) -> dict:
    """Download a search result into the library. Only items from a recent search are accepted
    (the server's cached copy is used, so URLs and licence data cannot be supplied by the client).
    """
    it = req.item
    item = stock.find_listed(
        S(), str(it.get("provider", "")), str(it.get("id", "")), str(it.get("kind", ""))
    )
    if not item:
        raise HTTPException(
            400, "Search for the item first; only recent search results can be imported"
        )
    try:
        return stock.download(S(), item, tags=req.tags)
    except (ProviderError, UploadError) as e:
        raise _err(e) from e


@router.post("/api/visuals/auto", status_code=202)
def visuals_auto(req: AutoVisualsRequest) -> dict:
    _check_assets([sc.asset_id for sc in req.storyboard.scenes])
    return job_out(
        JobRepo(S()).create(
            "visuals",
            req.model_dump(),
            title=f"Visuals: {req.storyboard.title or 'storyboard'}",
        )
    )


@router.post("/api/ai/image", status_code=202)
def ai_image(req: AIImageRequest) -> dict:
    st = aiimage.status(S())
    if not st.get("ready"):
        raise HTTPException(
            503,
            f"AI image generation unavailable: {st.get('reason', 'not configured')}",
        )
    return job_out(
        JobRepo(S()).create(
            "aiimage", req.model_dump(), title=f"AI image: {req.prompt[:60]}"
        )
    )


@router.post("/api/generate", status_code=202)
def generate_reel(req: AutoReelRequest) -> dict:
    """One-click reel generation (topic -> finished MP4) as a single background job."""
    o = req.options
    _check_assets(
        [
            o.brand.logo_asset_id,
            o.music.asset_id,
            None if req.music in ("auto", "none") else req.music,
        ]
    )
    if o.voice.provider == "upload":
        raise HTTPException(
            400,
            "One-click generation supports Edge TTS or no voice; use the editor for uploaded narration",
        )
    job = JobRepo(S()).create(
        "auto",
        req.model_dump(),
        title=req.title or req.topic[:80],
        scheduled_for=req.scheduled_for,
        notes=req.notes,
    )
    return job_out(job)


@router.post("/api/movies", status_code=202)
def generate_movie(req: MovieRequest) -> dict:
    """Short AI movie (premise -> characters + scenes -> free AI video or cinematic stills -> MP4) as one job."""
    o = req.options
    _check_assets([o.brand.logo_asset_id, o.music.asset_id, None if req.music in ("auto", "none") else req.music])
    refs = [c.ref_asset_id for c in req.characters if c.ref_asset_id]
    _check_assets(refs)
    for rid in refs:
        if (AssetRepo(S()).get(rid) or {}).get("kind") != "image":
            raise HTTPException(400, "Character reference must be an image in the media library")
    if o.voice.provider == "upload":
        raise HTTPException(400, "Movies support Edge TTS, Piper, VoxCPM or no voice; use the editor for uploaded narration")
    job = JobRepo(S()).create("movie", req.model_dump(), title=req.title or req.premise[:80],
                              scheduled_for=req.scheduled_for, notes=req.notes)
    return job_out(job)


class RealignRequest(BaseModel):
    segments: list[TranscriptSegment] = Field(min_length=1, max_length=20000)
    text: str = Field(min_length=1, max_length=100000)


@router.post("/api/transcript/realign")
def transcript_realign(req: RealignRequest) -> list[dict]:
    """Replace transcript text with a corrected script while keeping the speech timing."""
    cues = cap.realign_text([(s.start, s.end) for s in req.segments], req.text)
    return [
        {"start": round(c.start, 3), "end": round(c.end, 3), "text": c.text}
        for c in cues
    ]


@router.get("/api/music")
def music_list() -> list[dict]:
    return music.list_tracks(S())


@router.post("/api/music/{track_id}", status_code=201)
def music_ensure(track_id: str) -> dict:
    try:
        return music.ensure_track(S(), track_id)
    except ValueError as e:
        raise HTTPException(404, str(e)) from e


@router.get("/api/presets")
def presets_list() -> list[dict]:
    return presets.list_presets()


@router.post("/api/batch", status_code=202)
def batch(req: BatchRequest) -> list[dict]:
    for item in req.items:
        _check_assets(_story_assets(item))
    return [_enqueue_story(item) for item in req.items]


@router.post("/api/jobs", status_code=202)
async def create_job_legacy(
    mode: str = Form(...),
    topic: str = Form(""),
    lang: str = Form("en"),
    seconds: int = Form(30),
    generate: bool = Form(False),
    narrate: bool = Form(True),
    images: list[UploadFile] = File(default=[]),
    video: UploadFile | None = File(None),
    music: UploadFile | None = File(None),
) -> dict:
    """Original MVP endpoint (multipart). Kept for compatibility; uploads become library assets."""
    s = S()
    images = [f for f in images if f.filename]
    if (
        mode not in ("text", "image", "long")
        or lang not in ("en", "km")
        or not 5 <= seconds <= 120
        or len(images) > s.max_images
        or len(topic) > 10000
    ):
        raise HTTPException(400, "Invalid settings")
    if (
        (mode == "long" and not video)
        or (mode == "image" and not images)
        or (mode == "text" and not topic.strip())
    ):
        raise HTTPException(400, "Missing required input")
    created: list[str] = []

    async def add(f: UploadFile, kind: str) -> str:
        created.append((await asset_svc.ingest(f, s, expect={kind}))["id"])
        return created[-1]

    try:
        asset_svc.check_quota(s)
        img_ids = [await add(f, "image") for f in images] if mode != "long" else []
        vid = await add(video, "video") if mode == "long" and video else None
        mus = await add(music, "audio") if music and music.filename else None
        _check_assets(created)
    except (UploadError, ValueError, HTTPException) as e:
        for aid in created:  # roll back assets stored by this failed request
            AssetRepo(s).delete(aid)
            asset_svc.delete_asset_files(s, aid)
        raise e if isinstance(e, HTTPException) else _err(e) from e
    opts = RenderOptions(voice=VoiceOptions(provider="edge" if narrate else "none"))
    opts.music.asset_id = mus
    repo = JobRepo(s)
    if mode == "long":
        req = LongRenderRequest(video_asset_id=vid, split_seconds=seconds, lang=lang, options=opts)  # type: ignore[arg-type]
        return {
            "id": repo.create(
                "long", {**req.model_dump(), "mode": "long"}, title=topic[:80]
            )["id"]
        }
    sbreq = StoryboardRequest(topic=topic, lang=lang, seconds=seconds, provider="ollama" if generate else "manual", asset_ids=img_ids)  # type: ignore[arg-type]
    params = {
        "mode": mode,
        "title": topic[:80],
        "options": opts.model_dump(),
        "storyboard_request": sbreq.model_dump(),
    }
    return {"id": repo.create("story", params, title=topic[:80])["id"]}


@router.get("/api/jobs")
def list_jobs(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    status: str | None = None,
    kind: str | None = None,
) -> dict:
    jobs, total = JobRepo(S()).list(limit, offset, status, kind)
    return {"total": total, "items": [job_out(j) for j in jobs]}


@router.get("/api/jobs/{jid}")
def get_job(jid: str) -> dict:
    job = JobRepo(S()).get(jid)
    if not job:
        raise HTTPException(404, "Job not found")
    return job_out(job)


@router.patch("/api/jobs/{jid}")
def update_job(jid: str, body: JobMetaUpdate) -> dict:
    job = JobRepo(S()).update_meta(jid, body.title, body.scheduled_for, body.notes)
    if not job:
        raise HTTPException(404, "Job not found")
    return job_out(job)


@router.post("/api/jobs/{jid}/cancel")
def cancel_job(jid: str) -> dict:
    job = JobRepo(S()).request_cancel(jid)
    if not job:
        raise HTTPException(404, "Job not found")
    return job_out(job)


@router.post("/api/jobs/{jid}/retry")
def retry_job(jid: str) -> dict:
    repo = JobRepo(S())
    if not repo.get(jid):
        raise HTTPException(404, "Job not found")
    job = repo.retry(jid)
    if not job:
        raise HTTPException(409, "Only failed or cancelled jobs can be retried")
    return job_out(job)


@router.delete("/api/jobs/{jid}")
def delete_job(jid: str) -> dict:
    s = S()
    repo = JobRepo(s)
    job = repo.get(jid)
    if not job:
        raise HTTPException(404, "Job not found")
    if job["status"] in ("queued", "running"):
        raise HTTPException(409, "Cancel the job before deleting it")
    repo.delete(jid)
    target = (s.jobs_dir / jid).resolve()
    if target.parent == s.jobs_dir.resolve():
        shutil.rmtree(target, ignore_errors=True)
    return {"deleted": jid}


@router.post("/api/jobs/{jid}/duplicate", status_code=202)
def duplicate_job(jid: str) -> dict:
    """Re-render with the same parameters as a new job (used for 'render final from preview')."""
    repo = JobRepo(S())
    job = repo.get(jid)
    if job and job["kind"] in ("auto", "movie"):
        # One-click and movie jobs re-render the storyboard/visuals they produced (no new script or stock search)
        res = job.get("result") or {}
        if not res.get("storyboard"):
            raise HTTPException(
                400, "This one-click job has no finished storyboard to render again"
            )
        params = {
            "mode": "text",
            "title": job["title"],
            "storyboard": res["storyboard"],
            "options": res.get("options") or {},
            "scheduled_for": job["scheduled_for"],
            "notes": job["notes"],
        }
        req = StoryRenderRequest.model_validate(params)
        return _enqueue_story(req)
    if not job or job["kind"] not in ("story", "long"):
        raise HTTPException(404, "Job not found")
    return job_out(
        repo.create(
            job["kind"],
            job["params"],
            title=job["title"],
            scheduled_for=job["scheduled_for"],
            notes=job["notes"],
        )
    )


def _output_path(job: dict, name: str) -> Path:
    s = S()
    if name not in job["outputs"]:
        raise HTTPException(404, "File not found")
    base = (
        Path(job["legacy_dir"])
        if job["kind"] == "legacy" and job.get("legacy_dir")
        else s.jobs_dir / job["id"] / "out"
    )
    p = (base / name).resolve()
    if not p.is_relative_to(s.data_dir.resolve()) or not p.is_file():
        raise HTTPException(404, "File not found")
    return p


@router.get("/api/jobs/{jid}/download.zip")
def download_zip(jid: str) -> StreamingResponse:
    return _zip([jid])


@router.get("/api/download.zip")
def download_many(ids: str = Query(..., max_length=4000)) -> StreamingResponse:
    return _zip([i for i in ids.split(",") if i][:50])


def _zip(ids: list[str]) -> StreamingResponse:
    repo = JobRepo(S())
    files: list[tuple[str, Path]] = []
    for jid in ids:
        job = repo.get(jid)
        if not job or job["status"] != "done":
            continue
        for name in job["outputs"]:
            try:
                files.append(
                    (
                        f"{(job['title'] or 'reel')[:40].strip() or 'reel'}-{jid[:8]}/{name}",
                        _output_path(job, name),
                    )
                )
            except HTTPException:
                continue
    if not files:
        raise HTTPException(404, "No finished outputs to download")

    def gen() -> Iterator[bytes]:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:
            for arc, p in files:
                z.write(p, arc)
        buf.seek(0)
        while chunk := buf.read(1024 * 1024):
            yield chunk

    return StreamingResponse(
        gen(),
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="tufu-reels.zip"'},
    )


# ------------------------------------------------------------------ calendar
@router.get("/api/calendar")
def calendar() -> list[dict]:
    jobs, _ = JobRepo(S()).list(limit=200)
    return [job_out(j) for j in jobs if j.get("scheduled_for")]


@router.get("/api/calendar.csv")
def calendar_csv() -> StreamingResponse:
    jobs, _ = JobRepo(S()).list(limit=200)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["scheduled_for", "title", "status", "mode", "files", "notes", "job_id"])
    for j in sorted(
        (j for j in jobs if j.get("scheduled_for")), key=lambda j: j["scheduled_for"]
    ):
        w.writerow(
            [
                j["scheduled_for"],
                j["title"],
                j["status"],
                j["params"].get("mode", j["kind"]),
                " ".join(j["outputs"]),
                j["notes"],
                j["id"],
            ]
        )
    data = "﻿" + buf.getvalue()  # BOM so Excel opens Khmer text correctly
    return StreamingResponse(
        iter([data.encode("utf-8")]),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="tufu-content-calendar.csv"'
        },
    )


# ------------------------------------------------------------------ media (outputs only)
@media_router.get("/media/{jid}/{name}")
def media(jid: str, name: str) -> FileResponse:
    job = JobRepo(S()).get(jid)
    if not job:
        raise HTTPException(404, "File not found")
    p = _output_path(job, name)
    types = {
        ".mp4": "video/mp4",
        ".m4a": "audio/mp4",
        ".mkv": "video/x-matroska",
        ".ass": "text/x-ssa",
        ".srt": "application/x-subrip",
        ".vtt": "text/vtt",
        ".json": "application/json",
        ".txt": "text/plain; charset=utf-8",
    }
    return FileResponse(p, media_type=types.get(p.suffix, "application/octet-stream"))


def validate_storyboard(data: dict) -> Storyboard:
    try:
        return Storyboard.model_validate(data)
    except ValidationError as e:
        raise HTTPException(422, str(e)) from e
