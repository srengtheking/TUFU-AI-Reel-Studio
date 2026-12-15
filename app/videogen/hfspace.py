"""Hugging Face Spaces: free text/image-to-video through public Gradio Spaces on ZeroGPU.

Only documented, public interfaces are used:
* the official ``gradio_client`` library (https://www.gradio.app/guides/getting-started-with-the-python-client),
  calling the API endpoints each Space publishes itself (schemas checked live with ``Client.view_api`` on
  2026-12-06; the adapter re-checks the endpoint names before every submit);
* ``GET https://huggingface.co/api/spaces/{id}`` (Hub API) to see if a Space is running before sending anything.

Quota (https://huggingface.co/docs/hub/spaces-zerogpu, checked 2026-12-06): ZeroGPU time is limited per user per
day: 2 min unauthenticated, 5 min with a free account token, reset 24 h after the first GPU use. Live test
2026-12-06: a Space call *requests* a GPU slot (e.g. 120 s) and is refused when less than that is left ("120s requested
vs. -60s left. Try again in 0:00:00"), so anonymous use allows only a few clips per day; a free token helps. A free token
never costs money; the studio never uses PRO or paid hardware. The studio counts the time of each request and
also reads the "Try again in H:MM:SS" quota message, then skips the provider until the quota resets.

Privacy: prompts and images are sent to Hugging Face and the Space owner's app. The provider is off until
the user enables it. Licences: each Space and model has its own licence (LTX-Video: see the Lightricks model
card; Wan 2.2: Apache-2.0 per the Wan-AI model card). Not verified here for commercial use: check the model
card before publishing.
"""

from __future__ import annotations

import re
import shutil
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

import httpx

from .. import vault
from ..providers import ProviderError
from .base import FREE, ModelInfo, ProviderBusy, QuotaExhausted, QuotaSpec, TaskStatus, VideoProvider, VideoRequest

HUB_API = "https://huggingface.co/api/spaces"
ZEROGPU_DOCS = "https://huggingface.co/docs/hub/spaces-zerogpu"
ANON_DAILY_S = 120
TOKEN_DAILY_S = 300
BAD_STAGES = {"RUNTIME_ERROR", "BUILD_ERROR", "CONFIG_ERROR", "NO_APP_FILE", "PAUSED", "DELETING", "STOPPED"}


@dataclass(frozen=True)
class SpacePreset:
    id: str
    label: str
    space: str
    modes: tuple[str, ...]
    endpoints: dict[str, str]  # mode -> api_name
    durations: tuple[int, ...]
    license_note: str
    model_card: str


PRESETS: dict[str, SpacePreset] = {
    "ltx-fast": SpacePreset(
        "ltx-fast", "LTX-Video distilled (Space: Lightricks/ltx-video-distilled)", "Lightricks/ltx-video-distilled",
        ("text", "image"), {"text": "/text_to_video", "image": "/image_to_video"}, (2, 3, 4, 5, 6, 7, 8),
        "LTX-Video weights: Lightricks open-weights licence (see model card); Space: Lightricks. Check before commercial use.",
        "https://huggingface.co/Lightricks/LTX-Video"),
    "wan22-fast": SpacePreset(
        "wan22-fast", "Wan 2.2 14B fast image-to-video (Space: zerogpu-aoti/wan2-2-fp8da-aoti-faster)",
        "zerogpu-aoti/wan2-2-fp8da-aoti-faster", ("image",), {"image": "/generate_video"}, (2, 3, 4, 5),
        "Wan 2.2 weights: Apache-2.0 (Wan-AI model card); Space: community demo, terms not verified.",
        "https://huggingface.co/Wan-AI/Wan2.2-I2V-A14B"),
}
SIZES = {"9:16": (480, 832), "16:9": (832, 480), "1:1": (512, 512), "4:5": (512, 640)}  # multiples of 32, ~400k px (ZeroGPU friendly)
NEGATIVE = "worst quality, inconsistent motion, blurry, jittery, distorted, watermark, text"

# Gradio jobs live in this process; they cannot be resumed after a restart (resumable = False)
_JOBS: dict[str, dict] = {}
_LOCK = threading.Lock()
_QUOTA_RE = re.compile(r"(?i)(zerogpu|gpu)\s*(quota|task)|exceeded your|quota (exceeded|reached)|no gpu quota|out of quota")


def _enabled(settings) -> bool:  # type: ignore[no-untyped-def]
    return vault.get(settings, "HF_SPACES_ENABLED").strip().lower() in ("1", "true", "yes", "on")


def space_stage(space: str, token: str = "") -> tuple[str, str]:
    """(runtime stage, hardware) from the Hub API, e.g. ('RUNNING', 'zero-a10g')."""
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    try:
        r = httpx.get(f"{HUB_API}/{space}", headers=headers, timeout=20, follow_redirects=True)
    except httpx.HTTPError as e:
        raise ProviderError(f"Hugging Face is not reachable ({e.__class__.__name__}); check the internet connection") from e
    if r.status_code == 404:
        raise ProviderError(f"Space {space} not found (removed or private)")
    if r.status_code >= 400:
        raise ProviderError(f"Hugging Face Hub API HTTP {r.status_code} for {space}")
    rt = (r.json() or {}).get("runtime") or {}
    hw = rt.get("hardware") or {}
    return str(rt.get("stage") or "UNKNOWN"), str(hw.get("current") or hw.get("requested") or "")


def classify_error(msg: str) -> ProviderError:
    """Map a Space error message to QuotaExhausted / ProviderBusy / ProviderError."""
    from .quota import parse_retry_after

    if _QUOTA_RE.search(msg) or "try again in" in msg.lower():
        return QuotaExhausted(f"Hugging Face ZeroGPU free quota used up: {msg[:300]}", parse_retry_after(msg))
    if re.search(r"(?i)queue (is )?full|too many requests|429|503|sleeping|starting", msg):
        return ProviderBusy(f"Space busy: {msg[:200]}")
    return ProviderError(f"Space error: {msg[:400]}")


class HFSpaceVideo(VideoProvider):
    name = "hfspace"
    label = "Hugging Face Spaces (free ZeroGPU)"
    key_name = "HF_TOKEN"
    docs_url = ZEROGPU_DOCS
    license_note = "Per Space / model card (see each model); AI-generated video"
    kind = "hfspace"
    resumable = False

    def token(self) -> str:
        return vault.get(self.s, "HF_TOKEN")

    def models(self) -> list[ModelInfo]:
        out = []
        for p in PRESETS.values():
            out.append(ModelInfo(p.id, p.label, FREE, list(p.modes), list(SIZES), list(p.durations), ["480p"],
                                 supports_seed=True, supports_negative=True,
                                 price_note="Free ZeroGPU daily allowance (no card, no PRO); counted locally",
                                 image_note="" if "text" in p.modes else "Image-to-video only: needs a start image"))
        return out

    def configured(self) -> tuple[bool, str]:
        if not _enabled(self.s):
            return False, ("Hugging Face Spaces is off. Enable it on the AI Providers page (prompts and images are sent "
                           "to huggingface.co and the Space owner's app).")
        try:
            import gradio_client  # noqa: F401
        except ImportError:
            return False, "gradio_client is not installed (pip install -r requirements.txt)"
        return True, ""

    def quota(self) -> QuotaSpec:
        limit = self.s.hf_daily_gpu_s or (TOKEN_DAILY_S if self.token() else ANON_DAILY_S)
        who = "free account token" if self.token() else "no token (anonymous)"
        return QuotaSpec("daily_rolling", float(limit), f"ZeroGPU {limit / 60:.0f} min per 24 h ({who})", ZEROGPU_DOCS)

    def estimate_usd(self, req: VideoRequest) -> float | None:
        return 0.0

    def test_connection(self) -> dict:
        """Checks that each Space is running (Hub API only; no generation, no GPU time used)."""
        rows, ok = [], False
        for p in PRESETS.values():
            try:
                stage, hw = space_stage(p.space, self.token())
            except ProviderError as e:
                rows.append(f"{p.space}: {e}")
                continue
            ok = ok or stage in ("RUNNING", "SLEEPING")
            rows.append(f"{p.space}: {stage} ({hw or 'hardware n/a'})")
        return {"ok": ok, "message": vault.redact(self.s, "; ".join(rows))}

    # -------------------------------------------------------------- generation
    def _client(self, space: str):  # type: ignore[no-untyped-def]
        from gradio_client import Client

        dl = self.s.data_dir / "tmp" / "hfspace"
        dl.mkdir(parents=True, exist_ok=True)
        try:
            return Client(space, token=self.token() or None, verbose=False, download_files=str(dl), analytics_enabled=False)
        except Exception as e:  # noqa: BLE001 - gradio raises many types (ValueError, httpx errors, ...)
            raise classify_error(vault.redact(self.s, f"{space}: {e}")) from e

    def submit(self, req: VideoRequest) -> str:
        from gradio_client import handle_file

        preset = PRESETS.get(req.model) or PRESETS["ltx-fast"]
        if req.mode not in preset.modes:
            raise ProviderError(f"{preset.label} supports only {', '.join(preset.modes)}-to-video")
        if req.mode == "image" and not (req.image_path and Path(req.image_path).exists()):
            raise ProviderError("Image-to-video needs a start image")
        stage, _ = space_stage(preset.space, self.token())
        if stage in BAD_STAGES:
            raise ProviderError(f"Space {preset.space} is not running (stage {stage}); try another model later")
        client = self._client(preset.space)
        api = preset.endpoints[req.mode]
        info = client.view_api(return_format="dict", print_info=False)
        if api not in (info.get("named_endpoints") or {}):
            raise ProviderError(f"Space {preset.space} no longer publishes {api}; the adapter needs an update")
        w, h = SIZES.get(req.aspect, SIZES["9:16"])
        dur = max(min(preset.durations), min(max(preset.durations), int(req.duration)))
        seed = req.seed if req.seed is not None else 42
        neg = req.negative_prompt or NEGATIVE
        if preset.id == "wan22-fast":
            kwargs = {"input_image": handle_file(str(req.image_path)), "prompt": req.full_prompt(), "steps": 6,
                      "negative_prompt": neg, "duration_seconds": float(dur), "guidance_scale": 1, "guidance_scale_2": 1,
                      "seed": seed, "randomize_seed": req.seed is None}
        else:
            img = handle_file(str(req.image_path)) if req.mode == "image" else None
            kwargs = {"prompt": req.full_prompt(), "negative_prompt": neg, "input_image_filepath": img,
                      "input_video_filepath": None, "height_ui": h, "width_ui": w,
                      "mode": "image-to-video" if req.mode == "image" else "text-to-video", "duration_ui": dur,
                      "ui_frames_to_use": 9, "seed_ui": seed, "randomize_seed": req.seed is None, "ui_guidance_scale": 1,
                      "improve_texture_flag": True}
        try:
            job = client.submit(api_name=api, **kwargs)
        except Exception as e:  # noqa: BLE001
            raise classify_error(vault.redact(self.s, str(e))) from e
        tid = f"hf-{uuid.uuid4().hex[:12]}"
        with _LOCK:
            _JOBS[tid] = {"job": job, "space": preset.space, "started": time.time()}
        return tid

    def poll(self, task_id: str, model: str) -> TaskStatus:
        with _LOCK:
            rec = _JOBS.get(task_id)
        if not rec:
            return TaskStatus("failed", error="The Space session was lost (studio restarted); submit again")
        job = rec["job"]
        if not job.done():
            st = job.status()
            code = getattr(st.code, "name", str(st.code))
            if code == "QUEUE_FULL":
                return TaskStatus("queued", error="Space queue is full, waiting")
            if code in ("IN_QUEUE", "JOINING_QUEUE", "STARTING"):
                pos = f" (position {st.rank + 1} of {st.queue_size})" if st.rank is not None and st.queue_size else ""
                return TaskStatus("queued", error=f"waiting in the Space queue{pos}")
            frac = None
            if st.progress_data:
                u = st.progress_data[-1]
                if getattr(u, "length", None) and getattr(u, "index", None) is not None:
                    frac = min(0.95, float(u.index) / float(u.length))
            return TaskStatus("running", frac)
        try:
            out = job.result(timeout=5)
        except Exception as e:  # noqa: BLE001 - Space raised (quota, OOM, bad input): classify it
            with _LOCK:
                _JOBS.pop(task_id, None)
            err = classify_error(vault.redact(self.s, str(e) or e.__class__.__name__))
            if isinstance(err, QuotaExhausted):
                raise err from e
            return TaskStatus("failed", error=str(err))
        video = out[0] if isinstance(out, (list, tuple)) else out
        if isinstance(video, dict):
            video = video.get("video") or video.get("path") or ""
        if not video or not Path(str(video)).exists():
            return TaskStatus("failed", error="The Space returned no video file")
        return TaskStatus("succeeded", 1.0, str(video), raw={"seed": out[1] if isinstance(out, (list, tuple)) and len(out) > 1 else None})

    def cancel(self, task_id: str) -> bool:
        with _LOCK:
            rec = _JOBS.pop(task_id, None)
        return bool(rec and rec["job"].cancel())

    def fetch(self, status: TaskStatus, dest: Path, check=None) -> None:  # type: ignore[no-untyped-def]
        src = Path(status.video_url)
        dl = (self.s.data_dir / "tmp" / "hfspace").resolve()
        if dl not in src.resolve().parents:
            raise ProviderError("Unexpected output location from the Space client")
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), dest)
        shutil.rmtree(src.parent, ignore_errors=True)  # gradio_client puts each file in its own folder
        with _LOCK:
            for k in [k for k, v in _JOBS.items() if v["job"].done()]:
                _JOBS.pop(k, None)
