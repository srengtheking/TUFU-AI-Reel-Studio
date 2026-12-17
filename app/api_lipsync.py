"""Short single-speaker dubbing previews. Only normalized inputs cross the host bridge."""
import shutil
import subprocess
import time
import uuid
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, HTTPException, UploadFile
from fastapi.responses import FileResponse

from .config import get_settings
from .heavy import heavy
from .providers import ProviderError

router = APIRouter(prefix="/api/lipsync")
MAX_SECONDS = 10


def root() -> Path:
    return get_settings().data_dir / "lipsync"


def online() -> bool:
    try:
        return abs(time.time() - (root() / "heartbeat").stat().st_mtime) < 20
    except OSError:
        return False


def folder(key: str) -> Path:
    if len(key) != 32 or any(c not in "0123456789abcdef" for c in key) or not (root() / key / "state").is_file():
        raise HTTPException(404, "Unknown preview")
    return root() / key


@router.get("")
def availability() -> dict:
    return {"online": online(), "max_seconds": MAX_SECONDS, "automatic": (root() / "automatic").is_file()}


@router.put("/automatic")
def automatic(enabled: bool) -> dict:
    flag = root() / "automatic"
    if enabled:
        if not online():
            raise HTTPException(503, "MuseTalk helper offline")
        flag.touch()
    else:
        flag.unlink(missing_ok=True)
    return availability()


def sync_scene(video: Path, audio: Path, target: Path) -> None:
    """Use the shared bridge before captions. Inputs belong to the render cache."""
    if not online():
        raise ProviderError("MuseTalk is offline. Start the Windows helper or turn off automatic lip sync.")
    d = root() / uuid.uuid4().hex
    d.mkdir()
    try:
        shutil.copyfile(video, d / "video")
        shutil.copyfile(audio, d / "audio")
        render(d)
        if not (d / "result.mp4").is_file():
            raise ProviderError("MuseTalk failed. Check the face and GPU or turn off automatic lip sync.")
        shutil.copyfile(d / "result.mp4", target)
    finally:
        shutil.rmtree(d, ignore_errors=True)


def save(upload: UploadFile, dest: Path, limit: int) -> None:
    with dest.open("xb") as out:
        while chunk := upload.file.read(1024 * 1024):
            if out.tell() + len(chunk) > limit * 1024 * 1024:
                raise HTTPException(413, f"Upload exceeds {limit} MB")
            out.write(chunk)
        if not out.tell():
            raise HTTPException(422, "Empty upload")


def convert(src: Path, dest: Path, args: list[str]) -> None:
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-xerror", "-protocol_whitelist", "file", "-format_whitelist",
                    "mov,matroska,webm,wav,mp3,flac,ogg,aac", "-i", str(src), "-map_metadata", "-1", "-t", str(MAX_SECONDS),
                    *args, str(dest)], check=True, capture_output=True, timeout=90)
    if dest.stat().st_size < 256:
        raise ValueError("Empty stream")


def render(d: Path) -> None:
    state = d / "state"
    try:
        convert(d / "video", d / "input.mp4", ["-map", "0:V:0", "-an", "-vf",
                "fps=25,scale=720:720:force_original_aspect_ratio=decrease:force_divisible_by=2,setsar=1", "-pix_fmt", "yuv420p", "-c:v", "libx264"])
        convert(d / "audio", d / "voice.wav", ["-map", "0:a:0", "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le"])
        state.write_text("waiting")
        with heavy(get_settings(), "Lip sync", uses="musetalk"):
            if not online():
                raise TimeoutError
            state.write_text("running")
            (d / "request").touch()
            deadline = time.monotonic() + 900
            while time.monotonic() < deadline and online():
                if (d / "result.mp4").is_file():
                    state.write_text("done")
                    return
                if (d / "failed").exists():
                    state.write_text("failed")
                    return
                time.sleep(1)
            raise TimeoutError
    except (subprocess.SubprocessError, ValueError):
        state.write_text("invalid")
    except Exception:
        state.write_text("failed")
    finally:
        for name in ("video", "audio", "request", "input.mp4", "voice.wav", "preview.mp4"):
            (d / name).unlink(missing_ok=True)


@router.post("", status_code=202)
def submit(video: UploadFile, audio: UploadFile, tasks: BackgroundTasks) -> dict:
    if not online():
        raise HTTPException(503, "MuseTalk helper offline")
    d = root() / uuid.uuid4().hex
    d.mkdir()
    try:
        save(video, d / "video", 100)
        save(audio, d / "audio", 20)
        (d / "state").write_text("preparing")
        tasks.add_task(render, d)
    except Exception:
        shutil.rmtree(d)
        raise
    return {"id": d.name}


@router.get("/{key}")
def progress(key: str) -> dict:
    state = folder(key) / "state"
    status = state.read_text() or "preparing"
    if status in ("preparing", "waiting", "running") and time.time() - state.stat().st_mtime > 1200:
        status = "failed"
    return {"status": status}


@router.get("/{key}/video")
def result(key: str) -> FileResponse:
    path = folder(key) / "result.mp4"
    if not path.is_file():
        raise HTTPException(404, "No preview")
    return FileResponse(path, media_type="video/mp4")
