"""HTTP routes for Khmer/English quality tools: dictionary, proofreading, caption timing/editing and language review."""

from __future__ import annotations

import time

from fastapi import APIRouter, File, HTTPException, Path, Query, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

from . import khmer_quality, lexicon, textcheck, textlibrary
from .assistant import langreview
from .config import get_settings
from .providers import ProviderError

router = APIRouter()
ID = r"^[0-9a-f]{32}$"
JOB = r"^[0-9a-f]{32}$"
FILE = r"^[\w.-]{1,120}\.mp4$"
LANG = r"^(en|km)$"


def _err(e: Exception) -> HTTPException:
    return HTTPException(400, str(e))


# ------------------------------------------------------------------ dictionary
@router.get("/api/lexicon")
def lexicon_list(lang: str | None = Query(default=None, pattern=LANG)) -> list[dict]:
    return lexicon.entries(get_settings(), lang)


@router.post("/api/lexicon", status_code=201)
def lexicon_add(b: lexicon.EntryIn) -> dict:
    try:
        return lexicon.add(get_settings(), b)
    except lexicon.LexiconError as e:
        raise _err(e) from e


@router.put("/api/lexicon/{eid}")
def lexicon_update(b: lexicon.EntryIn, eid: str = Path(pattern=ID)) -> dict:
    try:
        return lexicon.update(get_settings(), eid, b)
    except lexicon.LexiconError as e:
        raise HTTPException(404 if "not found" in str(e) else 400, str(e)) from e


@router.delete("/api/lexicon/{eid}")
def lexicon_delete(eid: str = Path(pattern=ID)) -> dict:
    if not lexicon.delete(get_settings(), eid):
        raise HTTPException(404, "Entry not found")
    return {"deleted": eid}


@router.get("/api/lexicon/export.csv")
def lexicon_export() -> Response:
    return Response(lexicon.export_csv(get_settings()), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="tufu-dictionary-{time.strftime("%Y%m%d")}.csv"'})


@router.post("/api/lexicon/import")
async def lexicon_import(file: UploadFile = File(...), dry_run: bool = Query(default=True)) -> dict:
    raw = await file.read(25 * 1024 * 1024 + 1)
    if len(raw) > 25 * 1024 * 1024:
        raise HTTPException(413, "CSV too large (max 25 MB)")
    try:
        return lexicon.import_csv(get_settings(), raw.decode("utf-8", errors="replace"), dry_run=dry_run)
    except lexicon.LexiconError as e:
        raise _err(e) from e


class SpeakIn(BaseModel):
    text: str = Field(min_length=1, max_length=3000)
    lang: str = Field(pattern=LANG)


@router.post("/api/lexicon/spoken")
def lexicon_spoken(b: SpeakIn) -> dict:
    """What the voice will read after the pronunciation dictionary is applied."""
    text, used = lexicon.spoken_for(get_settings(), b.text, b.lang)
    return {"text": text, "replaced": [{"term": w, "spoken": s} for w, s in used]}


# ------------------------------------------------------------------ proofreading
class ProofIn(BaseModel):
    text: str = Field(min_length=1, max_length=20000)
    lang: str = Field(pattern=LANG)
    ai: bool = False


@router.post("/api/proofread")
def proofread(b: ProofIn) -> dict:
    s = get_settings()
    out = textcheck.proofread(b.text, b.lang, lexicon.entries(s, b.lang))
    out["ai"] = None
    if b.ai:
        try:
            out["ai"] = textcheck.ai_suggestions(s, b.text[:4000], b.lang)
        except ProviderError as e:
            out["ai"] = {"suggestions": [], "error": str(e)[:300]}
    return out


# ------------------------------------------------------------------ captions of a finished video
class QualityIn(BaseModel):
    text: str = Field(min_length=1, max_length=8000)
    topic: str = Field(default="", max_length=300)
    source: str = Field(default="", max_length=8000)  # the English text when this is a translation
    names: list[str] = Field(default_factory=list, max_length=30)
    correct: bool = False


@router.post("/api/khmer-quality")
def khmer_check(b: QualityIn) -> dict:
    """Khmer quality director: rules, dictionary and (with Gemini) meaning and grammar. ``correct``: also one round of corrections."""
    fn = khmer_quality.improve if b.correct else khmer_quality.check
    return fn(get_settings(), b.text, b.topic, tuple(n for n in b.names if n.strip()), source=b.source)


@router.get("/api/text-library")
def library(lang: str = Query(default="", pattern=r"^(|km|en)$"), approved: bool | None = None) -> list[dict]:
    return textlibrary.entries(get_settings(), lang, approved)


@router.post("/api/text-library", status_code=201)
def library_add(b: textlibrary.EntryIn) -> dict:
    return textlibrary.add(get_settings(), b)


class ApproveIn(BaseModel):
    approved: bool


@router.patch("/api/text-library/{eid}")
def library_approve(b: ApproveIn, eid: str = Path(pattern=ID)) -> dict:
    r = textlibrary.approve(get_settings(), eid, b.approved)
    if not r:
        raise HTTPException(404, "Text not found")
    return r


@router.delete("/api/text-library/{eid}")
def library_delete(eid: str = Path(pattern=ID)) -> dict:
    if not textlibrary.delete(get_settings(), eid):
        raise HTTPException(404, "Text not found")
    return {"deleted": True}


class CuesIn(BaseModel):
    cues: list[dict] = Field(min_length=1, max_length=5000)


class TimingIn(CuesIn):
    duration: float | None = Field(default=None, gt=0, le=36000)
    offset: float = Field(default=0.0, ge=-60, le=60)
    min_dur: float = Field(default=0.8, ge=0.2, le=5)


@router.post("/api/captions/fix-timing")
def captions_fix_timing(b: TimingIn) -> dict:
    return textcheck.fix_timing(b.cues, b.duration, b.offset, b.min_dur)


@router.get("/api/language/captions")
def captions_get(job_id: str = Query(pattern=JOB), file: str = Query(pattern=FILE)) -> dict:
    s = get_settings()
    try:
        d = langreview.load_captions(s, job_id, file)
        d["review"] = langreview.status(s, job_id, file)
    except ProviderError as e:
        raise _err(e) from e
    vocab = lexicon.entries(s, d["lang"])
    d["issues"] = [{"index": i, **{k: v for k, v in x.items()}} for i, c in enumerate(d["cues"])
                   for x in textcheck.proofread(c["text"], d["lang"], vocab)["issues"]]
    tf = textcheck.fix_timing(d["cues"], d["duration"]) if d["cues"] else {"warnings": [], "changes": []}
    d["timing"], d["timing_fixable"] = tf["warnings"], len(tf["changes"])
    return d


class SaveCuesIn(CuesIn):
    job_id: str = Field(pattern=JOB)
    file: str = Field(pattern=FILE)


@router.put("/api/language/captions")
def captions_put(b: SaveCuesIn) -> dict:
    s = get_settings()
    try:
        d = langreview.save_captions(s, b.job_id, b.file, b.cues)
        d["review"] = langreview.status(s, b.job_id, b.file)
    except (ProviderError, ValueError, TypeError) as e:
        raise _err(e) from e
    return d


# ------------------------------------------------------------------ human review
@router.get("/api/language/reviews")
def reviews() -> dict:
    s = get_settings()
    return {"required": s.require_khmer_review, "videos": langreview.pending(s)}


class ReviewIn(BaseModel):
    job_id: str = Field(pattern=JOB)
    file: str = Field(pattern=FILE)
    status: str = Field(pattern=r"^(approved|changes_needed)$")
    note: str = Field(default="", max_length=500)


@router.post("/api/language/review")
def review_set(b: ReviewIn) -> dict:
    try:
        return langreview.set_status(get_settings(), b.job_id, b.file, b.status, b.note)
    except ProviderError as e:
        raise _err(e) from e
