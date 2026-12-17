"""Windows-only MuseTalk bridge. Run with data/musetalk/runtime/Scripts/python.exe."""
import importlib.util
import os
import re
import subprocess
import sys
import time
import wave
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "data"
QUEUE = DATA / "lipsync"
MODELS = DATA / "musetalk" / "verified"
UNET = MODELS / "TMElyralab/MuseTalk/musetalkV15"
VAE = MODELS / "stabilityai/sd-vae-ft-mse"
WHISPER = MODELS / "openai/whisper-tiny"


def ready() -> bool:
    files = [UNET / "unet.pth", UNET / "musetalk.json", VAE / "diffusion_pytorch_model.safetensors",
             VAE / "config.json", WHISPER / "config.json", WHISPER / "preprocessor_config.json", WHISPER / "model.safetensors"]
    return all(p.is_file() for p in files) and all(importlib.util.find_spec(m) for m in ("cv2", "torch", "diffusers", "transformers"))


def infer(d: Path) -> None:
    import cv2
    import numpy as np
    import torch
    from diffusers import AutoencoderKL, UNet2DConditionModel
    from transformers import WhisperFeatureExtractor, WhisperModel

    if not torch.cuda.is_available():
        raise RuntimeError("CUDA unavailable")
    torch.set_num_threads(4)
    with wave.open(str(d / "voice.wav")) as f:
        audio = np.frombuffer(f.readframes(160000), dtype="<i2").astype(np.float32) / 32768
    count = len(audio) // 640
    if count < 2:
        raise ValueError("Voice too short")
    # Whisper produces two feature steps per video frame. Include two frames of context on either side.
    extractor = WhisperFeatureExtractor.from_pretrained(WHISPER, local_files_only=True)
    speech = extractor(audio, sampling_rate=16000, return_tensors="pt").input_features
    encoder = WhisperModel.from_pretrained(WHISPER, local_files_only=True).encoder.eval()
    features = torch.stack(encoder(speech, output_hidden_states=True).hidden_states, dim=2)[:, :count * 2]
    features = torch.nn.functional.pad(features, (0, 0, 0, 0, 4, 4))
    del encoder
    angles = torch.arange(50)[:, None] * torch.exp(torch.arange(0, 384, 2) * (-np.log(10000) / 384))
    position = torch.stack((angles.sin(), angles.cos()), dim=-1).flatten(1)
    detector = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    cap = cv2.VideoCapture(str(d / "input.mp4"))
    vae = AutoencoderKL.from_pretrained(VAE, local_files_only=True).eval().half().cuda()
    boxes, latents = [], []
    box = None
    for _ in range(count):
        ok, frame = cap.read()
        if not ok:
            break
        faces = detector.detectMultiScale(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), 1.1, 6, minSize=(64, 64))
        if len(faces) != 1:
            raise ValueError("Use one clearly visible front-facing speaker")
        box = faces[0] if box is None else 0.65 * box + 0.35 * faces[0]
        x, y, w, h = map(int, box)
        bottom = min(frame.shape[0], y + int(h * 1.1))
        boxes.append((x, y, x + w, bottom))
        crop = cv2.resize(frame[y:bottom, x:x+w], (256, 256))
        tensor = torch.from_numpy(crop[:, :, ::-1].copy()).permute(2, 0, 1).cuda().half() / 127.5 - 1
        masked = tensor.clone()
        masked[:, 128:] = -1
        z = vae.encode(torch.stack([masked, tensor])).latent_dist.mode() * vae.config.scaling_factor
        latents.append(z.reshape(1, 8, 32, 32).cpu())
    cap.release()
    if not boxes:
        raise ValueError("No video frames")
    # Keep only one large network on the GPU at a time.
    vae.cpu()
    torch.cuda.empty_cache()
    with torch.device("meta"):
        net = UNet2DConditionModel.from_config(UNet2DConditionModel.load_config(UNET / "musetalk.json"))
    weights = torch.load(UNET / "unet.pth", map_location="cpu", weights_only=True, mmap=True)
    net.load_state_dict(weights, assign=True)
    del weights
    net.eval().half().cuda()
    step = torch.tensor([0], device="cuda")
    for i, latent in enumerate(latents):
        context = features[:, i*2:i*2+10].reshape(1, 50, 384) + position
        latents[i] = net(latent.cuda(), step, encoder_hidden_states=context.half().cuda()).sample.cpu()
    del net
    torch.cuda.empty_cache()
    vae.cuda()
    mask = np.zeros((256, 256), np.float32)
    cv2.ellipse(mask, (128, 172), (74, 47), 0, 0, 360, 1, -1)
    mask = cv2.GaussianBlur(mask, (41, 41), 10)
    cap = cv2.VideoCapture(str(d / "input.mp4"))
    width, height = int(cap.get(3)), int(cap.get(4))
    command = ["ffmpeg", "-v", "error", "-nostdin", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{width}x{height}",
               "-r", "25", "-i", "-", "-i", str(d / "voice.wav"), "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
               "-shortest", "-movflags", "+faststart", str(d / "preview.mp4")]
    with subprocess.Popen(command, stdin=subprocess.PIPE) as mux:
        for latent, (x, y, right, bottom) in zip(latents, boxes):
            ok, frame = cap.read()
            if not ok:
                raise ValueError("Incomplete input")
            patch = vae.decode(latent.cuda() / vae.config.scaling_factor).sample[0]
            rgb = ((patch.float() + 1) * 127.5).clamp(0, 255).byte().permute(1, 2, 0).cpu().numpy()
            size = (right-x, bottom-y)
            alpha = cv2.resize(mask, size)[:, :, None]
            roi = frame[y:bottom, x:right]
            roi[:] = roi * (1-alpha) + cv2.resize(rgb[:, :, ::-1], size) * alpha
            mux.stdin.write(frame.tobytes())
    cap.release()
    if mux.returncode:
        raise RuntimeError("Mux failed")
    (d / "preview.mp4").replace(d / "result.mp4")
    print("Frames", len(boxes), "peak allocated MiB", torch.cuda.max_memory_allocated() // 2**20)


def serve() -> None:
    import msvcrt

    QUEUE.mkdir(exist_ok=True)
    with (QUEUE / "host.lock").open("wb") as lock:
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        while ready():
            (QUEUE / "heartbeat").touch()
            for req in QUEUE.glob("*/request"):
                d = req.parent
                if not re.fullmatch("[a-f0-9]{32}", d.name) or d.resolve().parent != QUEUE.resolve():
                    continue
                if time.time() - req.stat().st_mtime > 30:
                    continue
                try:
                    req.rename(d / "claimed")
                except OSError:
                    continue
                with subprocess.Popen([sys.executable, "-I", __file__, d.name]) as child:
                    start = time.monotonic()
                    while child.poll() is None:
                        (QUEUE / "heartbeat").touch()
                        if time.monotonic() - start > 840:
                            child.kill()
                        time.sleep(1)
                    if child.returncode:
                        (d / "failed").touch()
            time.sleep(2)


if __name__ == "__main__":
    os.environ["HF_HUB_OFFLINE"] = "1"
    if len(sys.argv) == 2 and re.fullmatch("[a-f0-9]{32}", sys.argv[1]):
        import torch

        with torch.inference_mode():
            infer(QUEUE / sys.argv[1])
    elif ready():
        serve()
    else:
        sys.exit("MuseTalk installation incomplete")
