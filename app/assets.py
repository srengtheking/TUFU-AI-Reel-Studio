"""Media library ingest: validate, store under a generated id, create render copies and thumbnails."""

from __future__ import annotations

import asyncio
import hashlib
import shutil
import subprocess
import uuid
from pathlib import Path

from fastapi import UploadFile

from .config import Settings
from .media.ffmpeg import FFmpegError, run
from .repository import AssetRepo
from .validation import UploadError, ValidatedFile, save_upload, store_validated, validate_file


def disk_usage_bytes(settings: Settings) -> int:
    total = 0
    for p in settings.data_dir.rglob("*"):
        try:
            if p.is_file():
                total += p.stat().st_size
        except OSError:
            continue
    return total


def check_quota(settings: Settings, incoming: int = 0) -> None:
    quota = settings.disk_quota_gb * 1024**3
    if disk_usage_bytes(settings) + incoming > quota:
        raise UploadError(
            f"Disk quota of {settings.disk_quota_gb} GB reached. Delete old projects or assets.",
            507,
        )
    free = shutil.disk_usage(settings.data_dir).free
    if free < 1024**3:
        raise UploadError("Less than 1 GB of free disk space left", 507)


def _prepare_upload(tmp: Path, size: int, sha: str, settings: Settings, expect: set[str] | None) -> ValidatedFile:
    vf = validate_file(tmp, size, sha, settings, expect)
    if vf.ext != ".ts":
        return vf
    # Only replace the generated upload scratch file. Preserve every audio track.
    out = tmp.with_suffix(".mp4")
    try:
        run(["-protocol_whitelist", "file", "-f", "mpegts", "-i", tmp, "-map", "0:v:0", "-map", "0:a?",
             "-c", "copy", "-movflags", "+faststart", out], timeout=300)
        length = out.stat().st_size
        if length > settings.max_upload_mb * 1024 * 1024:
            raise UploadError("Converted video exceeds the upload limit", 413)
        with out.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        result = validate_file(out, length, digest, settings, {"video"})
        if abs(result.duration - vf.duration) > max(2, vf.duration * 0.01) or result.has_audio != vf.has_audio:
            raise UploadError("Incomplete transport stream conversion")
        out.replace(tmp)
        result.path = tmp
        return result
    except FFmpegError as exc:
        raise UploadError("Cannot copy this transport stream into MP4. Choose an H.264/AAC video.") from exc
    finally:
        out.unlink(missing_ok=True)


async def ingest(
    upload: UploadFile,
    settings: Settings,
    *,
    expect: set[str] | None = None,
    source: str = "user-upload",
    license: str = "user-owned",
) -> dict:
    tmp, size, sha = await save_upload(upload, settings)
    try:
        vf = await asyncio.to_thread(_prepare_upload, tmp, size, sha, settings, expect)
        aid = uuid.uuid4().hex
        dest = store_validated(vf, aid, settings)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    try:
        make_derivatives(vf.kind, dest)
    except Exception:  # noqa: BLE001 - derivatives are optional conveniences
        pass
    return AssetRepo(settings).add(
        {
            "id": aid,
            "kind": vf.kind,
            "filename": dest.name,
            "original_name": Path(upload.filename or "upload").name[:200],
            "mime": vf.mime,
            "bytes": vf.bytes,
            "width": vf.width,
            "height": vf.height,
            "duration": vf.duration,
            "has_audio": int(vf.has_audio),
            "source": (source or "user-upload")[:300],
            "license": (license or "user-owned")[:300],
            "sha256": vf.sha256,
        }
    )


def ingest_file(
    path: Path,
    settings: Settings,
    *,
    original_name: str,
    source: str,
    license: str,
    origin: str = "",
    attribution: str = "",
    tags: str = "",
    expect: set[str] | None = None,
) -> dict:
    """Validate and store a file produced by the app (stock download, AI image, generated music).

    ``path`` is moved into the asset store on success and deleted on failure.
    """
    h = hashlib.sha256()
    size = 0
    try:
        with path.open("rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
                size += len(chunk)
        if size == 0:
            raise UploadError(f"'{original_name}' is empty")
        if size > settings.max_upload_mb * 1024 * 1024:
            raise UploadError(
                f"'{original_name}' exceeds {settings.max_upload_mb} MB", 413
            )
        vf = validate_file(path, size, h.hexdigest(), settings, expect)
        aid = uuid.uuid4().hex
        dest = store_validated(vf, aid, settings)
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    try:
        make_derivatives(vf.kind, dest)
    except Exception:  # noqa: BLE001
        pass
    return AssetRepo(settings).add(
        {
            "id": aid,
            "kind": vf.kind,
            "filename": dest.name,
            "original_name": original_name[:200],
            "mime": vf.mime,
            "bytes": vf.bytes,
            "width": vf.width,
            "height": vf.height,
            "duration": vf.duration,
            "has_audio": int(vf.has_audio),
            "source": source[:300],
            "license": license[:300],
            "sha256": vf.sha256,
            "origin": origin[:200],
            "attribution": attribution[:600],
            "tags": tags[:300],
        }
    )


def make_derivatives(kind: str, original: Path) -> None:
    d = original.parent
    if kind == "image":
        from PIL import Image, ImageOps

        with Image.open(original) as im:
            im = ImageOps.exif_transpose(im).convert("RGB")
            im.thumbnail((4096, 4096))
            im.save(d / "render.jpg", quality=93)
            im.thumbnail((360, 360))
            im.save(d / "thumb.jpg", quality=82)
    elif kind == "video":
        subprocess.run(
            [
                "ffmpeg",
                "-hide_banner",
                "-loglevel",
                "error",
                "-y",
                "-ss",
                "1",
                "-i",
                str(original),
                "-frames:v",
                "1",
                "-vf",
                "scale=360:360:force_original_aspect_ratio=decrease",
                str(d / "thumb.jpg"),
            ],
            capture_output=True,
            timeout=60,
        )
        if not (d / "thumb.jpg").exists():
            subprocess.run(
                [
                    "ffmpeg",
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-y",
                    "-i",
                    str(original),
                    "-frames:v",
                    "1",
                    "-vf",
                    "scale=360:360:force_original_aspect_ratio=decrease",
                    str(d / "thumb.jpg"),
                ],
                capture_output=True,
                timeout=60,
            )


def delete_asset_files(settings: Settings, aid: str) -> None:
    target = (settings.assets_dir / aid).resolve()
    if target.parent == settings.assets_dir.resolve():
        shutil.rmtree(target, ignore_errors=True)
