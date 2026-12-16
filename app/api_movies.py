"""AI Movie Studio API: projects, screenplay generation (background job), versions, scene edits, story memory and
continuity report."""

from __future__ import annotations

from pathlib import Path as FsPath

from fastapi import APIRouter, HTTPException, Path, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from .api import job_out
from .config import get_settings
from .moviestudio import characters, memory, projects, scenerender, screenplay, storyboard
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
    characters: list[str] | None = Field(default=None, max_length=12)  # who is seen; names from the character library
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
    if "characters" in ch:
        ch["characters"] = list(dict.fromkeys(str(n).strip()[:60] for n in ch["characters"] if str(n).strip()))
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
    if v.get("preset_id"):  # saved VoxCPM2 voice from the Voice Library (local; slower than Edge)
        from . import voices

        try:
            spec = voices.resolve(s, provider="voxcpm", lang=lang, preset_id=str(v["preset_id"]))
            path = voices.preview(s, spec, characters.sample_line(s, ch, lang), lang)
        except ProviderError as e:
            raise HTTPException(503, str(e)) from e
        return FileResponse(path, media_type="audio/wav")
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


# ------------------------------------------------------------------ storyboards and scene rendering (A11)
SB_FILE = Path(pattern=r"^[A-Za-z0-9_.-]{1,120}$")


def _storyboard(pid: str, version: int) -> dict:
    sb = storyboard.get(get_settings(), pid, version)
    if not sb:
        raise HTTPException(404, "Storyboard version not found")
    return sb


def _movie_busy(pid: str) -> str:
    """The id of a storyboard/render job of this project that is still queued or running, else ''."""
    s = get_settings()
    repo = JobRepo(s)
    for v in storyboard.versions(s, pid):
        j = repo.get(v["job_id"]) if v["job_id"] else None
        if j and j["status"] in ("queued", "running"):
            return j["id"]
    return ""


def _start(pid: str, version: int, kind: str, params: dict, title: str) -> dict:
    if busy := _movie_busy(pid):
        raise HTTPException(409, f"Another storyboard or render job is still running ({busy})")
    s = get_settings()
    job = JobRepo(s).create(kind, {"project_id": pid, "version": version} | params, title=title)
    storyboard.save(s, pid, version, job_id=job["id"])
    return job_out(job) | {"version": version}


class StoryboardIn(BaseModel):
    aspect: str = Field(default="9:16", pattern=r"^(9:16|16:9|1:1)$")
    draw: bool = True  # start drawing the frame images right away


@router.get("/api/movie-projects/{pid}/storyboards")
def list_storyboards(pid: str = PID) -> dict:
    _project(pid)
    s = get_settings()
    return {"versions": storyboard.versions(s, pid), "latest": storyboard.get(s, pid)}


@router.post("/api/movie-projects/{pid}/storyboards", status_code=201)
def create_storyboard(b: StoryboardIn, pid: str = PID) -> dict:
    """A new storyboard version from the latest finished screenplay (earlier versions are kept)."""
    p = _project(pid)
    if busy := _movie_busy(pid):
        raise HTTPException(409, f"Another storyboard or render job is still running ({busy})")
    try:
        sb = storyboard.create(get_settings(), pid, b.aspect)
    except ValueError as e:
        raise HTTPException(409, str(e)) from e
    job = _start(pid, sb["version"], "storyboard", {}, f"Storyboard v{sb['version']}: {p['title'] or p['idea'][:60]}") if b.draw else None
    return {"storyboard": storyboard.get(get_settings(), pid, sb["version"]), "job": job}


@router.get("/api/movie-projects/{pid}/storyboards/{version}")
def get_storyboard(pid: str = PID, version: int = Path(ge=1)) -> dict:
    _project(pid)
    return _storyboard(pid, version)


class FrameEdit(BaseModel):
    prompt: str | None = Field(default=None, min_length=5, max_length=1000)
    move: str | None = Field(default=None, pattern=r"^(zoom_in|zoom_out|pan_left|pan_right|pan_up|pan_down|ken_burns|dolly|parallax|none)$")
    transition: str | None = Field(default=None, pattern=r"^(cut|fade)$")
    approved: bool | None = None  # the owner looked at the picture


@router.put("/api/movie-projects/{pid}/storyboards/{version}/frames/{seq}")
def edit_frame(b: FrameEdit, pid: str = PID, version: int = Path(ge=1), seq: int = Path(ge=1)) -> dict:
    _project(pid)
    if _movie_busy(pid):
        raise HTTPException(409, "Wait until the running storyboard or render job has finished")
    try:
        return storyboard.update_frame(get_settings(), pid, version, seq, b.model_dump(exclude_none=True))
    except KeyError as e:
        raise HTTPException(404, "Frame not found") from e
    except ValueError as e:
        raise HTTPException(409, str(e)) from e


class ApproveIn(BaseModel):
    seqs: list[int] | None = Field(default=None, max_length=200)  # default: every frame that has a picture
    approved: bool = True


@router.post("/api/movie-projects/{pid}/storyboards/{version}/approve")
def approve_frames(b: ApproveIn, pid: str = PID, version: int = Path(ge=1)) -> dict:
    """The owner confirms they looked at these pictures; only approved pictures are rendered."""
    _project(pid)
    _storyboard(pid, version)
    if _movie_busy(pid):
        raise HTTPException(409, "Wait until the running storyboard or render job has finished")
    return {"approved" if b.approved else "unapproved": storyboard.approve(get_settings(), pid, version, b.seqs, b.approved)}


class DrawIn(BaseModel):
    seqs: list[int] | None = Field(default=None, max_length=200)
    new_seed: bool = False  # a different picture for the same prompt (the owner rejected the frame)


@router.post("/api/movie-projects/{pid}/storyboards/{version}/draw", status_code=202)
def draw_frames(b: DrawIn, pid: str = PID, version: int = Path(ge=1)) -> dict:
    """Frame images (local AI image service when it runs; otherwise character sheets or labelled placeholder cards)."""
    p = _project(pid)
    _storyboard(pid, version)
    return _start(pid, version, "storyboard", {"seqs": b.seqs or [], "new_seed": b.new_seed},
                  f"Storyboard frames v{version}: {p['title'] or p['idea'][:60]}")


class RenderIn(BaseModel):
    quality: str = Field(default="preview", pattern=r"^(preview|final)$")
    seqs: list[int] | None = Field(default=None, max_length=200)


@router.post("/api/movie-projects/{pid}/storyboards/{version}/render", status_code=202)
def render_scenes(b: RenderIn, pid: str = PID, version: int = Path(ge=1)) -> dict:
    """Render scene clips (cached: unchanged scenes are reused) and join a rough cut when every scene has a clip."""
    p = _project(pid)
    sb = _storyboard(pid, version)
    if bad := storyboard.unapproved(sb, b.seqs):
        raise HTTPException(409, f"Look at and approve the pictures of scene(s) {', '.join(map(str, bad))} first")
    return _start(pid, version, "scene_render", {"quality": b.quality, "seqs": b.seqs or []},
                  f"Scenes ({b.quality}) v{version}: {p['title'] or p['idea'][:60]}")


class AssembleIn(BaseModel):
    quality: str = Field(default="preview", pattern=r"^(preview|final)$")
    music: str = Field(default="auto", pattern=r"^(auto|none|[a-z0-9_]{2,40}|[0-9a-f]{32})$")  # built-in id or library audio asset
    music_volume: float = Field(default=0.22, ge=0, le=1)
    ducking: bool = True
    ambience: bool = True
    ambience_volume: float = Field(default=0.6, ge=0, le=1.5)
    titles: bool = True
    credits: bool = True
    source: str = Field(default="stills", pattern=r"^(stills|real)$")  # real = scenes cut from accepted AI video shots
    sound: str = Field(default="beds", pattern=r"^(beds|director)$")  # director = AI Sound Director scene mixes


@router.post("/api/movie-projects/{pid}/storyboards/{version}/assemble", status_code=202)
def assemble_movie(b: AssembleIn, pid: str = PID, version: int = Path(ge=1)) -> dict:
    """Title card + scenes + credits, music and ambience under the voices (ducked), loudness-normalised, Khmer and
    English subtitles. Every scene must be approved and rendered in this quality first."""
    from . import music as builtin_music
    from .moviestudio import assembly
    from .repository import AssetRepo

    p = _project(pid)
    sb = _storyboard(pid, version)
    s = get_settings()
    if b.music not in ("auto", "none") and b.music not in builtin_music.TRACKS:
        a = AssetRepo(s).get(b.music)
        if not a or a["kind"] != "audio":
            raise HTTPException(422, "Music: choose a built-in track or an audio file from your media library")
    if problems := assembly.check_ready(s, p, sb, b.quality, b.source):
        raise HTTPException(409, "; ".join(problems[:6]))
    return _start(pid, version, "movie_assemble", b.model_dump(),
                  f"Movie ({b.quality}) v{version}: {p['title'] or p['idea'][:60]}")


class QcIn(BaseModel):
    quality: str = Field(default="preview", pattern=r"^(preview|final)$")
    source: str = Field(default="stills", pattern=r"^(stills|real)$")
    repair: bool = True  # safe automatic repairs (re-render stale scenes, loudness, subtitle timing); never publishes


@router.post("/api/movie-projects/{pid}/storyboards/{version}/qc", status_code=202)
def movie_qc(b: QcIn, pid: str = PID, version: int = Path(ge=1)) -> dict:
    """Measure the finished movie (streams, length, loudness, black/frozen picture, silences, subtitles, Khmer
    lines, stale scenes) and repair what is safe; the rest becomes owner actions."""
    from .moviestudio import assembly

    p = _project(pid)
    sb = _storyboard(pid, version)
    if not (sb.get("movie") or {}).get(assembly.render_key(b.quality, b.source)):
        raise HTTPException(409, "Finish the movie in this quality first")
    return _start(pid, version, "movie_qc", b.model_dump(), f"Movie QC ({b.quality}) v{version}: {p['title'] or p['idea'][:60]}")


class PromoIn(BaseModel):
    quality: str = Field(default="preview", pattern=r"^(preview|final)$")
    source: str = Field(default="stills", pattern=r"^(stills|real)$")
    trailer_seconds: int = Field(default=30, ge=0, le=60)  # 0 = no trailer
    reels: int = Field(default=3, ge=0, le=3)
    posters: bool = True


@router.post("/api/movie-projects/{pid}/storyboards/{version}/promo", status_code=202)
def movie_promo(b: PromoIn, pid: str = PID, version: int = Path(ge=1)) -> dict:
    """Cut a trailer, posters and short reels from the finished, quality-checked movie. Nothing is published."""
    from .moviestudio import assembly, promo

    p = _project(pid)
    sb = _storyboard(pid, version)
    if 0 < b.trailer_seconds < 15:
        raise HTTPException(422, "A trailer is 15 to 60 seconds (or 0 for none)")
    if not (b.trailer_seconds or b.reels or b.posters):
        raise HTTPException(422, "Choose at least one: trailer, posters or reels")
    if problems := promo.check_ready(sb, assembly.render_key(b.quality, b.source)):
        raise HTTPException(409, "; ".join(problems))
    return _start(pid, version, "movie_promo", b.model_dump(), f"Trailer and reels ({b.quality}) v{version}: {p['title'] or p['idea'][:60]}")


class ReviewIn(BaseModel):
    quality: str = Field(default="preview", pattern=r"^(preview|final)$")
    source: str = Field(default="stills", pattern=r"^(stills|real)$")
    pieces: list[str] | None = Field(default=None, max_length=10)  # None = every piece not approved yet


class DecisionIn(BaseModel):
    approve: bool
    reason: str = Field(default="", max_length=300)


def _reviews(pid: str, version: int, rkey: str) -> dict:
    from . import approvals
    from .moviestudio import review

    s = get_settings()
    movie = ((_storyboard(pid, version).get("movie") or {}).get(rkey)) or {}
    st = review.state(s, pid, version, rkey)
    return {"pieces": [x | {"label": review.label(x["piece"]), "review": st.get(x["piece"])} for x in review.pieces(movie)] if movie else [],
            "qc": (movie.get("qc") or {}).get("status"), "channel": approvals.channel(s)}


@router.get("/api/movie-projects/{pid}/storyboards/{version}/reviews")
def movie_reviews(pid: str = PID, version: int = Path(ge=1), quality: str = Query("preview", pattern=r"^(preview|final)$"),
                  source: str = Query("stills", pattern=r"^(stills|real)$")) -> dict:
    """The owner's review of each finished piece (movie, trailer, reels, posters), checked against the files now on disk."""
    from .moviestudio import assembly

    _project(pid)
    return _reviews(pid, version, assembly.render_key(quality, source))


@router.post("/api/movie-projects/{pid}/storyboards/{version}/reviews")
def send_movie_reviews(b: ReviewIn, pid: str = PID, version: int = Path(ge=1)) -> dict:
    """Send pieces for the owner's review (Telegram with Approve / Reject when the bot is on). Nothing is published."""
    from .approvals import ApprovalError
    from .moviestudio import assembly, review

    _project(pid)
    rkey = assembly.render_key(b.quality, b.source)
    try:
        r = review.request(get_settings(), pid, version, rkey, b.pieces, actor="web")
    except ApprovalError as e:
        raise HTTPException(409, str(e)) from e
    return _reviews(pid, version, rkey) | {"sent": len(r["sent"]), "telegram": r["telegram"]}


@router.post("/api/movie-reviews/{rid}/decision")
def decide_movie_review(b: DecisionIn, rid: str = Path(pattern=r"^[0-9a-f]{16}$")) -> dict:
    """Approve or reject the exact file that was sent (refused if it changed, the movie failed QC, or approvals are
    set to Telegram only)."""
    from .approvals import ApprovalError
    from .moviestudio import review

    try:
        return review.decide(get_settings(), rid, "web", b.approve, b.reason)
    except ApprovalError as e:
        raise HTTPException(409, str(e)) from e


MOVIE_TYPES = {".png": "image/png", ".mp4": "video/mp4", ".srt": "application/x-subrip; charset=utf-8",
               ".vtt": "text/vtt; charset=utf-8"}


def _movie_file(base: FsPath, name: str, media: str | None = None) -> FileResponse:
    path = base / FsPath(name).name
    if not path.is_file() or path.suffix.lower() not in MOVIE_TYPES:
        raise HTTPException(404, "File not found")
    return FileResponse(path, media_type=media or MOVIE_TYPES[path.suffix.lower()])


@router.get("/api/movie-projects/{pid}/movie-files/{name}")
def movie_file(pid: str = PID, name: str = SB_FILE) -> FileResponse:
    """Finished movies and their subtitle files (only files named movie-*)."""
    _project(pid)
    if not FsPath(name).name.startswith("movie-"):
        raise HTTPException(404, "File not found")
    return _movie_file(scenerender.movie_dir(get_settings(), pid), name)


@router.get("/api/movie-projects/{pid}/frames/{name}")
def frame_image(pid: str = PID, name: str = SB_FILE) -> FileResponse:
    _project(pid)
    return _movie_file(storyboard.frames_dir(get_settings(), pid), name, "image/png")


@router.get("/api/movie-projects/{pid}/scene-clips/{name}")
def scene_clip(pid: str = PID, name: str = SB_FILE) -> FileResponse:
    _project(pid)
    return _movie_file(scenerender.cache_dir(get_settings(), pid), name, "video/mp4")


@router.get("/api/movie-projects/{pid}/rough-cuts/{name}")
def rough_cut_file(pid: str = PID, name: str = SB_FILE) -> FileResponse:
    _project(pid)
    return _movie_file(scenerender.movie_dir(get_settings(), pid), name, "video/mp4")
