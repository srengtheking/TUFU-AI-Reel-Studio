"""Human language review of finished videos + editing their caption files (transcript / translation correction).

Khmer narration, transcripts and translations are machine-made and can be wrong (similar-sounding spellings,
names). With REQUIRE_KHMER_REVIEW=true (default) a Khmer video cannot be approved for publishing or exported as a
posting kit until a person marks its text as checked. The approval is tied to the caption file's content: editing
the captions afterwards needs a new check.

Caption edits rewrite the SRT/VTT sidecar files next to the MP4 (the first edit keeps ``<name>.orig.srt``). Captions
already burned into the picture and dubbed audio do not change; re-render the video for that.
"""

from __future__ import annotations

import hashlib
import shutil
import time
from pathlib import Path

from ..config import Settings
from ..db import session
from ..media import captions as cap
from . import common

STATUSES = ("approved", "changes_needed")


class ReviewError(common.AssistantError):
    pass


def caption_file(path: Path) -> Path | None:
    for p in (path.with_suffix(".srt"), path.parent / "captions.srt"):
        if p.is_file():
            return p
    return None


def _fingerprint(path: Path) -> str:
    srt = caption_file(path)
    h = hashlib.sha256(common.fingerprint(path).encode())
    if srt:
        h.update(srt.read_bytes())
    return h.hexdigest()[:32]


def required(settings: Settings, job: dict) -> bool:
    return settings.require_khmer_review and common.job_language(job) == "km"


def status(settings: Settings, job_id: str, file: str) -> dict:
    job, path = common.video_path(settings, job_id, file)
    with session(settings) as c:
        r = c.execute("SELECT * FROM language_reviews WHERE job_id=? AND file=?", (job_id, file)).fetchone()
    st = "needs_review"
    if r:
        st = r["status"] if r["fingerprint"] == _fingerprint(path) or r["status"] != "approved" else "changed"
    return {"required": required(settings, job), "status": st, "note": r["note"] if r else "",
            "reviewed_at": r["reviewed_at"] if r else None, "lang": common.job_language(job)}


def set_status(settings: Settings, job_id: str, file: str, st: str, note: str = "") -> dict:
    if st not in STATUSES:
        raise ReviewError("Status must be approved or changes_needed")
    _, path = common.video_path(settings, job_id, file)
    with session(settings) as c:
        c.execute("INSERT INTO language_reviews (job_id, file, status, note, fingerprint, reviewed_at) VALUES (?,?,?,?,?,?) "
                  "ON CONFLICT(job_id, file) DO UPDATE SET status=excluded.status, note=excluded.note, "
                  "fingerprint=excluded.fingerprint, reviewed_at=excluded.reviewed_at",
                  (job_id, file, st, note.strip()[:500], _fingerprint(path), time.time()))
    return status(settings, job_id, file)


def blocker(settings: Settings, job_id: str, file: str) -> str | None:
    """Publish gate text when a required review is missing (None = OK)."""
    try:
        s = status(settings, job_id, file)
    except common.AssistantError:
        return None
    if not s["required"] or s["status"] == "approved":
        return None
    why = {"changed": "the captions changed after your check", "changes_needed": "you marked it as needing changes"}.get(s["status"], "")
    return ("Khmer text not yet checked by a person" + (f" ({why})" if why else "") +
            ": open Language check → Review & captions, check narration and captions, then mark it as checked")


# The whole text must fit in one Telegram message next to the rest of the approval card (TEXT_MAX 4096).
APPROVAL_TEXT_MAX = 1800


def review_text(settings: Settings, job_id: str, file: str) -> str:
    """The narration/caption text a person checks (one cue per line), or "" when there are no captions."""
    try:
        _, path = common.video_path(settings, job_id, file)
    except common.AssistantError:
        return ""
    srt = caption_file(path)
    return "\n".join(c["text"].strip() for c in common._srt_text(srt) if c["text"].strip()) if srt else ""


def in_approval(settings: Settings, job_id: str, file: str) -> bool:
    """True when the missing Khmer check will be done by the person approving the post: KHMER_REVIEW_IN_APPROVAL is on,
    a check is still needed, and the whole text fits in the approval message (so the person really sees all of it)."""
    if not settings.khmer_review_in_approval or blocker(settings, job_id, file) is None:
        return False
    try:
        st = status(settings, job_id, file)
    except common.AssistantError:
        return False
    if st["status"] == "changes_needed":  # the owner asked for changes: approving the post must not override that
        return False
    return 0 < len(review_text(settings, job_id, file)) <= APPROVAL_TEXT_MAX


def confirm_by_approval(settings: Settings, job_id: str, file: str, actor: str) -> bool:
    """Record the Khmer check as done by the person who approved the post (only when ``in_approval``)."""
    if not in_approval(settings, job_id, file):
        return False
    set_status(settings, job_id, file, "approved", f"Checked with the publish approval by {actor}")
    return True


def pending(settings: Settings, limit: int = 100) -> list[dict]:
    """Khmer videos with their review state (newest first)."""
    out = []
    for v in common.list_videos(settings, limit=limit):
        if v["lang"] != "km":
            continue
        try:
            out.append(v | {"review": status(settings, v["job_id"], v["file"])})
        except common.AssistantError:
            continue
    return out


# ------------------------------------------------------------------ captions of a finished video
def load_captions(settings: Settings, job_id: str, file: str) -> dict:
    job, path = common.video_path(settings, job_id, file)
    srt = caption_file(path)
    cues = []
    if srt:
        try:
            cues = [{"start": round(c.start, 3), "end": round(c.end, 3), "text": c.text} for c in cap.parse_subtitles(srt.read_text(encoding="utf-8"))]
        except (OSError, ValueError) as e:
            raise ReviewError(f"Caption file cannot be read: {e}") from e
    from ..media.ffmpeg import media_info

    source = None
    p = job.get("params") or {}
    if job["kind"] == "translate" and p.get("job_id") and p.get("file"):
        try:  # translation editing: show the original-language cues next to the translated ones
            src = load_captions(settings, p["job_id"], p["file"])
            source = {"lang": src["lang"], "cues": src["cues"]}
        except common.AssistantError:
            source = None
    sb = (job.get("result") or {}).get("storyboard") or {}
    script = "\n".join(sc.get("narration", "") for sc in sb.get("scenes", []) if sc.get("narration"))
    return {"job_id": job_id, "file": file, "title": job["title"], "kind": job["kind"], "lang": common.job_language(job),
            "duration": round(media_info(path).duration, 3), "cues": cues, "has_file": bool(srt),
            "edited": bool(srt and srt.with_name(srt.stem + ".orig.srt").is_file()), "source": source, "script": script,
            "video_url": f"/media/{job_id}/{file}"}


def save_captions(settings: Settings, job_id: str, file: str, cues: list[dict]) -> dict:
    _, path = common.video_path(settings, job_id, file)
    clean = []
    for c in cues:
        text = str(c.get("text") or "").strip()
        a, b = float(c.get("start") or 0), float(c.get("end") or 0)
        if not text:
            continue
        if b <= a:
            raise ReviewError(f"Cue '{text[:30]}' ends before it starts")
        clean.append(cap.Cue(a, b, text))
    if not clean:
        raise ReviewError("No captions to save")
    srt = caption_file(path) or path.with_suffix(".srt")
    orig = srt.with_name(srt.stem + ".orig.srt")
    if srt.is_file() and not orig.exists():
        shutil.copy2(srt, orig)  # the first edit keeps the generated captions
    tmp = srt.with_name(srt.name + ".part")
    tmp.write_text(cap.to_srt(clean), encoding="utf-8")
    tmp.replace(srt)
    vtt = srt.with_suffix(".vtt")
    tmp = vtt.with_name(vtt.name + ".part")
    tmp.write_text(cap.to_vtt(clean), encoding="utf-8")
    tmp.replace(vtt)
    return load_captions(settings, job_id, file)
