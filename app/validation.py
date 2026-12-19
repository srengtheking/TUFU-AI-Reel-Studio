"""Upload validation: magic-byte sniffing, ffprobe/Pillow verification and limits."""

from __future__ import annotations

import hashlib
import shutil
import uuid
from dataclasses import dataclass
from pathlib import Path

from fastapi import UploadFile

from .config import Settings
from .media.ffmpeg import FFmpegError, media_info

IMAGE_EXT = {"jpeg": ".jpg", "png": ".png", "webp": ".webp"}
VIDEO_EXT = {"mp4": ".mp4", "matroska": ".mkv", "avi": ".avi", "mpegts": ".ts"}
AUDIO_EXT = {
    "mp3": ".mp3",
    "wav": ".wav",
    "m4a": ".m4a",
    "ogg": ".ogg",
    "flac": ".flac",
    "aac": ".aac",
}


class UploadError(ValueError):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def sniff(head: bytes) -> tuple[str, str] | None:
    """Return (family, subtype) from file signature, or None if unsupported."""
    if head[:3] == b"\xff\xd8\xff":
        return "image", "jpeg"
    if head[:8] == b"\x89PNG\r\n\x1a\n":
        return "image", "png"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image", "webp"
    if head[:4] == b"RIFF" and head[8:12] == b"WAVE":
        return "audio", "wav"
    if head[:4] == b"RIFF" and head[8:12] == b"AVI ":
        return "video", "avi"
    if head[4:8] == b"ftyp":
        brand = head[8:12]
        if brand in (b"M4A ", b"M4B "):
            return "audio", "m4a"
        return "container", "mp4"  # mp4/mov/m4a: decided by ffprobe streams
    if head[:4] == b"\x1aE\xdf\xa3":
        return "container", "matroska"
    # A transport stream has a sync byte every 188 bytes, even when named .mp4.
    if len(head) >= 5 * 188 and all(head[i * 188] == 0x47 for i in range(5)):
        return "video", "mpegts"
    if head[:3] == b"ID3" or (
        len(head) > 1
        and head[0] == 0xFF
        and (head[1] & 0xE0) == 0xE0
        and (head[1] & 0x06) != 0
    ):
        return "audio", "mp3"
    if head[:4] == b"OggS":
        return "audio", "ogg"
    if head[:4] == b"fLaC":
        return "audio", "flac"
    if len(head) > 1 and head[0] == 0xFF and head[1] in (0xF1, 0xF9):
        return "audio", "aac"
    return None


@dataclass
class ValidatedFile:
    kind: str  # image | video | audio
    path: Path
    ext: str
    mime: str
    bytes: int
    width: int | None
    height: int | None
    duration: float | None
    has_audio: bool
    sha256: str


async def save_upload(
    upload: UploadFile, settings: Settings, max_bytes: int | None = None
) -> tuple[Path, int, str]:
    """Stream an upload to a generated temp path, enforcing a byte limit."""
    limit = max_bytes or settings.max_upload_mb * 1024 * 1024
    tmp = settings.tmp_dir / f"up-{uuid.uuid4().hex}"
    size = 0
    h = hashlib.sha256()
    try:
        with tmp.open("wb") as out:
            while chunk := await upload.read(1024 * 1024):
                size += len(chunk)
                if size > limit:
                    raise UploadError(
                        f"'{upload.filename}' exceeds the {limit // (1024 * 1024)} MB limit",
                        413,
                    )
                h.update(chunk)
                out.write(chunk)
        if size == 0:
            raise UploadError(f"'{upload.filename}' is empty")
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return tmp, size, h.hexdigest()


def validate_file(
    path: Path, size: int, sha: str, settings: Settings, expect: set[str] | None = None
) -> ValidatedFile:
    with path.open("rb") as f:
        head = f.read(5 * 188)
    sig = sniff(head)
    if not sig:
        raise UploadError(
            "Unsupported or unrecognised file type (allowed: JPG, PNG, WEBP, MP4, TS, MOV, MKV, WEBM, AVI, MP3, WAV, M4A, AAC, OGG, FLAC)"
        )
    family, sub = sig
    if family == "image":
        return _validate_image(path, sub, size, sha, settings, expect)
    try:
        info = media_info(path)
    except (FFmpegError, ValueError) as e:
        raise UploadError(f"File is corrupt or unreadable: {str(e)[:200]}") from e
    if family == "container":
        family = (
            "video"
            if info.has_video and (info.frames is None or info.frames > 1)
            else "audio" if info.has_audio else "invalid"
        )
    if family == "video":
        if sub == "mpegts" and info.format_name != "mpegts":
            raise UploadError("Invalid MPEG transport stream")
        if not info.has_video:
            raise UploadError("Video file contains no video stream")
        if info.duration <= 0.2:
            raise UploadError("Video is too short or has no duration")
        if info.duration > settings.max_video_seconds:
            raise UploadError(
                f"Video is longer than the {settings.max_video_seconds // 60} minute limit"
            )
        w, h = info.display_size
        if not w or not h or w > 8192 or h > 8192:
            raise UploadError("Unsupported video dimensions")
        kind, ext = "video", VIDEO_EXT.get(sub, ".mp4")
        if sub == "matroska" and "webm" in info.format_name:
            ext = ".webm"
        mime = "video/webm" if ext == ".webm" else f"video/{ext[1:]}"
        if sub == "mpegts":
            mime = "video/mp2t"
        width, height = w, h
    elif family == "audio":
        if not info.has_audio:
            raise UploadError("Audio file contains no audio stream")
        if info.duration <= 0.1 or info.duration > settings.max_audio_seconds:
            raise UploadError("Audio duration is out of range")
        kind = "audio"
        ext = AUDIO_EXT.get(sub, ".m4a" if sub == "mp4" else ".mka")
        mime = f"audio/{ext[1:]}"
        width = height = None
    else:
        raise UploadError("File has no usable audio or video streams")
    if expect and kind not in expect:
        raise UploadError(f"Expected {' or '.join(sorted(expect))} but got {kind}")
    return ValidatedFile(
        kind,
        path,
        ext,
        mime,
        size,
        width,
        height,
        round(info.duration, 3),
        info.has_audio,
        sha,
    )


def _validate_image(
    path: Path,
    sub: str,
    size: int,
    sha: str,
    settings: Settings,
    expect: set[str] | None,
) -> ValidatedFile:
    if expect and "image" not in expect:
        raise UploadError(f"Expected {' or '.join(sorted(expect))} but got image")
    from PIL import Image, ImageOps

    Image.MAX_IMAGE_PIXELS = settings.max_image_pixels
    try:
        with Image.open(path) as im:
            im.verify()
        with Image.open(path) as im:
            im.load()
            im = ImageOps.exif_transpose(im)
            w, h = im.size
    except Image.DecompressionBombError as e:
        raise UploadError("Image has too many pixels") from e
    except Exception as e:  # noqa: BLE001 - Pillow raises many types for corrupt files
        raise UploadError(f"Image is corrupt or unreadable: {str(e)[:200]}") from e
    if w < 16 or h < 16 or w * h > settings.max_image_pixels:
        raise UploadError("Image dimensions out of range (16px minimum, 50 MP maximum)")
    return ValidatedFile(
        "image", path, IMAGE_EXT[sub], f"image/{sub}", size, w, h, None, False, sha
    )


def store_validated(vf: ValidatedFile, asset_id: str, settings: Settings) -> Path:
    dest_dir = settings.assets_dir / asset_id
    dest_dir.mkdir(parents=True, exist_ok=False)
    dest = dest_dir / f"original{vf.ext}"
    shutil.move(str(vf.path), dest)
    return dest
