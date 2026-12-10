# syntax=docker/dockerfile:1
FROM node:22-bookworm-slim AS ui
WORKDIR /ui
COPY frontend/package.json frontend/package-lock.json* ./
RUN npm ci --no-audit --no-fund || npm install --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim-bookworm
ARG INSTALL_ML=false
# NVIDIA only (compose.gpu.yaml): CUDA 12 cuBLAS + cuDNN 9 wheels so faster-whisper can use the GPU (~1.5 GB).
ARG INSTALL_CUDA_LIBS=false
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 DATA_DIR=/data PYTHONPATH=/studio/backend
RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg fonts-noto-core fonts-noto-cjk fontconfig libgl1 libglib2.0-0 \
 && rm -rf /var/lib/apt/lists/* && fc-cache -f
WORKDIR /studio
COPY requirements.txt requirements-ml.txt ./
RUN python -m pip install --upgrade "pip==26.3" \
 && pip install -r requirements.txt \
 && if [ "$INSTALL_ML" = "true" ]; then pip install -r requirements-ml.txt; fi  && if [ "$INSTALL_CUDA_LIBS" = "true" ]; then pip install "nvidia-cublas-cu12==12.*" "nvidia-cudnn-cu12==9.*"; fi
# harmless when the CUDA wheels are absent
ENV LD_LIBRARY_PATH=/usr/local/lib/python3.12/site-packages/nvidia/cublas/lib:/usr/local/lib/python3.12/site-packages/nvidia/cudnn/lib
COPY backend/app ./backend/app
COPY --from=ui /ui/dist ./frontend/dist
RUN useradd --create-home --uid 1000 studio && mkdir -p /data && chown studio:studio /data
USER studio
EXPOSE 8090
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8090/api/health',timeout=4).status==200 else 1)"
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8090", "--proxy-headers"]
