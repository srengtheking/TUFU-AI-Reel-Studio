"""Validated request / storyboard models."""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

Lang = Literal["en", "km"]
Aspect = Literal["9:16", "4:5", "1:1", "16:9"]
Quality = Literal["final", "preview"]
Motion = Literal[
    "zoom_in",
    "zoom_out",
    "pan_left",
    "pan_right",
    "pan_up",
    "pan_down",
    "ken_burns",
    "dolly",  # eased push-in with a slight rise (camera dolly feel)
    "parallax",  # 2.5D pseudo-parallax from one still: blurred background and masked foreground move apart
    "none",
]
Transition = Literal[
    "cut",
    "fade",
    "dissolve",
    "slideleft",
    "slideright",
    "slideup",
    "wipeleft",
    "circleopen",
    "fadeblack",
    "fadewhite",
    "smoothleft",
    "smoothup",
    "radial",
    "zoomin",
]
VisualSource = Literal[
    "auto", "stock", "pexels", "pixabay", "openverse", "wikimedia", "library", "ai", "template"
]
HEX = re.compile(r"^#[0-9a-fA-F]{6}$")

RESOLUTIONS: dict[tuple[str, str], tuple[int, int]] = {
    ("9:16", "final"): (1080, 1920),
    ("9:16", "preview"): (720, 1280),
    ("4:5", "final"): (1080, 1350),
    ("4:5", "preview"): (720, 900),
    ("1:1", "final"): (1080, 1080),
    ("1:1", "preview"): (720, 720),
    ("16:9", "final"): (1920, 1080),
    ("16:9", "preview"): (1280, 720),
}


class CaptionCue(BaseModel):
    start: float = Field(ge=0, le=3600)
    end: float = Field(ge=0, le=3600)
    text: str = Field(max_length=500)

    @model_validator(mode="after")
    def _order(self) -> CaptionCue:
        if self.end <= self.start:
            raise ValueError("caption cue end must be after start")
        return self


class Scene(BaseModel):
    id: str = Field(default="", max_length=40)
    narration: str = Field(default="", max_length=3000)
    visual_prompt: str = Field(default="", max_length=1000)
    duration: float = Field(default=5.0, ge=1.0, le=120.0)
    asset_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")
    template: str | None = Field(default=None, max_length=40)
    motion: Motion = "zoom_in"
    transition: Transition = "fade"
    overlay_text: str = Field(default="", max_length=200)
    caption_cues: list[CaptionCue] = Field(default_factory=list, max_length=200)
    # Optional trim for video assets used as scene visuals
    trim_start: float = Field(default=0.0, ge=0)
    # Video Editor: framing, speed and the clip's own sound. The defaults keep the plain centre-cropped, silent clip.
    speed: float = Field(default=1.0, ge=0.25, le=4.0)
    rotate: Literal[0, 90, 180, 270] = 0
    fit: Literal["cover", "contain"] = "cover"
    zoom: float = Field(default=1.0, ge=1.0, le=3.0)  # crop in (cover only)
    pan_x: float = Field(default=0.0, ge=-1.0, le=1.0)  # which part stays visible: -1 left/top .. 1 right/bottom
    pan_y: float = Field(default=0.0, ge=-1.0, le=1.0)
    clip_volume: float = Field(default=0.0, ge=0.0, le=1.5)  # sound of the source video
    # Provenance of the chosen visual (set by automatic selection; shown to the user)
    keywords: str = Field(default="", max_length=200)
    visual_source: str = Field(
        default="", max_length=40
    )  # upload | stock:pexels | ai:comfyui | template | library


class Storyboard(BaseModel):
    title: str = Field(default="", max_length=200)
    lang: Lang = "en"
    scenes: list[Scene] = Field(min_length=1, max_length=60)
    source: str = Field(default="manual", max_length=40)  # manual | ollama | template
    warnings: list[str] = Field(
        default_factory=list, max_length=10
    )  # shown to the user, not rendered

    @model_validator(mode="after")
    def _ids(self) -> Storyboard:
        seen: set[str] = set()
        for i, s in enumerate(self.scenes):
            if not s.id or s.id in seen:
                s.id = f"s{i + 1}"
            seen.add(s.id)
        return self

    @property
    def total_duration(self) -> float:
        return sum(s.duration for s in self.scenes)


class VoiceOptions(BaseModel):
    provider: Literal["edge", "voxcpm", "piper", "upload", "none"] = "edge"
    voice: str = Field(default="", max_length=80)
    rate: int = Field(default=0, ge=-50, le=50)  # percent (Edge TTS)
    audio_asset_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")
    # VoxCPM2: a saved preset, or an ad-hoc voice description + emotion
    preset_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")
    design: str = Field(default="", max_length=300)
    emotion: str = Field(default="", max_length=40)
    fallback: bool = (
        True  # VoxCPM2 unavailable/failing -> Edge TTS for the whole video (noted in metadata)
    )


class MusicOptions(BaseModel):
    asset_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")
    volume: float = Field(default=0.15, ge=0, le=1)
    ducking: bool = True
    fade_in: float = Field(default=1.0, ge=0, le=10)
    fade_out: float = Field(default=2.0, ge=0, le=10)


class CaptionOptions(BaseModel):
    enabled: bool = True
    style: Literal["clean", "bold", "boxed", "highlight"] = "bold"
    animation: Literal[
        "none", "fade", "pop", "slide_up", "karaoke", "word_highlight", "typewriter", "word_pop"
    ] = "none"
    position: Literal["bottom", "center", "top"] = "bottom"
    font_size: int = Field(default=0, ge=0, le=200)  # 0 = automatic for resolution
    color: str = "#FFFFFF"
    outline_color: str = "#000000"
    highlight_color: str = "#FFD400"
    max_chars: int = Field(default=0, ge=0, le=80)  # 0 = automatic per language

    @field_validator("color", "outline_color", "highlight_color")
    @classmethod
    def _hex(cls, v: str) -> str:
        if not HEX.match(v):
            raise ValueError("colour must be #RRGGBB")
        return v


class BrandOptions(BaseModel):
    primary: str = "#14283F"
    accent: str = "#A5B4FC"
    watermark_text: str = Field(default="", max_length=60)
    logo_asset_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")
    position: Literal["top-left", "top-right", "bottom-left", "bottom-right"] = (
        "top-right"
    )

    @field_validator("primary", "accent")
    @classmethod
    def _hex(cls, v: str) -> str:
        if not HEX.match(v):
            raise ValueError("colour must be #RRGGBB")
        return v


class EffectOptions(BaseModel):
    grade: Literal["none", "cinematic", "warm", "cool", "vivid", "bw", "vintage"] = (
        "none"
    )
    vignette: bool = False
    grain: bool = False
    letterbox: bool = False  # thin cinematic bars top/bottom
    flicker: bool = False  # subtle film exposure flicker
    progress_bar: bool = False  # thin bar along the bottom edge that fills over the video (brand accent colour)


class SoundClip(BaseModel):
    """One extra sound (effect or ambience) placed on the timeline."""

    asset_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    start: float = Field(default=0.0, ge=0, le=900)
    volume: float = Field(default=0.8, ge=0, le=1.5)


class RenderOptions(BaseModel):
    aspect: Aspect = "9:16"
    quality: Quality = "final"
    export: Literal["standard", "high", "small"] = (
        "standard"  # encoder quality / file size
    )
    effects: EffectOptions = Field(default_factory=EffectOptions)
    voice: VoiceOptions = Field(default_factory=VoiceOptions)
    music: MusicOptions = Field(default_factory=MusicOptions)
    sfx: list[SoundClip] = Field(default_factory=list, max_length=40)
    captions: CaptionOptions = Field(default_factory=CaptionOptions)
    brand: BrandOptions = Field(default_factory=BrandOptions)
    transition_seconds: float = Field(default=0.5, ge=0.1, le=2.0)
    # Scene length vs narration: "fixed" keeps scene durations (only extends when speech is longer);
    # "fit_voice" sizes each narrated scene to its speech + a short pause (no silent gaps);
    # "auto" = fit_voice for one-click reels, fixed in the editor.
    pacing: Literal["auto", "fixed", "fit_voice"] = "auto"

    @property
    def size(self) -> tuple[int, int]:
        return RESOLUTIONS[(self.aspect, self.quality)]


class StoryRenderRequest(BaseModel):
    mode: Literal["text", "image"] = "text"
    title: str = Field(default="", max_length=200)
    storyboard: Storyboard
    options: RenderOptions = Field(default_factory=RenderOptions)
    scheduled_for: str = Field(default="", max_length=40)
    notes: str = Field(default="", max_length=2000)


class TranscriptSegment(BaseModel):
    start: float = Field(ge=0)
    end: float = Field(ge=0)
    text: str = Field(max_length=2000)


class Clip(BaseModel):
    start: float = Field(ge=0)
    end: float = Field(gt=0)
    title: str = Field(default="", max_length=200)

    @model_validator(mode="after")
    def _order(self) -> Clip:
        if self.end - self.start < 1.0:
            raise ValueError("clip must be at least 1 second long")
        if self.end - self.start > 180:
            raise ValueError("clip must be at most 180 seconds long")
        return self


class LongRenderRequest(BaseModel):
    title: str = Field(default="", max_length=200)
    video_asset_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    clips: list[Clip] = Field(default_factory=list, max_length=30)
    split_seconds: int = Field(default=30, ge=5, le=180)  # used when clips is empty
    crop: Literal["center", "fit", "track"] = "center"
    transcript: list[TranscriptSegment] = Field(default_factory=list, max_length=20000)
    lang: Lang = "en"
    options: RenderOptions = Field(default_factory=RenderOptions)
    scheduled_for: str = Field(default="", max_length=40)
    notes: str = Field(default="", max_length=2000)


class AnalyzeRequest(BaseModel):
    subtitle_timing: bool = False
    transcription_model: str = Field(default="", max_length=32)
    video_asset_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    lang: Lang | Literal["auto"] = "auto"
    target_seconds: int = Field(default=30, ge=10, le=180)
    max_candidates: int = Field(default=8, ge=1, le=20)
    transcribe: bool = True
    use_llm: bool = False
    permission_project: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")  # a film project of the Translator


class StoryboardRequest(BaseModel):
    topic: str = Field(default="", max_length=10000)
    lang: Lang = "en"
    seconds: int = Field(default=30, ge=5, le=300)
    provider: Literal["ollama", "template", "manual"] = "manual"
    asset_ids: list[str] = Field(default_factory=list, max_length=60)
    scenes: int = Field(default=0, ge=0, le=30)  # 0 = automatic
    # Khmer + Ollama: write directly in Khmer, or write in English and translate (see PROGRESS benchmark)
    khmer_strategy: Literal["direct", "translate"] = "direct"
    facts: str = Field(default="", max_length=6000)  # source text: the script may only state what it says
    category: str = Field(default="", max_length=60)  # picks the owner's approved examples
    fiction: bool = False


class AutoVisualsOptions(BaseModel):
    source: VisualSource = "auto"  # auto: AI (if ready) -> stock -> library -> template
    media: Literal["image", "video", "mixed"] = "mixed"
    replace_existing: bool = False  # also replace scenes that already have a visual
    motion: Literal["auto", "keep"] = "auto"
    translate_keywords: bool = True  # Khmer narration -> English keywords via local LLM


class AutoVisualsRequest(BaseModel):
    storyboard: Storyboard
    options: AutoVisualsOptions = Field(default_factory=AutoVisualsOptions)
    aspect: Aspect = "9:16"


class StockSearchRequest(BaseModel):
    provider: Literal["pexels", "pixabay", "openverse", "wikimedia"] = "openverse"
    query: str = Field(min_length=1, max_length=100)
    kind: Literal["image", "video"] = "image"
    orientation: Literal["portrait", "landscape", "square"] = "portrait"


class StockImportRequest(BaseModel):
    item: dict
    tags: str = Field(default="", max_length=300)


class AIImageRequest(BaseModel):
    prompt: str = Field(min_length=3, max_length=1500)
    aspect: Aspect = "9:16"
    seed: int | None = Field(default=None, ge=0, le=2**31 - 1)
    steps: int | None = Field(default=None, ge=1, le=80)  # None = engine default (ComfyUI 20, local LCM 4)
    cfg: float | None = Field(default=None, ge=0, le=30)  # None = engine default (ComfyUI 7, local LCM 8)


VideoStyle = Literal["cinematic", "realistic", "documentary", "animation", "historical", "educational", "fantasy",
                     "nature", "custom"]
Camera = Literal["none", "static", "pan_left", "pan_right", "zoom_in", "zoom_out", "orbit", "tracking", "aerial"]


class AIVideoRequest(BaseModel):
    """Generative AI video (cloud provider). ``fallback`` is explicit: never applied silently."""

    mode: Literal["text", "image"] = "text"
    prompt: str = Field(min_length=3, max_length=2000)
    negative_prompt: str = Field(default="", max_length=1000)
    provider: str = Field(default="auto", pattern=r"^[a-z0-9_]{1,30}$")  # auto | a registered provider (comfyui)
    model: str = Field(default="", max_length=80)
    duration: int = Field(default=5, ge=2, le=12)
    aspect: Aspect = "9:16"
    resolution: str = Field(default="", max_length=20)
    style: VideoStyle = "cinematic"
    camera: Camera = "none"
    motion: Literal["low", "medium", "high"] = "medium"
    seed: int | None = Field(default=None, ge=0, le=2**31 - 1)
    image_asset_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")
    approve_cost: bool = False  # explicit approval for a paid request (only when FREE_ONLY=false)
    fallback: Literal["none", "animated_image", "stock"] = "none"
    # local video model: "" = the model's official setting; steps, cache and scale count for "custom" only
    quality: Literal["", "auto", "fast", "balanced", "high", "custom"] = ""
    steps: int = Field(default=0, ge=0, le=50)
    cache: float = Field(default=0.0, ge=0, le=0.5)
    scale: float = Field(default=1.0, ge=0.5, le=1.0)

    @model_validator(mode="after")
    def _image(self) -> AIVideoRequest:
        if self.mode == "image" and not self.image_asset_id:
            raise ValueError("Image-to-video needs image_asset_id")
        return self


class KeySetting(BaseModel):
    name: str = Field(min_length=3, max_length=60)
    value: str = Field(min_length=1, max_length=4000)


class AutoReelRequest(BaseModel):
    """One-click: topic -> script -> storyboard -> visuals -> voice -> captions -> music -> MP4."""

    topic: str = Field(min_length=2, max_length=2000)
    lang: Lang = "en"
    seconds: int = Field(default=30, ge=10, le=180)
    script_provider: Literal["auto", "ollama", "template"] = "auto"
    khmer_strategy: Literal["direct", "translate"] = "direct"
    script: str = Field(
        default="", max_length=10000
    )  # optional: your own script instead of AI
    visuals: AutoVisualsOptions = Field(default_factory=AutoVisualsOptions)
    music: Literal["auto", "none"] | str = (
        "auto"  # auto = built-in generated track, or an audio asset id
    )
    template: str = Field(default="", max_length=40)  # video template preset id
    title: str = Field(default="", max_length=200)
    options: RenderOptions = Field(default_factory=RenderOptions)
    scheduled_for: str = Field(default="", max_length=40)
    notes: str = Field(default="", max_length=2000)
    # Generative AI video for scenes: off | prefer (AI clips where possible, other visuals for the rest,
    # labelled per scene) | only (fail clearly when a scene cannot get an AI clip)
    ai_video: Literal["off", "prefer", "only"] = "off"
    ai_video_provider: str = Field(default="auto", pattern=r"^[a-z0-9_]{1,30}$")  # auto | a registered provider
    ai_video_scenes: int = Field(default=4, ge=1, le=12)  # quota guard: AI clips per reel
    ai_video_style: VideoStyle = "cinematic"
    image_to_video: bool = False  # animate each scene's chosen image with AI video (where supported)

    @field_validator("music")
    @classmethod
    def _music(cls, v: str) -> str:
        if v in ("auto", "none") or re.fullmatch(r"[0-9a-f]{32}", v):
            return v
        raise ValueError("music must be 'auto', 'none' or an audio asset id")


class TTSPreviewRequest(BaseModel):
    text: str = Field(min_length=1, max_length=500)
    lang: Lang = "en"
    voice: str = Field(default="", max_length=80)
    rate: int = Field(default=0, ge=-50, le=50)
    provider: Literal["edge", "voxcpm", "piper"] = "edge"
    preset_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")
    design: str = Field(default="", max_length=300)
    emotion: str = Field(default="", max_length=200)  # a preset name or free delivery text ("sad, soft")
    delivery: Literal["preserve", "auto", "custom"] | None = None  # try a saved voice with another delivery


CONSENT_MIN = 20


class VoicePresetIn(BaseModel):
    """A reusable voice. Cloning (ref_asset_id) is only allowed with an explicit consent statement."""

    name: str = Field(min_length=1, max_length=80)
    engine: Literal["edge", "voxcpm"] = "voxcpm"
    lang: Literal["en", "km", "any"] = "any"
    edge_voice: str = Field(default="", max_length=80)
    rate: int = Field(default=0, ge=-50, le=50)
    design: str = Field(default="", max_length=300)
    emotion: str = Field(default="", max_length=200)
    ref_asset_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")
    ref_text: str = Field(default="", max_length=2000)
    consent: bool = (
        False  # "I am this speaker, or the speaker gave me permission to clone this voice"
    )
    consent_statement: str = Field(default="", max_length=500)
    # the AI Voice Cleaner's cleaned reference is used when the recording had music/noise; True keeps the original
    use_original_reference: bool = False
    cfg: float = Field(default=2.0, ge=0.5, le=5.0)
    steps: int = Field(default=10, ge=4, le=50)
    seed: int | None = Field(default=None, ge=0, le=2**31 - 1)

    @model_validator(mode="after")
    def _clone_needs_consent(self) -> VoicePresetIn:
        if self.ref_asset_id:
            if self.engine != "voxcpm":
                raise ValueError("Voice cloning needs the VoxCPM2 engine")
            if not self.consent or len(self.consent_statement.strip()) < CONSENT_MIN:
                raise ValueError(
                    "Cloning a voice needs consent: tick the confirmation and describe who gave permission "
                    f"(at least {CONSENT_MIN} characters, e.g. 'My own voice, recorded 2026-12-04')."
                )
        return self


class VoicePresetPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    lang: Literal["en", "km", "any"] | None = None
    edge_voice: str | None = Field(default=None, max_length=80)
    rate: int | None = Field(default=None, ge=-50, le=50)
    design: str | None = Field(default=None, max_length=300)
    emotion: str | None = Field(default=None, max_length=200)
    ref_text: str | None = Field(default=None, max_length=2000)
    delivery: Literal["preserve", "auto", "custom"] | None = None
    cfg: float | None = Field(default=None, ge=0.5, le=5.0)
    steps: int | None = Field(default=None, ge=4, le=50)
    seed: int | None = Field(default=None, ge=0, le=2**31 - 1)


class JobMetaUpdate(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    scheduled_for: str | None = Field(default=None, max_length=40)
    notes: str | None = Field(default=None, max_length=2000)


class BatchRequest(BaseModel):
    items: list[StoryRenderRequest] = Field(min_length=1, max_length=20)


class MovieCharacter(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    look: str = Field(default="", max_length=300)  # fixed visual description used in every scene prompt
    ref_asset_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")  # reference image (start frame)


class MovieRequest(BaseModel):
    """Short AI movie: premise -> characters + scenes -> AI video clips (free providers) or cinematic stills -> MP4."""

    premise: str = Field(min_length=5, max_length=3000)
    title: str = Field(default="", max_length=200)
    lang: Lang = "en"
    style: VideoStyle = "cinematic"
    seconds: int = Field(default=60, ge=20, le=180)
    scenes: int = Field(default=6, ge=3, le=12)
    characters: list[MovieCharacter] = Field(default_factory=list, max_length=6)
    script_provider: Literal["auto", "ai", "template"] = "auto"
    ai_video: Literal["off", "prefer", "only"] = "prefer"
    ai_video_provider: str = Field(default="auto", pattern=r"^[a-z0-9_]{1,30}$")
    ai_video_scenes: int = Field(default=6, ge=1, le=12)
    # when every permitted free quota is used up: pause the job until the quota resets, or finish now with
    # cinematic stills for the remaining scenes (labelled)
    on_quota_exhausted: Literal["fallback", "pause"] = "fallback"
    # REALISTIC_VIDEO / ANIMATED_VIDEO: every scene must be generated AI video (strict unless the owner allowed
    # fallbacks in the settings); HYBRID_VIDEO: AI video where possible, labelled stills elsewhere; IMAGE_MOTION:
    # animated stills only (labelled). Empty = DEFAULT_MOVIE_MODE.
    production_mode: Literal["", "REALISTIC_VIDEO", "ANIMATED_VIDEO", "HYBRID_VIDEO", "IMAGE_MOTION"] = ""
    seed: int | None = Field(default=None, ge=0, le=2**31 - 1)  # one seed for every scene (consistency)
    visuals: AutoVisualsOptions = Field(default_factory=AutoVisualsOptions)
    music: Literal["auto", "none"] | str = "auto"
    options: RenderOptions = Field(default_factory=RenderOptions)
    scheduled_for: str = Field(default="", max_length=40)
    notes: str = Field(default="", max_length=2000)

    @field_validator("music")
    @classmethod
    def _music(cls, v: str) -> str:
        if v in ("auto", "none") or re.fullmatch(r"[0-9a-f]{32}", v):
            return v
        raise ValueError("music must be 'auto', 'none' or an audio asset id")


class ReelsRequest(BaseModel):
    """Long video -> reels in one job: (import a link or use a library video) -> analyze -> pick clips -> render."""

    url: str = Field(default="", max_length=2000)
    asset_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")
    permission_confirmed: bool = False  # user owns the video or has permission to reuse it (required for links)
    title: str = Field(default="", max_length=200)
    clip_count: int = Field(default=10, ge=1, le=10)
    min_seconds: int = Field(default=30, ge=5, le=180)
    max_seconds: int = Field(default=60, ge=5, le=180)
    lang: Lang | Literal["auto"] = "auto"
    face_tracking: bool = True
    use_llm: bool = True  # Ollama highlight ranking when available (heuristic fallback)
    auto_title: bool = True
    auto_hashtags: bool = True
    options: RenderOptions = Field(default_factory=RenderOptions)
    scheduled_for: str = Field(default="", max_length=40)
    notes: str = Field(default="", max_length=2000)

    @model_validator(mode="after")
    def _check(self) -> ReelsRequest:
        if bool(self.url.strip()) == bool(self.asset_id):
            raise ValueError("Give either a video link or a media-library video (not both)")
        if self.url.strip() and not self.permission_confirmed:
            raise ValueError("Confirm that you own this video or have permission to reuse it")
        if self.min_seconds > self.max_seconds:
            raise ValueError("Minimum clip length is longer than the maximum")
        return self
