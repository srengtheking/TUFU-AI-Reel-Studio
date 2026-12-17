"""Realistic AI video production: shot by shot through the AI video providers, each clip checked by the motion
check, bounded repair, and an owner hold instead of a silent slideshow.

A production is either one prompt (``source='prompt'``) or a movie storyboard version (``source='movie'``) planned
by the Cinematic Director. The worker job ``real_video`` walks the shot list:

1. start picture: the approved storyboard frame (first shot of a scene) or the last frame of the previous accepted
   shot (continuity); otherwise text-to-video;
2. generate through ``videogen`` (same quotas, cache and free-only policy as everywhere else);
3. motion check (``motionqc``): only ``generative_motion`` is accepted; zoom/pan over a still, parallax layers and
   frozen clips are rejected;
4. on rejection try again with a new seed and stronger motion wording, at most ``VIDEO_REPAIR_ATTEMPTS`` times, then
   mark the shot ``needs_owner_review`` (every attempt is kept);
5. when no provider may take the request at all, the job is held (not failed, not replaced by stills) with an
   explanation and the options, until the owner decides; used-up free quotas pause it until they reset.

Movie cuts can opt into MuseTalk for short single-speaker scenes. Shot generation itself does not sync dialogue.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import time
import uuid
from pathlib import Path

from ..config import Settings
from ..db import session
from ..providers import ProviderError
from . import director, motionqc, subjectqc, visualqc

MODES = ("REALISTIC_VIDEO", "ANIMATED_VIDEO", "HYBRID_VIDEO", "IMAGE_MOTION")
GENERATIVE = ("REALISTIC_VIDEO", "ANIMATED_VIDEO")
STATUSES = ("planned", "generating", "needs_review", "held", "shots_ready", "cut_ready", "failed")
SHOT_STATUSES = ("planned", "accepted", "needs_owner_review", "owner_accepted", "skipped")
DONE_SHOTS = ("accepted", "owner_accepted")
REPAIR_WORDS = (
    "",
    "clearly visible natural movement throughout the whole shot, the subject keeps moving",
    "strong continuous natural motion of the body and limbs, wind moving hair, clothes and leaves, no still frames",
    "dynamic real motion in every second, the subject walks or acts continuously, natural motion blur",
)
SUBJECT_WORDS = "the person is clearly visible in full body in the centre of the frame for the whole shot, performing the action"
NO_PROVIDER_OPTIONS = (
    "Turn on the free Hugging Face Spaces provider (AI Providers page) — a few short clips per day",
    "Wait for the NVIDIA computer and a local ComfyUI server with a benchmarked model (Phase B)",
    "Choose IMAGE_MOTION for this production instead (labelled animated stills, not AI video)",
    "Cancel the production",
)


class NeedsOwner(ProviderError):
    """Realistic video cannot continue without an owner decision: the worker holds the job (no automatic fallback)."""

    def __init__(self, msg: str, options: tuple[str, ...] | list[str] = NO_PROVIDER_OPTIONS):
        super().__init__(msg)
        self.options = list(options)


def strict(settings: Settings, mode: str) -> bool:
    """Realistic/animated video must be generated motion: no stills, no slideshow, unless the owner allowed it."""
    return mode in GENERATIVE and settings.require_generative_video and not (
        settings.allow_static_image_fallback or settings.allow_slideshow_fallback)


def out_dir(settings: Settings, prod_id: str) -> Path:
    d = settings.data_dir / "realvideo" / prod_id
    d.mkdir(parents=True, exist_ok=True)
    return d


# ------------------------------------------------------------------ persistence
def _row(r) -> dict:  # type: ignore[no-untyped-def]
    d = dict(r)
    for k, default in (("settings", {}), ("shots", []), ("notes", []), ("result", {})):
        d[k] = json.loads(d.get(k) or "null") or default
    return d


def get(settings: Settings, prod_id: str) -> dict | None:
    with session(settings) as c:
        r = c.execute("SELECT * FROM real_productions WHERE id=?", (prod_id,)).fetchone()
    return _row(r) if r else None


def list_all(settings: Settings, limit: int = 50) -> list[dict]:
    with session(settings) as c:
        rows = c.execute("SELECT * FROM real_productions ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()
    return [_row(r) for r in rows]


def save(settings: Settings, prod_id: str, /, **fields) -> None:  # type: ignore[no-untyped-def]
    sets, vals = [], []
    for k, v in fields.items():
        if k not in ("status", "shots", "notes", "job_id", "result", "settings", "title", "storyboard_version"):
            raise ValueError(k)
        sets.append(f"{k}=?")
        vals.append(json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v)
    with session(settings) as c:
        c.execute(f"UPDATE real_productions SET {', '.join(sets)}, updated_at=? WHERE id=?", (*vals, time.time(), prod_id))


def _shot_state(shot: dict) -> dict:
    return shot | {"status": "planned", "attempts": [], "accepted": None, "owner_note": ""}


OWN_CAMERA = re.compile(r"\b(close[- ]?ups?|shots?|pov|point[- ]of[- ]view|aerial|drone|camera)\b", re.I)


def prompt_shots(prompt: str, seconds: float, clip_seconds: float, style: str = "realistic", subjects: list[str] | None = None) -> list[dict]:
    """A one-prompt production: consecutive shots of the same subject, each continuing from the last frame. A shot with its own
    subject shows that instead, starts fresh, and takes the place, light and mood from the prompt."""
    n = max(1, min(12, math.ceil(seconds / clip_seconds)))
    own = [" ".join(x.split()).rstrip(".") for x in subjects or []]
    if any(own[n:]):
        raise ValueError(f"There are {len(own)} shot subjects, but this length gives {n} shots")
    own += [""] * (n - len(own))
    scene = {"visual": prompt, "location": "", "lighting": "", "summary": prompt}
    env = director.environment_of(scene)
    shots = []
    for k in range(n):
        kind = "wide" if k == 0 else ("tracking", "medium", "wide")[(k - 1) % 3]
        text = prompt.strip().rstrip(".")
        if own[k]:
            text = f"{own[k]}. Setting: {text}"
        elif k:
            text += ", the same scene continues seamlessly from the previous shot"
        camera = director.CAMERA_FOR.get(kind, "steady camera")
        # the owner already described the framing: do not contradict it
        framing = "" if OWN_CAMERA.search(f"{own[k]} {prompt}") or n == 1 else f"{kind} shot, {camera}"
        shots.append({
            "id": f"p001-{k + 1:02d}", "scene": 1, "index": k, "type": kind, "camera": camera,
            "subjects": [], "environment_motion": env, "lighting": "", "time_of_day": director.time_of_day(scene), "location": "",
            "objects": [], "mood": "", "seconds": round(min(clip_seconds, max(2.0, seconds / n)), 2), "dialogue_lines": [],
            "narration": False, "transition": "cut", "start_frame": "text" if k == 0 or own[k] else "previous_last_frame",
            "lip_sync": "none", "sfx": [], "style": style, "subject": own[k],
            "prompt": ". ".join(p for p in (director.STYLE_WORDS.get(style, "cinematic film footage"), framing, text,
                                            "continuous natural motion, no text") if p),
        })
        shots[-1]["key"] = hashlib.sha256(shots[-1]["prompt"].encode()).hexdigest()[:16]
    return shots


def movie_plan(settings: Settings, project_id: str, version: int, clip_seconds: float) -> tuple[dict, list[dict]]:
    """(plan summary, shots) for a storyboard version: the Cinematic Director with the real speech lengths."""
    from ..moviestudio import characters, projects, scenerender, storyboard

    p = projects.get(settings, project_id)
    sb = storyboard.get(settings, project_id, version)
    if not p or not sb:
        raise ProviderError("Movie project or storyboard not found")
    sp = projects.screenplay(settings, project_id, sb["screenplay_version"]) or {}
    cast = {c["name"].lower(): c for c in characters.list_characters(settings, p["universe"])}
    frames = {int(f["seq"]): f for f in sb["frames"]}
    speech: dict[int, list[float]] = {}
    for sc in sp.get("scenes") or []:
        parts, _ = scenerender.spoken_parts(sc, cast, p["lang"], p.get("genre") or "")
        try:  # cached voice lines give exact lengths; without them the director estimates from the text
            speech[int(sc["seq"])] = [d for _, d in scenerender._speech(settings, parts, p["lang"])]
        except Exception:  # noqa: BLE001 - TTS offline: estimate
            pass
    style = "realistic" if "real" in str(p.get("style") or "") else str(p.get("style") or "")
    plan = director.plan_movie(sp, cast, p["lang"], frames=frames, clip_seconds=clip_seconds, style=style, speech=speech)
    return {k: v for k, v in plan.items() if k != "shots"}, plan["shots"]


def create(settings: Settings, *, source: str, mode: str = "", title: str = "", prompt: str = "", seconds: float = 5.0,
           project_id: str = "", version: int = 0, aspect: str = "9:16", clip_seconds: float = 5.0, provider: str = "auto",
           style: str = "realistic", max_shots: int = 120, subjects: list[str] | None = None, gen_quality: str = "",
           keep_look: bool = False) -> dict:
    mode = mode or settings.default_movie_mode
    if mode not in MODES:
        raise ValueError(f"Unknown production mode {mode}")
    if mode == "IMAGE_MOTION":
        raise ValueError("IMAGE_MOTION productions are made on the Movie Studio storyboard page (animated stills, labelled)")
    summary: dict = {}
    if source == "prompt":
        if len(prompt.strip()) < 5:
            raise ValueError("Write a prompt of at least a few words")
        shots = prompt_shots(prompt, seconds, clip_seconds, style, subjects)
        title = title or prompt.strip()[:80]
    elif source == "movie":
        summary, shots = movie_plan(settings, project_id, version, clip_seconds)
        title = title or f"Movie {project_id[:8]} storyboard v{version}"
    else:
        raise ValueError("source must be 'prompt' or 'movie'")
    if len(shots) > max_shots:
        raise ValueError(f"The plan has {len(shots)} shots; the limit per production is {max_shots}")
    if mode == "ANIMATED_VIDEO":
        for s in shots:
            s["prompt"] = s["prompt"].replace(director.STYLE_WORDS.get("realistic", "@@"), "animated film")
    warn = [f"{s['id']}: check the plan before generating: {c}" for s in shots for c in director.contradictions(s["prompt"], len(s["subjects"]))]
    now = time.time()
    pid = uuid.uuid4().hex
    st = {"aspect": aspect, "clip_seconds": clip_seconds, "provider": provider, "style": style, "seconds": seconds,
          "prompt": prompt, "plan": summary, "strict": strict(settings, mode),
          "repair_attempts": settings.video_repair_attempts, "gen_quality": gen_quality, "keep_look": keep_look}
    with session(settings) as c:
        c.execute("INSERT INTO real_productions (id, title, source, project_id, storyboard_version, mode, status, settings, shots, "
                  "notes, created_at, updated_at) VALUES (?,?,?,?,?,?, 'planned', ?, ?, ?, ?, ?)",
                  (pid, title[:200], source, project_id, version, mode, json.dumps(st, ensure_ascii=False),
                   json.dumps([_shot_state(s) for s in shots], ensure_ascii=False), json.dumps(warn[:20], ensure_ascii=False), now, now))
    return get(settings, pid)  # type: ignore[return-value]


def create_pending(settings: Settings, *, project_id: str, title: str, mode: str = "", aspect: str = "9:16", clip_seconds: float = 5.0,
                   provider: str = "auto", style: str = "realistic", max_shots: int = 120, gen_quality: str = "", keep_look: bool = False) -> dict:
    """A movie production whose storyboard does not exist yet (status ``preparing``, no shots). The movie workflow
    writes the screenplay, character sheets and storyboard, then :func:`plan_from_storyboard` fills in the shots."""
    mode = mode or settings.default_movie_mode
    if mode not in GENERATIVE:
        raise ValueError("Only generative video modes can be prepared automatically")
    now = time.time()
    pid = uuid.uuid4().hex
    st = {"aspect": aspect, "clip_seconds": clip_seconds, "provider": provider, "style": style, "seconds": 0, "prompt": "", "plan": {},
          "strict": strict(settings, mode), "repair_attempts": settings.video_repair_attempts, "max_shots": max_shots,
          "gen_quality": gen_quality, "keep_look": keep_look}
    with session(settings) as c:
        c.execute("INSERT INTO real_productions (id, title, source, project_id, storyboard_version, mode, status, settings, shots, "
                  "notes, created_at, updated_at) VALUES (?,?, 'movie', ?, 0, ?, 'preparing', ?, '[]', '[]', ?, ?)",
                  (pid, title[:200], project_id, mode, json.dumps(st, ensure_ascii=False), now, now))
    return get(settings, pid)  # type: ignore[return-value]


def plan_from_storyboard(settings: Settings, prod_id: str, version: int) -> dict:
    """Shot list of a ``preparing`` production from its now finished storyboard (the same plan as :func:`create`)."""
    pr = get(settings, prod_id)
    if not pr:
        raise ValueError("Production not found")
    summary, shots = movie_plan(settings, pr["project_id"], version, pr["settings"]["clip_seconds"])
    limit = int(pr["settings"].get("max_shots") or 120)
    if len(shots) > limit:
        raise ValueError(f"The plan has {len(shots)} shots; the limit per production is {limit}")
    if pr["mode"] == "ANIMATED_VIDEO":
        for sh in shots:
            sh["prompt"] = sh["prompt"].replace(director.STYLE_WORDS.get("realistic", "@@"), "animated film")
    save(settings, prod_id, storyboard_version=version, shots=[_shot_state(sh) for sh in shots],
         settings=pr["settings"] | {"plan": summary}, status="planned")
    return get(settings, prod_id)  # type: ignore[return-value]


def owner_decision(settings: Settings, prod_id: str, shot_id: str, action: str, attempt: int = 0, note: str = "") -> dict:
    """Owner review of a shot: accept one attempt anyway, retry (new attempts), or skip it."""
    pr = get(settings, prod_id)
    if not pr:
        raise ValueError("Production not found")
    shot = next((s for s in pr["shots"] if s["id"] == shot_id), None)
    if not shot:
        raise ValueError("Shot not found")
    if action == "accept":
        att = next((a for a in shot["attempts"] if a["n"] == attempt and a.get("asset_id")), None)
        if not att:
            raise ValueError("That attempt has no clip")
        shot |= {"status": "owner_accepted", "accepted": att, "owner_note": note[:300] or f"accepted by the owner ({att['qc'].get('verdict')})"}
    elif action == "retry":
        shot |= {"status": "planned", "accepted": None, "owner_note": note[:300],
                 "retry_round": int(shot.get("retry_round") or 0) + 1}
    elif action == "skip":
        shot |= {"status": "skipped", "accepted": None, "owner_note": note[:300] or "skipped by the owner"}
    else:
        raise ValueError("action must be accept, retry or skip")
    pr["result"].pop("cut", None)  # any change invalidates the cut (and with it any approval of it)
    save(settings, prod_id, shots=pr["shots"], result=pr["result"], status=_overall(pr["shots"]))
    return get(settings, prod_id)  # type: ignore[return-value]


def _overall(shots: list[dict]) -> str:
    if any(s["status"] == "needs_owner_review" for s in shots):
        return "needs_review"
    if all(s["status"] in DONE_SHOTS + ("skipped",) for s in shots):
        return "shots_ready"
    return "planned"


# ------------------------------------------------------------------ generation
def _seed(prod_id: str, shot: dict, attempt: int) -> int:
    # the shot id keeps two shots with the same words apart; otherwise the second one reuses the first one's clip
    raw = f"{prod_id}:{shot['id']}:{shot['key']}:{attempt}:{shot.get('retry_round') or 0}"
    return int(hashlib.sha256(raw.encode()).hexdigest()[:8], 16) % (2**31 - 1)


def _earlier(ctx, shots: list[dict], i: int) -> Path | None:  # type: ignore[no-untyped-def]
    """The first accepted shot before this one that shows one of the same people (the same wording in a one-prompt production)."""
    who = {s.get("character") for s in shots[i].get("subjects") or []} - {None, ""}
    for prev in shots[:i]:
        same = who & {s.get("character") for s in prev.get("subjects") or []} if who else prev.get("key") == shots[i].get("key")
        if same and prev.get("accepted"):
            return ctx.asset_path(prev["accepted"]["asset_id"], expect="video")[1]
    return None


def _request(shot: dict, attempt: int, seed: int, aspect: str, image: Path | None,  # type: ignore[no-untyped-def]
             need_subject: bool = False, quality: str = "", more: str = "", reference: bool = False):
    from ..videogen.base import VideoRequest

    words = REPAIR_WORDS[min(attempt - 1, len(REPAIR_WORDS) - 1)]
    prompt = shot["prompt"] + (f". {SUBJECT_WORDS}" if need_subject else "") + (f". {words}" if words else "") + (f". {more}" if more else "")
    sha = hashlib.sha256(image.read_bytes()).hexdigest() if image else ""
    mode = "reference" if image and reference else "image" if image else "text"
    return VideoRequest(mode=mode, prompt=prompt[:1800], duration=int(min(5, max(2, round(shot["seconds"])))),
                        aspect=aspect, style="custom", motion="high" if attempt > 1 else "medium", seed=seed,
                        image_path=image, image_sha=sha, negative_prompt=str(shot.get("negative") or ""), quality=quality)


def last_frame(ctx, clip: Path, out: Path) -> Path:  # type: ignore[no-untyped-def]
    if not out.is_file():
        ctx.ffmpeg(["-sseof", "-0.25", "-i", clip, "-frames:v", "1", "-q:v", "2", out])
    return out


def _character_picture(ctx, pr: dict, shot: dict, notes: list[str]) -> Path | None:  # type: ignore[no-untyped-def]
    """The reference sheet of the one person in this shot, on a canvas of the film's shape. One person only: the model was tested with one."""
    from ..moviestudio import characters, projects

    who = [x.get("character") for x in shot.get("subjects") or [] if x.get("character")]
    p = projects.get(ctx.settings, pr["project_id"]) if pr["source"] == "movie" else None
    if not who or not p:
        return None
    if len(who) > 1:
        notes.append(f"{shot['id']}: {len(who)} people in one shot, so it is made from text (a reference picture works for one person)")
        return None
    ch = next((c for c in characters.list_characters(ctx.settings, p["universe"]) if c["name"].lower() == str(who[0]).lower()), None)
    name = ((ch or {}).get("reference") or {}).get("image")
    src = characters.ref_dir(ctx.settings, p["universe"]) / Path(str(name)).name if name else None
    if not src or not src.is_file():
        notes.append(f"{shot['id']}: {who[0]} has no reference picture, so it is made from text")
        return None
    aspect = pr["settings"]["aspect"]
    if aspect == "9:16":
        return src
    w, h = {"16:9": (832, 480), "1:1": (624, 624)}[aspect]  # the model crops the middle: without borders a wide film would lose the head
    out = out_dir(ctx.settings, pr["id"]) / f"ref-{src.stem}-{w}x{h}.png"
    if not out.is_file():
        ctx.ffmpeg(["-i", src, "-vf", f"scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:white", "-frames:v", "1", out])
    return out


def _start_image(ctx, pr: dict, shots: list[dict], i: int, notes: list[str]) -> Path | None:  # type: ignore[no-untyped-def]
    shot = shots[i]
    if shot["start_frame"] == "storyboard" and pr["source"] == "movie":
        from ..moviestudio import storyboard

        sb = storyboard.get(ctx.settings, pr["project_id"], pr["storyboard_version"]) or {"frames": []}
        f = next((f for f in sb["frames"] if int(f["seq"]) == int(shot["scene"])), None)
        if f and f.get("approved") and f.get("image"):
            img = storyboard.frames_dir(ctx.settings, pr["project_id"]) / f["image"]
            if img.is_file():
                return img
        notes.append(f"{shot['id']}: storyboard frame not approved or missing; text-to-video instead")
        return None
    if shot["start_frame"] == "previous_last_frame" and i > 0:
        prev = shots[i - 1]
        if prev["status"] in DONE_SHOTS and prev.get("accepted"):
            _, clip = ctx.asset_path(prev["accepted"]["asset_id"], expect="video")
            return last_frame(ctx, clip, out_dir(ctx.settings, pr["id"]) / f"{prev['id']}-last.png")
        notes.append(f"{shot['id']}: the previous shot was not accepted, so it starts from text (continuity not guaranteed)")
    return None


def preflight(settings: Settings, pr: dict) -> None:
    """Raise NeedsOwner when no permitted provider may take this production's requests at all (nothing is spent)."""
    from .. import videogen
    from ..videogen.base import VideoRequest

    st = pr["settings"]
    req = VideoRequest(mode="text", prompt="preflight", duration=int(min(5, max(2, round(st["clip_seconds"])))), aspect=st["aspect"])
    try:
        videogen.choose(settings, req, st.get("provider") or "auto")
    except videogen.QuotaPaused:
        raise
    except videogen.PolicyError as e:
        raise NeedsOwner(
            "Realistic AI video is not available right now, so this production is on hold (it was not replaced by "
            f"pictures or a slideshow). Reason: {e}. Hardware: {_hardware_line(settings)}") from e


def _image_to_video_possible(settings: Settings, st: dict) -> bool:
    """False only when image-to-video is refused by policy while text-to-video is allowed (e.g. only a local
    text-to-video model is installed). A paused quota or no provider at all keeps the image (the usual hold applies)."""
    from .. import videogen
    from ..videogen.base import VideoRequest

    dur = int(min(5, max(2, round(st.get("clip_seconds") or 4))))
    try:
        videogen.choose(settings, VideoRequest(mode="image", prompt="check", duration=dur, aspect=st["aspect"]),
                        st.get("provider") or "auto")
        return True
    except videogen.QuotaPaused:
        return True
    except videogen.PolicyError:
        pass
    try:
        videogen.choose(settings, VideoRequest(mode="text", prompt="check", duration=dur, aspect=st["aspect"]),
                        st.get("provider") or "auto")
        return False
    except videogen.PolicyError:
        return True


def _hardware_line(settings: Settings) -> str:
    from .catalog import _comfy_stats, gpu_info

    g = gpu_info(_comfy_stats(settings) if settings.comfyui_url else None, settings)
    if not g["present"]:
        if g.get("host_gpu"):
            return (f"this container cannot see your {g['host_gpu']}; local video needs ComfyUI running on Windows "
                    "(scripts\\start-local-ai.ps1 -Services comfyui)")
        return f"no NVIDIA GPU visible ({g.get('reason') or 'CPU only'}), so no local video model can run on this PC"
    return f"{g['name']} with {g['vram_gb']:g} GB VRAM" + (" (ComfyUI on Windows)" if g.get("where") == "comfyui" else "")


def generate_shot(ctx, pr: dict, shots: list[dict], i: int, notes: list[str], pct: float = 50.0) -> dict:  # type: ignore[no-untyped-def]
    """Attempts for one shot until the motion check accepts one or the repair budget is spent."""
    from .. import videogen

    s = ctx.settings
    shot = shots[i]
    st = pr["settings"]
    budget = max(1, int(st.get("repair_attempts") or s.video_repair_attempts or 1))
    image = _character_picture(ctx, pr, shot, notes) if st.get("keep_look") else None
    reference = image is not None
    if not reference:
        image = _start_image(ctx, pr, shots, i, notes)
    if image is not None and not reference and not _image_to_video_possible(s, st):
        notes.append(f"{shot['id']}: no permitted provider does image-to-video here (the local Wan 2.1 1.3B is text-to-video "
                     "only), so it is generated from text; character continuity relies on the prompt")
        image = None
    rnd = int(shot.get("retry_round") or 0)
    tried = [a for a in shot["attempts"] if int(a.get("round", 0)) == rnd]
    need_subject = any(a.get("rejected_for") == "subject_missing" for a in tried)
    more = next((visualqc.repair_words(a["visual"]) for a in reversed(tried) if a.get("rejected_for") == "visual"), "")
    for n in range(len(tried) + 1, budget + 1):
        ctx.check()
        ctx.restart_deadline()
        seed = _seed(pr["id"], shot, n)
        req = _request(shot, n, seed, st["aspect"], image, need_subject, st.get("gen_quality") or "", more, reference)
        att: dict = {"n": len(shot["attempts"]) + 1, "round": rnd, "try": n, "seed": seed, "mode": req.mode, "at": time.time(),
                     "repair": REPAIR_WORDS[min(n - 1, len(REPAIR_WORDS) - 1)]}
        t0 = time.time()
        failed = ""
        while True:
            try:
                asset, info = videogen.generate(s, req, ctx.work, provider_name=st.get("provider") or "auto",
                                                job_id=f"{ctx.job['id']}:{shot['id']}:{n}",
                                                progress=lambda f, m, n=n, sid=shot["id"]: ctx.progress(pct, f"{sid} try {n}: {m}"),
                                                check=ctx.check)
            except videogen.QuotaPaused:
                raise
            except videogen.PolicyError as e:
                if req.mode != "text":  # e.g. only the local text-to-video model is installed: try text before holding
                    what = "the character picture cannot be used" if reference else "image-to-video cannot run"
                    notes.append(f"{shot['id']}: {what} now ({str(e)[:160]}); generated from text instead")
                    image, reference = None, False
                    req = _request(shot, n, seed, st["aspect"], None, need_subject, st.get("gen_quality") or "", more)
                    att["mode"] = req.mode
                    continue
                raise NeedsOwner(f"Shot {shot['id']}: no AI video provider may take it now ({e}). Hardware: {_hardware_line(s)}") from e
            except ProviderError as e:
                failed = str(e) or e.__class__.__name__
            break
        if failed:
            att |= {"error": failed[:400], "qc": {"verdict": "failed"}}
            shot["attempts"].append(att)
            notes.append(f"{shot['id']} try {n}: provider error: {failed[:160]}")
            continue
        _, clip = ctx.asset_path(asset["id"], expect="video")
        qc = motionqc.analyze(clip)
        att |= {"asset_id": asset["id"], "provider": info["provider"], "model": info["model"], "cached": bool(info.get("cached")),
                "took_s": None if info.get("cached") else round(time.time() - t0, 1),
                "width": qc.get("width"), "height": qc.get("height"), "duration": qc.get("duration"),
                "qc": {k: qc.get(k) for k in ("verdict", "reason", "outside_one_layer", "outside_two_layers", "camera_shift_px",
                                              "frozen_ratio", "flicker", "fps", "frames")}}
        if qc["verdict"] in motionqc.ACCEPTED and s.video_subject_check:
            sub = subjectqc.check(shot | {"style": shot.get("style") or st.get("style") or ""}, clip)
            att["subject"] = sub
            if not sub["ok"]:
                att["rejected_for"] = "subject_missing"
                need_subject = True
        if qc["verdict"] in motionqc.ACCEPTED and not att.get("rejected_for"):
            ctx.progress(pct, f"{shot['id']} try {n}: looking at the picture")
            vis = att["visual"] = visualqc.review(s, shot, clip, _earlier(ctx, shots, i))
            if vis["status"] == "fail":
                att["rejected_for"] = "visual"
                more = visualqc.repair_words(vis)
            elif vis.get("same_people") == "no":
                notes.append(f"{shot['id']}: the person looks different from the earlier shot ({vis['people_note'][:140]})")
        shot["attempts"].append(att)
        if qc["verdict"] in motionqc.ACCEPTED and not att.get("rejected_for"):
            shot |= {"status": "accepted", "accepted": att}
            return shot
        why = "no person found (subject check)" if att.get("rejected_for") == "subject_missing" else "visual review: " + "; ".join(
            f["what"] for f in att["visual"]["blocking"])[:200] if att.get("rejected_for") else f"motion check '{qc['verdict']}'"
        notes.append(f"{shot['id']} try {n}: {why} — trying again" if n < budget else f"{shot['id']} try {n}: {why}")
    shot["status"] = "needs_owner_review"
    return shot


def run(ctx) -> tuple[list[str], dict]:  # type: ignore[no-untyped-def]
    """Worker job 'real_video': params {production_id, cut (bool, default true), quality}."""
    s = ctx.settings
    prod_id = ctx.params["production_id"]
    pr = get(s, prod_id)
    if not pr:
        raise ProviderError("Production not found")
    shots = pr["shots"]
    notes: list[str] = list(pr["notes"])[-200:]
    todo = [i for i, sh in enumerate(shots) if sh["status"] == "planned"]
    save(s, prod_id, status="generating", job_id=ctx.job["id"])
    try:
        if todo:
            preflight(s, pr)
        for k, i in enumerate(todo):
            ctx.progress(2 + 88 * k / max(1, len(todo)), f"Shot {shots[i]['id']} ({k + 1}/{len(todo)})")
            shots[i] = generate_shot(ctx, pr, shots, i, notes, 2 + 88 * k / max(1, len(todo)))
            save(s, prod_id, shots=shots, notes=notes[-200:])  # checkpoint after every shot
    except NeedsOwner as e:
        save(s, prod_id, shots=shots, notes=(notes + [str(e)])[-200:], status="held",
             result=pr["result"] | {"hold": {"reason": str(e), "options": e.options, "at": time.time()}})
        raise
    except BaseException:
        save(s, prod_id, shots=shots, notes=notes[-200:], status="planned")
        raise
    status = _overall(shots)
    result = pr["result"]
    result.pop("hold", None)
    if status == "shots_ready" and ctx.params.get("cut", True):
        ctx.progress(92, "Joining the accepted shots")
        if pr["source"] == "prompt":
            result["cut"] = cut_prompt(ctx, pr, shots, ctx.params.get("quality") or "preview")
            status = "cut_ready"
        else:
            result["scenes"] = cut_movie_scenes(ctx, pr, shots, ctx.params.get("quality") or "preview", notes)
            result["scenes_at"] = time.time()  # the movie workflow re-finishes a movie older than this
            status = "cut_ready"
    save(s, prod_id, shots=shots, notes=notes[-200:], status=status, result=result)
    review = [sh["id"] for sh in shots if sh["status"] == "needs_owner_review"]
    return [], {"production_id": prod_id, "status": status, "needs_review": review,
                "accepted": sum(sh["status"] in DONE_SHOTS for sh in shots), "shots": len(shots), "notes": notes[-20:]}


# ------------------------------------------------------------------ cutting
SIZES = {"preview": {"9:16": (720, 1280), "16:9": (1280, 720), "1:1": (720, 720)},
         "final": {"9:16": (1080, 1920), "16:9": (1920, 1080), "1:1": (1080, 1080)}}


def _join(ctx, clips: list[Path], size: tuple[int, int], out: Path) -> None:  # type: ignore[no-untyped-def]
    """Scale/crop every clip to one size at 30 fps and join them (re-encoded; sources differ in size and fps)."""
    from ..media.ffmpeg import mp4_args, video_encode_args

    W, H = size
    args: list[object] = []
    for c in clips:
        args += ["-i", c]
    chain = "".join(f"[{i}:v]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},setsar=1,fps=30,format=yuv420p[v{i}];"
                    for i in range(len(clips)))
    graph = chain + "".join(f"[v{i}]" for i in range(len(clips))) + f"concat=n={len(clips)}:v=1:a=0[out]"
    ctx.ffmpeg([*args, "-filter_complex", graph, "-map", "[out]", "-an", *video_encode_args(), *mp4_args(), out])


def _scaling_label(atts: list[dict], size: tuple[int, int]) -> dict:
    natives = sorted({(int(a.get("width") or 0), int(a.get("height") or 0)) for a in atts})
    up = any(w and h and (w < size[0] or h < size[1]) for w, h in natives)
    return {"native_sizes": [list(n) for n in natives], "upscaled": up,
            "scaling_note": (f"upscaled from {', '.join(f'{w}x{h}' for w, h in natives)} to {size[0]}x{size[1]}; "
                             "not generated natively at this size") if up else "native size or larger (scaled down/cropped)"}


def cut_prompt(ctx, pr: dict, shots: list[dict], quality: str) -> dict:  # type: ignore[no-untyped-def]
    from ..media.ffmpeg import audio_encode_args, media_info, mp4_args
    from ..moviestudio import assembly

    size = SIZES[quality][pr["settings"]["aspect"]]
    use = [sh for sh in shots if sh["status"] in DONE_SHOTS]
    clips = [ctx.asset_path(sh["accepted"]["asset_id"], expect="video")[1] for sh in use]
    pic = ctx.work / "picture.mp4"
    _join(ctx, clips, size, pic)
    dur = float(media_info(pic).duration or 0)
    bed = ctx.work / "bed.wav"
    kind = assembly.ambience_for({"visual": pr["settings"].get("prompt") or pr["title"]})
    assembly._bed(ctx, kind, dur, bed)
    out = out_dir(ctx.settings, pr["id"]) / f"cut-{quality}.mp4"
    tmp = out.with_suffix(".part.mp4")
    ctx.ffmpeg(["-i", pic, "-i", bed, "-map", "0:v", "-map", "1:a", "-c:v", "copy", *audio_encode_args(), "-shortest",
                *mp4_args(), tmp])
    info = media_info(tmp)
    if (info.width, info.height) != size or not info.has_audio:
        tmp.unlink(missing_ok=True)
        raise ProviderError("The joined clip failed its check (size or audio)")
    tmp.replace(out)
    qc = motionqc.analyze(out)
    models = sorted({f"{sh['accepted'].get('provider')}:{sh['accepted'].get('model')}" for sh in use})
    return {"file": out.name, "quality": quality, "size": list(size), "duration": round(float(info.duration or 0), 2),
            "shots": len(use), "models": models, "ambience": kind, "qc": {k: qc.get(k) for k in ("verdict", "outside_two_layers")},
            "label": "generated AI video shots (motion-checked) with a synthesised ambience bed; no voice, no lip sync",
            "at": time.time()} | _scaling_label([sh["accepted"] for sh in use], size)


def cut_movie_scenes(ctx, pr: dict, shots: list[dict], quality: str, notes: list[str]) -> dict:  # type: ignore[no-untyped-def]
    """Per scene: join its accepted shots, then the normal scene render adds voices and Khmer/English captions on
    top. The clips are stored on the storyboard under ``real-<quality>``; the Finish-the-movie step assembles them
    with ``source='real'``."""
    from ..moviestudio import assembly, characters, projects, scenerender, storyboard

    s = ctx.settings
    p = projects.get(s, pr["project_id"])
    sb = storyboard.get(s, pr["project_id"], pr["storyboard_version"])
    if not p or not sb:
        raise ProviderError("Movie project or storyboard not found")
    sp = projects.screenplay(s, p["id"], sb["screenplay_version"]) or {}
    scenes = {int(sc["seq"]): sc for sc in sp.get("scenes") or []}
    cast = {c["name"].lower(): c for c in characters.list_characters(s, p["universe"])}
    aspect = sb["settings"].get("aspect", "9:16")
    size = SIZES[quality][aspect]
    rkey = assembly.render_key(quality, "real")
    frames = sb["frames"]
    out: dict = {}
    for fi, f in enumerate(frames):
        seq = int(f["seq"])
        own = [sh for sh in shots if int(sh["scene"]) == seq and sh["status"] in DONE_SHOTS]
        if not own or seq not in scenes:
            notes.append(f"Scene {seq}: no accepted shots; not cut")
            continue
        clips = [ctx.asset_path(sh["accepted"]["asset_id"], expect="video")[1] for sh in own]
        pic_key = hashlib.sha256("|".join(sh["accepted"]["asset_id"] for sh in own).encode()).hexdigest()[:16]
        pic = out_dir(s, pr["id"]) / f"scene{seq:03d}-{quality}-{pic_key}.mp4"
        if not pic.is_file():
            _join(ctx, clips, size, pic)
        scene = scenes[seq]
        if (s.data_dir / "lipsync" / "automatic").is_file() and any(sh["lip_sync"] == "needed" for sh in own):
            speakers = {str(line.get("character") or "").strip().casefold() for line in scene.get("dialogue") or [] if line.get("line")}
            if len(own) == 1 and len(speakers) == 1 and "" not in speakers and not scene.get("narration"):
                pic_key += "-musetalk"
            else:
                notes.append(f"Scene {seq}: automatic lip sync requires one shot, one speaker and no narration")
        info = scenerender.render_scene(ctx, p, f | {"picture": str(pic), "picture_key": pic_key}, scene, cast, quality, aspect)
        pic_key = info.pop("picture_key", pic_key)
        notes += info.pop("notes")
        info |= {"picture_key": pic_key, "shots": [sh["id"] for sh in own], "production_id": pr["id"],
                 "models": sorted({f"{sh['accepted'].get('model')}" for sh in own}),
                 "lip_sync": "MuseTalk" if pic_key.endswith("-musetalk") else "not applied" if any(sh["lip_sync"] == "needed" for sh in own) else "none needed"}
        info |= _scaling_label([sh["accepted"] for sh in own], size)
        frames[fi]["render"] = (f.get("render") or {}) | {rkey: info}
        storyboard.save(s, p["id"], sb["version"], frames=frames)
        out[str(seq)] = {"file": info["file"], "duration": info["duration"], "shots": len(own)}
    return out
