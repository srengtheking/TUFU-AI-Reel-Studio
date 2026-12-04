"""Video template presets: bundles of transition, motion, colour grade, caption style and music mood.

A preset only fills render options; everything stays editable afterwards.
"""

from __future__ import annotations

from .schemas import RenderOptions, Storyboard

PRESETS: dict[str, dict] = {
    "clean": {
        "name": "Clean",
        "description": "Simple fades, bold captions, no grading.",
        "transition": "fade",
        "effects": {"grade": "none"},
        "captions": {"style": "bold", "animation": "fade"},
        "music": "calm",
    },
    "cinematic": {
        "name": "Cinematic",
        "description": "Slow Ken Burns moves, film grade, vignette, letterbox bars.",
        "transition": "fadeblack",
        "motion": "ken_burns",
        "effects": {
            "grade": "cinematic",
            "vignette": True,
            "grain": True,
            "letterbox": True,
        },
        "captions": {"style": "clean", "animation": "fade"},
        "music": "cinematic",
    },
    "energetic": {
        "name": "Energetic",
        "description": "Fast slides, vivid colour, pop-in highlighted captions.",
        "transition": "slideleft",
        "effects": {"grade": "vivid"},
        "transition_seconds": 0.3,
        "captions": {"style": "highlight", "animation": "pop"},
        "music": "upbeat",
    },
    "karaoke": {
        "name": "Karaoke captions",
        "description": "Words light up as they are spoken; smooth transitions.",
        "transition": "smoothleft",
        "effects": {"grade": "warm"},
        "captions": {"style": "bold", "animation": "karaoke"},
        "music": "lofi",
    },
    "news": {
        "name": "News / explainer",
        "description": "Boxed captions, cool grade, quick dissolves.",
        "transition": "dissolve",
        "effects": {"grade": "cool"},
        "captions": {"style": "boxed", "animation": "slide_up"},
        "music": "calm",
    },
    "vintage": {
        "name": "Vintage",
        "description": "Warm faded film look with grain.",
        "transition": "fade",
        "effects": {"grade": "vintage", "grain": True, "vignette": True},
        "captions": {"style": "clean", "animation": "fade"},
        "music": "lofi",
    },
}


def list_presets() -> list[dict]:
    return [
        {"id": k, **{x: v[x] for x in ("name", "description")}, "settings": v}
        for k, v in PRESETS.items()
    ]


def apply(
    preset_id: str, sb: Storyboard, opts: RenderOptions
) -> tuple[Storyboard, RenderOptions, str | None]:
    """Return (storyboard, options, music mood) with the preset applied. Unknown ids change nothing."""
    p = PRESETS.get(preset_id)
    if not p:
        return sb, opts, None
    sb = sb.model_copy(deep=True)
    o = opts.model_dump()
    o["effects"] = {**o["effects"], **p.get("effects", {})}
    o["captions"] = {**o["captions"], **p.get("captions", {})}
    if "transition_seconds" in p:
        o["transition_seconds"] = p["transition_seconds"]
    for i, sc in enumerate(sb.scenes):
        if i > 0:
            sc.transition = p["transition"]
        if p.get(
            "motion"
        ):  # only affects still images; video clips keep their own motion
            sc.motion = p["motion"]
    return sb, RenderOptions.model_validate(o), p.get("music")
