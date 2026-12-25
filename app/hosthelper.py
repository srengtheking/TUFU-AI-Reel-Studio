"""Link to ``scripts\\host-helper.ps1`` on Windows: live GPU readings, and start/stop of the local AI services.

The studio usually runs in Docker, where it can neither see the GPU nor start Windows programs. Both sides exchange two small
files in ``data/host``; the helper accepts only the fixed actions and service names below.
"""

from __future__ import annotations

import json
import os
import re
import time
import uuid
from urllib.parse import urlparse

from .config import Settings
from .providers import imagegen, voxcpm

SERVICES = ("comfyui", "imagegen", "voxcpm")
ACTIONS = ("start", "stop")
FRESH_S = 20  # the helper writes every 3 s
PICKUP_S = 20  # a request nobody picked up by then is no longer shown as waiting
START_COMMAND = r"powershell -ExecutionPolicy Bypass -File scripts\host-helper.ps1"


class HelperError(RuntimeError):
    pass


def _read(settings: Settings, name: str) -> dict:
    try:
        d = json.loads(
            (settings.data_dir / "host" / name).read_text(encoding="utf-8-sig")
        )
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def _status(settings: Settings) -> dict:
    """The helper's last report; empty when it is not running."""
    d = _read(settings, "status.json")
    return d if abs(time.time() - float(d.get("at") or 0)) < FRESH_S else {}


def gpu(settings: Settings) -> dict | None:
    """The Windows GPU right now, in the shape of the metrics card. None without a running helper or an NVIDIA GPU."""
    g = _status(settings).get("gpu")
    if not g or not g.get("name"):
        return None

    def gb(key: str) -> float | None:
        return None if g.get(key) is None else round(g[key] / 1024, 2)

    return {
        "name": g["name"],
        "load_pct": g.get("utilization_pct"),
        "vram_used_gb": gb("vram_used_mb"),
        "vram_total_gb": gb("vram_total_mb"),
        "temperature_c": g.get("temperature_c"),
        "live": True,
    }


def memory(settings: Settings) -> dict:
    """Free memory of the Windows PC in GB: ``ram_free_gb`` and ``free_gb`` (with the page file). Empty without a running helper."""
    m = _status(settings).get("memory")
    return m if isinstance(m, dict) and isinstance(m.get("free_gb"), (int, float)) else {}


def _pending(settings: Settings) -> dict | None:
    r = _read(settings, "request.json")
    return r if r and abs(time.time() - float(r.get("at") or 0)) < PICKUP_S else None


def report(settings: Settings) -> dict:
    st = _status(settings)
    url = {"comfyui": settings.comfyui_url, "imagegen": imagegen.gpu_url(settings) or settings.imagegen_url,
           "voxcpm": voxcpm.gpu_url(settings) or settings.voxcpm_url}
    local = ("host.docker.internal", "127.0.0.1", "localhost")
    action = st.get("action")
    if st and (r := _pending(settings)):
        action = {
            "id": r["id"],
            "action": r["action"],
            "services": r.get("services", []),
            "state": "waiting",
            "message": "",
        }
    if action and isinstance(
        action.get("services"), str
    ):  # PowerShell writes one item as a plain value
        action["services"] = [action["services"]]
    known = st.get("services") or {}
    return {
        "helper": bool(st),
        "command": START_COMMAND,
        "action": action,
        "services": [
            {
                "id": n,
                "installed": known.get(n, {}).get("installed"),
                "running": known.get(n, {}).get("running"),
                "used_by_studio": urlparse(url[n] or "").hostname in local,
            }
            for n in SERVICES
        ],
    }


def request(settings: Settings, action: str, services: list[str]) -> dict:
    names = [n for n in SERVICES if n in services]
    if action not in ACTIONS or not names or len(names) != len(set(services)):
        raise ValueError("Unknown action or service")
    _send(settings, {"action": action, "services": names})
    return report(settings)


def read_text(settings: Settings, asset: str, top: int, bottom: int) -> None:
    """Ask Windows to read the subtitles in the picture of one library video (percent of the height)."""
    if not re.fullmatch(r"[0-9a-f]{32}", asset) or not 0 <= top < bottom <= 100:
        raise ValueError("Unknown video or area")
    _send(settings, {"action": "read-text", "services": [], "asset": asset, "top": top, "bottom": bottom})


def reading(settings: Settings, asset: str) -> dict | None:
    """The request for this video that waits or was handled last."""
    pending = _pending(settings) if _status(settings) else None
    action = pending | {"state": "waiting", "message": ""} if pending else _status(settings).get("action")
    return action if action and action.get("action") == "read-text" and action.get("asset") == asset else None


def _send(settings: Settings, body: dict) -> None:
    now = report(settings)
    if not now["helper"]:
        raise HelperError(
            f"The Windows helper is not running. Start it on this PC: {START_COMMAND}"
        )
    if now["action"] and now["action"]["state"] in ("waiting", "running"):
        raise HelperError(
            "A start or stop is already in progress; wait until it has finished"
        )
    d = settings.data_dir / "host"
    tmp = d / f"request-{uuid.uuid4().hex}.tmp"
    tmp.write_text(
        json.dumps(
            body | {"id": uuid.uuid4().hex, "at": time.time()}
        ),
        encoding="utf-8",
    )
    os.replace(tmp, d / "request.json")
