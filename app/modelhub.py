"""AI Model Manager: one honest list of every model the studio can use.

Facts come from the running services (Ollama, VoxCPM2, imagegen, ComfyUI, Whisper folder, Piper) and from the model
cards already recorded in this project; unknown values stay ``None`` and the UI shows them as unknown. Only Ollama text
models can be installed, paused, loaded, tested and removed here: they are the only ones with an API for it.

Nothing is downloaded by itself: an install is a user action, checked first against the registry's real size, the free
disk space (``MIN_FREE_DISK_GB`` stays free) and the memory of this computer.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import threading
from dataclasses import dataclass, field
from pathlib import Path
from time import monotonic
from typing import Any
from urllib.parse import urlparse

import httpx

from . import hardware, vault
from .config import Settings
from .providers import ProviderError, ollama

NAME = re.compile(r"^[a-z0-9][a-z0-9._-]{0,60}(/[a-z0-9][a-z0-9._-]{0,60})?(:[a-zA-Z0-9._-]{1,60})?$")
REGISTRY = "https://registry.ollama.ai/v2"
ACTIVE = ("starting", "downloading", "verifying")

# Text models worth offering on a small PC. Sizes are the Ollama library's rounded download sizes; the exact size is
# read from the registry before every install. ram_gb = weights plus context and runtime overhead (estimate).
_GEMMA = {"license": "Gemma Terms of Use", "commercial": "conditional", "license_note": "Commercial use allowed under Google's use restrictions."}
_APACHE = {"license": "Apache-2.0", "commercial": "yes", "license_note": ""}
_QWEN = "English, Chinese and others; Khmer is weak"
TEXT_CATALOG: list[dict] = [
    {"name": "qwen2.5:3b", "download_gb": 1.9, "ram_gb": 3.5, "languages": _QWEN, "license": "Qwen Research License", "commercial": "no",
     "license_note": "The 3B size is research/non-commercial; the 1.5B and 7B sizes are Apache-2.0."},
    {"name": "qwen2.5:1.5b", "download_gb": 1.0, "ram_gb": 2.2, "languages": _QWEN, **_APACHE},
    {"name": "qwen2.5:7b", "download_gb": 4.7, "ram_gb": 6.5, "languages": _QWEN, **_APACHE},
    {"name": "gemma3:4b", "download_gb": 3.3, "ram_gb": 5.0, "languages": "Many languages including Khmer", **_GEMMA},
    {"name": "gemma3:1b", "download_gb": 0.8, "ram_gb": 1.8, "languages": "Mainly English", **_GEMMA},
]


class ModelError(ProviderError):
    """A model action that cannot be done; the message is shown to the user."""


# ------------------------------------------------------------------ compatibility
def compatibility(need_gb: float | None, hw: dict, *, gpu_gb: float | None = None) -> dict:
    """ok (fits comfortably) | slow (CPU / partly offloaded) | no | unknown."""
    ram, vram = hw.get("ram_gb"), hw.get("vram_gb") or 0
    if gpu_gb is not None:
        if not vram:
            return {"level": "no", "note": f"Needs an NVIDIA GPU with about {gpu_gb:g} GB VRAM; none is visible here."}
        ok = vram + 0.3 >= gpu_gb
        return {"level": "ok" if ok else "no", "note": f"Needs about {gpu_gb:g} GB VRAM; this GPU has {vram:g} GB."}
    if need_gb is None or not ram:
        return {"level": "unknown", "note": "The requirement is not published; test it before relying on it."}
    if vram >= need_gb:
        return {"level": "ok", "note": f"Fits in {vram:g} GB VRAM."}
    if ram * 0.75 >= need_gb:
        return {"level": "slow" if need_gb > 3 else "ok", "note": f"Uses about {need_gb:g} of {ram:g} GB RAM; runs partly or fully on the CPU."}
    return {"level": "no", "note": f"Needs about {need_gb:g} GB of memory; this computer has {ram:g} GB."}


def model_space(settings: Settings) -> float:
    """Free GB where Ollama stores its models, which is rarely the drive of the studio's data folder. In Docker it is a volume
    on Docker's own disk, whose size is also limited by the Windows drive that holds it (named in the host snapshot). When that
    drive is unknown, the fullest fixed drive counts: better a refused download than a full system drive."""
    if hardware.docker_gpu()["in_docker"]:
        host = hardware.host_snapshot(settings)
        drives = [d for d in host.get("drives") or [] if d.get("free_gb") is not None and d.get("type", "Fixed") == "Fixed"] if host.get("available") else []
        on_windows = urlparse(settings.ollama_url).hostname == "host.docker.internal"
        store = next((x for x in host.get("stores") or [] if x.get("id") == "ollama"), {}) if on_windows else (host.get("docker") or {}).get("disk") or {}
        home = [d for d in drives if str(d.get("letter", "")).upper() == str(store.get("drive", "")).upper()] or drives
        free = [float(d["free_gb"]) for d in home]
        return round(min(free if on_windows and free else [shutil.disk_usage("/").free / 1024**3, *free]), 1)
    folder = Path(os.getenv("OLLAMA_MODELS") or Path.home() / ".ollama" / "models")
    while not folder.exists() and folder != folder.parent:
        folder = folder.parent
    return round(shutil.disk_usage(folder).free / 1024**3, 1)


def machine(settings: Settings) -> dict:
    """RAM/VRAM behind the compatibility labels: this process' view, or the Windows snapshot when running in Docker."""
    mem, gpu = hardware.memory(), hardware.nvidia()
    vram, name, source = None, "", ""
    if gpu["gpus"]:
        vram, name, source = gpu["gpus"][0]["vram_total_gb"], gpu["gpus"][0]["name"], "this process"
    else:
        host = hardware.host_snapshot(settings)
        if host.get("available") and host.get("nvidia"):
            g = host["nvidia"][0]
            vram, name, source = round((g.get("vram_total_mb") or 0) / 1024, 1), g.get("name", ""), "Windows host"
    return {"ram_gb": mem["total_gb"], "ram_free_gb": mem["available_gb"], "vram_gb": vram, "gpu": name, "gpu_source": source,
            "disk_free_gb": model_space(settings), "min_free_gb": settings.min_free_disk_gb}


# ------------------------------------------------------------------ installs (Ollama pulls)
@dataclass
class Pull:
    name: str
    url: str
    status: str = "starting"  # starting | downloading | verifying | paused | done | failed
    completed: int = 0
    total: int = 0
    error: str = ""
    stop: threading.Event = field(default_factory=threading.Event)

    def view(self) -> dict:
        pct = round(100 * self.completed / self.total, 1) if self.total else None
        status = "pausing" if self.stop.is_set() and self.status in ACTIVE else self.status
        return {"name": self.name, "status": status, "completed": self.completed, "total": self.total, "percent": pct, "error": self.error}


_pulls: dict[str, Pull] = {}
_lock = threading.Lock()


def valid_name(name: str) -> str:
    name = (name or "").strip()
    if not NAME.fullmatch(name):
        raise ModelError("Enter a model name such as gemma3:4b")
    return name if ":" in name else name + ":latest"


def registry_size(name: str) -> int | None:
    """Exact download size in bytes from the Ollama registry (None when it cannot be read)."""
    repo, _, tag = name.partition(":")
    repo = repo if "/" in repo else "library/" + repo
    try:
        r = httpx.get(f"{REGISTRY}/{repo}/manifests/{tag}", timeout=8, follow_redirects=True,
                      headers={"Accept": "application/vnd.docker.distribution.manifest.v2+json"})
        if r.status_code == 404:
            raise ModelError(f"The Ollama library has no model called '{name}'")
        r.raise_for_status()
        d = r.json()
        return sum(int(x.get("size") or 0) for x in [*(d.get("layers") or []), d.get("config") or {}]) or None
    except (httpx.HTTPError, ValueError):
        return None


def check_install(settings: Settings, name: str) -> dict:
    """What an install would cost, before anything is downloaded."""
    name = valid_name(name)
    known = next((m for m in TEXT_CATALOG if m["name"] == name), {})
    size = registry_size(name)
    gb = round(size / 1e9, 2) if size else known.get("download_gb")
    hw = machine(settings)
    need = known.get("ram_gb") or (round(gb * 1.3 + 0.8, 1) if gb else None)
    comp = compatibility(need, hw)
    problems = []
    if gb is None:
        problems.append("The download size could not be read (is this computer online?).")
    elif hw["disk_free_gb"] - gb < settings.min_free_disk_gb:
        problems.append(f"Needs {gb:g} GB, but {hw['disk_free_gb']:g} GB is free and {settings.min_free_disk_gb} GB must stay free.")
    if comp["level"] == "no":
        problems.append(comp["note"])
    return {"name": name, "download_gb": gb, "exact": bool(size), "ram_gb": need, "compat": comp, "ok": not problems, "problems": problems,
            "license": known.get("license", ""), "license_note": known.get("license_note", ""), "machine": hw}


def install(settings: Settings, name: str) -> dict:
    """Start or resume a download (Ollama keeps the finished parts) after the size, disk and memory checks."""
    plan = check_install(settings, name)
    if not plan["ok"]:
        raise ModelError(" ".join(plan["problems"]))
    if not ollama.status(settings, max_age=0)["reachable"]:
        raise ModelError(f"Ollama is not reachable at {settings.ollama_url}")
    with _lock:
        if any(p.status in ACTIVE for p in _pulls.values()):
            raise ModelError("Another model is downloading; wait for it or pause it first")
        p = _pulls[plan["name"]] = Pull(plan["name"], settings.ollama_url)
    threading.Thread(target=_pull, args=(p,), name=f"pull-{p.name}", daemon=True).start()
    return p.view()


def _pull(p: Pull) -> None:
    layers: dict[str, tuple[int, int]] = {}
    try:
        with httpx.stream("POST", p.url + "/api/pull", json={"model": p.name}, timeout=httpx.Timeout(30, read=300)) as r:
            r.raise_for_status()
            for line in r.iter_lines():
                if p.stop.is_set():
                    p.status = "paused"  # closing the stream stops the download
                    return
                if not line:
                    continue
                d = json.loads(line)
                if d.get("error"):
                    raise ModelError(str(d["error"])[:300])
                if d.get("digest") and d.get("total"):
                    layers[d["digest"]] = (int(d.get("completed") or 0), int(d["total"]))
                    p.completed, p.total = sum(x[0] for x in layers.values()), sum(x[1] for x in layers.values())
                    p.status = "downloading"
                elif d.get("status") == "success":
                    p.status = "done"
                elif "verifying" in str(d.get("status")):
                    p.status = "verifying"
        if p.status != "done":
            p.status, p.error = "failed", "The download ended early; resume it to continue"
    except (httpx.HTTPError, ValueError, ModelError) as e:
        p.status, p.error = "failed", str(e)[:300] or type(e).__name__
    finally:
        ollama._status_cache.clear()


def pause(name: str) -> dict:
    p = _pulls.get(valid_name(name))
    if not p or p.status not in ACTIVE:
        raise ModelError("This model is not downloading")
    p.stop.set()
    return p.view()  # "pausing" until Ollama's stream is closed


def downloads() -> list[dict]:
    return [p.view() for p in _pulls.values()]


# ------------------------------------------------------------------ actions on installed Ollama models
def _engines(settings: Settings) -> dict[str, str]:
    """The Ollama servers of this studio, by the name shown on the page."""
    return {k: v for k, v in (("Ollama", settings.ollama_url), ("Ollama (Windows GPU)", ollama.gpu_url(settings))) if v}


def _url_for(settings: Settings, name: str, engine: str = "") -> str:
    for label, url in _engines(settings).items():
        if engine in ("", label) and name in ollama._tags(url, 0).get("models", []):
            return url
    raise ModelError(f"'{name}' is not installed" + (f" in {engine}" if engine else ""))


def _call(method: str, url: str, body: dict, timeout: float, failed: str) -> dict:
    try:
        r = httpx.request(method, url, json=body, timeout=timeout)
        r.raise_for_status()
        return r.json() if r.content else {}
    except (httpx.HTTPError, ValueError) as e:
        raise ModelError(f"{failed}: {str(e)[:160]}") from e


def remove(settings: Settings, name: str, engine: str = "") -> dict:
    name = valid_name(name)
    _call("DELETE", _url_for(settings, name, engine) + "/api/delete", {"model": name}, 30, f"Ollama could not remove {name}")
    ollama._status_cache.clear()
    _pulls.pop(name, None)
    for key in ollama.CHOICE_KEYS.values():
        if vault.get_value(settings, key) == name:
            vault.delete_value(settings, key)
    return {"removed": name}


def load(settings: Settings, name: str, on: bool = True) -> dict:
    """Load into memory (kept 10 minutes) or unload now. Loading waits for the one-heavy-model lock."""
    from .heavy import heavy

    name = valid_name(name)
    url = _url_for(settings, name) + "/api/generate"
    if not on:
        _call("POST", url, {"model": name, "keep_alive": 0}, 30, f"Ollama could not unload {name}")
        return {"name": name, "loaded": False}
    with heavy(settings, f"Ollama ({name})", timeout=5, uses="ollama:" + url.removesuffix("/api/generate")):
        _call("POST", url, {"model": name, "keep_alive": "10m"}, settings.ollama_timeout, f"Ollama could not load {name}")
    return {"name": name, "loaded": True}


def test(settings: Settings, name: str) -> dict:
    """A real short generation: the actual answer and the measured speed."""
    from .heavy import heavy

    name = valid_name(name)
    url = _url_for(settings, name) + "/api/generate"
    t = monotonic()
    with heavy(settings, f"Ollama ({name})", timeout=5, uses="ollama:" + url.removesuffix("/api/generate")):
        d = _call("POST", url, {"model": name, "prompt": "Reply with one short sentence about the sea.", "stream": False,
                                "options": {"num_predict": 48, "temperature": 0.2}}, settings.ollama_timeout, f"{name} did not answer")
    n, ns = d.get("eval_count") or 0, d.get("eval_duration") or 0
    answer = str(d.get("response", "")).strip()[:300]
    return {"name": name, "ok": bool(answer), "answer": answer, "seconds": round(monotonic() - t, 1),
            "tokens_per_s": round(n / (ns / 1e9), 1) if n and ns else None}


def choose(settings: Settings, name: str, role: str) -> dict:
    """Default text model, or the one that writes Khmer. Stored in the database, so the worker uses it too."""
    key = ollama.CHOICE_KEYS.get(role)
    if not key:
        raise ModelError("role must be default or khmer")
    if name:
        name = valid_name(name)
        _url_for(settings, name)
        vault.set_value(settings, key, name, secret=False)
    else:
        vault.delete_value(settings, key)
    return {"role": role, "name": name or None}


# ------------------------------------------------------------------ the list
def _folder_gb(path: Path | None) -> float | None:
    if not path or not path.is_dir():
        return None
    return round(sum(f.stat().st_size for f in path.rglob("*") if f.is_file()) / 1e9, 2)


def _row(**kw: Any) -> dict:
    base = {"id": "", "name": "", "version": "", "category": "", "engine": "", "installed": False, "loaded": False, "health": "unknown",
            "reason": "", "download_gb": None, "disk_gb": None, "ram_gb": None, "vram_gb": None, "languages": "", "license": "",
            "commercial": "unknown", "license_note": "", "compat": {"level": "unknown", "note": ""}, "default": [], "actions": [],
            "download": None, "page": ""}
    return base | kw


def _pull_actions(p: Pull | None) -> list[str]:
    if not p or p.status == "done":
        return ["install"]
    if p.status in ACTIVE:
        return [] if p.stop.is_set() else ["pause"]
    return ["resume"]


def _ollama_rows(settings: Settings, hw: dict) -> list[dict]:
    rows: dict[str, dict] = {}
    defaults = {"default": ollama.with_choice(settings).ollama_model, "khmer": ollama.km_settings(settings).ollama_model}
    reach = False
    for label, url in _engines(settings).items():
        try:
            tags = httpx.get(url + "/api/tags", timeout=2).json().get("models") or []
            loaded = {m.get("name"): m for m in httpx.get(url + "/api/ps", timeout=2).json().get("models") or []}
        except (httpx.HTTPError, ValueError):
            continue
        reach = reach or url == settings.ollama_url
        for m in tags:
            name = m.get("name", "")
            if not name or name in rows:
                continue
            known = next((c for c in TEXT_CATALOG if c["name"] == name), {})
            det, live = m.get("details") or {}, loaded.get(name)
            gb = round((m.get("size") or 0) / 1e9, 2)
            need = known.get("ram_gb") or round(gb * 1.3 + 0.8, 1)
            rows[name] = _row(
                id=f"ollama:{name}", name=name, version=" · ".join(x for x in (det.get("parameter_size"), det.get("quantization_level")) if x),
                category="text", engine=label, installed=True, loaded=bool(live), health="ready", disk_gb=gb, ram_gb=need,
                vram_gb=round((live.get("size_vram") or 0) / 1e9, 2) if live else None, compat=compatibility(need, hw),
                default=[r for r, n in defaults.items() if n == name], actions=["test", "unload" if live else "load", "choose", "remove"],
                **{k: known[k] for k in ("languages", "license", "commercial", "license_note") if k in known})
    for c in TEXT_CATALOG:
        if c["name"] not in rows:
            rows[c["name"]] = _row(
                id=f"ollama:{c['name']}", category="text", engine="Ollama", health="not_installed", compat=compatibility(c["ram_gb"], hw),
                reason="" if reach else f"Ollama is not reachable at {settings.ollama_url}",
                actions=_pull_actions(_pulls.get(c["name"])) if reach else [], **c)
    for name, p in _pulls.items():
        if p.status == "done":
            continue
        rows.setdefault(name, _row(id=f"ollama:{name}", name=name, category="text", engine="Ollama", health="not_installed", actions=_pull_actions(p)))
        rows[name]["download"] = p.view()
    return sorted(rows.values(), key=lambda r: (not r["installed"], r["name"]))


def _speech_rows(settings: Settings, hw: dict) -> list[dict]:
    from .providers import piper, transcribe, voxcpm

    v = voxcpm.status(settings)
    folder = settings.models_dir / "VoxCPM2"
    out = [_row(id="voxcpm2", name="VoxCPM2", version="OpenBMB", category="voice", engine="VoxCPM service",
                installed=bool(v.get("model_present")) or folder.is_dir(), loaded=bool(v.get("loaded")), health="ready" if v.get("ready") else "unavailable",
                reason=v.get("reason", ""), download_gb=5.0, disk_gb=_folder_gb(folder), languages="Khmer, English and others",
                license="Apache-2.0", commercial="yes", license_note="Voice cloning only with the speaker's consent.", page="#/voices")]
    for p in piper.installed(settings):
        out.append(_row(id=f"piper:{p['key']}", name=p["key"], version="Piper", category="voice", engine="Piper", installed=True, health="ready",
                        disk_gb=round(p["size_mb"] / 1000, 3), languages=p["language"], license="See the voice's model card", commercial="check",
                        compat={"level": "ok", "note": "Runs on the CPU."}, page="#/voices"))
    on = settings.edge_tts_enabled
    out.append(_row(id="edge-tts", name="Edge TTS", category="voice", engine="Online service", installed=on, health="ready" if on else "unavailable",
                    reason="" if on else "EDGE_TTS_ENABLED=false", languages="Khmer, English and more", license="Unofficial use of an online service",
                    commercial="check", license_note="Needs the internet; there is no local model.",
                    compat={"level": "ok", "note": "Runs online."}, page="#/voices"))
    w = transcribe.status(settings)
    ram = {"tiny": 0.5, "base": 0.6, "small": 1.2, "medium": 2.6}
    if settings.whisper_model:
        need = ram.get(settings.whisper_model)
        out.append(_row(id="whisper", name=f"faster-whisper {settings.whisper_model}", category="speech", engine="faster-whisper",
                        installed=bool(w.get("downloaded")), health="ready" if w.get("ready") else "unavailable", reason=w.get("reason", ""),
                        disk_gb=_folder_gb(transcribe._local_model_dir(settings)), ram_gb=need, languages="English and 90+ others; Khmer accuracy is low",
                        license="MIT", commercial="yes", compat=compatibility(need, hw), page="#/create/long"))
    else:
        out.append(_row(id="whisper", name="faster-whisper", category="speech", engine="faster-whisper", health="not_installed",
                        reason=w.get("reason", ""), languages="English and 90+ others", license="MIT", commercial="yes", page="#/create/long"))
    if settings.whisper_model_km:
        ok = bool(w.get("khmer_model_local"))
        out.append(_row(id="whisper-km", name=f"Khmer Whisper ({settings.whisper_model_km.split('/')[-1]})", category="speech", engine="faster-whisper",
                        installed=ok, health="ready" if ok and w.get("installed") else "unavailable", reason="" if ok else "Its folder is not in data/models",
                        disk_gb=_folder_gb(settings.models_dir / settings.whisper_model_km), languages="Khmer", license="See the model card",
                        commercial="check", page="#/create/long"))
    return out


def _visual_rows(settings: Settings, hw: dict) -> list[dict]:
    from .providers import imagegen
    from .realvideo import catalog

    i = imagegen.status(settings)
    folder = settings.models_dir / "LCM_Dreamshaper_v7"
    out = [_row(id="imagegen", name="LCM Dreamshaper v7", category="image", engine="Local image service",
                installed=bool(i.get("model_present")) or folder.is_dir(), loaded=bool(i.get("loaded")), health="ready" if i.get("ready") else "unavailable",
                reason=i.get("reason", ""), download_gb=4.3, disk_gb=_folder_gb(folder), languages="English prompts", license="See the model card",
                commercial="check", page="#/aiimage")]
    usable = set(catalog.report(settings)["usable_local"])
    for m in catalog.MODELS:
        lips = bool(set(m.tasks) & {"lip_sync", "talking_head"})
        if m.id == "musetalk":
            continue  # listed once, by the Sound Director
        ready, comfy = m.id in usable, "comfyui:" in m.route
        out.append(_row(id=f"video:{m.id}", name=m.name, category="lipsync" if lips else "video", engine="ComfyUI" if comfy else "", installed=ready,
                        health="ready" if ready else "not_installed",
                        reason="" if ready else "Its files are not in ComfyUI, or ComfyUI is not running" if comfy else "This studio has no adapter for it yet",
                        vram_gb=m.vram_min_gb, languages="English prompts" if "t2v" in m.tasks else "", license=m.licence, license_note=m.commercial,
                        commercial="yes" if m.licence.startswith("Apache") else "check",
                        compat={"level": "ok", "note": m.verified_here} if ready and m.verified_here else
                        compatibility(None, hw, gpu_gb=m.vram_min_gb), page="#/realvideo"))
    return out


def _sound_rows(settings: Settings, hw: dict) -> list[dict]:
    from .sound import models as sm

    st = sm.status(settings)
    vram = {"ace-step": 8.0, "latentsync": 18.0}  # as stated on the model cards (app/sound/models.py)
    out = []
    for key, category in (("music", "sound"), ("lipsync", "lipsync")):
        for r in st[key]:
            if r["key"] == "none":
                continue
            out.append(_row(id=f"sound:{r['key']}", name=r["name"], category=category, engine="Sound Director", installed=r["ready"],
                            health="ready" if r["ready"] else "not_installed", reason=r["why_not"], vram_gb=vram.get(r["key"]), license=r["licence"],
                            commercial={True: "yes", False: "no"}.get(r["commercial"], "conditional"), default=["sound"] if r["selected"] else [],
                            compat=compatibility(None, hw, gpu_gb=vram.get(r["key"])) if r["needs_gpu"] else {"level": "ok", "note": "Runs on the CPU."},
                            page="#/movies"))
    return out


def listing(settings: Settings) -> dict:
    from .heavy import holder

    hw = machine(settings)
    rows: list[dict] = []
    errors: list[str] = []
    for part in (_ollama_rows, _speech_rows, _visual_rows, _sound_rows):
        try:
            rows += part(settings, hw)
        except Exception as e:  # noqa: BLE001 - one broken provider must not hide the others
            errors.append(f"{part.__name__.strip('_')}: {type(e).__name__}: {str(e)[:160]}")
    return {"machine": hw, "profile": hardware.profile(settings), "models": rows, "downloads": downloads(), "busy_with": holder(settings) or None,
            "ollama": {"reachable": ollama.status(settings)["reachable"]}, "errors": errors}
