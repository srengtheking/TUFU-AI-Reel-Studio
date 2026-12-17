"""Provider interface for generative AI video (text-to-video / image-to-video).

Every adapter declares what it can do (``ModelInfo``) so the UI can disable unsupported controls, and how
much it costs (``cost_class``) so FREE_ONLY can refuse anything that is not verified free.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path

from ..config import Settings
from ..providers import ProviderError

# cost classes, from safest to least safe
FREE = "free"  # provider documents the model as free (no charge)
FREE_TRIAL = "free_trial"  # $0 trial price published by the provider, may end at any time
PAID = "paid"  # billed per request / second
UNKNOWN = "unknown"  # pricing not verified: treated as paid

STYLES = {
    "cinematic": "cinematic film look, dramatic lighting, shallow depth of field",
    "realistic": "photorealistic, natural lighting, realistic detail",
    "documentary": "documentary footage, handheld feel, natural colours",
    "animation": "3D animated style, soft shading, vibrant colours",
    "historical": "historical setting, period-accurate costumes and architecture, warm film grain",
    "educational": "clear, well-lit explanatory shot, simple composition",
    "fantasy": "fantasy world, magical atmosphere, rich colours",
    "nature": "nature footage, wildlife-documentary quality, golden hour light",
    "custom": "",
}
CAMERA = {
    "none": "",
    "static": "static camera",
    "pan_left": "slow camera pan to the left",
    "pan_right": "slow camera pan to the right",
    "zoom_in": "slow dolly in towards the subject",
    "zoom_out": "slow dolly out revealing the scene",
    "orbit": "smooth orbit around the subject",
    "tracking": "tracking shot following the subject",
    "aerial": "aerial drone shot",
}
MOTION = {"low": "subtle, gentle motion", "medium": "", "high": "dynamic, energetic motion"}


@dataclass
class ModelInfo:
    id: str
    label: str
    cost_class: str
    modes: list[str]  # text | image
    aspects: list[str]
    durations: list[int]  # selectable seconds; [] = fixed by the provider (reported after generation)
    resolutions: list[str]
    supports_seed: bool = False
    supports_negative: bool = False
    price_note: str = ""
    usd_per_second: float | None = None  # list price when known (used for estimates)
    image_note: str = ""


@dataclass
class VideoRequest:
    mode: str  # text | image (first frame) | reference (a picture of the person, not a frame of the clip)
    prompt: str
    model: str = ""
    negative_prompt: str = ""
    duration: int = 5
    aspect: str = "9:16"
    resolution: str = ""
    style: str = "cinematic"
    camera: str = "none"
    motion: str = "medium"
    seed: int | None = None
    image_path: Path | None = None
    image_sha: str = ""
    # quality profile of the local video model (videogen/quality.py); steps, cache and scale count for "custom" only
    quality: str = ""
    steps: int = 0
    cache: float = 0.0
    scale: float = 1.0

    def full_prompt(self) -> str:
        parts = [self.prompt.strip(), STYLES.get(self.style, ""), CAMERA.get(self.camera, ""), MOTION.get(self.motion, "")]
        return ", ".join(p for p in parts if p)

    def cache_dict(self) -> dict:
        d = asdict(self)
        d.pop("image_path")
        if not self.quality:  # requests without a profile keep their old cache key
            for k in ("quality", "steps", "cache", "scale"):
                d.pop(k)
        return d


class ProviderBusy(ProviderError):
    """The provider refused a new task for now (HTTP 429/503, queue full); nothing was started. Safe to resubmit."""


class NotSent(ProviderError):
    """The request never became a task (server unreachable, model files missing), so it must not use up the daily limit.

    ``unreachable``: the whole provider is down, so its other models cannot work either."""

    def __init__(self, msg: str, *, unreachable: bool = False):
        super().__init__(msg)
        self.unreachable = unreachable


class QuotaExhausted(ProviderError):
    """The provider's free quota is used up (reported by the provider or by the studio's own tracking)."""

    def __init__(self, msg: str, reset_at: float | None = None):
        super().__init__(msg)
        self.reset_at = reset_at


@dataclass
class QuotaSpec:
    """A free usage allowance tracked locally (the providers do not expose the remaining quota via API)."""

    kind: str  # daily_rolling (resets 24 h after the first use) | weekly_rolling (7 days)
    limit_s: float  # seconds of GPU/compute time per window
    label: str  # e.g. "ZeroGPU daily GPU time"
    source: str = ""  # where the number comes from (docs URL / user setting)


@dataclass
class TaskStatus:
    state: str  # queued | running | succeeded | failed
    progress: float | None = None  # 0..1 when the provider reports it
    video_url: str = ""
    cover_url: str = ""
    error: str = ""
    raw: dict = field(default_factory=dict)


class VideoProvider:
    name = ""
    label = ""
    docs_url = ""
    key_name = ""  # vault / .env name of the API key
    license_note = ""
    resumable = True  # False: a task cannot be polled again after a worker restart (resubmit instead)

    def __init__(self, settings: Settings):
        self.s = settings

    def timeout_s(self) -> float:
        """Longest wait for one submitted clip."""
        return 30 * 60

    # -- capabilities
    def models(self) -> list[ModelInfo]:
        raise NotImplementedError

    def model(self, mid: str) -> ModelInfo | None:
        return next((m for m in self.models() if m.id == mid), None)

    def configured(self) -> tuple[bool, str]:
        """(ok, reason). Credentials present? Never makes a network call."""
        raise NotImplementedError

    # -- operations
    def test_connection(self) -> dict:
        raise NotImplementedError

    def submit(self, req: VideoRequest) -> str:
        """Start a generation; returns the provider task id."""
        raise NotImplementedError

    def poll(self, task_id: str, model: str) -> TaskStatus:
        raise NotImplementedError

    def cancel(self, task_id: str) -> bool:
        return False  # not supported unless overridden

    def fetch(self, status: TaskStatus, dest: Path, check=None) -> None:
        """Download the finished video (public https URL from a cloud provider)."""
        from ..net import download

        download(status.video_url, dest, limit_bytes=300 * 1024 * 1024, deadline_s=600, check=check)

    def quota(self) -> QuotaSpec | None:
        """Free allowance to track and respect (None = unlimited, e.g. your own ComfyUI server)."""
        return None

    def estimate_usd(self, req: VideoRequest) -> float | None:
        m = self.model(req.model)
        if not m:
            return None
        if m.cost_class == FREE or m.cost_class == FREE_TRIAL:
            return 0.0
        if m.usd_per_second is None:
            return None
        return round(m.usd_per_second * max(1, req.duration), 4)
