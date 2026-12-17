"""The five ways to make a video here, with the real method behind each one. The label is what may be said about the result."""

from __future__ import annotations

from . import capacity
from .config import Settings

STOCK, CLOUD, LOCAL, STILLS = "stock_and_stills", "ai_video_online", "ai_video_local", "moving_stills"


def modes(settings: Settings) -> list[dict]:
    from .providers import llm

    video = _video(settings)
    khmer = llm.order(settings)[0] == "gemini"
    reel, full = capacity.reel(settings), capacity.film(settings, 15)
    film = full if video else {"pc_minutes": full["other_minutes"]}  # pictures with camera motion need no video model
    return [
        {"id": "daily_reels", "link": "#/master", "method": STOCK, "generated_video": False, "ready": True,
         "khmer_unattended": False, "khmer_text": khmer, "estimate": reel},
        {"id": "cinematic_reels", "link": "#/realvideo", "method": video or "none", "generated_video": bool(video), "ready": bool(video),
         "estimate": {"shot": capacity.shot_minutes(settings, 5.0)}},
        {"id": "short_film", "link": "#/movies", "method": video or STILLS, "generated_video": bool(video), "ready": True, "estimate": film},
        {"id": "series", "link": "#/movies", "method": video or STILLS, "generated_video": bool(video), "ready": True,
         "identity": "reference sheets, fixed descriptions and story memory are shared by all episodes; faces can differ; "
                     "\"Keep the character's look\" in the AI Movie Director keeps clothes, hair and age closer, not the face",
         "estimate": film},
        {"id": "manual", "link": "#/create/text", "method": "your_choice", "generated_video": False, "ready": True, "estimate": None},
    ]


def _video(settings: Settings) -> str:
    """Which generator would answer a shot request now ("" = none)."""
    from . import videogen
    from .videogen.base import VideoRequest

    try:
        chain = videogen.choose(settings, VideoRequest(mode="text", prompt="check", duration=5, aspect="9:16"), "auto")
    except Exception:  # noqa: BLE001 - no provider, quota used up or ComfyUI not started
        return ""
    return LOCAL if chain[0][0].name == "comfyui" else CLOUD
