# Quality control and automatic repair

Every video is inspected before it can be approved. A video that fails is **never** sent to Telegram for
approval and can never be approved on the web; the AI Master Agent first tries safe repairs.

Code: `app/qc.py` (inspection + repairs), used by `app/master.py` (review step), `app/approvals.py`
(`qc_for`, approval refusal) and `app/telegram/outbox.py` (only passing videos get an approval card).
API: `GET /api/qc/{job_id}?file=reel.mp4&refresh=false`. Telegram: **📋 Quality report** button on every card.

## What is checked

Each check says its **basis**: `measured` (ffprobe/FFmpeg), `records` (the app's own data) or `estimate`
(a score derived from measured checks only; it never decides alone). Nothing is guessed: a value that could not be
measured is shown as such.

| Check | Basis | Fails when | Warns when |
|---|---|---|---|
| Valid MP4 | measured | ffprobe cannot read it / no video stream | |
| Video codec | measured | | not H.264 yuv420p |
| Duration | measured | < 3 s or > 3 min | |
| Resolution | measured | below 720p | below 1080p |
| Aspect ratio | measured | | not 9:16 |
| Frame rate | measured | | outside 23–61 fps |
| Audio stream | measured | missing **and** narration/music was requested | not AAC |
| Narration present | measured | > 60 % silence when narration was requested | > 15 % silence |
| Loudness | measured (EBU R128 integrated LUFS, not mean dB) | below −30 LUFS with narration | outside target ± tolerance |
| True peak / clipping | measured (dBTP) | | above `TRUE_PEAK_MAX_DB` |
| Audio/video length | measured | | streams differ by > 0.3 s |
| Black frames, frozen frames, opening silence | measured | | found |
| Subtitle timing, readability, language | measured | | from the existing technical review |
| Subtitles present | records | | missing on a narrated video |
| Khmer caption font | measured (`fc-list :lang=km`) | Khmer video and no Khmer font | fonts cannot be listed |
| Title and metadata | records | no title (at approval time) | no hashtags |
| Copyright and licences | records (`assistant/rights.py`) | a licence blocker is on record | |
| Originality: identical video | records (content hash) | | same file as another job |

"Silent on purpose": a video made with voice **none** and no music is not failed for missing audio; the card says
so. Hook strength and story completeness are judged only by the separate AI review (Assistant page) and are labelled
as AI opinions there; they do not block publishing.

## Automatic repairs (AI Master Agent)

| Problem | Repair |
|---|---|
| Missing audio / silent narration | render the same job again (`JobRepo.rerun`), e.g. after an online-voice outage |
| Loudness, clipping | `loudnorm` to `LOUDNESS_TARGET_LUFS` (default −14) with true peak ≤ `TRUE_PEAK_MAX_DB` (−1); video copied unchanged |
| Audio shorter/longer than video | pad/trim the audio to the video length |
| Wrong codec / pixel format / frame rate | re-encode H.264 yuv420p 30 fps, AAC 48 kHz, faststart |
| Missing title | title from the video's metadata or job title |

Rules: at most `MAX_AUTO_REPAIR_ATTEMPTS` (default 3) per video; the original is kept as `reel.qcN.mp4`; every attempt
is logged in `jobs/<id>/qc/history.json` and shown in the quality report; a repaired file is a new revision, so no
earlier approval carries over. If the video still fails, the agent holds it and sends a Telegram alert with the
reasons. `AUTO_REPAIR_ENABLED=false` turns repairs off (failed videos are then only held).

Not repaired automatically (held for you): broken or unlicensed visuals, wrong facts, missing subtitles. Replacing
scenes or correcting a script needs your decision (Regenerate on the card, or the Content planner).

## Settings (.env)

```
AUTO_REPAIR_ENABLED=true
MAX_AUTO_REPAIR_ATTEMPTS=3
LOUDNESS_TARGET_LUFS=-14
LOUDNESS_TOLERANCE=2
TRUE_PEAK_MAX_DB=-1
```
