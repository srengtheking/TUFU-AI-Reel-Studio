# Khmer Video Tutorials — screen recordings of the real studio

Built and recorded 2026-12-08. Each tutorial is a real screen recording of the running TUFU AI Reel Studio
(http://localhost:8090, Khmer UI). It has Khmer narration, burned Khmer subtitles, and soft Khmer and English SRT
tracks. Nothing is mocked: the clicks, uploads and jobs shown are real. Long waits for a job are sped up, and each one
is marked on screen by the narration ("we speed up the wait").

## Outputs (`data/tutorials/`, gitignored with the rest of `data/`)

| # | File | Shows | Length | Notes |
|---|------|-------|--------|-------|
| 1 | `01-overview.mp4` | dashboard, navigation, language toggle, job history | 57.7 s | |
| 2 | `02-one-click-reel.mp4` | text → reel: Khmer topic, 30 s, offline script template, local visuals, real render | 55.0 s | real `auto` job 2f9b010a (165 s recorded) |
| 3 | `03-voices.mp4` | voice library, Edge voices, VoxCPM2 voice design, consent-gated cloning | 61.7 s | the typed design is discarded (page reloaded), nothing saved |
| 4 | `04-long-video.mp4` | long video → shorts: upload (user-owned licence), settings, real cutting job, result player | 63.0 s | real `reels` job 9d833986 (373 s recorded); source = Lesson 1's own MP4 |
| 5 | `05-ai-movie-sound.mp4` | Movie Studio project, AI Sound Director table, audio timeline editor, Finish the movie with Sound = Director | 82.8 s | no new render is started |
| 6 | `06-publish-approval.mp4` | publisher, content calendar, Telegram approval settings | 32.4 s | the bot token is never shown |
| 7 | `07-ai-generators.mp4` | AI image and text-to-video pages, provider choice, quotas | 32.6 s | no generation started |
| 8 | `08-master-agent.mp4` | the AI Master Agent | 32.2 s | |

Each file is 1920×1080 H.264 (yuv420p, 30 fps), with mono AAC narration loudness-normalised to −16 LUFS and faststart.
It also has `<id>.km.srt`, `<id>.en.srt` and `<id>/report.json` (ffprobe streams, durations, cue count). The checks are
in TEST_REPORT.md.

## How it works

- `scripts/tutorials/tutorials.json` is the script: per lesson, a start route and steps. Each step has `say` (Khmer
  narration and burned subtitle), `en` (English subtitle) and UI `actions`: goto, click, type, select, point, scroll,
  upload, until, until_job, sleep and eval. Targets are found by CSS, visible text, form label or select option. They
  are never found by screen coordinates, so recordings survive layout changes.
- `scripts/tutorials/recorder.mjs` (Node 22+, no npm packages) starts headless Chrome or Edge with a 1280×720 viewport
  at 1.5× scale and drives it over the DevTools protocol. It records a JPEG screencast with monotonic timestamps. It
  gets the narration of each step from the studio's own `/api/tts/preview` (Edge TTS `km-KH-SreymomNeural`, cached in
  `<id>/narration/`) and runs the actions while that narration plays. A visible cursor and highlight show each click.
  On failure it saves `error.png` and prints the page state.
- `scripts/tutorials/render.py` runs inside the studio container (Noto Sans Khmer and libass are there). It builds the
  video from the frames with real timing, squeezes each long job wait to 3 s, places the narration, burns the ASS Khmer
  subtitles plus a title card, and writes the SRTs and report.

```powershell
node scripts/tutorials/recorder.mjs all            # or: 02-one-click-reel,04-long-video
docker compose cp scripts/tutorials/render.py studio:/tmp/render.py
docker compose exec -T studio python /tmp/render.py /data/tutorials
```

Options: `--base http://localhost:8090`, `--out data/tutorials`, `--voice km-KH-PisethNeural`, `--rate 10` (percent).

## Limitations (honest)

- **The narration voice is Edge TTS**, an unofficial online service. It needs internet access and sometimes fails with
  an SSL certificate error. The recorder retries 3 times; re-run the lesson if it still fails. Cached narration is
  reused, so a re-run only fetches the missing lines.
- **The Khmer subtitles were checked visually** on frames of every lesson (shaping, coyeng, vowel signs). Line breaks
  follow spaces and Khmer punctuation, never inside a grapheme cluster. A native speaker should still review the
  wording of the narration.
- **Sped-up waits:** lessons 2 and 4 contain real jobs of several minutes on this CPU-only PC. The video keeps 3 s of
  each wait.
- **Not demonstrated, because it needs the GPU PC or a paid or blocked service:** real VoxCPM2 cloning of a new voice,
  local text-to-video, lip-sync and long directed-movie renders. Lesson 5 shows the Sound Director using results that
  were already produced in the live acceptance run (CINEMATIC_AUDIO_TEST_REPORT.md).
- **No publishing:** Lesson 6 only shows the approval flow. Nothing is posted, and the Telegram token stays hidden.
- **Lesson 4 shows the fallbacks honestly:** in that run Gemini timed out and Ollama was not running, so clip ranking
  used the deterministic heuristic, and no face was found, so the crop is centred. The job's own warnings are visible in
  the video. The Khmer transcript comes from whisper-small-khmer; expect some wrong words and review it in Language check.
- **Lesson 2's visuals are the designed template** (gradient and title cards, honestly labelled), not AI imagery, because
  the lesson avoids large models and accounts.
- **One report shows a wrong `recorded_at`:** the PC clock jumped (02's report says 2026-04-30). Video timing is not
  affected, because the recorder uses a monotonic clock.
- **Recording is headless:** it records the page only, not the OS desktop or native file dialogs. The upload in
  Lesson 4 sets the file directly, so the OS file picker is never shown.
