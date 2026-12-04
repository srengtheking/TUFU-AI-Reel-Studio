FROM node:22-bookworm-slim AS ui
WORKDIR /ui
COPY frontend/ ./
RUN npm install && npm run build
FROM python:3.12-slim-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg fonts-noto-core && rm -rf /var/lib/apt/lists/*
WORKDIR /studio
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
COPY --from=ui /ui/index.html /ui/assets.js ./frontend/
ENV DATA_DIR=/data
EXPOSE 8090
CMD ["uvicorn","app.main:app","--host","0.0.0.0","--port","8090"]
