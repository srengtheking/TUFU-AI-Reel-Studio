# Optional AI Voice Cleaner service: Demucs (music/voice separation), Silero VAD (speech detection),
# DeepFilterNet3 (noise removal, standalone binary). Owner-approved downloads (2026-12-08). CPU by default; the GPU
# compose file builds it with CUDA PyTorch. The first lines match services/voxcpm so the PyTorch layers are shared.
FROM python:3.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 HF_HUB_DISABLE_TELEMETRY=1
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg libsndfile1 && rm -rf /var/lib/apt/lists/*
ARG TORCH_VERSION=2.9.1
# cpu (default) or e.g. https://download.pytorch.org/whl/cu128 for NVIDIA (compose.gpu.yaml sets it)
ARG TORCH_INDEX=https://download.pytorch.org/whl/cpu
ARG VOXCPM_VERSION=
RUN python -m pip install --upgrade "pip==26.3" \
 && pip install --index-url ${TORCH_INDEX} "torch==${TORCH_VERSION}" "torchaudio==${TORCH_VERSION}"
# MIT: demucs, silero-vad. Versions checked for Python 3.12 before installing (pip download, 2026-12-08).
RUN pip install --extra-index-url https://download.pytorch.org/whl/cpu "demucs==4.1.0" "silero-vad==6.3" "soundfile==0.13.*" \
    "librosa==0.11.*" "fastapi==0.115.*" "uvicorn==0.34.*" psutil
# Apache-2.0 speaker embeddings (ECAPA-TDNN). 1.1.2 checked with torch 2.9.1 / Python 3.12 (pip --dry-run: adds only
# HyperPyYAML, ruamel.yaml, sentencepiece). Model ~85 MB downloads once into HF_HOME (approved 2026-12-08).
RUN pip install "speechbrain==1.1.2"
# Apache-2.0. Used only to rebuild the IEMOCAP emotion model's wav2vec2 encoder from its checkpoint; 5.27.0 keeps the
# installed huggingface_hub (4.x would downgrade it). Checked with pip --dry-run 2026-12-08.
RUN pip install "transformers==5.27.0"
# DeepFilterNet3 standalone binary (MIT/Apache-2.0); its Python package has no Python 3.12 wheel.
ARG DEEPFILTER_URL=https://github.com/Rikorose/DeepFilterNet/releases/download/v0.5.6/deep-filter-0.5.6-x86_64-unknown-linux-musl
ADD ${DEEPFILTER_URL} /usr/local/bin/deep-filter
RUN chmod 755 /usr/local/bin/deep-filter && /usr/local/bin/deep-filter --version
RUN useradd -m -u 1000 tts
WORKDIR /svc
COPY server.py /svc/
USER tts
EXPOSE 8120
CMD ["python", "-m", "uvicorn", "server:app", "--host", "0.0.0.0", "--port", "8120"]
