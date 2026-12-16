"""Short AI movie: premise -> characters + scene plan -> per-scene AI video (free providers only) -> cinematic MP4.

Character consistency (what the studio can actually control):
* one character sheet (name + fixed look) injected word-for-word into every scene prompt that shows the character;
* one seed for every scene (``req.seed`` or derived from the title), so retries and resumed jobs reproduce clips;
* a character reference image is used as the image-to-video start frame (and as the still for fallback scenes).
None of this guarantees identical faces between independent generations; the report says so.

Every scene is labelled with its real source: ``aivideo:<provider>`` (generative motion) or the still-image
source animated with camera moves / pseudo-parallax (not AI video). When the free quotas run out the job either
pauses until they reset (``on_quota_exhausted=pause``) or finishes with cinematic stills (``fallback``).
"""

from __future__ import annotations

import hashlib
import json

from . import music
from .context import JobContext
from .media.render import render_story
from .providers import ProviderError, llm, ollama, script
from .schemas import MovieCharacter, MovieRequest, Scene, Storyboard, StoryRenderRequest
from .visuals import auto_visuals

CINEMATIC_MOTIONS = ["dolly", "parallax", "ken_burns", "pan_right", "zoom_out", "parallax", "pan_left", "dolly"]
TRANSITIONS = ["fadeblack", "dissolve", "fade", "dissolve", "smoothleft", "fade"]

MOVIE_SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "logline": {"type": "string"},
        "characters": {"type": "array", "items": {"type": "object", "properties": {
            "name": {"type": "string"}, "look": {"type": "string"}}, "required": ["name", "look"]}},
        "scenes": {"type": "array", "items": {"type": "object", "properties": {
            "narration": {"type": "string"}, "visual": {"type": "string"}, "characters": {"type": "array", "items": {"type": "string"}},
            "camera": {"type": "string"}}, "required": ["narration", "visual", "characters"]}},
    },
    "required": ["title", "characters", "scenes"],
}

BEATS = {
    "en": ["Our story begins: {t}.", "{c} sets out, not knowing what lies ahead.", "Along the way, a challenge appears.",
           "For a moment, everything seems lost.", "With courage, {c} finds a way forward.",
           "And so the journey ends, changed forever."],
    "km": ["រឿងរបស់យើងចាប់ផ្តើម៖ {t}។", "{c} ចេញដំណើរ ដោយមិនដឹងថាមានអ្វីរង់ចាំនៅខាងមុខ។", "នៅតាមផ្លូវ មានឧបសគ្គមួយបានលេចឡើង។",
           "មួយភ្លែតនោះ អ្វីៗហាក់ដូចជាបាត់បង់អស់។", "ដោយក្តីក្លាហាន {c} រកឃើញផ្លូវទៅមុខ។",
           "ហើយដំណើរនេះក៏បានបញ្ចប់ ដោយអ្វីៗបានផ្លាស់ប្តូរជារៀងរហូត។"],
}
BEAT_VISUALS = ["wide establishing shot of the setting at dawn", "{c} begins the journey, walking forward",
                "{c} faces an obstacle, tense atmosphere", "{c} alone in the dark, rain, low light",
                "{c} pushes forward with determination, light breaking through", "{c} at the destination, golden hour, calm"]


def movie_seed(req: MovieRequest, title: str) -> int:
    if req.seed is not None:
        return req.seed
    return int(hashlib.sha256((title or req.premise).encode()).hexdigest()[:8], 16) % (2**31 - 1)


def _merge_characters(user: list[MovieCharacter], ai: list[dict]) -> list[MovieCharacter]:
    out = {c.name.strip().lower(): c for c in user}
    for c in ai or []:
        name = str(c.get("name") or "").strip()[:40]
        if name and name.lower() not in out and len(out) < 6:
            out[name.lower()] = MovieCharacter(name=name, look=str(c.get("look") or "").strip()[:300])
    for k, c in list(out.items()):  # user characters without a look get the AI's description
        if not c.look:
            ai_look = next((str(a.get("look") or "") for a in ai or [] if str(a.get("name", "")).strip().lower() == k), "")
            out[k] = c.model_copy(update={"look": ai_look[:300]})
    return list(out.values())


def scene_prompt(visual: str, names: list[str], cast: list[MovieCharacter], style_hint: str, camera: str = "") -> str:
    """Scene prompt with the fixed character descriptions repeated verbatim (consistency anchor)."""
    sheet = {c.name.lower(): c for c in cast}
    looks = [f"{sheet[n.lower()].name}: {sheet[n.lower()].look}" for n in names if n.lower() in sheet and sheet[n.lower()].look]
    parts = [visual.strip().rstrip("."), camera.strip(), "; ".join(looks), style_hint,
             "same characters and art direction as the rest of the film"]
    return ". ".join(p for p in parts if p)[:1400]


def write_script(ctx: JobContext, req: MovieRequest, notes: list[str]) -> tuple[str, list[MovieCharacter], list[dict], str]:
    """(title, cast, scenes[{narration, visual, characters, camera}], source)."""
    s = ctx.settings
    if req.lang == "km":
        s = ollama.km_settings(s)
    want_ai = req.script_provider in ("auto", "ai")
    if want_ai and llm.available(s):
        cast_hint = "; ".join(f"{c.name}: {c.look}" if c.look else c.name for c in req.characters)
        km_direct = req.lang == "km" and llm.order(s)[0] == "gemini"
        lang_rule = ("Write every 'narration' in natural spoken Khmer (Khmer script only)." if km_direct
                     else "Write every 'narration' in English.")
        words = int(req.seconds * 2.3)
        prompt = (
            f"Write a short {req.style} film in exactly {req.scenes} scenes from this premise:\n{req.premise}\n\n"
            f"Narration for the whole film: about {words} words in total, voice-over style, vivid and concrete. {lang_rule}\n"
            "Characters: 1-3 recurring characters. For each give a fixed visual 'look' in English (age, face, hair, "
            "clothing, colours) that never changes between scenes."
            + (f" Use these characters: {cast_hint}." if cast_hint else "")
            + "\nFor each scene give 'visual': one English sentence describing the shot for a text-to-video model "
              "(setting, action, lighting; no text on screen), 'characters': names visible in the shot, and 'camera': "
              "a short camera move (e.g. slow dolly in, aerial, tracking shot)."
        )
        try:
            d = llm.generate_json(s, prompt, MOVIE_SCHEMA, system="You are a screenwriter for short cinematic films. Reply with JSON only.",
                                  temperature=0.7)
            scenes = [sc for sc in d.get("scenes") or [] if isinstance(sc, dict) and str(sc.get("narration") or "").strip()]
            if len(scenes) < 2:
                raise ProviderError("the AI returned too few scenes")
            scenes = scenes[: req.scenes]
            if d.get("_llm_note"):
                notes.append(d["_llm_note"])
            if req.lang == "km" and not km_direct:
                lines = script.translate_lines(s, [str(sc["narration"]) for sc in scenes], "km")
                for sc, line in zip(scenes, lines, strict=True):
                    sc["narration"] = line
                notes.append("Khmer narration: written in English and translated by the local model; please review it")
            cast = _merge_characters(req.characters, d.get("characters") or [])
            return str(d.get("title") or req.title or req.premise[:80])[:200], cast, scenes, str(d.get("_llm", "ai"))
        except ProviderError as e:
            notes.append(f"AI script failed ({str(e)[:160]}); used the offline story template")
    elif want_ai:
        notes.append("No text AI available (Gemini key or local Ollama); used the offline story template")
    # offline: a classic story arc with the user's characters
    cast = list(req.characters) or [MovieCharacter(name="The traveler" if req.lang == "en" else "អ្នកដំណើរ",
                                                   look="a young traveler in a simple linen shirt and a worn backpack")]
    lead = cast[0]
    t = req.premise.strip().rstrip(".។")[:120]
    beats = BEATS[req.lang]
    idx = [round(i * (len(beats) - 1) / max(1, req.scenes - 1)) for i in range(req.scenes)]
    scenes = [{"narration": beats[i].format(t=t, c=lead.name), "visual": BEAT_VISUALS[i].format(c=lead.name) + f", {t}",
               "characters": [] if i == 0 else [lead.name], "camera": ""} for i in idx]
    return req.title or t[:80], cast, scenes, "template"


def build_storyboard(req: MovieRequest, title: str, cast: list[MovieCharacter], scenes: list[dict], source: str) -> Storyboard:
    from .videogen.base import STYLES

    style_hint = STYLES.get(req.style, "")
    refs = {c.name.lower(): c.ref_asset_id for c in cast if c.ref_asset_id}
    out = []
    for i, sc in enumerate(scenes):
        names = [str(n)[:40] for n in sc.get("characters") or [] if str(n).strip()]
        narration = str(sc.get("narration") or "").strip()[:3000]
        ref = next((refs[n.lower()] for n in names if n.lower() in refs), None)
        out.append(Scene(id=f"s{i + 1}", narration=narration,
                         visual_prompt=scene_prompt(str(sc.get("visual") or ""), names, cast, style_hint, str(sc.get("camera") or "")),
                         duration=max(3.0, min(20.0, script.estimate_seconds(narration, req.lang) + 0.8)),
                         asset_id=ref, motion=CINEMATIC_MOTIONS[i % len(CINEMATIC_MOTIONS)],  # type: ignore[arg-type]
                         transition=TRANSITIONS[i % len(TRANSITIONS)],  # type: ignore[arg-type]
                         overlay_text=title if i == 0 else "", keywords=str(sc.get("visual") or "")[:200],
                         visual_source="character-reference" if ref else ""))
    return Storyboard(title=title, lang=req.lang, scenes=out, source=source)


def production_policy(settings, req: MovieRequest, scenes: int) -> tuple[MovieRequest, str, bool]:  # type: ignore[no-untyped-def]
    """Apply the production mode: strict realistic/animated video forces AI video for every scene and pauses on
    used-up quotas instead of falling back to stills."""
    from .realvideo.production import strict

    mode = req.production_mode or settings.default_movie_mode
    if mode == "IMAGE_MOTION":
        return req.model_copy(update={"ai_video": "off"}), mode, False
    if strict(settings, mode):
        return req.model_copy(update={"ai_video": "only", "on_quota_exhausted": "pause", "ai_video_scenes": max(1, scenes)}), mode, True
    return req, mode, False


def _ai_clips(ctx: JobContext, req: MovieRequest, sb: Storyboard, seed: int, report: list[dict], notes: list[str],
              strict_mode: bool = False) -> Storyboard:
    from . import videogen
    from .videogen.base import VideoRequest

    scenes = list(sb.scenes)
    done = 0
    for i, sc in enumerate(scenes):
        if done >= req.ai_video_scenes:
            notes.append(f"AI clips limited to {req.ai_video_scenes} per movie; the other scenes use cinematic stills")
            break
        image_path, sha, mode = None, "", "text"
        if sc.asset_id:
            a = ctx.assets.get(sc.asset_id)
            if a and a["kind"] == "image":
                a, image_path = ctx.asset_path(sc.asset_id, expect="image")
                sha, mode = a.get("sha256") or "", "image"
        vreq = VideoRequest(mode=mode, prompt=sc.visual_prompt, duration=int(min(5, max(2, round(sc.duration)))),
                            aspect=req.options.aspect, style="custom", seed=seed, image_path=image_path, image_sha=sha)
        ctx.progress(10, f"AI video for scene {i + 1}/{len(scenes)}")
        try:
            asset, info = videogen.generate(ctx.settings, vreq, ctx.work, provider_name=req.ai_video_provider,
                                            job_id=f"{ctx.job['id']}:scene{i}",
                                            progress=lambda f, m, i=i: ctx.progress(10, f"Scene {i + 1}: {m}"), check=ctx.check)
        except ProviderError as e:
            if isinstance(e, videogen.QuotaPaused) and req.on_quota_exhausted == "pause":
                raise  # worker pauses the job; finished scenes are reused from the cache on resume (same seed)
            if strict_mode and isinstance(e, videogen.PolicyError):
                from .realvideo.production import NeedsOwner

                raise NeedsOwner(f"Realistic video mode: scene {i + 1} cannot be generated now ({e}); the movie is on "
                                 "hold instead of being made from stills") from e
            if req.ai_video == "only":
                raise ProviderError(f"AI video 'only' mode: scene {i + 1} could not be generated: {e}") from e
            notes.append(f"Scene {i + 1}: AI video unavailable ({str(e)[:160]}); used a cinematic still instead")
            report.append({"scene": i + 1, "ok": False, "error": str(e)[:300]})
            if isinstance(e, videogen.PolicyError):
                break
            continue
        if strict_mode:
            from .realvideo import motionqc
            from .realvideo.production import NeedsOwner

            qc = motionqc.analyze(ctx.asset_path(asset["id"], expect="video")[1])
            if qc["verdict"] not in motionqc.ACCEPTED:
                raise NeedsOwner(f"Realistic video mode: the clip of scene {i + 1} failed the motion check ({qc['verdict']}: "
                                 f"{qc.get('reason')}); use the Realistic AI Video Studio for shot-by-shot repair")
            if ctx.settings.video_subject_check:
                from .realvideo import subjectqc

                sub = subjectqc.check({"prompt": sc.visual_prompt, "style": ""}, ctx.asset_path(asset["id"], expect="video")[1])
                if not sub["ok"]:
                    raise NeedsOwner(f"Realistic video mode: scene {i + 1} — {sub['reason']}; use the Realistic AI Video "
                                     "Studio for shot-by-shot repair")
        scenes[i] = sc.model_copy(update={"asset_id": asset["id"], "motion": "none", "trim_start": 0.0,
                                          "visual_source": f"aivideo:{info['provider']}"})
        report.append({"scene": i + 1, "ok": True, "provider": info["provider"], "model": info["model"],
                       "cached": info.get("cached", False), "asset_id": asset["id"], "mode": mode})
        done += 1
    return sb.model_copy(update={"scenes": scenes})


def run(ctx: JobContext, req: MovieRequest) -> tuple[list[str], dict]:
    s = ctx.settings
    notes: list[str] = []
    ctx.progress(1, "Writing the film script")
    with ctx.timed("script"):
        title, cast, raw_scenes, source = write_script(ctx, req, notes)
    sb = build_storyboard(req, title, cast, raw_scenes, source)
    seed = movie_seed(req, title)
    ctx.progress(8, f"Script ready: {len(sb.scenes)} scenes, {len(cast)} character(s)")

    req, mode, strict_mode = production_policy(s, req, len(sb.scenes))
    if strict_mode:
        notes.append(f"{mode}: every scene must be generated AI video that passes the motion check; no stills, no slideshow")
    elif mode == "IMAGE_MOTION":
        notes.append("IMAGE_MOTION: animated stills with camera moves (not AI video)")
    ai_report: list[dict] = []
    if req.ai_video != "off":
        with ctx.timed("ai video"):
            sb = _ai_clips(ctx, req, sb, seed, ai_report, notes, strict_mode)

    with ctx.stage(40, 55), ctx.timed("visuals"):
        # keep the film's camera moves (dolly / parallax / ken burns) instead of the reel defaults
        sb, vis_report = auto_visuals(s, sb, req.visuals.model_copy(update={"motion": "keep"}), req.options.aspect,
                                      progress=lambda f, m: ctx.progress(f * 100, m), check=ctx.check)
    for r in vis_report:
        notes += [f"Scene {r['scene']}: {n}" for n in r.get("notes", [])[:2]]

    opts = req.options
    fx = opts.effects
    if fx.grade == "none" and not (fx.vignette or fx.grain or fx.letterbox):
        opts = opts.model_copy(update={"effects": fx.model_copy(update={"grade": "cinematic", "vignette": True, "grain": True,
                                                                         "letterbox": True, "flicker": True})})
    if req.music == "auto":
        track = music.ensure_track(s, music.track_for_mood(req.premise))
        opts = opts.model_copy(update={"music": opts.music.model_copy(update={"asset_id": track["id"]})})
    elif req.music != "none":
        opts = opts.model_copy(update={"music": opts.music.model_copy(update={"asset_id": req.music})})
    if opts.pacing == "auto":
        opts = opts.model_copy(update={"pacing": "fit_voice"})

    report = {"title": title, "seed": seed, "script_source": source,
              "characters": [c.model_dump() for c in cast], "ai_video": ai_report, "production_mode": mode, "visuals": vis_report, "notes": notes,
              "consistency": "Same character descriptions and seed in every scene prompt; reference images as start "
                             "frames. Independent generations can still differ in details."}
    (ctx.out / "movie-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    rreq = StoryRenderRequest(mode="text", title=title, storyboard=sb, options=opts, scheduled_for=req.scheduled_for, notes=req.notes)
    with ctx.stage(56, 100), ctx.timed("render"):
        outputs, result = render_story(ctx, rreq)
    result["movie"] = report
    result["storyboard"] = sb.model_dump()
    result["options"] = opts.model_dump()
    return [*outputs, "movie-report.json"], result
