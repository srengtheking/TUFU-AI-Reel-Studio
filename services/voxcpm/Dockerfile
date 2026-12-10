# Optional VoxCPM2 TTS service (official OpenBMB `voxcpm` package, CPU build of PyTorch).
# Model weights are NOT baked in: they live in ./data/models (download is opt-in, ~5 GB).
FROM python:3.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 HF_HUB_DISABLE_TELEMETRY=1
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg libsndfile1 && rm -rf /var/lib/apt/lists/*
ARG TORCH_VERSION=2.9.1
# cpu (default) or e.g. https://download.pytorch.org/whl/cu128 for NVIDIA (compose.gpu.yaml sets it)
ARG TORCH_INDEX=https://download.pytorch.org/whl/cpu
ARG VOXCPM_VERSION=
RUN python -m pip install --upgrade "pip==26.3" \
 && pip install --index-url ${TORCH_INDEX} "torch==${TORCH_VERSION}" "torchaudio==${TORCH_VERSION}"
RUN pip install --extra-index-url https://download.pytorch.org/whl/cpu "voxcpm${VOXCPM_VERSION:+==${VOXCPM_VERSION}}" "fastapi==0.115.*" "uvicorn==0.34.*" psutil
RUN useradd -m -u 1000 tts
WORKDIR /svc
COPY server.py lowmem.py /svc/
USER tts
EXPOSE 8100
CMD ["python", "-m", "uvicorn", "server:app", "--host", "0.0.0.0", "--port", "8100"]
