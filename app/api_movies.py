"""AI Movie Studio API: projects, screenplay generation (background job), versions, scene edits, story memory and
continuity report."""

from __future__ import annotations

from pathlib import Path as FsPath

from fastapi import APIRouter, HTTPException, Path
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from .api import job_out
from .config import get_settings
from .moviestudio import characters, memory, projects, screenplay
from .repository import JobRepo

router = APIRouter()
PID = Path(pattern=r"^[0-9a-f]{32}$")


def _project(pid: str) -> dict:
    p = projects.get(get_settings(), pid)
    if not p:
        raise HTTPException(404, "Movie project not found")
    return p


@router.get("/api/movie-studio/options")
def options() -> dict:
    from . import languages

    return {
        "genres": projects.GENRES,
        "styles": projects.STYLES,
        "durations": projects.DURATIONS,
        "languages": languages.public()["content"],
        "plan": {
            str(m): dict(
                zip(
                    ("scene_seconds", "scenes", "chapters"),
                    screenplay.plan_counts(m),
                    strict=True,
                )
            )
            for m in projects.DURATIONS
        },
        "note": "Durations over 10 minutes depend on measured production capacity (rendering arrives in later phases).",
    }


@router.get("/api/movie-projects")
def list_projects() -> list[dict]:
    return projects.list_projects(get_settings())


@router.post("/api/movie-projects", status_code=201)
def create_project(b: projects.ProjectIn) -> dict:
    return projects.create(get_settings(), b)


@router.get("/api/movie-projects/{pid}")
def get_project(pid: str = PID) -> dict:
    p = _project(pid)
    s = get_settings()
    return p | {
        "screenplay": projects.screenplay(s, pid),
        "versions": projects.versions(s, pid),
    }


class ArchiveIn(BaseModel):
    archived: bool = True


@router.post("/api/movie-projects/{pid}/archive")
def archive(b: ArchiveIn, pid: str = PID) -> dict:
    """Hide a project from the list (nothing is deleted)."""
    _project(pid)
    projects.update(get_settings(), pid, status="archived" if b.archived else "draft")
    return _project(pid)


@router.post("/api/movie-projects/{pid}/screenplay", status_code=202)
def write_screenplay(pid: str = PID) -> dict:
    """Write a new screenplay version in the background (earlier versions are kept)."""
    s = get_settings()
    p = _project(pid)
    busy = [v for v in projects.versions(s, pid) if v["status"] == "generating"]
    if busy:
        raise HTTPException(
            409, f"Screenplay version {busy[0]['version']} is still being written"
        )
    v = projects.new_screenplay(
        s, pid
    )  # reserve the version first, so the job never runs with a wrong one
    job = JobRepo(s).create(
        "screenplay",
        {"project_id": pid, "version": v},
        title=f"Screenplay: {p['title'] or p['idea'][:60]}",
    )
    projects.set_job(s, pid, v, job["id"])
    return job_out(job) | {"version": v}


@router.post("/api/movie-projects/{pid}/screenplays/{version}/resume", status_code=202)
def resume_screenplay(pid: str = PID, version: int = Path(ge=1)) -> dict:
    """Continue a failed screenplay version from its saved outline and finished chapters (nothing is rewritten)."""
    s = get_settings()
    p = _project(pid)
    sp = projects.screenplay(s, pid, version)
    if not sp:
        raise HTTPException(404, "Screenplay version not found")
    if sp["status"] != "failed" or not (sp.get("data") or {}).get("chapters"):
        raise HTTPException(
            409, "Only a failed version with a saved outline can be resumed"
        )
    if any(v["status"] == "generating" for v in projects.versions(s, pid)):
        raise HTTPException(409, "Another screenplay version is being written")
    projects.save_screenplay(
        s,
        pid,
        version,
        status="generating",
        source=sp["source"],
        data=sp["data"],
        notes=sp.get("notes") or [],
    )
    job = JobRepo(s).create(
        "screenplay",
        {"project_id": pid, "version": version},
        title=f"Screenplay (resume v{version}): {p['title'] or p['idea'][:60]}",
    )
    projects.set_job(s, pid, version, job["id"])
    return job_out(job) | {"version": version}


@router.post("/api/movie-projects/{pid}/screenplays/{version}/retranslate", status_code=202)
def retranslate_screenplay(pid: str = PID, version: int = Path(ge=1)) -> dict:
    """Re-check a finished non-English version with the current translation quality gate and translate failing or
    untranslated lines again. Scenes edited by hand are kept."""
    s = get_settings()
    p = _project(pid)
    if p["lang"] == "en":
        raise HTTPException(409, "This screenplay is in English: nothing to translate")
    sp = projects.screenplay(s, pid, version)
    if not sp:
        raise HTTPException(404, "Screenplay version not found")
    if sp["status"] != "ready":
        raise HTTPException(409, "Only a finished version can be translated again")
    if any(v["status"] == "generating" for v in projects.versions(s, pid)):
        raise HTTPException(409, "Another screenplay version is being written")
    projects.save_screenplay(s, pid, version, status="generating", source=sp["source"], data=sp["data"], notes=sp.get("notes") or [])
    job = JobRepo(s).create("screenplay", {"project_id": pid, "version": version, "retranslate": True},
                            title=f"Screenplay (translate again v{version}): {p['title'] or p['idea'][:60]}")
    projects.set_job(s, pid, version, job["id"])
    return job_out(job) | {"version": version}


@router.get("/api/movie-projects/{pid}/screenplays/{version}")
def get_version(pid: str = PID, version: int = Path(ge=1)) -> dict:
    _project(pid)
    sp = projects.screenplay(get_settings(), pid, version)
    if not sp:
        raise HTTPException(404, "Screenplay version not found")
    return sp


class SceneEdit(BaseModel):
    title: str | None = Field(default=None, max_length=120)
    summary: str | None = Field(default=None, max_length=400)
    location: str | None = Field(default=None, max_length=120)
    narration: str | None = Field(default=None, max_length=1500)
    narration_en: str | None = Field(default=None, max_length=1500)  # English original of a translated narration
    dialogue: list[dict] | None = Field(default=None, max_length=12)
    visual: str | None = Field(default=None, max_length=500)
    camera: str | None = Field(default=None, max_length=80)
    shot: str | None = Field(default=None, max_length=40)
    lighting: str | None = Field(default=None, max_length=80)
    mood: str | None = Field(default=None, max_length=60)
    duration_s: float | None = Field(default=None, ge=2, le=600)


@router.put("/api/movie-projects/{pid}/screenplays/{version}/scenes/{seq}")
def edit_scene(
    b: SceneEdit, pid: str = PID, version: int = Path(ge=1), seq: int = Path(ge=1)
) -> dict:
    """Manual correction of one scene; the continuity report is recomputed."""
    s = get_settings()
    p = _project(pid)
    ch = b.model_dump(exclude_none=True)
    if "dialogue" in ch:
        ch["dialogue"] = [
            {
                "character": str(d.get("character") or "")[:60],
                "line": str(d.get("line") or "")[:600],
                "emotion": str(d.get("emotion") or "")[:40],
            }
            | ({"line_en": str(d["line_en"])[:600]} if str(d.get("line_en") or "").strip() else {})
            for d in ch["dialogue"]
            if str(d.get("line") or "").strip()
        ]
    try:
        scene = projects.edit_scene(s, pid, version, seq, ch)
    except KeyError as e:
        raise HTTPException(404, "Scene not found") from e
    sp = projects.screenplay(s, pid, version) or {}
    issues = memory.continuity(
        s,
        p["universe"],
        sp.get("scenes") or [],
        target_seconds=float(p["minutes"]) * 60,
        lang=p["lang"],
    )
    projects.save_screenplay(
        s,
        pid,
        version,
        status=sp["status"],
        source=sp["source"],
        data=(sp.get("data") or {}) | {"continuity": issues},
        notes=_english_note(sp.get("notes") or [], sp.get("scenes") or [], p["lang"]),
    )
    return {"scene": scene, "continuity": issues}


def _english_note(notes: list[str], scenes: list[dict], lang: str) -> list[str]:
    """Keep the "still in English" note true after a manual edit (recounted, or dropped when none are left)."""
    if lang == "en":
        return notes
    kept = [n for n in notes if "could not be translated" not in n]
    left = screenplay._untranslated(scenes)
    if left:
        kept.append(f"{left} line(s) could not be translated and are still in English: edit them, or write a new version")
    return kept


CID = Path(pattern=r"^[0-9a-f]{32}$")


@router.get("/api/movie-projects/{pid}/characters")
def project_characters(pid: str = PID) -> dict:
    """The project's cast from the character library (filled from story memory; edits are kept)."""
    p = _project(pid)
    s = get_settings()
    chars = characters.sync(
        s,
        p["universe"],
        p["lang"],
        p["style"],
        narrator=(p.get("config") or {}).get("narration", True),
    )
    # the library is shared by the whole story universe (series); mark who appears in this project's latest version
    sp = projects.screenplay(s, pid) or {}
    names = {str(n).strip().lower() for sc in sp.get("scenes") or [] for n in sc.get("characters") or []}
    names |= {str(d.get("character") or "").strip().lower() for sc in sp.get("scenes") or [] for d in sc.get("dialogue") or []}
    for c in chars:
        c["in_screenplay"] = c["kind"] == "narrator" or c["name"].lower() in names
    chars.sort(key=lambda c: not c["in_screenplay"])  # stable: library order within each group
    from .providers import tts

    return {
        "universe": p["universe"],
        "characters": chars,
        "voices": tts.VOICES.get(p["lang"], []),
        "voice_types": characters.VOICE_TYPES,
    }


class CharacterEdit(BaseModel):
    data: dict | None = None
    voice: dict | None = None


@router.put("/api/movie-characters/{cid}")
def edit_character(b: CharacterEdit, cid: str = CID) -> dict:
    try:
        return characters.update(get_settings(), cid, b.data, b.voice)
    except KeyError as e:
        raise HTTPException(404, "Character not found") from e
    except ValueError as e:
        raise HTTPException(422, str(e)) from e


@router.post("/api/movie-characters/{cid}/voice-preview")
def character_voice_preview(cid: str = CID) -> FileResponse:
    """A short sample in the character's voice (its own line from the screenplay when there is one). Edge TTS: online."""
    from .providers import ProviderError, tts

    s = get_settings()
    ch = characters.get(s, cid)
    if not ch:
        raise HTTPException(404, "Character not found")
    v = ch["voice"]
    lang = v.get("lang") or "km"
    try:
        path = tts.preview(
            s,
            characters.sample_line(s, ch, lang),
            lang,
            v.get("voice_id") or "",
            int(v.get("rate") or 0),
            int(v.get("pitch") or 0),
        )
    except ProviderError as e:
        raise HTTPException(503, str(e)) from e
    return FileResponse(path, media_type="audio/mpeg")


class RefsIn(BaseModel):
    ids: list[str] | None = Field(default=None, max_length=50)  # only these characters (default: the whole library)
    new_seed: bool = False  # a different picture for the same look (the owner rejected the current sheet)


@router.post("/api/movie-projects/{pid}/characters/references", status_code=202)
def character_references(b: RefsIn | None = None, pid: str = PID) -> dict:
    """Reference sheets for the cast (local AI image service when available, otherwise labelled placeholder cards)."""
    p = _project(pid)
    s = get_settings()
    chars = characters.sync(s, p["universe"], p["lang"], p["style"])
    ids = [i for i in (b.ids if b and b.ids else []) if i in {c["id"] for c in chars}]
    if b and b.ids and not ids:
        raise HTTPException(404, "None of these characters belong to this story")
    job = JobRepo(s).create(
        "character_refs",
        {"universe": p["universe"], "project_id": pid} | ({"ids": ids} if ids else {}) | ({"new_seed": True} if b and b.new_seed else {}),
        title=f"Character sheets: {p['title'] or p['idea'][:60]}",
    )
    return job_out(job)


@router.get("/api/movie-characters/{cid}/reference")
def character_reference(cid: str = CID) -> FileResponse:
    s = get_settings()
    ch = characters.get(s, cid)
    name = (ch or {}).get("reference", {}).get("image")
    if not ch or not name:
        raise HTTPException(404, "No reference image yet")
    path = characters.ref_dir(s, ch["universe"]) / FsPath(name).name
    if not path.is_file():
        raise HTTPException(404, "No reference image yet")
    return FileResponse(path, media_type="image/png")


@router.get("/api/movie-projects/{pid}/memory")
def story_memory(pid: str = PID) -> dict:
    p = _project(pid)
    return {
        "universe": p["universe"],
        "memory": memory.summary(get_settings(), p["universe"]),
    }


@router.get("/api/movie-projects/{pid}/continuity")
def continuity(pid: str = PID) -> dict:
    p = _project(pid)
    s = get_settings()
    sp = projects.screenplay(s, pid)
    if not sp:
        raise HTTPException(404, "No screenplay yet")
    return {
        "version": sp["version"],
        "issues": memory.continuity(
            s,
            p["universe"],
            sp["scenes"],
            target_seconds=float(p["minutes"]) * 60,
            lang=p["lang"],
        ),
    }
