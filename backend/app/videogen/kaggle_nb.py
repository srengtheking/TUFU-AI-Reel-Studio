"""Kaggle notebooks: experimental AI video on Kaggle's free notebook GPU, driven by the official Kaggle CLI.

Documented interface only (https://github.com/Kaggle/kaggle-cli, docs/kernels.md and kernels_metadata.md, read
2026-12-06): ``kaggle kernels push -p DIR`` with a ``kernel-metadata.json``, ``kaggle kernels status``,
``kaggle kernels output -p DIR --file-pattern``. Auth via the ``KAGGLE_API_TOKEN`` environment variable (passed
to the subprocess only, never on the command line or in logs).

Free use, within Kaggle's own limits: notebooks get a weekly GPU allowance shown on the user's Kaggle account
page. Kaggle does not publish a quota API, so the studio uses the weekly hours the user enters
(KAGGLE_WEEKLY_GPU_H, 0 = off) and counts each run's wall-clock time against it. GPU and internet access in
notebooks may require a phone-verified Kaggle account; whether that works from Cambodia is not verified.
Notebooks are pushed private. One notebook slug per request (no parallel GPU sessions).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from .. import vault
from ..providers import ProviderError
from . import notebook
from .base import FREE, ModelInfo, QuotaExhausted, QuotaSpec, TaskStatus, VideoProvider, VideoRequest

DOCS = "https://github.com/Kaggle/kaggle-cli/blob/main/docs/kernels.md"
_run = subprocess.run  # replaced in tests
_SLUG = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,48}/[a-z0-9][a-z0-9-]{2,49}$")


class KaggleVideo(VideoProvider):
    name = "kaggle"
    label = "Kaggle notebook GPU (free weekly allowance, experimental)"
    key_name = "KAGGLE_API_TOKEN"
    docs_url = DOCS
    license_note = notebook.MODEL_LICENSE
    kind = "notebook"
    resumable = True  # the remote notebook run survives a studio restart

    def _user(self) -> str:
        return vault.get(self.s, "KAGGLE_USERNAME").strip()

    def models(self) -> list[ModelInfo]:
        return [ModelInfo("ltx-video", "LTX-Video 2B (diffusers) on a Kaggle T4", FREE, ["text", "image"], list(notebook.SIZES),
                          [2, 3, 4, 5], ["480p"], supports_seed=True, supports_negative=True,
                          price_note="Free Kaggle notebook GPU hours (weekly allowance you enter); experimental, slow (model download each run)")]

    def weekly_hours(self) -> float:
        """KAGGLE_WEEKLY_GPU_H from .env, else the value saved on the AI Video page (0 = off)."""
        try:
            return max(0.0, float(vault.get(self.s, "KAGGLE_WEEKLY_GPU_H") or 0))
        except ValueError:
            return 0.0

    def configured(self) -> tuple[bool, str]:
        if self.weekly_hours() <= 0:
            return False, "Kaggle is off: enter the weekly GPU hours shown on your Kaggle account (AI Providers > Kaggle, or KAGGLE_WEEKLY_GPU_H)"
        if not vault.get(self.s, "KAGGLE_API_TOKEN") or not self._user():
            return False, "Add KAGGLE_API_TOKEN and KAGGLE_USERNAME (kaggle.com > Settings > API > Create New Token)"
        try:
            import importlib.util

            if not importlib.util.find_spec("kaggle"):
                raise ImportError
        except ImportError:
            return False, "The official kaggle CLI is not installed (pip install -r requirements.txt)"
        return True, ""

    def quota(self) -> QuotaSpec | None:
        h = self.weekly_hours()
        if h <= 0:
            return None  # provider off
        return QuotaSpec("weekly_rolling", h * 3600, f"Kaggle GPU {h:g} h per week (your entry)", "https://www.kaggle.com/docs/notebooks")

    def estimate_usd(self, req: VideoRequest) -> float | None:
        return 0.0

    # -------------------------------------------------------------- CLI
    def _cli(self, *args: str, timeout: int = 300) -> str:
        cfg = Path(tempfile.mkdtemp(prefix="kgcfg-"))
        env = {k: v for k, v in os.environ.items() if not k.startswith("KAGGLE_")}
        env |= {"KAGGLE_API_TOKEN": vault.get(self.s, "KAGGLE_API_TOKEN"), "KAGGLE_USERNAME": self._user(),
                "KAGGLE_CONFIG_DIR": str(cfg), "PYTHONIOENCODING": "utf-8"}
        try:
            r = _run([sys.executable, "-m", "kaggle", *args], capture_output=True, text=True, encoding="utf-8",
                               errors="replace", timeout=timeout, env=env)
        except subprocess.TimeoutExpired as e:
            raise ProviderError(f"Kaggle CLI timed out ({args[0]} {args[1]})") from e
        finally:
            shutil.rmtree(cfg, ignore_errors=True)
        out = vault.redact(self.s, (r.stdout or "") + (r.stderr or ""))
        if r.returncode != 0:
            low = out.lower()
            if "quota" in low or "gpu limit" in low or "exceeded" in low:
                raise QuotaExhausted(f"Kaggle GPU quota: {out.strip()[:300]}")
            if "401" in out or "403" in out or "unauthorized" in low:
                raise ProviderError("Kaggle rejected the token (check KAGGLE_API_TOKEN / phone verification)")
            raise ProviderError(f"Kaggle CLI error: {out.strip()[:400]}")
        return out

    def test_connection(self) -> dict:
        """Lists your own notebooks (one item). Uses no GPU time."""
        ok, why = self.configured()
        if not ok:
            return {"ok": False, "message": why}
        try:
            self._cli("kernels", "list", "--mine", "--page-size", "1", timeout=60)
            return {"ok": True, "message": "Kaggle token works (no notebook was run)"}
        except ProviderError as e:
            return {"ok": False, "message": str(e)}

    def work_dir(self, slug: str) -> Path:
        d = self.s.data_dir / "tmp" / "kaggle" / slug.replace("/", "__")
        d.mkdir(parents=True, exist_ok=True)
        return d

    def submit(self, req: VideoRequest) -> str:
        key = hashlib.sha256(json.dumps(req.cache_dict(), sort_keys=True).encode()).hexdigest()[:10]
        slug = f"{self._user()}/tufu-video-{key}"
        if not _SLUG.match(slug):
            raise ProviderError("KAGGLE_USERNAME looks invalid")
        img = notebook.image_b64(Path(req.image_path)) if req.mode == "image" and req.image_path else ""
        if req.mode == "image" and not img:
            raise ProviderError("Image-to-video needs a start image")
        d = self.work_dir(slug)
        (d / "run.py").write_text(notebook.script(req.full_prompt(), mode=req.mode, aspect=req.aspect, seconds=req.duration,
                                                  seed=req.seed, negative=req.negative_prompt, image_b64_data=img),
                                  encoding="utf-8")
        meta = {"id": slug, "title": f"tufu-video-{key}", "code_file": "run.py", "language": "python", "kernel_type": "script",
                "is_private": True, "enable_gpu": True, "enable_internet": True, "dataset_sources": [], "competition_sources": [],
                "kernel_sources": [], "model_sources": []}
        (d / "kernel-metadata.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
        self._cli("kernels", "push", "-p", str(d), "-t", "3600", timeout=600)
        return slug

    def poll(self, task_id: str, model: str) -> TaskStatus:
        if not _SLUG.match(task_id):
            return TaskStatus("failed", error="invalid notebook id")
        out = self._cli("kernels", "status", task_id, timeout=120).lower()
        if "complete" in out:
            return TaskStatus("succeeded", 1.0, task_id)
        if "error" in out or "cancel" in out:
            return TaskStatus("failed", error=f"Kaggle notebook run failed ({out.strip()[-200:]}); open it on kaggle.com/code to see the log")
        if "running" in out:
            return TaskStatus("running")
        return TaskStatus("queued", error=out.strip()[-120:])

    def fetch(self, status: TaskStatus, dest: Path, check=None) -> None:  # type: ignore[no-untyped-def]
        d = self.work_dir(status.video_url) / "output"
        shutil.rmtree(d, ignore_errors=True)
        d.mkdir(parents=True)
        self._cli("kernels", "output", status.video_url, "-p", str(d), "--file-pattern", r"video\.mp4$", "-o", "-q", timeout=900)
        found = next((p for p in d.rglob("video.mp4")), None)
        if not found:
            raise ProviderError("The Kaggle notebook finished but produced no video.mp4 (see its log on kaggle.com)")
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(found), dest)
        shutil.rmtree(d.parent, ignore_errors=True)
