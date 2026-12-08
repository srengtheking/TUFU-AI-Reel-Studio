"""AI Voice Cleaner API: status, clean a recording (job ``voice_clean``), results, audio/waveform files and the
original-vs-cleaned cloning comparison (job ``voice_clone_compare``, consent required)."""

from __future__ import annotations

import re

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, model_validator

from .api import job_out
from .config import get_settings
from .repository import AssetRepo, JobRepo
from .schemas import CONSENT_MIN
from .voiceclean import client, pipeline

router = APIRouter()
FILE_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,40}\.(wav|png)$")
SHOWN = {"original.wav", "cleaned.wav", "reference.wav", "reference-original.wav", "rest.wav", "removed-noise.wav",
         "clone-original.wav", "clone-cleaned.wav", "original.png", "cleaned.png", "autoclone-preview.wav"}


@router.get("/api/voice-cleaner/status")
def status() -> dict:
    from .heavy import holder

    s = get_settings()
    sr, why = pipeline.model_sample_rate(s)
    return {"enabled": s.voice_cleaner_enabled, "service": client.status(s), "defaults": pipeline.defaults(s),
            "speaker_selection": s.voice_speaker_selection_enabled, "use_clean_reference": s.voice_clone_use_clean_reference,
            "preserve_original": s.voice_preserve_original, "device": s.voice_cleaner_device, "local_only": s.local_only,
            "reference": {"min_seconds": s.voice_ref_min_seconds, "max_seconds": s.voice_ref_max_seconds, "sample_rate": sr,
                          "sample_rate_source": why},
            "heavy_task": holder(s) or None,
            "fallback": "FFmpeg only (energy VAD + FFT denoiser + loudness); background music cannot be removed without the service"}


class CleanIn(BaseModel):
    asset_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    auto: bool | None = None
    music: bool | None = None
    noise: bool | None = None
    echo: str | None = Field(default=None, pattern=r"^(auto|true|false|AUTO|TRUE|FALSE)$")
    trim: bool | None = None
    normalize: bool | None = None
    range: list[float] | None = Field(default=None, min_length=2, max_length=2)  # part of the upload to use (trim)
    speaker: int | None = Field(default=None, ge=0, le=9)
    segment: list[float] | None = Field(default=None, min_length=2, max_length=2)  # manual reference, in cleaned-audio seconds

    @model_validator(mode="after")
    def _spans(self) -> CleanIn:
        for span in (self.range, self.segment):
            if span and not (0 <= span[0] < span[1]):
                raise ValueError("start must be before end")
        if self.segment and self.segment[1] - self.segment[0] > 60:
            raise ValueError("a manual reference segment can be at most 60 seconds")
        return self


def _opts(b: CleanIn) -> dict:
    s = get_settings()
    o = pipeline.defaults(s)
    for k in ("auto", "music", "noise", "trim", "normalize"):
        if getattr(b, k) is not None:
            o[k] = getattr(b, k)
    if b.echo is not None:
        o["echo"] = b.echo.lower()
    if b.range:
        o["range"] = [round(b.range[0], 2), round(b.range[1], 2)]
    if b.speaker is not None:
        o["speaker"] = b.speaker
    if b.segment:
        o["segment"] = [round(b.segment[0], 2), round(b.segment[1], 2)]
    return o


def _out(row: dict) -> dict:
    s = get_settings()
    job = JobRepo(s).get(row["job_id"]) if row.get("job_id") else None
    st = row["status"]
    if job and st in ("queued", "running") and job["status"] in ("failed", "cancelled"):
        st = job["status"]
    base = f"/api/voice-cleaner/cleanings/{row['id']}/files/"
    res = row["result"]
    return {**row, "status": st, "job": job_out(job) if job else None,
            "urls": {n: base + n for n in res.get("files", []) + [res.get("removed") or ""] if n in SHOWN}
            | ({f"clone-{k}.wav": base + f"clone-{k}.wav" for k in ("original", "cleaned")} if res.get("compare") else {})}


@router.post("/api/voice-cleaner/clean", status_code=201)
def clean(b: CleanIn) -> dict:
    s = get_settings()
    if not s.voice_cleaner_enabled:
        raise HTTPException(409, "The AI Voice Cleaner is turned off (VOICE_CLEANER_ENABLED=false)")
    a = AssetRepo(s).get(b.asset_id)
    if not a:
        raise HTTPException(404, "Recording not found in the media library")
    if a["kind"] not in ("audio", "video") or (a["kind"] == "video" and not a["has_audio"]):
        raise HTTPException(400, "Choose an audio file or a video with sound")
    row, reused = pipeline.create(s, a, _opts(b))
    if reused:
        return _out(row) | {"reused": True}
    job = JobRepo(s).create("voice_clean", {"cleaning_id": row["id"]}, title=f"Clean voice: {(a['original_name'] or a['filename'])[:60]}")
    pipeline._save(s, row["id"], job_id=job["id"])
    return _out(pipeline.get(s, row["id"])) | {"reused": False}  # type: ignore[arg-type]


@router.get("/api/voice-cleaner/cleanings")
def cleanings(asset_id: str | None = None) -> list[dict]:
    s = get_settings()
    rows = pipeline.for_asset(s, asset_id) if asset_id else pipeline.latest(s)
    return [_out(r) for r in rows]


def _row(cid: str) -> dict:
    if not re.fullmatch(r"[0-9a-f]{32}", cid):
        raise HTTPException(404, "Cleaning not found")
    r = pipeline.get(get_settings(), cid)
    if not r:
        raise HTTPException(404, "Cleaning not found")
    return r


@router.get("/api/voice-cleaner/cleanings/{cid}")
def cleaning(cid: str) -> dict:
    return _out(_row(cid))


@router.get("/api/voice-cleaner/cleanings/{cid}/files/{name}")
def cleaning_file(cid: str, name: str, download: bool = False) -> FileResponse:
    r = _row(cid)
    if not FILE_RE.fullmatch(name) or name not in SHOWN:
        raise HTTPException(404, "File not found")
    p = pipeline.work_dir(get_settings(), r["cache_key"]) / name
    if not p.is_file():
        raise HTTPException(404, "File not found")
    media = "image/png" if name.endswith(".png") else "audio/wav"
    return FileResponse(p, media_type=media, filename=f"voice-{cid[:8]}-{name}" if download else None)


class CompareIn(BaseModel):
    text: str = Field(min_length=2, max_length=400)
    lang: str = Field(default="km", pattern=r"^(km|en)$")
    ref_text: str = Field(default="", max_length=2000)
    consent: bool = False
    consent_statement: str = Field(default="", max_length=500)

    @model_validator(mode="after")
    def _consent(self) -> CompareIn:
        if not self.consent or len(self.consent_statement.strip()) < CONSENT_MIN:
            raise ValueError("Cloning needs your confirmation that this is your voice or that the speaker gave permission "
                             f"(at least {CONSENT_MIN} characters, e.g. 'My own voice, recorded 2026-12-08').")
        return self


@router.post("/api/voice-cleaner/cleanings/{cid}/compare", status_code=201)
def compare(cid: str, b: CompareIn) -> dict:
    s = get_settings()
    r = _row(cid)
    if r["status"] != "done":
        raise HTTPException(409, "Clean the recording first (this cleaning has no usable reference)")
    if not s.voxcpm_url:
        raise HTTPException(409, "VoxCPM2 is not configured: start it with docker compose --profile voxcpm up -d")
    job = JobRepo(s).create("voice_clone_compare", {"cleaning_id": cid, "text": b.text, "lang": b.lang, "ref_text": b.ref_text,
                                                    "consent": b.consent_statement.strip()},
                            title="Compare voice clones: original vs cleaned")
    return job_out(job)


# ------------------------------------------------------------------ automatic voice cloning (job voice_auto_clone)
class AutoCloneIn(BaseModel):
    asset_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    consent: bool = False
    consent_statement: str = Field(default="", max_length=500)
    name: str = Field(default="", max_length=60)
    lang: str = Field(default="auto", pattern=r"^(auto|km|en)$")
    speaker: int | None = Field(default=None, ge=0, le=9)
    clean: bool = True
    ref_text: str = Field(default="", max_length=2000)  # known transcript: skips Whisper
    delivery: str | None = Field(default=None, pattern=r"^(preserve|auto|custom)$")
    custom_delivery: str = Field(default="", max_length=200)
    preview_text: str = Field(default="", max_length=300)
    emotion: bool = True  # Auto Detect Emotion (also needs VOICE_AUTO_EMOTION_DETECTION)
    style: bool = True  # Auto Detect Style (also needs VOICE_AUTO_STYLE_DETECTION)
    segment: list[float] | None = Field(default=None, min_length=2, max_length=2)  # Auto Select Reference off: this part

    @model_validator(mode="after")
    def _consent(self) -> AutoCloneIn:
        if self.segment and not (0 <= self.segment[0] < self.segment[1] <= self.segment[0] + 60):
            raise ValueError("the reference segment must start before it ends and be at most 60 seconds")
        if not self.consent or len(self.consent_statement.strip()) < CONSENT_MIN:
            raise ValueError("Cloning needs your confirmation that this is your voice or that the speaker gave permission "
                             f"(at least {CONSENT_MIN} characters, e.g. 'My own voice, recorded 2026-12-08').")
        if self.delivery == "custom" and not self.custom_delivery.strip():
            raise ValueError("Describe the custom delivery (for example 'calm, warm storytelling')")
        return self


@router.post("/api/voice-cleaner/auto-clone", status_code=201)
def auto_clone(b: AutoCloneIn) -> dict:
    s = get_settings()
    if not s.voice_auto_clone_enabled:
        raise HTTPException(409, "Automatic voice cloning is turned off (VOICE_AUTO_CLONE_ENABLED=false)")
    if s.voice_engine.upper() != "VOXCPM2":
        raise HTTPException(409, f"Automatic cloning needs VOICE_ENGINE=VOXCPM2 (now {s.voice_engine})")
    if not s.voxcpm_url:
        raise HTTPException(409, "VoxCPM2 is not configured: start it with docker compose --profile voxcpm up -d")
    a = AssetRepo(s).get(b.asset_id)
    if not a:
        raise HTTPException(404, "Recording not found in the media library")
    if a["kind"] not in ("audio", "video") or (a["kind"] == "video" and not a["has_audio"]):
        raise HTTPException(400, "Choose an audio file or a video with sound")
    params = b.model_dump(exclude={"consent", "consent_statement"}) | {"consent": b.consent_statement.strip()}
    job = JobRepo(s).create("voice_auto_clone", params, title=f"Auto clone voice: {(a['original_name'] or a['filename'])[:60]}")
    return job_out(job)


@router.get("/api/voice-cleaner/auto-clone/settings")
def auto_clone_settings() -> dict:
    s = get_settings()
    from .voiceclean import autoclone, expressive

    return {"enabled": s.voice_auto_clone_enabled, "engine": s.voice_engine, "device": s.voice_device,
            "auto": {"clean": s.voice_auto_clean_enabled, "emotion": s.voice_auto_emotion_detection, "style": s.voice_auto_style_detection,
                     "language": s.voice_auto_language_detection, "transcribe": s.voice_auto_transcribe,
                     "reference": s.voice_auto_reference_selection},
            "preserve": {"identity": s.voice_preserve_identity, "emotion": s.voice_preserve_emotion, "style": s.voice_preserve_style},
            "require_consent": True, "emotion_model": s.voice_emotion_model,
            "emotion_threshold": {"score": expressive.EMOTION_MIN_SCORE, "margin": expressive.EMOTION_MIN_MARGIN},
            "main_speaker_share": autoclone.MAIN_SPEAKER_SHARE, "style_rules": expressive.RULES,
            "custom_emotions": list(expressive.EMOTION_CONTROL), "custom_styles": list(expressive.STYLE_CONTROL),
            "free_only": True, "local_only": s.local_only}
