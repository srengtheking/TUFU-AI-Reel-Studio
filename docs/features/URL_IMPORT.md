# Long Video to Reels — import a link and generate reels automatically

Open the studio → **Long Video to Shorts** → **Automatic reels**. Choose a source tab:

| Tab | What it does |
|---|---|
| **Paste video link** | Paste a link → **Validate link** (title, thumbnail, duration, platform, licence; nothing is downloaded) → tick the permission box → **Import video** (optional) → **Generate reels**. |
| **Upload video** | Upload a file you own (progress bar); it goes to the media library. |
| **Media library** | Re-use a video that is already in the library. |
| **Batch links** | Paste many links (one per line). Each becomes its own queued job; duplicate links are skipped. |

The **Manual clip editor** tab keeps the previous workflow (analyze → pick/trim clips → render).

## Supported links

| Source | How | Tested |
|---|---|---|
| Direct file link (MP4/MOV/M4V/WEBM/MKV over http/https) | Streamed download | **Live**: archive.org *Elephants Dream* (CC-BY) — see PROGRESS.md |
| Google Drive file shared as "Anyone with the link" | Drive's own download form (the same as pressing *Download anyway*) | Mocked only (no public test file available) |
| YouTube, Facebook, TikTok, Vimeo (single video) | [yt-dlp](https://github.com/yt-dlp/yt-dlp) (Unlicense), restricted to these extractors | YouTube **metadata validation live-tested**; platform *downloads were not tested* (see below). Vimeo live probe returned "needs a login" (shown as an actionable message). |

Not supported, with a clear message: playlists/channels, Drive folders, private / members-only / age-restricted / paid / DRM videos, live streams and premieres, pages that are not a video. The studio never uses your cookies, accounts, passwords or netrc for imports and does not bypass any access control.

**Permission.** Every link import and batch requires ticking *"I own this video or have permission to download and reuse it"*. Platform terms often forbid downloading other people's videos (YouTube's terms allow downloads only where YouTube offers them or with permission). Use platform links for your own uploads or for openly licensed videos (e.g. Creative Commons), and otherwise download your authorized copy yourself (e.g. YouTube Studio → Download) and upload it.

## Pipeline (one job, one stage at a time)

1. Import (link) or use the library video. A link already imported is re-used (same normalized URL, e.g. `youtu.be/ID` = `youtube.com/watch?v=ID`) and identical files are de-duplicated by SHA-256.
2. Validate with ffprobe and store in the media library (source `url-import:<platform>`, licence and attribution recorded).
3. Extract 16 kHz audio → detect the language → transcribe with faster-whisper (Khmer model when Khmer is detected/chosen).
4. Scene changes and loudness → candidate windows → optional Ollama ranking (heuristic fallback).
5. Choose the best non-overlapping, non-duplicate clips (≤ 10, 30–60 s by default, cut on sentence ends where possible).
6. Render each clip: face tracking (OpenCV) with smooth reframing, 9:16 1080×1920 30 fps H.264/AAC, loudness-normalized original speech, animated captions (ASS/libass, Noto Sans Khmer), SRT files; every MP4 is verified with ffprobe.
7. Title, description and hashtags per clip (text AI if available, template otherwise) → `reels.json`.

Analyses (with transcripts) are cached in `data/cache/analysis/`, so a retry or a second render of the same video does not transcribe again. Heavy models never run at the same time because the single worker runs jobs and stages sequentially.

## Queue

Jobs are persistent (SQLite). **Pause** / **Resume** work on queued jobs; a running job can be **Cancelled** and **Retried** later. After a restart, interrupted jobs are re-queued and re-use the imported video and cached analysis. Download history: *Download history* under the link box (`GET /api/imports`, links shown without query strings). ZIP export: per job, or *Download all (ZIP)* for a batch.

## Scheduling

Under the finished reels: **Schedule to TikTok / Facebook / YouTube**. Choose connected accounts (official APIs, see SOCIAL_MEDIA_SETUP.md), publish times (default 07:00, 12:00, 19:00, Asia/Phnom_Penh) and a start date.
- **Save for review** creates posts in the Auto Publisher with status *awaiting approval*. Nothing is posted.
- **Approve & schedule** (with a confirmation) queues them for the chosen times.
- TikTok uses the *inbox/draft* upload so you finish the post in the TikTok app.

Only publish videos you own or have permission to republish.

## Security

- http/https only, ports 80/443, no credentials in URLs; localhost, `.local`/`.lan`, private, link-local (cloud metadata), reserved and multicast addresses are blocked.
- Every redirect hop is re-validated; the address actually connected to is checked again (DNS-rebinding protection).
- Limits: `IMPORT_MAX_MB` (2048), `IMPORT_MAX_SECONDS` (10800), `IMPORT_TIMEOUT_S` (1800), `IMPORT_MAX_HEIGHT` (1080). `URL_IMPORT_ENABLED=false` turns link import off.
- Downloads stream into the job folder with generated file names; partial files are deleted on failure.
- Job messages, errors, assets and history never contain the full link (query strings may carry private tokens). The normalized link is stored only in the job parameters and the `imports` table, for retries and duplicate detection.
- `WIKIMEDIA_CONTACT` (optional) adds your contact to the User-Agent, which Wikimedia's robot policy asks for; without it Wikimedia may refuse (HTTP 403/429), and the studio shows that message.

## API

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/import/status` | Enabled, yt-dlp available, limits, platforms |
| POST | `/api/import/detect` `{url}` | Offline: platform + already-imported asset |
| POST | `/api/import/probe` `{url}` | Online metadata (no download) |
| POST | `/api/import` `{url, permission_confirmed}` | Import job (or the existing asset if duplicate) |
| GET | `/api/imports` | Download history |
| POST | `/api/reels` | `ReelsRequest`: `url` + `permission_confirmed` **or** `asset_id`; `clip_count`, `min_seconds`, `max_seconds`, `lang`, `face_tracking`, `use_llm`, `auto_title`, `auto_hashtags`, `options` |
| POST | `/api/reels/batch` `{urls[], permission_confirmed, settings}` | One job per link |
| POST | `/api/jobs/{id}/pause`, `/resume` | Queued jobs |
| POST | `/api/reels/{id}/schedule` | `{clips[], targets[], times[], start_date, approve}` |
