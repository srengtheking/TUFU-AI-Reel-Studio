"""Agnes AI video (agnes-video-2.5-flash, agnes-video-2.5).

Verified 2026-12-06 against the official docs (agnes-ai.com -> wiki.agnes-ai.com):
* base ``https://apihub.agnes-ai.com/v1``, ``Authorization: Bearer <key>``;
* create ``POST /v1/videos`` {model, prompt, mode: text|keyframe|reference, seconds "4".."12", size,
  aspect_ratio, seed}; Flash requires size "720P";
* status ``GET https://apihub.agnes-ai.com/agnesapi?video_id=...&model_name=...`` -> status
  queued|in_progress|completed|failed, progress 0..100, url;
* pricing: Agnes Video 2.5 list price $0.025/s (720P) .. $0.055/s (2K); 2.5 Flash "currently free for a
  limited time" ($0 trial price for default users) -> FREE_TRIAL, may end at any time;
* image input (keyframe/reference) must be a publicly reachable URL, which a local studio does not have,
  so image-to-video is not offered here.
Not documented: watermark, quotas, rate limits (back off on HTTP 429), payment-card requirement.
"""

from __future__ import annotations

import httpx

from .. import vault
from ..providers import ProviderError
from .base import FREE_TRIAL, PAID, ModelInfo, ProviderBusy, TaskStatus, VideoProvider, VideoRequest

BASE = "https://apihub.agnes-ai.com"
ASPECTS = ["9:16", "16:9", "1:1", "3:4", "4:3"]


class Agnes(VideoProvider):
    name = "agnes"
    label = "Agnes AI Video"
    docs_url = "https://agnes-ai.com/en/docs/"
    key_name = "AGNES_API_KEY"
    license_note = ("Generated with Agnes AI; per the Agnes terms you may own the output where the law allows, "
                    "Agnes may use output to improve the service, and AI-generated content must be disclosed.")

    def models(self) -> list[ModelInfo]:
        no_image = "Agnes needs a public image URL for image input; not available in a local studio."
        return [
            ModelInfo(id="agnes-video-2.5-flash", label="Agnes Video 2.5 Flash (720p)", cost_class=FREE_TRIAL,
                      modes=["text"], aspects=ASPECTS, durations=list(range(4, 13)), resolutions=["720P"],
                      supports_seed=True, usd_per_second=0.025,
                      price_note="$0 limited-time trial price (list $0.025/s), verified 2026-12-06; may end without notice.",
                      image_note=no_image),
            ModelInfo(id="agnes-video-2.5", label="Agnes Video 2.5", cost_class=PAID, modes=["text"], aspects=ASPECTS,
                      durations=list(range(4, 13)), resolutions=["720P", "1080P"], supports_seed=True,
                      usd_per_second=0.025, price_note="Paid: $0.025/s at 720P, $0.040/s at 1080P (list price).",
                      image_note=no_image),
        ]

    def estimate_usd(self, req: VideoRequest) -> float | None:
        m = self.model(req.model)
        if m and m.cost_class == PAID:
            rate = 0.040 if req.resolution == "1080P" else 0.025
            return round(rate * max(4, min(12, req.duration)), 4)
        return super().estimate_usd(req)

    def _key(self) -> str:
        return vault.get(self.s, self.key_name)

    def configured(self) -> tuple[bool, str]:
        return (True, "") if self._key() else (False, "Add an Agnes API key (AGNES_API_KEY) on the AI Providers page")

    def _headers(self) -> dict:
        return {"Authorization": f"Bearer {self._key()}", "Content-Type": "application/json"}

    @staticmethod
    def _error(r: httpx.Response) -> str:
        try:
            d = r.json()
            msg = d.get("detail") or (d.get("error") or {}).get("message") or str(d)[:200]
        except ValueError:
            msg = r.text[:200]
        if r.status_code in (401, 403):
            return f"Agnes rejected the API key (HTTP {r.status_code}): {msg}"
        if r.status_code == 429:
            return f"Agnes rate limit reached (HTTP 429): {msg}. Try again later."
        return f"Agnes error HTTP {r.status_code}: {msg}"

    def test_connection(self) -> dict:
        ok, why = self.configured()
        if not ok:
            return {"ok": False, "message": why}
        try:
            r = httpx.get(f"{BASE}/v1/models", headers=self._headers(), timeout=15)
        except httpx.HTTPError as e:
            return {"ok": False, "message": f"Cannot reach apihub.agnes-ai.com ({e.__class__.__name__})"}
        if r.status_code in (401, 403):
            return {"ok": False, "message": self._error(r)}
        return {"ok": True, "message": f"API key accepted (model list answered HTTP {r.status_code}; no video generated)"}

    def submit(self, req: VideoRequest) -> str:
        if req.mode != "text":
            raise ProviderError(self.models()[0].image_note)
        m = self.model(req.model) or self.models()[0]
        body: dict = {
            "model": m.id,
            "prompt": req.full_prompt()[:2000],
            "mode": "text",
            "seconds": str(max(4, min(12, int(req.duration or 5)))),
            "size": "720P" if m.id.endswith("flash") else (req.resolution or "720P"),
            "aspect_ratio": req.aspect if req.aspect in ASPECTS else "9:16",
        }
        if req.seed is not None:
            body["seed"] = int(req.seed)
        try:
            r = httpx.post(f"{BASE}/v1/videos", headers=self._headers(), json=body, timeout=60)
        except httpx.HTTPError as e:
            raise ProviderError(f"Cannot reach Agnes ({e.__class__.__name__})") from e
        if r.status_code in (429, 503):
            raise ProviderBusy(self._error(r))
        if r.status_code >= 400:
            raise ProviderError(self._error(r))
        data = r.json()
        vid = data.get("video_id") or data.get("id")
        if not vid:
            raise ProviderError(f"Agnes did not return a video id: {str(data)[:300]}")
        return str(vid)

    def poll(self, task_id: str, model: str) -> TaskStatus:
        try:
            r = httpx.get(f"{BASE}/agnesapi", params={"video_id": task_id, "model_name": model},
                          headers=self._headers(), timeout=30)
        except httpx.HTTPError as e:
            return TaskStatus("running", error=f"poll failed ({e.__class__.__name__}); retrying")
        if r.status_code >= 400:
            if r.status_code in (429, 500, 502, 503, 504):
                return TaskStatus("running", error=self._error(r))
            return TaskStatus("failed", error=self._error(r))
        d = r.json()
        st = d.get("status")
        prog = d.get("progress")
        frac = max(0.0, min(1.0, float(prog) / 100)) if isinstance(prog, int | float) else None
        if st == "completed":
            if not d.get("url"):
                return TaskStatus("failed", error="Agnes reported completion without a video URL", raw=d)
            return TaskStatus("succeeded", 1.0, d["url"], raw=d)
        if st == "failed":
            return TaskStatus("failed", error=f"Agnes generation failed: {(d.get('error') or {}).get('message', '')}", raw=d)
        return TaskStatus("queued" if st == "queued" else "running", frac, raw=d)
