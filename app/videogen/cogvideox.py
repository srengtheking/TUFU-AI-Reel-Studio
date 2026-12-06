"""Zhipu BigModel CogVideoX-Flash (free video generation model).

Verified 2026-12-06 against the official docs (docs.bigmodel.cn):
* model page: "CogVideoX-Flash 是智谱推出的免费视频生成模型" (a free video generation model);
* create: ``POST https://open.bigmodel.cn/api/paas/v4/videos/generations`` (async), Bearer API key;
  fields: model, prompt (<=512 chars), image_url (URL or base64 data URI, PNG/JPEG <=5 MB), quality
  (speed|quality), with_audio, size (enum incl. 1080x1920, 1920x1080, 1024x1024), fps (30|60),
  watermark_enabled (true = explicit + invisible AI watermark; false only for accounts with a signed
  disclaimer);
* result: ``GET /api/paas/v4/async-result/{id}`` -> task_status PROCESSING|SUCCESS|FAIL, video_result[].url.
Not documented for Flash: duration (the provider decides; we report the real length), quotas, rate limits.
"""

from __future__ import annotations

import base64
import io

import httpx

from .. import vault
from ..providers import ProviderError
from .base import FREE, ModelInfo, ProviderBusy, TaskStatus, VideoProvider, VideoRequest

BASE = "https://open.bigmodel.cn/api/paas/v4"
SIZES = {"9:16": "1080x1920", "16:9": "1920x1080", "1:1": "1024x1024"}
MAX_IMAGE = 5 * 1024 * 1024


class CogVideoX(VideoProvider):
    name = "cogvideox"
    label = "CogVideoX-Flash (Zhipu BigModel)"
    docs_url = "https://docs.bigmodel.cn/cn/guide/models/free/cogvideox-flash"
    key_name = "BIGMODEL_API_KEY"
    license_note = ("Generated with Zhipu CogVideoX-Flash; subject to the ZHIPU AI developer terms "
                    "(https://chat.z.ai/legal-agreement/terms-of-service). Output carries Zhipu's AI watermark.")

    def models(self) -> list[ModelInfo]:
        return [ModelInfo(
            id="cogvideox-flash", label="CogVideoX-Flash", cost_class=FREE, modes=["text", "image"],
            aspects=list(SIZES), durations=[], resolutions=["1080p"],
            price_note="Free model per the official BigModel docs (verified 2026-12-06). Rate limits are not published.",
            image_note="Your image is sent inline (base64), no public URL needed.",
        )]

    def _key(self) -> str:
        return vault.get(self.s, self.key_name)

    def configured(self) -> tuple[bool, str]:
        return (True, "") if self._key() else (False, "Add a free BigModel API key (BIGMODEL_API_KEY) on the AI Providers page")

    def _headers(self) -> dict:
        return {"Authorization": f"Bearer {self._key()}", "Content-Type": "application/json"}

    @staticmethod
    def _error(r: httpx.Response) -> str:
        try:
            e = r.json().get("error") or {}
            msg = f"{e.get('code', '')} {e.get('message', '')}".strip()
        except ValueError:
            msg = r.text[:200]
        if r.status_code in (401, 403):
            return f"BigModel rejected the API key (HTTP {r.status_code}): {msg}"
        if r.status_code == 429:
            return f"BigModel rate limit or free quota reached (HTTP 429): {msg}. Try again later."
        return f"BigModel error HTTP {r.status_code}: {msg}"

    def test_connection(self) -> dict:
        ok, why = self.configured()
        if not ok:
            return {"ok": False, "message": why}
        # No documented "whoami" endpoint: query a task id that cannot exist. 401/403 = bad key; any other
        # answer means the key was accepted. This costs nothing (no generation is started).
        try:
            r = httpx.get(f"{BASE}/async-result/tufu-connection-test", headers=self._headers(), timeout=15)
        except httpx.HTTPError as e:
            return {"ok": False, "message": f"Cannot reach open.bigmodel.cn ({e.__class__.__name__})"}
        if r.status_code in (401, 403):
            return {"ok": False, "message": self._error(r)}
        return {"ok": True, "message": f"API key accepted (test query answered HTTP {r.status_code}; no video generated)"}

    def _image_data_uri(self, req: VideoRequest) -> str:
        from PIL import Image

        assert req.image_path is not None
        raw = req.image_path.read_bytes()
        if len(raw) <= MAX_IMAGE and raw[:3] == b"\xff\xd8\xff":
            return "data:image/jpeg;base64," + base64.b64encode(raw).decode()
        with Image.open(req.image_path) as im:
            im = im.convert("RGB")
            im.thumbnail((2048, 2048))
            for q in (92, 85, 75, 60):
                buf = io.BytesIO()
                im.save(buf, "JPEG", quality=q)
                if buf.tell() <= MAX_IMAGE:
                    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()
        raise ProviderError("Image is too large for CogVideoX (5 MB limit) even after compression")

    def submit(self, req: VideoRequest) -> str:
        body: dict = {
            "model": req.model or "cogvideox-flash",
            "prompt": req.full_prompt()[:512],
            "quality": "quality" if req.resolution == "quality" else "speed",
            "size": SIZES.get(req.aspect, "1080x1920"),
            "fps": 30,
            "with_audio": False,
            "watermark_enabled": True,
        }
        if req.mode == "image":
            if not req.image_path:
                raise ProviderError("Image-to-video needs an image")
            body["image_url"] = self._image_data_uri(req)
        try:
            r = httpx.post(f"{BASE}/videos/generations", headers=self._headers(), json=body, timeout=60)
        except httpx.HTTPError as e:
            raise ProviderError(f"Cannot reach BigModel ({e.__class__.__name__})") from e
        if r.status_code in (429, 503):
            raise ProviderBusy(self._error(r))
        if r.status_code >= 400:
            raise ProviderError(self._error(r))
        data = r.json()
        if data.get("task_status") == "FAIL" or not data.get("id"):
            raise ProviderError(f"BigModel did not start the task: {str(data)[:300]}")
        return str(data["id"])

    def poll(self, task_id: str, model: str) -> TaskStatus:
        try:
            r = httpx.get(f"{BASE}/async-result/{task_id}", headers=self._headers(), timeout=30)
        except httpx.HTTPError as e:
            return TaskStatus("running", error=f"poll failed ({e.__class__.__name__}); retrying")
        if r.status_code >= 400:
            if r.status_code in (429, 500, 502, 503, 504):
                return TaskStatus("running", error=self._error(r))
            return TaskStatus("failed", error=self._error(r))
        data = r.json()
        st = data.get("task_status")
        if st == "SUCCESS":
            vids = data.get("video_result") or []
            if not vids or not vids[0].get("url"):
                return TaskStatus("failed", error="BigModel reported success without a video URL", raw=data)
            return TaskStatus("succeeded", 1.0, vids[0]["url"], vids[0].get("cover_image_url", ""), raw=data)
        if st == "FAIL":
            return TaskStatus("failed", error=f"BigModel generation failed: {str(data)[:300]}", raw=data)
        return TaskStatus("running", raw=data)
