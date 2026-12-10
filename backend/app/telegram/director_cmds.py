"""Telegram control of the AI Movie Director: /director, /directmovie, /scenes, /shots, /reviewscene,
/regeneratescene, /movieprogress, and plain requests ("/director make scene 3 more cinematic").

Requests are matched to a fixed set of director actions (improve acting / camera / dialogue / lighting / consistency /
action / cinematic look, regenerate a shot or scene, change style); anything else is refused with the list. Every
change and every generation start asks for confirmation first (generation uses the free video quota). Creative
decisions here never approve publishing: publishing keeps its own Telegram approval.
"""

from __future__ import annotations

import json
import re

from .cards import btn, cb

KM_DIGITS = str.maketrans("០១២៣៤៥៦៧៨៩", "0123456789")
ASPECT_WORDS = (
    ("consistency", ("consistency", "consistent", "same face", "identity", "ដូចគ្នា")),
    ("action", ("action", "fight", "realistic movement", "សកម្មភាព")),
    ("acting", ("acting", "performance", "expression", "emotion on", "តួសម្ដែង", "ការសម្ដែង")),
    ("camera", ("camera", "angle", "shot type", "កាមេរ៉ា", "មុំ")),
    ("dialogue", ("dialogue", "voice", "emotional", "speech", "សន្ទនា", "សំឡេង")),
    ("lighting", ("lighting", "light", "ពន្លឺ")),
    ("cinematic", ("cinematic", "film look", "ភាពយន្ត")),
)
HELP = ("I can: improve acting, camera, dialogue, lighting, consistency, action or the cinematic look (for the movie, a scene or "
        "a shot), regenerate a scene or shot, or change the style. Examples:\n/director make scene 3 more cinematic\n"
        "/director improve the lighting\n/director regenerate scene 2\n/director style horror")


def parse_request(text: str) -> dict | None:
    """A director action from plain words, or None (only fixed actions; nothing free-form is executed)."""
    from ..realvideo import moviedirector

    low = text.lower().translate(KM_DIGITS)
    scene = re.search(r"(?:scene|ឈុត(?:ទី)?)\s*(\d{1,3})", low)
    shot = re.search(r"\b([a-z]\d{3}-\d{2})\b", low)
    target = {"scene": int(scene.group(1)) if scene else None, "shot": shot.group(1) if shot else ""}
    if re.search(r"regenerat|re-?do|again|បង្កើតឡើងវិញ|ម្ដងទៀត|ម្តងទៀត", low) and (target["scene"] or target["shot"]):
        return {"do": "regenerate"} | target
    m = re.search(r"(?:style|genre|make it (?:a |an )?)\s*([a-z_ -]+)", low)
    if m:
        want = m.group(1).strip().replace(" ", "_").replace("-", "_").replace("science_fiction", "scifi")
        g = next((k for k in moviedirector.GENRES if want.startswith(k) or k.startswith(want)), None)
        if g:
            return {"do": "style", "genre": g}
    for aspect, words in ASPECT_WORDS:
        if any(w in low for w in words):
            return {"do": "improve", "aspect": aspect} | target
    return None


def _latest(ctx):  # type: ignore[no-untyped-def]
    from ..realvideo import moviedirector, production

    return next((p for p in production.list_all(ctx.s, 50) if moviedirector.is_directed(p)), None)


def _describe(d: dict) -> str:
    where = f"shot {d['shot']}" if d.get("shot") else f"scene {d['scene']}" if d.get("scene") else "the whole movie"
    if d["do"] == "regenerate":
        return f"generate {where} again (other shots are kept)"
    if d["do"] == "style":
        return f"change the style to {d['genre']} (shots not accepted yet are directed again)"
    return f"improve the {d['aspect']} of {where}"


def c_director(ctx, arg: str) -> None:  # type: ignore[no-untyped-def]
    from ..realvideo import moviedirector

    pr = _latest(ctx)
    if not pr:
        ctx.say("No directed movie yet. Use /directmovie to let the AI Movie Director plan one.")
        return
    if arg.strip():
        d = parse_request(arg)
        if not d:
            ctx.say("Not a director action I support.\n" + HELP)
            return
        ctx.say(f"🎬 {pr['title'][:60]}\nI will {_describe(d)}. Creative changes never approve publishing. OK?",
                [[btn("✅ Yes", cb(ctx.s, ctx.chat, "dir_do", arg=json.dumps(d | {"id": pr["id"]}))),
                  btn("✖ No", cb(ctx.s, ctx.chat, "noop"))]])
        return
    vis = pr["settings"]["director"]
    pg = moviedirector.progress(ctx.s, pr)
    ctx.say(f"🎬 {pr['title'][:70]}\nStyle: {vis['genre_label']} · mode: {vis['mode']} · status: {pr['status']}\n"
            f"Shots: {pg['done']}/{pg['shots']} done, {pg['needs_review']} need review\n"
            + (f"On hold: {pr['result']['hold']['reason'][:300]}\n" if pr["result"].get("hold") else "") + HELP)


def c_directmovie(ctx, arg: str) -> None:  # type: ignore[no-untyped-def]
    from ..moviestudio import projects, storyboard

    projs = projects.list_projects(ctx.s, 30)
    want = arg.strip().lower()
    p = next((x for x in projs if want and (want in str(x.get("title") or "").lower() or x["id"].startswith(want))), None) or (
        None if want else next((x for x in projs if storyboard.get(ctx.s, x["id"])), None))
    sb = storyboard.get(ctx.s, p["id"]) if p else None
    if not p or not sb:
        ctx.say("No movie project with a storyboard found" + (f" for “{arg[:40]}”" if want else "") + ". Make the storyboard in Movie Studio first.")
        return
    base = {"project_id": p["id"], "version": sb["version"]}
    ctx.say(f"🎬 Direct “{(p.get('title') or p['idea'])[:60]}” (storyboard v{sb['version']}) as a realistic AI video movie?\n"
            "Plan only = you review the shot list first. Plan and generate = start now (uses the free video quota; "
            "with no video provider it is put on hold, never turned into a slideshow).",
            [[btn("📝 Plan only", cb(ctx.s, ctx.chat, "dir_new", arg=json.dumps(base | {"mode": "assisted"}))),
              btn("▶ Plan and generate", cb(ctx.s, ctx.chat, "dir_new", arg=json.dumps(base | {"mode": "auto"})))],
             [btn("✖ Cancel", cb(ctx.s, ctx.chat, "noop"))]])


def c_scenes(ctx, arg: str) -> None:  # type: ignore[no-untyped-def]
    pr = _latest(ctx)
    if not pr:
        ctx.say("No directed movie yet. /directmovie")
        return
    rows: dict[int, list[dict]] = {}
    for s in pr["shots"]:
        rows.setdefault(int(s["scene"]), []).append(s)
    lines = [f"Scene {k}: {sum(x['status'] in ('accepted', 'owner_accepted') for x in v)}/{len(v)} shots accepted"
             + (f", {sum(x['status'] == 'needs_owner_review' for x in v)} need review" if any(x["status"] == "needs_owner_review" for x in v) else "")
             for k, v in sorted(rows.items())]
    ctx.say(f"🎬 {pr['title'][:60]}\n" + "\n".join(lines[:40]))


def c_shots(ctx, arg: str) -> None:  # type: ignore[no-untyped-def]
    pr = _latest(ctx)
    if not pr:
        ctx.say("No directed movie yet. /directmovie")
        return
    n = re.search(r"\d+", arg.translate(KM_DIGITS))
    shots = [s for s in pr["shots"] if not n or int(s["scene"]) == int(n.group(0))]
    lines = [f"{s['id']} · {s['status']} · {s['direction']['description'][:70]}" for s in shots[:30]]
    ctx.say("\n".join(lines) or "No shots in that scene." + ("\n…" if len(shots) > 30 else ""))


def c_reviewscene(ctx, arg: str) -> None:  # type: ignore[no-untyped-def]
    from ..realvideo import moviedirector

    pr = _latest(ctx)
    n = re.search(r"\d+", arg.translate(KM_DIGITS))
    if not pr or not n:
        ctx.say("Usage: /reviewscene 3")
        return
    scene = int(n.group(0))
    rv = moviedirector.review(ctx.s, pr)
    own = [s for s in pr["shots"] if int(s["scene"]) == scene]
    ids = {s["id"] for s in own}
    probs = [p for p in rv["objective"]["continuity_plan"] + rv["objective"]["continuity_clips"] if p["shot"] in ids]
    fail = [f for f in rv["objective"]["failed"] if f["shot"] in ids]
    ctx.say(f"Scene {scene}: {sum(s['status'] in ('accepted', 'owner_accepted') for s in own)}/{len(own)} shots accepted (motion + subject checks)\n"
            + "".join(f"❌ {f['shot']}: {f['reason'] or f['last']} after {f['attempts']} tries\n" for f in fail)
            + "".join(f"⚠️ {p['shot']}: {p['detail']}\n" for p in probs[:10])
            + "Not assessed automatically: " + "; ".join(rv["not_assessed"]),
            [[btn(f"🔁 Regenerate scene {scene}", cb(ctx.s, ctx.chat, "dir_do", arg=json.dumps({"do": "regenerate", "scene": scene, "shot": "", "id": pr["id"]})))]])


def c_regeneratescene(ctx, arg: str) -> None:  # type: ignore[no-untyped-def]
    n = re.search(r"\d+", arg.translate(KM_DIGITS))
    if not n:
        ctx.say("Usage: /regeneratescene 3")
        return
    c_director(ctx, f"regenerate scene {n.group(0)}")


def c_movieprogress(ctx, arg: str) -> None:  # type: ignore[no-untyped-def]
    from ..realvideo import moviedirector

    pr = _latest(ctx)
    if not pr:
        ctx.say("No directed movie yet. /directmovie")
        return
    pg = moviedirector.progress(ctx.s, pr)
    steps = moviedirector.pipeline(ctx.s, pr)
    eta = f"about {round(pg['eta_s'] / 60)} min" if pg["eta_s"] else "unknown"
    ctx.say(f"🎬 {pr['title'][:60]} — {pr['status']}\nShots {pg['done']}/{pg['shots']}, attempts {pg['attempts']}, ETA {eta} ({pg['eta_basis']})\n"
            + "\n".join(f"{'✅' if s['status'] == 'done' else '⏳' if s['status'] in ('in progress', 'waiting', 'partial', 'planned') else '·'} "
                        f"{s['label']}: {s['status']}" for s in steps))


# ------------------------------------------------------------------ buttons
def a_dir_do(ctx, tok: dict) -> str:  # type: ignore[no-untyped-def]
    from .. import approvals
    from ..realvideo import moviedirector, production
    from ..repository import JobRepo

    d = json.loads(tok["arg"])
    pr = production.get(ctx.s, d["id"])
    if not pr:
        raise approvals.ApprovalError("That movie no longer exists")
    if pr.get("job_id") and (JobRepo(ctx.s).get(pr["job_id"]) or {}).get("status") in ("queued", "running"):
        raise approvals.ApprovalError("The director is generating right now; pause it first (web page) or wait")
    try:
        if d["do"] == "regenerate":
            moviedirector.regenerate(ctx.s, d["id"], scene=d.get("scene"), shot_id=d.get("shot") or "", actor=ctx.actor)
        elif d["do"] == "style":
            moviedirector.change_style(ctx.s, d["id"], d["genre"], actor=ctx.actor)
        else:
            moviedirector.improve(ctx.s, d["id"], d["aspect"], scene=d.get("scene"), shot_id=d.get("shot") or "", actor=ctx.actor)
    except ValueError as e:
        raise approvals.ApprovalError(str(e)) from e
    ctx.say(f"✅ Done: {_describe(d)}. Generate the changed shots now?",
            [[btn("▶ Generate now", cb(ctx.s, ctx.chat, "dir_start", arg=d["id"])), btn("Later", cb(ctx.s, ctx.chat, "noop"))]])
    return "Done"


def a_dir_start(ctx, tok: dict) -> str:  # type: ignore[no-untyped-def]
    from .. import approvals
    from ..realvideo import production
    from ..repository import JobRepo

    pr = production.get(ctx.s, tok["arg"])
    if not pr:
        raise approvals.ApprovalError("That movie no longer exists")
    if pr.get("job_id") and (JobRepo(ctx.s).get(pr["job_id"]) or {}).get("status") in ("queued", "running"):
        raise approvals.ApprovalError("Already generating")
    job = JobRepo(ctx.s).create("real_video", {"production_id": pr["id"], "quality": "preview"}, title=f"Real video: {pr['title'][:60]}")
    production.save(ctx.s, pr["id"], job_id=job["id"], status="planned")
    ctx.say(f"▶ Generating [{job['id'][:8]}]. /movieprogress shows how far it is.")
    return "Started"


def a_dir_new(ctx, tok: dict) -> str:  # type: ignore[no-untyped-def]
    from .. import approvals
    from ..realvideo import moviedirector

    d = json.loads(tok["arg"])
    try:
        pr = moviedirector.start(ctx.s, d["project_id"], int(d["version"]), mode=d["mode"])
    except ValueError as e:
        raise approvals.ApprovalError(str(e)) from e
    vis = pr["settings"]["director"]
    ctx.say(f"🎬 Directed: {pr['title'][:60]}\nStyle {vis['genre_label']}, {len(pr['shots'])} shots, palette: {vis['palette']}\n"
            f"{vis['camera_control']}")
    if d["mode"] == "auto":
        return a_dir_start(ctx, tok | {"arg": pr["id"]})
    return "Planned"


CMDS = {"director": c_director, "directmovie": c_directmovie, "scenes": c_scenes, "shots": c_shots, "reviewscene": c_reviewscene,
        "regeneratescene": c_regeneratescene, "movieprogress": c_movieprogress}
ACTIONS = {"dir_do": a_dir_do, "dir_start": a_dir_start, "dir_new": a_dir_new}
COMMANDS = [("director", "AI Movie Director: status or a request"), ("directmovie", "Let the AI Movie Director plan a movie"),
            ("scenes", "Scenes of the directed movie"), ("shots", "Shots (optionally of one scene)"),
            ("reviewscene", "Director review of a scene"), ("regeneratescene", "Generate one scene again"),
            ("movieprogress", "Movie production progress")]
COMMANDS_KM = [("director", "អ្នកដឹកនាំរឿង AI"), ("directmovie", "ឱ្យអ្នកដឹកនាំរឿង AI រៀបចំភាពយន្ត"), ("scenes", "ឈុតនៃភាពយន្ត"),
               ("shots", "ការថតនីមួយៗ"), ("reviewscene", "ពិនិត្យឈុត"), ("regeneratescene", "បង្កើតឈុតឡើងវិញ"),
               ("movieprogress", "វឌ្ឍនភាពផលិតកម្ម")]
