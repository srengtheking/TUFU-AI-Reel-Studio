"""HTTP routes for the AI Social Media Assistant (review, metadata, hooks, covers, previews, translator, growth, paid prep,
chat). Read-only by default; endpoints that create something make a NEW job/file/plan and never publish or spend."""

from __future__ import annotations

import re
import time
from dataclasses import replace
from typing import Annotated

from fastapi import APIRouter, HTTPException, Path, Query
from fastapi.responses import FileResponse, Response
from pydantic import AfterValidator, BaseModel, Field, StrictBool, model_validator

from .api import _asset_file, job_out
from .assistant import devmode, dub_review, episodes, line_review, movie_director, movie_dubbing, permissions, picture_text, production, recognition, references, speech_times, voice_cast
from .assistant.anime import Episode, Extract, LinePreview, anchored, line_voice, tidy
from .assistant.anime_auto import AutoDialogue
from .assistant.episode_voices import SourceVoices
from .assistant.voice_director import Delivery
from .assistant import chat, comments, common, cover, growth, hook, metadata, paid, review, rights, trends
from . import khmer_quality, languages
from .config import get_settings
from .db import session
from .providers import ProviderError
from .repository import JobRepo

router = APIRouter()
router.include_router(movie_director.router)
router.include_router(episodes.router)
router.include_router(production.router)
router.include_router(references.router)
router.include_router(voice_cast.router)
router.include_router(speech_times.router)
router.include_router(recognition.router)
router.include_router(picture_text.router)
router.include_router(dub_review.router)
router.include_router(devmode.router)
router.include_router(permissions.router)
router.include_router(movie_dubbing.router)
JOB = r"^[0-9a-f]{32}$"


class DialogueCue(BaseModel):
    source: str = Field(min_length=1, max_length=1000, pattern=r"\S")
    who: str = Field(default="", max_length=80)
    emotion: str = Field(default="", max_length=80)
    seconds: float = Field(gt=0, le=7200)
    character_notes: str = Field(default="", max_length=240)
    draft: str = Field(default="", max_length=500)
    measured_seconds: float | None = Field(default=None, gt=0, le=7200)


class DialogueRequest(BaseModel):
    project_id: movie_dubbing.Id | None = None
    share_memory: StrictBool = False
    start: float = Field(default=0, ge=0, le=10800)
    consent: StrictBool
    lines: list[DialogueCue] = Field(min_length=1, max_length=12)
    context: str = Field(default="", max_length=1800)


@router.post("/api/assistant/anime/dialogue")
def anime_dialogue(b: DialogueRequest) -> dict:
    from .assistant.translate import wrong_letters

    if not b.consent:
        raise HTTPException(403, "Confirm sharing dialogue with Gemini")
    settings = replace(get_settings(), khmer_local_fallback=False)
    permissions.require(settings, b.project_id, "media", "cloud")
    if not khmer_quality.can_judge(settings):
        raise HTTPException(503, "Configure Gemini for Khmer dialogue")
    try:
        inputs = [x.model_dump(exclude_none=True) for x in b.lines]
        history = b.context
        if b.project_id and b.share_memory:
            history = movie_dubbing.director(movie_dubbing.load_memory(settings, b.project_id), inputs, b.start, history)
        texts, issues = khmer_quality.polish_lines(settings, inputs, history, translate=True)
    except ProviderError as exc:
        raise HTTPException(503, "Gemini dialogue generation or review failed") from exc
    if issues or any(not re.search("[ក-អ]", t) or wrong_letters(t, "km") or len(t) > 500 for t in texts):
        raise HTTPException(422, "Incomplete or flagged Khmer dialogue. Check the source lines and retry.")
    for line, text in zip(b.lines, texts, strict=True):
        if line.draft and len("".join(text.split())) >= len("".join(line.draft.split())):
            raise HTTPException(422, "Gemini did not produce a shorter version. The original is unchanged.")
    return {"texts": texts, "review_required": True}


@router.post("/api/assistant/anime/auto", status_code=201)
def anime_auto(b: AutoDialogue) -> dict:
    from .repository import AssetRepo

    if not b.authorized:
        raise HTTPException(403, "Confirm permission to process the episode")
    settings = get_settings()
    asset = AssetRepo(settings).get(b.asset_id)
    if not asset or asset["kind"] != "video" or not asset["has_audio"]:
        raise HTTPException(400, "Choose a video with audio")
    movie_dubbing.require_project(settings, b.project_id, b.asset_id, b.audio_index)
    return job_out(JobRepo(settings).create("anime_auto", b.model_dump(), title="Detect episode dialogue"))


@router.post("/api/assistant/anime/voices", status_code=201)
def episode_voices(b: SourceVoices) -> dict:
    from .repository import AssetRepo

    s = get_settings()
    asset = AssetRepo(s).get(b.asset_id)
    if not asset or asset["kind"] != "video" or not asset["has_audio"]:
        raise HTTPException(400, "Choose a video with audio")
    movie_dubbing.require_project(s, b.permission_project, b.asset_id, b.audio_index)
    if b.character and not s.voice_auto_clone_enabled:
        raise HTTPException(409, "Automatic voice cloning is disabled")
    title = f"Character reference · {b.character}" if b.character else "Episode speakers"
    return job_out(JobRepo(s).create("anime_voices", b.model_dump(), title=title))


@router.post("/api/assistant/anime/tracks", status_code=201)
def anime_tracks(b: Extract) -> dict:
    if not b.authorized:
        raise HTTPException(400, "Confirm processing rights")
    movie_dubbing.require_project(get_settings(), b.permission_project, b.asset_id)
    return job_out(JobRepo(get_settings()).create("anime_tracks", b.model_dump(), title="Episode tracks"))


@router.post("/api/assistant/anime/original")
def anime_original(b: line_review.OriginalCue) -> Response:
    from .media.ffmpeg import FFmpegError
    from .repository import AssetRepo

    if not b.authorized:
        raise HTTPException(403, "Confirm permission for this source")
    settings = get_settings()
    movie_dubbing.require_project(settings, b.permission_project, b.asset_id, b.audio_index)
    permissions.require(settings, b.permission_project, "media")
    if (AssetRepo(settings).get(b.asset_id) or {}).get("kind") != "video":
        raise HTTPException(400, "Choose a video")
    try:
        audio, headers = line_review.review(settings, _asset_file(b.asset_id, "original"), b)
    except (ProviderError, FFmpegError) as exc:
        raise HTTPException(422, "Check the audio track and select up to 30 seconds") from exc
    return Response(audio, media_type="audio/wav", headers={"Cache-Control": "no-store", **headers})


@router.post("/api/assistant/anime/preview")
def anime_preview(b: LinePreview) -> FileResponse:
    from . import voices
    from .assistant.translate import wrong_letters
    from .media.ffmpeg import FFmpegError, media_info

    if not b.authorized:
        raise HTTPException(403, "Confirm permission for the performance")
    line = b.line
    if line.end <= line.start or wrong_letters(line.text, "km") or not re.search("[ក-អ]", line.text):
        raise HTTPException(422, "Check Khmer dialogue and timing")
    settings = get_settings()
    permissions.require(settings, b.project_id, "media", *(() if line.preset else ("speech",)))
    try:
        spec = line_voice(settings, line, b.online_voice)
        text = line.text
        if b.project_id:
            movie = movie_dubbing.load_memory(settings, b.project_id)
            if b.compare_asset and b.compare_asset != movie.asset_id:
                raise HTTPException(409, "Select the movie source")
            text = movie_dubbing.pronunciation(text, movie.glossary)
        path = voices.preview(settings, anchored(settings, spec), text, "km")
        # What the owner hears and measures here is what the film gets.
        path = tidy(path, path.with_name(f"{path.stem}-tidy{path.suffix}"))
        duration = media_info(path).duration
    except ProviderError as exc:
        raise HTTPException(400, str(exc)) from exc
    except FFmpegError as exc:
        raise HTTPException(422, "Cannot read preview audio") from exc
    headers = {"X-Audio-Seconds": str(duration), "Cache-Control": "no-store"}
    if b.compare_asset and spec.ref_path and 1 <= duration <= 30 and 1 <= line.end - line.start <= 30:
        from .repository import AssetRepo

        if (AssetRepo(settings).get(b.compare_asset) or {}).get("kind") == "video":
            cue = line_review.OriginalCue(asset_id=b.compare_asset, audio_index=b.audio_index, authorized=b.authorized,
                                          start=line.start, end=line.end)
            try:
                _, extra = line_review.review(settings, _asset_file(b.compare_asset, "original"), cue, path)
                headers.update(extra)
            except (ProviderError, FFmpegError):
                pass  # The preview is still usable without a score.
    return FileResponse(path, media_type="audio/wav" if path.suffix == ".wav" else "audio/mpeg", headers=headers)


@router.post("/api/assistant/anime", status_code=201)
def anime_dub(b: Episode) -> dict:
    from .repository import AssetRepo

    settings = get_settings()
    assets = AssetRepo(settings)
    for key, kind in [(b.asset_id, "video"), (b.bed, "audio"), *((line.recording, "audio") for line in b.lines)]:
        if key and (assets.get(key) or {}).get("kind") != kind:
            raise HTTPException(400, f"Missing {kind} asset")
    if any(not (line.recording or line.preset) for line in b.lines) and not settings.edge_tts_enabled:
        raise HTTPException(400, "Edge TTS disabled. Supply recordings for all lines.")
    movie_dubbing.require_project(settings, b.project_id, b.asset_id, b.audio_index)
    return job_out(JobRepo(settings).create("anime_dub", b.model_dump(), title="Khmer dub · " + b.title))


FILE = r"^[\w.-]{1,120}\.mp4$"
def _lang(v: str) -> str:
    """Central language rules (app.languages): Thai and unknown codes are refused with a clear message."""
    return languages.check(v, "this request", allowed=set(common.LANGS))


LangCode = Annotated[str, AfterValidator(_lang)]


def _err(e: Exception) -> HTTPException:
    return HTTPException(403 if isinstance(e, paid.PaidDisabled) else 400, str(e))


class VideoIn(BaseModel):
    job_id: str = Field(pattern=JOB)
    file: str = Field(pattern=FILE)


# ------------------------------------------------------------------ status / videos
@router.get("/api/assistant/status")
def status() -> dict:
    from .providers import llm, transcribe

    s = get_settings()
    st = llm.status(s)
    try:
        vision = review.vision_model(s)
    except Exception:  # noqa: BLE001 - status must not fail
        vision = None
    from .providers import gemini

    return {"translation_model": s.translation_model or gemini.DEFAULT_MODEL, "transcription_models": transcribe.installed_models(s), "text_ai": st, "vision_model": vision,
            "languages": {k: {"name": v[0], "native": v[1]} for k, v in common.LANGS.items()},
            "title_styles": metadata.STYLES, "platforms": common.PLATFORMS, "free_only": s.free_only,
            "daily_ai_budget_usd": s.daily_ai_budget_usd, "organic_boost_enabled": s.organic_boost_enabled,
            "paid_boost_enabled": s.paid_boost_enabled, "auto_publish_enabled": s.auto_publish_enabled,
            "require_publish_approval": s.require_publish_approval, "edge_tts_enabled": s.edge_tts_enabled,
            "cover_capabilities": cover.CAPABILITIES, "limits": metadata.LIMITS}


@router.get("/api/assistant/videos")
def videos(limit: int = Query(default=60, ge=1, le=300)) -> list[dict]:
    return common.list_videos(get_settings(), limit)


# ------------------------------------------------------------------ review / metadata
class ReviewIn(VideoIn):
    use_ai: bool = True
    use_vision: bool = False
    refresh: bool = False


@router.post("/api/assistant/review")
def do_review(b: ReviewIn) -> dict:
    try:
        return review.review(get_settings(), b.job_id, b.file, use_ai=b.use_ai, use_vision=b.use_vision, refresh=b.refresh)
    except ProviderError as e:
        raise _err(e) from e


class RightsIn(VideoIn):
    duplicates: bool = True


class ConfirmIn(VideoIn):
    basis: str = Field(pattern=r"^(own|licensed|public_domain)$")
    note: str = Field(default="", max_length=500)


@router.get("/api/assistant/export.zip")
def export_kit(job_id: str = Query(pattern=JOB), file: str = Query(pattern=FILE), platforms: str = Query(default="youtube,facebook,tiktok", max_length=40)):  # noqa: ANN201
    """Manual publishing kit (video, captions, cover, credits, per-platform post text and checklist). Uploads nothing."""
    from fastapi.responses import Response

    from .assistant import export

    try:
        data, name = export.build(get_settings(), job_id, file, platforms.split(","))
    except ProviderError as e:
        raise _err(e) from e
    return Response(data, media_type="application/zip", headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.post("/api/assistant/rights")
def rights_check(b: RightsIn) -> dict:
    """Copyright and monetization readiness: licences, imported footage, originality, near-duplicates, AI disclosure."""
    try:
        return rights.check(get_settings(), b.job_id, b.file, scan_duplicates=b.duplicates)
    except ProviderError as e:
        raise _err(e) from e


@router.post("/api/assistant/rights/confirm")
def rights_confirm(b: ConfirmIn) -> dict:
    try:
        return rights.confirm(get_settings(), b.job_id, b.file, b.basis, b.note)
    except ProviderError as e:
        raise _err(e) from e


@router.delete("/api/assistant/rights/confirm")
def rights_revoke(job_id: str = Query(pattern=JOB), file: str = Query(pattern=FILE)) -> dict:
    return {"revoked": rights.revoke(get_settings(), job_id, file)}


class TitlesIn(VideoIn):
    lang: LangCode | None = None
    styles: list[str] = Field(default_factory=list, max_length=9)
    per_style: int = Field(default=1, ge=1, le=3)


@router.post("/api/assistant/titles")
def do_titles(b: TitlesIn) -> dict:
    try:
        return metadata.titles(get_settings(), b.job_id, b.file, b.lang, b.styles, b.per_style)
    except ProviderError as e:
        raise _err(e) from e


class DescIn(VideoIn):
    lang: LangCode | None = None
    platforms: list[str] = Field(default_factory=list, max_length=3)
    title: str = Field(default="", max_length=200)
    hashtag_count: int = Field(default=8, ge=3, le=15)


@router.post("/api/assistant/descriptions")
def do_descriptions(b: DescIn) -> dict:
    try:
        return metadata.descriptions(get_settings(), b.job_id, b.file, b.lang, b.platforms, b.title, b.hashtag_count)
    except ProviderError as e:
        raise _err(e) from e


class TagsIn(VideoIn):
    lang: LangCode | None = None
    count: int = Field(default=8, ge=3, le=15)


@router.post("/api/assistant/hashtags")
def do_hashtags(b: TagsIn) -> dict:
    try:
        return metadata.hashtags(get_settings(), b.job_id, b.file, b.lang, b.count)
    except ProviderError as e:
        raise _err(e) from e


class TranslateTextIn(BaseModel):
    text: str = Field(min_length=1, max_length=6000)
    lang: LangCode


@router.post("/api/assistant/translate-text")
def do_translate_text(b: TranslateTextIn) -> dict:
    try:
        return metadata.translate_text(get_settings(), b.text, b.lang)
    except ProviderError as e:
        raise _err(e) from e


@router.get("/api/assistant/meta")
def get_meta(job_id: str = Query(pattern=JOB), file: str = Query(pattern=FILE)) -> dict:
    s = get_settings()
    try:
        ctx = common.video_context(s, job_id, file)
    except ProviderError as e:
        raise _err(e) from e
    saved = metadata.load(s, job_id, file)
    return {"saved": saved, "defaults": {"title": ctx["title"], "hashtags": ctx["hashtags"], "description": ctx["description"],
                                         "lang": ctx["lang"], "ai_generated": ctx["ai_generated"], "source": ctx["source"]}}


class MetaIn(VideoIn):
    data: dict


@router.put("/api/assistant/meta")
def put_meta(b: MetaIn) -> dict:
    try:
        return metadata.save(get_settings(), b.job_id, b.file, b.data)
    except ProviderError as e:
        raise _err(e) from e


# ------------------------------------------------------------------ hook / revision
class HookIn(VideoIn):
    use_ai: bool = True


@router.post("/api/assistant/hook")
def do_hook(b: HookIn) -> dict:
    try:
        return hook.analyze(get_settings(), b.job_id, b.file, b.use_ai)
    except ProviderError as e:
        raise _err(e) from e


class RevisionIn(VideoIn):
    trim_start: float = Field(default=0, ge=0, le=hook.MAX_TRIM)
    overlay_text: str = Field(default="", max_length=80)
    overlay_seconds: float = Field(default=3, ge=1, le=6)
    preview: bool = True


@router.post("/api/assistant/revision", status_code=201)
def do_revision(b: RevisionIn) -> dict:
    s = get_settings()
    try:
        job, _ = common.video_path(s, b.job_id, b.file)
    except ProviderError as e:
        raise _err(e) from e
    if not b.trim_start and not b.overlay_text.strip():
        raise HTTPException(400, "Nothing to change: set a trim or an overlay text")
    kind = "preview" if b.preview else "revision"
    return job_out(JobRepo(s).create("revision", b.model_dump(), title=f"{job['title'][:150]} ({kind})"))


# ------------------------------------------------------------------ covers
class CoverIn(VideoIn):
    n: int = Field(default=6, ge=3, le=10)


@router.post("/api/assistant/covers")
def do_covers(b: CoverIn) -> dict:
    try:
        return cover.candidates(get_settings(), b.job_id, b.file, b.n)
    except ProviderError as e:
        raise _err(e) from e


class TextCoverIn(VideoIn):
    frame: str = Field(max_length=80)
    text: str = Field(default="", max_length=90)
    position: str = Field(default="top", pattern=r"^(top|center|bottom)$")
    color: str = Field(default="#FFFFFF", pattern=r"^#[0-9A-Fa-f]{6}$")
    outline: str = Field(default="#000000", pattern=r"^#[0-9A-Fa-f]{6}$")
    style: str = Field(default="bold", pattern=r"^(bold|boxed|plain)$")
    size: float = Field(default=1.0, ge=0.6, le=1.6)


@router.post("/api/assistant/covers/text")
def do_text_cover(b: TextCoverIn) -> dict:
    try:
        return cover.render_text_cover(get_settings(), b.job_id, b.file, b.frame, b.text, position=b.position, color=b.color,
                                       outline=b.outline, style=b.style, size=b.size)
    except ProviderError as e:
        raise _err(e) from e


@router.get("/api/assistant/covers/{job_id}/{file}/{name}")
def cover_file(job_id: str, file: str, name: str) -> FileResponse:
    import re

    if not re.fullmatch(JOB[1:-1], job_id) or not re.fullmatch(FILE[1:-1], file):
        raise HTTPException(404, "Not found")
    try:
        p = cover.file_for(get_settings(), job_id, file, name)
    except ProviderError as e:
        raise HTTPException(404, "Not found") from e
    return FileResponse(p, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=3600"})


# ------------------------------------------------------------------ social preview (simulation)
@router.get("/api/assistant/preview")
def preview(job_id: str = Query(pattern=JOB), file: str = Query(pattern=FILE), platform: str = Query(pattern=r"^(facebook|tiktok|youtube)$")) -> dict:
    from .publish import accounts
    from .publish.service import video_info

    s = get_settings()
    try:
        ctx = common.video_context(s, job_id, file)
    except ProviderError as e:
        raise _err(e) from e
    saved = metadata.load(s, job_id, file) or {}
    accs = accounts.for_language(accounts.list_accounts(s, platform), saved.get("lang") or ctx["lang"])
    info = video_info(ctx["path"])
    title = saved.get("title") or ctx["title"]
    desc = (saved.get("descriptions") or {}).get(platform) or ctx["description"]
    tags = saved.get("hashtags") or ctx["hashtags"]
    problems = metadata.platform_check(platform, title, desc, tags)
    from .publish import platform as get_platform
    from .publish.base import PublishError

    try:
        problems += get_platform(s, platform).validate(info, {"title": title[:100], "description": desc, "privacy":
                                                              {"facebook": "DRAFT", "youtube": "private"}.get(platform, "SELF_ONLY"),
                                                              "options": {"tiktok_mode": "inbox"}, "scheduled_at": None})
    except PublishError as e:
        problems.append(str(e))
    return {"simulation": True, "label": "Simulated preview: the real app layout differs and changes over time.",
            "platform": platform, "video_url": f"/media/{job_id}/{file}", "accounts": [{"id": a["id"], "name": a.get("name"),
                                                                                       "picture": a.get("avatar_url", ""), "langs": a["langs"],
                                                                                       "other_language": a["other_language"]} for a in accs],
            "title": title, "description": desc, "hashtags": tags, "cover": saved.get("cover") or "",
            "cover_capability": cover.CAPABILITIES[platform], "duration": info["duration"], "width": info["width"],
            "height": info["height"], "lang": saved.get("lang") or ctx["lang"], "ai_generated": ctx["ai_generated"],
            "ai_disclosure": saved.get("ai_disclosure", True), "copyright_confirmed": saved.get("copyright_confirmed", False),
            "source": ctx["source"], "problems": problems, "compatible": not problems}


# ------------------------------------------------------------------ translator
class TranslateIn(VideoIn):
    target_lang: LangCode
    audio: str = Field(default="dub", pattern=r"^(dub|replace|subtitles)$")
    voice_gender: str = Field(default="female", pattern=r"^(female|male)$")
    voice: str = Field(default="", max_length=80)
    rate: int = Field(default=0, ge=-30, le=30)
    original_volume: float = Field(default=0.15, ge=0, le=1)


@router.post("/api/assistant/translate", status_code=201)
def do_translate(b: TranslateIn) -> dict:
    s = get_settings()
    try:
        ctx = common.video_context(s, b.job_id, b.file)
    except ProviderError as e:
        raise _err(e) from e
    if not ctx["cues"]:
        raise HTTPException(400, "This video has no subtitles to translate. Create the reel with captions first.")
    if b.audio != "subtitles" and not s.edge_tts_enabled:
        raise HTTPException(400, "Dubbing needs Edge TTS (EDGE_TTS_ENABLED=false). Choose 'subtitles only'.")
    if b.target_lang == ctx["lang"]:
        raise HTTPException(400, f"The video is already in {common.lang_name(b.target_lang)}")
    title = f"{ctx['title'][:140]} → {common.lang_name(b.target_lang)}"
    return job_out(JobRepo(s).create("translate", b.model_dump(), title=title))


class CueIn(BaseModel):
    start: float = Field(ge=0, le=36000)
    end: float = Field(gt=0, le=36000)
    text: str = Field(max_length=2000)


class TranslateDraftIn(BaseModel):
    voice_gender: str = Field(default="female", pattern=r"^(female|male)$")
    preset_id: str = Field(default="", pattern=r"^([0-9a-f]{32})?$")
    rate: int = Field(default=0, ge=-30, le=30)
    translation_model: str = Field(default="", pattern=r"^(gemini-[a-zA-Z0-9.-]{1,64})?$")
    """Translate to text only. The source is a finished reel, a finished analysis of an uploaded video, or pasted subtitles."""

    target_lang: LangCode
    job_id: str = Field(default="", pattern=r"^([0-9a-f]{32})?$")
    file: str = Field(default="", pattern=r"^([\w.-]{1,120}\.mp4)?$")
    analyze_job_id: str = Field(default="", pattern=r"^([0-9a-f]{32})?$")
    cues: list[CueIn] = Field(default_factory=list, max_length=5000)
    permission_project: movie_dubbing.Id | None = None
    source_lang: str = Field(default="", max_length=8)


@router.post("/api/assistant/translate/draft", status_code=201)
def translate_draft(b: TranslateDraftIn) -> dict:
    s = get_settings()
    params: dict = {"target_lang": b.target_lang, "source_lang": b.source_lang, "translation_model": b.translation_model}
    movie_dubbing.require_open(s, b.permission_project)
    if b.permission_project:
        params["permission_project"] = b.permission_project
    params.update(voice_gender=b.voice_gender, preset_id=b.preset_id, rate=b.rate)
    title = "Pasted subtitles"
    if b.job_id and b.file:
        try:
            v = common.video_context(s, b.job_id, b.file)
        except ProviderError as e:
            raise _err(e) from e
        if not v["cues"]:
            raise HTTPException(400, "This video has no subtitles to translate. Paste its subtitles, or create the reel with captions.")
        params |= {"job_id": b.job_id, "file": b.file}
        title = v["title"]
    elif b.analyze_job_id:
        j = JobRepo(s).get(b.analyze_job_id)
        if not j or j["kind"] != "analyze" or j["status"] != "done":
            raise HTTPException(400, "The transcription is not finished")
        params["keep_timing"] = True
        params["cues"] = (j["result"] or {}).get("transcript") or []
        params["source_lang"] = b.source_lang or (j["result"] or {}).get("language") or ""
        title = j["title"].removeprefix("Analyze: ")
        if not params["cues"]:
            raise HTTPException(400, "No speech was transcribed in this video")
    elif b.cues:
        params["cues"] = [c.model_dump() for c in b.cues]
    else:
        raise HTTPException(400, "Choose a video or paste subtitles")
    return job_out(JobRepo(s).create("translate_draft", params, title=f"{title[:140]} → {common.lang_name(b.target_lang)} (draft)"))


class SegmentIn(CueIn):
    recording: movie_dubbing.Id | None = None
    cue_id: movie_dubbing.Id | None = None
    character_id: movie_dubbing.Id | None = None
    generation: int = Field(default=0, ge=0)
    character_generation: int = Field(default=0, ge=0)
    emotion: str = Field(default="", max_length=80)
    delivery: Delivery | None = None
    rate: int = Field(default=0, ge=-30, le=30)
    speaker: str = Field(default="", max_length=80)
    cast: str = Field(default="", pattern=r"^(female|male|[0-9a-f]{32})?$")
    source: str = Field(default="", max_length=2000)


class TextRegion(BaseModel):
    mode: str = Field(pattern="^(box|blur)$")
    x: float = Field(ge=0, lt=100)
    y: float = Field(ge=0, lt=100)
    w: float = Field(gt=0, le=100)
    h: float = Field(gt=0, le=100)

    @model_validator(mode="after")
    def bounds(self) -> TextRegion:
        if self.x + self.w > 100.000001 or self.y + self.h > 100.000001:
            raise ValueError("Select a rectangle inside the video.")
        return self


class TranslateRenderIn(BaseModel):
    """Render a reviewed translation over a finished reel or an uploaded video."""

    authorized_recordings: StrictBool = False

    target_lang: LangCode
    khmer_only: StrictBool = False
    allow_slowdown: StrictBool = False
    fit_only: StrictBool = False
    measure_only: StrictBool = False
    next_start: float | None = Field(default=None, ge=0, le=36000)
    translation_model: str = Field(default="", pattern=r"^(gemini-[a-zA-Z0-9.-]{1,64})?$")
    region: TextRegion | None = None
    project_id: movie_dubbing.Id | None = None
    audio_index: int = Field(default=0, ge=0, le=63)
    segments: list[SegmentIn] = Field(max_length=5000)
    job_id: str = Field(default="", pattern=r"^([0-9a-f]{32})?$")
    file: str = Field(default="", pattern=r"^([\w.-]{1,120}\.mp4)?$")
    asset_id: str = Field(default="", pattern=r"^([0-9a-f]{32})?$")
    source_lang: str = Field(default="", max_length=8)
    model: str = Field(default="", max_length=120)
    audio: str = Field(default="dub", pattern=r"^(dub|replace|subtitles|background)$")
    preset_id: str = Field(default="", pattern=r"^([0-9a-f]{32})?$")
    separate_vocals: StrictBool = False
    burn: bool = True
    voice_gender: str = Field(default="female", pattern=r"^(female|male)$")
    voice: str = Field(default="", max_length=80)
    rate: int = Field(default=0, ge=-30, le=30)
    original_volume: float = Field(default=0.15, ge=0, le=1)


    @model_validator(mode="after")
    def validate_options(self) -> TranslateRenderIn:
        if self.measure_only and not self.fit_only:
            raise ValueError("Timing checks require fit_only")
        if self.fit_only and (self.audio not in ("dub", "replace") or not all(s.text.strip() for s in self.segments)):
            raise ValueError("Timing checks need non-empty dubbed lines")
        if self.fit_only and not self.measure_only and len(self.segments) != 1:
            raise ValueError("Re-fit needs one non-empty dubbed line")
        if self.audio == "background":
            if self.segments or self.preset_id:
                raise ValueError("Background-only output cannot include dialogue")
        elif not self.segments:
            raise ValueError("Supply translated lines")
        if self.preset_id and self.audio not in ("dub", "replace"):
            raise ValueError("Choose a dubbed audio mode for a cloned voice")
        if self.separate_vocals and self.audio != "dub":
            raise ValueError("Background separation is only available with mixed dubbing")
        return self


@router.post("/api/assistant/translate/render", status_code=201)
def translate_render(b: TranslateRenderIn) -> dict:
    from .repository import AssetRepo

    s = get_settings()
    if any(x.end <= x.start for x in b.segments):
        raise HTTPException(400, "Every line needs an end time after its start time")
    if b.project_id and b.job_id:
        raise HTTPException(400, "Movie projects use a library video")
    movie_dubbing.require_project(s, b.project_id, b.asset_id, b.audio_index)
    if any(row.recording for row in b.segments):
        if not b.project_id or not b.authorized_recordings:
            raise HTTPException(403, "Confirm rights to the movie performances")
        assets = AssetRepo(s)
        for key in {x.recording for x in b.segments if x.recording}:
            if not key or (assets.get(key) or {}).get("kind") != "audio":
                raise HTTPException(422, "Missing recording")
    choices = {row.cast or b.preset_id for row in b.segments if row.text.strip() and not row.recording}
    presets = {v for v in choices if len(v) == 32}
    if presets:
        from .assistant import translate

        if b.audio not in ("dub", "replace"):
            raise HTTPException(400, "Choose a dubbed audio mode for a cloned voice")
        try:
            for preset in presets:
                translate.clone_voice(s, preset, b.target_lang)
        except ProviderError as exc:
            raise _err(exc) from exc
    if choices - presets and b.audio in ("dub", "replace") and not s.edge_tts_enabled:
        raise HTTPException(400, "Enable Edge TTS or choose an authorized local clone")
    if b.job_id and b.file:
        try:
            title = common.video_context(s, b.job_id, b.file)["title"]
        except ProviderError as e:
            raise _err(e) from e
    else:
        a = AssetRepo(s).get(b.asset_id) if b.asset_id else None
        if not a or a["kind"] != "video":
            raise HTTPException(400, "Choose the video to translate")
        title = a["original_name"]
    return job_out(JobRepo(s).create("translate", b.model_dump(), title=f"{title[:140]} → {common.lang_name(b.target_lang)}"))


# ------------------------------------------------------------------ YouTube Trend Finder (official API only)
REGION = r"^[A-Z]{2}$"


@router.get("/api/trends/status")
def trends_status() -> dict:
    return trends.status(get_settings())


@router.get("/api/trends/categories")
def trends_categories(region: str = Query(default="KH", pattern=REGION)) -> list[dict]:
    try:
        return trends.categories(get_settings(), region)
    except ProviderError as e:
        raise _err(e) from e


class TrendingIn(BaseModel):
    region: str = Field(default="KH", pattern=REGION)
    category: str = Field(default="", pattern=r"^\d{0,3}$")
    refresh: bool = False


@router.post("/api/trends/trending")
def trends_trending(b: TrendingIn) -> dict:
    try:
        return trends.trending(get_settings(), b.region, b.category, refresh=b.refresh)
    except ProviderError as e:
        raise _err(e) from e


class TrendSearchIn(BaseModel):
    query: str = Field(min_length=2, max_length=100)
    region: str = Field(default="KH", pattern=REGION)
    days: int = Field(default=7, ge=1, le=30)
    lang: str = Field(default="", pattern=r"^([a-z]{2})?$")
    shorts: bool = True
    refresh: bool = False


@router.post("/api/trends/search")
def trends_search(b: TrendSearchIn) -> dict:
    try:
        return trends.search(get_settings(), b.query, b.region, b.days, b.lang, b.shorts, refresh=b.refresh)
    except ProviderError as e:
        raise _err(e) from e


class TrendIdeasIn(BaseModel):
    titles: list[str] = Field(default_factory=list, max_length=50)
    keywords: list[str] = Field(default_factory=list, max_length=30)
    lang: str = Field(default="km", pattern=r"^(en|km)$")
    use_llm: bool = True


@router.post("/api/trends/ideas")
def trends_ideas(b: TrendIdeasIn) -> dict:
    try:
        return trends.ideas(get_settings(), [t[:200] for t in b.titles], [k[:60] for k in b.keywords], b.lang, b.use_llm)
    except ProviderError as e:
        raise _err(e) from e


# ------------------------------------------------------------------ comment reply assistant (never posts on its own)
CID = r"^[\w.-]{6,120}$"


@router.get("/api/comments/status")
def comments_status() -> dict:
    return comments.status(get_settings())


@router.get("/api/comments")
def comments_list(status: str = Query(default="", pattern=r"^(new|drafted|replied|ignored)?$"),
                  kind: str = Query(default="", pattern=r"^(question|complaint|praise|spam|other)?$")) -> list[dict]:
    return comments.list_comments(get_settings(), status, kind)


@router.post("/api/comments/fetch")
def comments_fetch() -> dict:
    return comments.fetch(get_settings(), force=True)


class DraftIn(BaseModel):
    lang: str | None = Field(default=None, pattern=r"^(en|km)$")
    use_llm: bool = True


@router.post("/api/comments/{cid}/draft")
def comments_draft(b: DraftIn, cid: str = Path(pattern=CID)) -> dict:
    try:
        return comments.draft(get_settings(), cid, b.lang, b.use_llm)
    except ProviderError as e:
        raise _err(e) from e


class DraftTextIn(BaseModel):
    text: str = Field(max_length=1000)


@router.put("/api/comments/{cid}/draft")
def comments_set_draft(b: DraftTextIn, cid: str = Path(pattern=CID)) -> dict:
    try:
        return comments.set_draft(get_settings(), cid, b.text)
    except ProviderError as e:
        raise _err(e) from e


class IgnoreIn(BaseModel):
    ignored: bool = True


@router.post("/api/comments/{cid}/ignore")
def comments_ignore(b: IgnoreIn, cid: str = Path(pattern=CID)) -> dict:
    try:
        return comments.set_ignored(get_settings(), cid, b.ignored)
    except ProviderError as e:
        raise _err(e) from e


class ReplyIn(BaseModel):
    text: str = Field(min_length=1, max_length=1000)
    confirm: bool = False  # the UI sends true only from the per-comment Post button after the user confirms


@router.post("/api/comments/{cid}/reply")
def comments_reply(b: ReplyIn, cid: str = Path(pattern=CID)) -> dict:
    try:
        return comments.reply(get_settings(), cid, b.text, confirm=b.confirm)
    except ProviderError as e:
        raise _err(e) from e


# ------------------------------------------------------------------ growth
@router.get("/api/assistant/analytics")
def analytics_summary() -> dict:
    return growth.summary(get_settings())


@router.get("/api/assistant/posting-times")
def posting_times(platform: str | None = Query(default=None, pattern=r"^(facebook|tiktok|youtube)$")) -> dict:
    return growth.posting_times(get_settings(), platform)


class OrganicIn(VideoIn):
    use_ai: bool = False


@router.post("/api/assistant/organic")
def organic(b: OrganicIn) -> dict:
    try:
        return growth.organic(get_settings(), b.job_id, b.file, b.use_ai)
    except ProviderError as e:
        raise _err(e) from e


class StrategyIn(BaseModel):
    category: str = Field(default="cambodian_history", max_length=40)
    lang: str = Field(default="km", pattern=r"^(en|km)$")
    days: int = Field(default=7, ge=1, le=14)
    per_day: int = Field(default=3, ge=1, le=6)
    use_llm: bool = True
    custom: list[str] = Field(default_factory=list, max_length=200)


@router.post("/api/assistant/strategy")
def strategy(b: StrategyIn) -> dict:
    try:
        return growth.strategy(get_settings(), b.category, b.lang, b.days, b.per_day, b.use_llm, b.custom)
    except ProviderError as e:
        raise _err(e) from e


class RescheduleIn(BaseModel):
    scheduled_at: str = Field(default="", max_length=40)


@router.post("/api/publish/jobs/{pid}/reschedule")
def reschedule(pid: str, b: RescheduleIn) -> dict:
    """Change the time of a post that has not started uploading (approval state is kept)."""
    from .api_publish import parse_when
    from .publish import service

    s = get_settings()
    when = parse_when(b.scheduled_at)
    if when is not None and when < time.time() - 60:
        raise HTTPException(400, "The new time is in the past")
    with session(s) as c:
        n = c.execute("UPDATE publish_jobs SET scheduled_at=?, updated_at=?, message='Rescheduled' WHERE id=? AND "
                      "status IN ('awaiting_approval','queued') AND remote_id=''", (when, time.time(), pid)).rowcount
    if not n:
        raise HTTPException(400, "Only posts that are waiting (not uploading or published) can be rescheduled")
    return service.public(service.get(s, pid))  # type: ignore[arg-type]


# ------------------------------------------------------------------ paid promotion (prep only)
@router.get("/api/assistant/paid")
def paid_status() -> dict:
    s = get_settings()
    return paid.status(s) | {"plans": paid.plans(s)}


class PlanIn(VideoIn):
    platform: str = Field(pattern=r"^(facebook|tiktok|youtube)$")
    budget_usd: float = Field(gt=0, le=paid.MAX_BUDGET)
    days: int = Field(default=3, ge=1, le=30)
    objective: str = Field(default="views", max_length=20)
    audience: str = Field(default="", max_length=500)


@router.post("/api/assistant/paid/plans", status_code=201)
def paid_create(b: PlanIn) -> dict:
    try:
        return paid.create(get_settings(), platform=b.platform, job_id=b.job_id, file=b.file, budget_usd=b.budget_usd, days=b.days,
                           objective=b.objective, audience=b.audience)
    except ProviderError as e:
        raise _err(e) from e


class ApproveIn(BaseModel):
    confirm_budget_usd: float = Field(gt=0, le=paid.MAX_BUDGET)
    confirm_text: str = Field(max_length=60)


@router.post("/api/assistant/paid/plans/{pid}/approve")
def paid_approve(pid: str, b: ApproveIn) -> dict:
    try:
        return paid.approve(get_settings(), pid, b.confirm_budget_usd, b.confirm_text)
    except ProviderError as e:
        raise _err(e) from e


class BudgetIn(BaseModel):
    budget_usd: float = Field(gt=0, le=paid.MAX_BUDGET)
    days: int = Field(ge=1, le=30)


@router.put("/api/assistant/paid/plans/{pid}")
def paid_update(pid: str, b: BudgetIn) -> dict:
    try:
        return paid.update_budget(get_settings(), pid, b.budget_usd, b.days)
    except ProviderError as e:
        raise _err(e) from e


@router.post("/api/assistant/paid/plans/{pid}/cancel")
def paid_cancel(pid: str) -> dict:
    try:
        return paid.cancel(get_settings(), pid)
    except ProviderError as e:
        raise _err(e) from e


# ------------------------------------------------------------------ chat
class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    job_id: str | None = Field(default=None, pattern=JOB)
    file: str | None = Field(default=None, pattern=FILE)


@router.post("/api/assistant/chat")
def do_chat(b: ChatIn) -> dict:
    try:
        return chat.respond(get_settings(), b.message, b.job_id, b.file)
    except ProviderError as e:
        raise _err(e) from e


@router.get("/api/assistant/chat")
def chat_history(limit: int = Query(default=50, ge=1, le=200)) -> list[dict]:
    return chat.history(get_settings(), limit)


@router.delete("/api/assistant/chat")
def chat_clear() -> dict:
    chat.clear(get_settings())
    return {"cleared": True}
