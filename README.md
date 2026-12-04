# TUFU AI Reel Studio
Local MVP for Windows Docker Desktop (Linux containers). No API key required.

## Start
Open PowerShell in this folder:
```
docker compose up -d --build
docker compose exec ollama ollama pull qwen2.5:3b
```
Open http://localhost:8090. Model download is optional if you enter your own script. First build requires internet. Edge TTS requires internet and is an unofficial online service, not a guaranteed free production API.

## Modes
- Text: enter narration or enable Ollama to generate it from a topic. Upload images for visuals; without images the output is a captioned solid background.
- Image: upload up to 20 images, optionally add narration and music. Slow zoom animation is applied.
- Long video: upload video, choose clip length. Up to 20 consecutive center-cropped clips with original audio; no AI highlight detection or automatic reframing.
- Captions are approximate equal-duration text chunks, not word-aligned. Khmer script generation quality depends on the model. Khmer font installed in Docker.
- Narration may extend the selected duration. Maximum narration duration 300 seconds. Each upload limit 500 MB. Use media you own or have permission to use.

## Operations
`docker compose logs -f studio` shows logs. `docker compose down` stops services. Data persists in `data/`; remove old job folders manually when not rendering. Single worker, local only; no authentication, production security, stock media search, generative AI motion, or job cancellation. Do not expose to the public internet. Interrupted jobs are marked failed on restart.

## Native development
Python 3.12, Node 22, FFmpeg/ffprobe on PATH, Noto Sans Khmer installed. Use Docker for reliable font and subtitle paths on Windows.
```
cd frontend
npm install
npm run build
cd ..
python -m venv .venv
# Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn app.main:app --port 8090
```
For AI script generation install Ollama locally and run `ollama pull qwen2.5:3b`.

## API
POST /api/jobs multipart form: mode (text/image/long), topic, lang (en/km), seconds, generate, narrate, images (repeated), video, music. GET /api/jobs/{id} returns status and output URLs. GET /api/health returns health.
