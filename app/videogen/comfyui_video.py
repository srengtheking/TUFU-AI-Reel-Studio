"""External (remote or LAN) ComfyUI server running a text/image-to-video workflow.

Built-in templates (``comfy_templates``: Wan 2.2 TI2V 5B and LTX-Video 2B, from the official ComfyUI examples)
need only ``COMFYUI_URL`` and the model files on that server; a custom workflow can be added as before.

The studio never downloads video models. You run ComfyUI yourself (any machine with a suitable GPU) with
a video workflow exported in *API format* and point ``COMFYUI_VIDEO_WORKFLOW`` at it. Placeholders:
``{{prompt}} {{negative}} {{seed}} {{width}} {{height}} {{seconds}} {{frames}} {{image}}``.
The output node must save a video (e.g. VHS Video Combine / SaveVideo / SaveAnimatedWEBP).

Cost: ComfyUI may run on your own hardware (free) or on a rented GPU (paid). FREE_ONLY only uses it when
``COMFYUI_VIDEO_COST=free`` states that it costs nothing.
"""

from __future__ import annotations

import json
import random
import time
import uuid
from pathlib import Path

import httpx

from ..config import Settings
from ..providers import ProviderError
from ..providers.comfyui import _fill
from . import comfy_templates, quality
from .base import FREE, PAID, UNKNOWN, ModelInfo, NotSent, TaskStatus, VideoProvider, VideoRequest

DIMS = {"9:16": (480, 848), "16:9": (848, 480), "1:1": (640, 640), "4:5": (576, 720)}
VIDEO_EXT = (".mp4", ".webm", ".mov", ".gif", ".webp")


def local_vram_gb(settings: Settings) -> float:
    """The PC's NVIDIA card (from a container: the one of the Windows host); 0 when none or unknown. Only orders the templates."""
    try:
        from .. import hardware

        return float(max((x["vram_total_gb"] for x in hardware.ai_gpu(settings).get("gpus") or []), default=0.0))
    except Exception:  # noqa: BLE001 - ordering hint only
        return 0.0


class ComfyUIVideo(VideoProvider):
    name = "comfyui"
    label = "ComfyUI video workflow (your server)"
    docs_url = "https://docs.comfy.org/"
    license_note = "Generated with your own ComfyUI workflow; the licence of the model you run applies."

    def timeout_s(self) -> float:
        return self.s.comfyui_video_timeout_s

    def _cost(self) -> str:
        c = self.s.comfyui_video_cost
        return FREE if c == "free" else PAID if c == "paid" else UNKNOWN

    def _price_note(self) -> str:
        return {FREE: "Declared free (COMFYUI_VIDEO_COST=free: your own hardware).",
                PAID: "Declared paid (COMFYUI_VIDEO_COST=paid).",
                UNKNOWN: "Cost unknown: set COMFYUI_VIDEO_COST=free if it runs on your own hardware."}[self._cost()]

    def models(self) -> list[ModelInfo]:
        out = [ModelInfo(id=t.id, label=t.label, cost_class=self._cost(), modes=list(t.modes), aspects=list(t.sizes),
                         durations=[2, 3, 4, 5], resolutions=["template"], supports_seed=True, supports_negative=True,
                         price_note=self._price_note() + " Needs on the server: " + ", ".join(f"{k}/{v}" for k, v in t.files.items()))
               for t in comfy_templates.ordered(local_vram_gb(self.s))]
        if not self.s.comfyui_video_workflow:
            return out
        wf = Path(self.s.comfyui_video_workflow).name
        return out + [ModelInfo(id="workflow", label=f"ComfyUI: {wf}", cost_class=self._cost(), modes=["text", "image"],
                          aspects=list(DIMS), durations=[2, 3, 4, 5, 6, 8], resolutions=["workflow"], supports_seed=True,
                          supports_negative=True,
                          price_note={FREE: "Declared free (COMFYUI_VIDEO_COST=free: your own hardware).",
                                      PAID: "Declared paid (COMFYUI_VIDEO_COST=paid).",
                                      UNKNOWN: "Cost unknown: set COMFYUI_VIDEO_COST=free if it runs on your own hardware."}[self._cost()])]

    def configured(self) -> tuple[bool, str]:
        if not self.s.comfyui_url:
            return False, "Set COMFYUI_URL to your ComfyUI server (your own PC/LAN machine or server with a GPU)"
        return True, ""

    def _client(self, timeout: float = 30) -> httpx.Client:
        return httpx.Client(base_url=self.s.comfyui_url, timeout=timeout)

    def test_connection(self) -> dict:
        ok, why = self.configured()
        if not ok:
            return {"ok": False, "message": why}
        try:
            with self._client(5) as c:
                c.get("/system_stats").raise_for_status()
                info = c.get("/object_info", timeout=30).json()
            if self.s.comfyui_video_workflow:
                json.loads(Path(self.s.comfyui_video_workflow).read_text(encoding="utf-8"))
        except (httpx.HTTPError, OSError, ValueError) as e:
            return {"ok": False, "message": f"ComfyUI or workflow not usable: {e.__class__.__name__}: {str(e)[:150]}"}
        ready = []
        for t in comfy_templates.TEMPLATES.values():
            probs = comfy_templates.check_against_server(
                comfy_templates.build(t.id, prompt="x", negative="", seed=1, aspect="9:16", seconds=2), info)
            ready.append(f"{t.label}: " + ("ready" if not probs else "; ".join(probs[:2])))
        return {"ok": True, "message": "ComfyUI reachable. " + " | ".join(ready)}

    def template_problems(self) -> dict[str, list[str]] | None:
        """Per built-in template: what the live server lacks ([] = ready). None when the server cannot be reached."""
        if not self.s.comfyui_url:
            return None
        try:
            with self._client(5) as c:
                info = c.get("/object_info", timeout=30).json()
        except (httpx.HTTPError, ValueError):
            return None
        return {t.id: comfy_templates.check_against_server(
                    comfy_templates.build(t.id, prompt="x", negative="", seed=1, aspect="9:16", seconds=2), info)
                for t in comfy_templates.TEMPLATES.values()}

    def submit(self, req: VideoRequest) -> str:
        if req.model in comfy_templates.TEMPLATES:
            return self._submit_template(req)
        if not self.s.comfyui_video_workflow:
            raise ProviderError("Set COMFYUI_VIDEO_WORKFLOW or choose a built-in template (" + ", ".join(comfy_templates.TEMPLATES) + ")")
        try:
            wf = json.loads(Path(self.s.comfyui_video_workflow).read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            raise ProviderError(f"Cannot read COMFYUI_VIDEO_WORKFLOW: {e}") from e
        w, h = DIMS.get(req.aspect, DIMS["9:16"])
        values = {"prompt": req.full_prompt(), "negative": req.negative_prompt, "seed": req.seed if req.seed is not None
                  else random.randint(0, 2**31 - 1), "width": w, "height": h, "seconds": req.duration,
                  "frames": int(req.duration * 16) + 1, "image": ""}
        try:
            with self._client(60) as c:
                if req.mode == "image":
                    if not req.image_path:
                        raise ProviderError("Image-to-video needs an image")
                    with req.image_path.open("rb") as f:
                        up = c.post("/upload/image", files={"image": (f"tufu-{uuid.uuid4().hex[:8]}.png", f)},
                                    data={"overwrite": "true"})
                    up.raise_for_status()
                    values["image"] = up.json()["name"]
                r = c.post("/prompt", json={"prompt": _fill(wf, values), "client_id": uuid.uuid4().hex})
                if r.status_code >= 400:
                    raise ProviderError(f"ComfyUI rejected the workflow: {r.text[:300]}")
                return str(r.json()["prompt_id"])
        except (httpx.ConnectError, httpx.ConnectTimeout) as e:
            raise self._unreachable(e) from e
        except httpx.HTTPError as e:
            raise ProviderError(f"ComfyUI request failed ({e.__class__.__name__})") from e

    @staticmethod
    def _unreachable(e: Exception) -> NotSent:
        return NotSent(f"ComfyUI is not running or cannot be reached ({e.__class__.__name__}). Start it, then try again "
                       "(on this PC: scripts\\start-local-ai.ps1 -Services comfyui)", unreachable=True)

    def _upload(self, c: httpx.Client, path: Path) -> str:
        with path.open("rb") as f:
            up = c.post("/upload/image", files={"image": (f"tufu-{uuid.uuid4().hex[:8]}{path.suffix or '.png'}", f)},
                        data={"overwrite": "true"})
        up.raise_for_status()
        return str(up.json()["name"])

    def _release_other_gpu_users(self) -> None:
        """Best effort: unload the local image service first, so a 4 GB card has room for the video model."""
        from ..providers import imagegen

        imagegen.unload(self.s)

    def release(self) -> None:
        """Best effort: ask ComfyUI to unload its models (frees VRAM/RAM for TTS, images and the next model)."""
        try:
            with self._client(15) as c:
                c.post("/free", json={"unload_models": True, "free_memory": True})
        except httpx.HTTPError:
            pass

    def _submit_template(self, req: VideoRequest) -> str:
        seed = req.seed if req.seed is not None else random.randint(0, 2**31 - 1)
        self._release_other_gpu_users()
        try:
            with self._client(60) as c:
                info = c.get("/object_info").json()
                image = ""
                if req.mode in ("image", "reference"):
                    if not req.image_path:
                        raise ProviderError("Image-to-video needs an image")
                    image = self._upload(c, Path(req.image_path))
                if req.mode not in comfy_templates.TEMPLATES[req.model].modes:
                    raise ProviderError(f"{comfy_templates.TEMPLATES[req.model].label} cannot do {req.mode}-to-video")
                q = quality.plan(comfy_templates.TEMPLATES[req.model], req.quality, req.aspect, req.duration, steps=req.steps,
                                 cache=req.cache, scale=req.scale, default_steps=self.s.comfyui_video_steps)
                graph = comfy_templates.build(req.model, prompt=req.full_prompt(), negative=req.negative_prompt, seed=seed,
                                              aspect=req.aspect, seconds=req.duration, image=image,
                                              steps=q.steps, cache=q.cache, size=(q.width, q.height))
                probs = comfy_templates.check_against_server(graph, info)
                if probs:
                    raise NotSent("ComfyUI server is not ready for this template: " + "; ".join(probs[:4]))
                r = c.post("/prompt", json={"prompt": graph, "client_id": uuid.uuid4().hex})
                if r.status_code >= 400:
                    raise ProviderError(f"ComfyUI rejected the workflow: {r.text[:300]}")
                return str(r.json()["prompt_id"])
        except (httpx.ConnectError, httpx.ConnectTimeout) as e:
            raise self._unreachable(e) from e
        except (httpx.HTTPError, ValueError) as e:
            raise ProviderError(f"ComfyUI request failed ({e.__class__.__name__})") from e

    def poll(self, task_id: str, model: str) -> TaskStatus:
        try:
            with self._client(15) as c:
                hist = c.get(f"/history/{task_id}").json().get(task_id)
        except (httpx.HTTPError, ValueError) as e:
            return TaskStatus("running", error=f"poll failed ({e.__class__.__name__})")
        if not hist:
            return TaskStatus("running")
        st = (hist.get("status") or {}).get("status_str")
        if st == "error":
            return TaskStatus("failed", error="ComfyUI workflow failed (see the ComfyUI console)")
        for node in (hist.get("outputs") or {}).values():
            for key in ("videos", "gifs", "images", "animated"):
                for f in node.get(key) or []:
                    if isinstance(f, dict) and str(f.get("filename", "")).lower().endswith(VIDEO_EXT):
                        return TaskStatus("succeeded", 1.0, json.dumps(f))
        if (hist.get("status") or {}).get("completed"):
            return TaskStatus("failed", error="ComfyUI finished but the workflow saved no video file")
        return TaskStatus("running")

    def fetch(self, status: TaskStatus, dest: Path, check=None) -> None:
        f = json.loads(status.video_url)
        t_end = time.monotonic() + 600
        with self._client(120) as c, c.stream("GET", "/view", params={"filename": f["filename"], "subfolder": f.get("subfolder", ""),
                                                                        "type": f.get("type", "output")}) as r:
            if r.status_code >= 400:
                raise ProviderError(f"ComfyUI /view failed: HTTP {r.status_code}")
            with dest.open("wb") as out:
                for chunk in r.iter_bytes(1 << 16):
                    out.write(chunk)
                    if check:
                        check()
                    if time.monotonic() > t_end:
                        raise ProviderError("ComfyUI download too slow")
        if self.s.comfyui_video_free_after:
            self.release()

    def cancel(self, task_id: str) -> bool:
        try:
            with self._client(10) as c:
                c.post("/queue", json={"delete": [task_id]})
                running = c.get("/queue").json().get("queue_running", [])
                if any(len(item) > 1 and item[1] == task_id for item in running):
                    c.post("/interrupt")
            return True
        except (httpx.HTTPError, ValueError):
            return False
