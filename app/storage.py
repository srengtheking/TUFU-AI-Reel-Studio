"""Storage management: per-category usage and budgets, a free-space guard that pauses heavy jobs, and a safe cleanup
that only touches temporary files and caches.

Budgets (GB, ``STORAGE_BUDGET_<CATEGORY>_GB``) are soft limits shown on the Hardware page; the hard rule is
``MIN_FREE_DISK_GB`` (default 30): below it, new render/AI jobs pause and resume by themselves once space is back.
Cleanup never deletes finished videos, approved or published content, uploads, character references, backups or models.
"""

from __future__ import annotations

import os
import shutil
import time
from pathlib import Path

from .config import Settings
from .videogen import QuotaPaused

# category -> (folders under DATA_DIR, default budget GB, safe to clean automatically)
CATEGORIES: dict[str, tuple[tuple[str, ...], float, bool]] = {
    "models": (("models",), 35, False),
    "projects": (("jobs", "movies", "realvideo", "sound", "voiceclean", "tutorials", "dubbing", "faces"), 35, False),
    "assets": (("assets", "characters"), 10, False),
    "cache": (("cache", "tmp", "scene_cache"), 15, True),
    "backups": (("backups",), 10, False),
    "tests": (("regress", "bench", "sound-acceptance"), 5, False),
}
HEAVY_KINDS = {
    "anime_dub",
    "anime_auto",
    "dub_voices",
    "dub_cast",
    "episode_cut",
    "episode_look",
    "anime_voices",
    "story",
    "long",
    "auto",
    "reels",
    "import",
    "movie",
    "visuals",
    "aiimage",
    "aivideo",
    "revision",
    "scene_render",
    "sound_design",
    "movie_render",
    "character_refs",
    "storyboard",
    "movie_qc",
    "movie_promo",
    "real_video",
    "voice_clean",
    "voice_clone_compare",
    "voice_auto_clone",
}
PAUSE_S = 15 * 60

_cache: tuple[float, dict] | None = None


class StoragePaused(QuotaPaused):
    """Too little free disk space: the job waits and is retried automatically."""

    kind = "disk"


def budget(category: str) -> float:
    default = CATEGORIES[category][1]
    try:
        return float(os.getenv(f"STORAGE_BUDGET_{category.upper()}_GB") or default)
    except ValueError:
        return default


def _size(p: Path) -> int:
    """Bytes below ``p``. A file with several hard links (shared model weights) counts once; symlinks count as links."""
    total = 0
    seen: set[tuple[int, int]] = set()
    try:
        if p.is_file():
            return p.stat().st_size
        for root, _dirs, files in os.walk(p):
            for f in files:
                try:
                    st = os.lstat(os.path.join(root, f))
                    if st.st_nlink > 1:
                        if (st.st_dev, st.st_ino) in seen:
                            continue
                        seen.add((st.st_dev, st.st_ino))
                    total += st.st_size
                except OSError:
                    pass
    except OSError:
        pass
    return total


def _elsewhere(settings: Settings) -> list[dict]:
    """Docker's disk and the model folders outside the data folder, as measured by the last Windows snapshot."""
    from . import hardware

    host = hardware.host_snapshot(settings)
    if not host.get("available"):
        return []
    disk = (host.get("docker") or {}).get("disk")
    return ([{"id": "docker"} | disk] if disk else []) + [x for x in host.get("stores") or [] if isinstance(x, dict)]


def usage(settings: Settings, max_age: float = 120) -> dict:
    """Bytes per category (cached for ``max_age`` seconds; walking model folders takes a moment)."""
    global _cache
    if (
        _cache
        and time.monotonic() - _cache[0] < max_age
        and _cache[1].get("path") == str(settings.data_dir)
    ):
        return _cache[1]
    cats = {}
    for name, (dirs, _b, cleanable) in CATEGORIES.items():
        used = sum(_size(settings.data_dir / d) for d in dirs)
        bud = budget(name)
        cats[name] = {
            "used_gb": round(used / 1024**3, 2),
            "budget_gb": bud,
            "over": used / 1024**3 > bud,
            "cleanable": cleanable,
        }
    du = shutil.disk_usage(settings.data_dir)
    out = {
        "path": str(settings.data_dir),
        "categories": cats,
        "free_gb": round(du.free / 1024**3, 1),
        "total_gb": round(du.total / 1024**3, 1),
        "min_free_gb": settings.min_free_disk_gb,
        "low": du.free / 1024**3 < settings.min_free_disk_gb,
        "measured_at": time.time(),
        "elsewhere": _elsewhere(settings),
    }
    _cache = (time.monotonic(), out)
    return out


def free_gb(settings: Settings) -> float:
    return shutil.disk_usage(settings.data_dir).free / 1024**3


def guard(settings: Settings, what: str) -> None:
    """Pause heavy work when free space is below MIN_FREE_DISK_GB (raises StoragePaused)."""
    free = free_gb(settings)
    if free < settings.min_free_disk_gb:
        raise StoragePaused(
            f"only {free:.1f} GB free on the data drive (minimum {settings.min_free_disk_gb} GB) before '{what}'. "
            "Free some space (Hardware page → Storage → Clean temporary files, or move old projects); "
            "the job resumes by itself.",
            time.time() + PAUSE_S,
        )


def cleanup(
    settings: Settings,
    dry_run: bool = True,
    tmp_hours: float = 24,
    cache_days: float = 14,
) -> dict:
    """Delete only temporary files older than ``tmp_hours`` and cache files older than ``cache_days``."""
    now = time.time()
    rules = [
        (settings.data_dir / "tmp", tmp_hours * 3600),
        (settings.data_dir / "cache", cache_days * 86400),
        (settings.data_dir / "scene_cache", cache_days * 86400),
    ]
    files, freed = [], 0
    for base, age in rules:
        if not base.is_dir():
            continue
        for root, _dirs, names in os.walk(base):
            for n in names:
                p = Path(root) / n
                try:
                    st = p.lstat()
                except OSError:
                    continue
                if now - st.st_mtime < age or p.suffix in (".lock", ".alive"):
                    continue
                files.append(str(p.relative_to(settings.data_dir)))
                freed += st.st_size
                if not dry_run:
                    try:
                        p.unlink()
                    except OSError:
                        pass
    global _cache
    if not dry_run:
        _cache = None
    return {
        "dry_run": dry_run,
        "files": len(files),
        "freed_mb": round(freed / 1024**2, 1),
        "sample": files[:20],
    }
