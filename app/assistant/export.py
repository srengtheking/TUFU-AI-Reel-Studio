"""Manual publishing kit: everything needed to post one finished reel by hand when direct publishing is unavailable.

ZIP contents: the MP4, its captions (SRT/VTT), the chosen cover, CREDITS.txt, and one folder per platform with
post.txt (title, description, hashtags, settings to switch on, disclosure and credits, upload steps) plus a
rights.json summary. Built from the saved Assistant text, falling back to the job's own title/description. A video
with rights blockers (e.g. imported footage without your confirmation) is not exported. Nothing is uploaded.
"""

from __future__ import annotations

import io
import json
import time
import zipfile

from ..config import Settings
from . import common, metadata, rights

PLATFORMS = ("youtube", "facebook", "tiktok")
STEPS = {
    "youtube": ["Open YouTube Studio → Create → Upload videos and choose video.mp4.",
                "Paste the title and description; add the hashtags at the end of the description.",
                "Thumbnail: upload cover.jpg if you have one (Shorts may ignore custom thumbnails).",
                "Subtitles → Upload file → captions.srt (choose the video's language).",
                "Altered or synthetic content: answer as listed under SETTINGS.",
                "Choose Private or Unlisted first, check it on your phone, then publish."],
    "facebook": ["Open Meta Business Suite (or the Page) → Create reel → upload video.mp4.",
                 "Paste the description with the hashtags.",
                 "Add captions.srt if the composer offers caption upload, or turn on auto captions and correct them.",
                 "Switch on the AI label if listed under SETTINGS.",
                 "Schedule or publish."],
    "tiktok": ["Open TikTok (app or tiktok.com/upload) and upload video.mp4.",
               "Paste the description with the hashtags (TikTok uses one caption field).",
               "More options → AI-generated content: switch on if listed under SETTINGS.",
               "Pick the cover frame; check auto captions (TikTok does not import SRT on every client).",
               "Post or save as draft."],
}


def _post_text(p: str, title: str, desc: str, tags: str, disclosure: list[dict], credits: list[str], checklist: list[dict], lang: str) -> str:
    settings_lines = [f"- {i['text']} ({i['source']['url']})" for i in checklist if i["status"] == "manual"] or ["- No extra labels needed."]
    lines = [f"PLATFORM: {p}", f"LANGUAGE: {lang}", "", "TITLE:", title, "", "DESCRIPTION:", desc, "", "HASHTAGS:", tags or "(none saved: add them in Assistant → Title & text)", "",
             "SETTINGS TO SWITCH ON:", *settings_lines]
    if disclosure:
        lines += ["", "AI USE IN THIS VIDEO:", *[f"- {d['what']} — label needed: {d['needed']}" for d in disclosure]]
    if credits:
        lines += ["", "CREDITS (include in the description where required):", *credits]
    problems = [i for i in checklist if i["status"] in ("fail", "warn")]
    if problems:
        lines += ["", "CHECK BEFORE POSTING:", *[f"- {i['text']}" for i in problems]]
    lines += ["", "STEPS:", *[f"{n}. {s}" for n, s in enumerate(STEPS[p], 1)], "",
              "Post only if you own the content or have permission. Monetization is decided by the platform."]
    return "\n".join(lines) + "\n"


def build(settings: Settings, job_id: str, file: str, platforms: list[str] | None = None) -> tuple[bytes, str]:
    plats = [p for p in (platforms or PLATFORMS) if p in PLATFORMS] or list(PLATFORMS)
    r = rights.check(settings, job_id, file, scan_duplicates=False)
    if r["blockers"]:
        raise rights.RightsError("Cannot export yet: " + " ".join(r["blockers"]))
    ctx = common.video_context(settings, job_id, file)
    saved = metadata.load(settings, job_id, file) or {}
    lang = saved.get("lang") or ctx["lang"]
    title = (saved.get("title") or ctx["title"] or "").strip()
    tags = (saved.get("hashtags") or ctx["hashtags"] or "").strip()
    path = ctx["path"]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(path, "video.mp4", compress_type=zipfile.ZIP_STORED)
        for ext in (".srt", ".vtt"):
            side = path.with_suffix(ext)
            if not side.is_file():
                side = path.parent / f"captions{ext}"
            if side.is_file():
                z.write(side, f"captions{ext}")
        if saved.get("cover"):
            from . import cover

            try:
                z.write(cover.file_for(settings, job_id, file, saved["cover"]), "cover.jpg")
            except common.AssistantError:  # a deleted cover must not stop the export
                pass
        credits_file = settings.jobs_dir / job_id / "out" / "CREDITS.txt"
        if credits_file.is_file():
            z.write(credits_file, "CREDITS.txt")
        for p in plats:
            desc = ((saved.get("descriptions") or {}).get(p) or ctx["description"] or title).strip()
            z.writestr(f"{p}/post.txt", _post_text(p, title, desc, tags, r["disclosure"], r["credits"], r["platforms"][p], lang))
        z.writestr("rights.json", json.dumps({k: r[k] for k in ("status", "warnings", "licences", "originality", "disclosure", "confirmation", "note")},
                                             ensure_ascii=False, indent=2, default=str))
        z.writestr("README.txt", "Manual publishing kit made by TUFU AI Reel Studio on " + time.strftime("%Y-%m-%d %H:%M") +
                   ".\nOpen the folder of the platform you post to and follow post.txt. Nothing was uploaded by the app.\n")
    safe = "".join(ch for ch in title if ch.isalnum() or ch in " -_")[:40].strip().replace(" ", "-") or "reel"
    return buf.getvalue(), f"tufu-{safe}-{job_id[:6]}-kit.zip"
