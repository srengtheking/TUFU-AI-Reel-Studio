# Test report: interface redesign

2026-12-15, branch `feature/complete-ui-ux-redesign`, Windows 11, Python 3.12, Node 26, FFmpeg 9.1, Chrome. The release-level report is [../TEST_REPORT.md](../TEST_REPORT.md).

## Results

| Check | Command | Result |
|---|---|---|
| Backend before the redesign | `pytest -q` | 591 passed |
| Backend after the redesign | `.venv\Scripts\python.exe -m pytest -q` | 608 passed, 0 failed (14 min 48 s) |
| Backend tests affected by later edits | see "Later edits" | 511 passed |
| Python lint | `.venv\Scripts\ruff.exe check app tests` | passed |
| Interface unit tests | `npm.cmd test` | 23 passed |
| Production build | `npm.cmd run build` | passed, no warnings |
| Browser workflows, Windows | `npm.cmd run test:e2e` | 9 passed |
| Browser pages, Windows | same | 6 runs of 52 pages passed |
| Docker image | build, start, health check | healthy |
| Browser tests against the Docker image | `E2E_BASE=… npm.cmd run test:e2e` | 15 passed |
| Addresses used by the interface | `node tests/apimap.mjs` | all exist on the server |

## What the page check covers

All 52 pages at 1920×1080, 1440×900, 1366×768, 1280×720 and 390×844, in English and Khmer, dark and light. For each page: no script error, no failed request, nothing wider than the window, no gradient, no raw label.

## What the workflow check covers

Language, theme and menu memory; script to finished 1080×1920 MP4; editor with two uploads, split, undo, redo, trim, title, captions, sound effect, reload and 4:5 export; subtitle import; poster; search with the keyboard; cancel in the delete dialog; no post without an account; server failure is shown.

## Done by hand with real services

- Reel with Edge TTS voice and openly licensed stock pictures.
- Script and Khmer translation with local gemma3:4b.
- Rejection in the Approval Center with a test account in a scratch database; the post was cancelled.
- Khmer captions and title in a rendered 4:5 video, checked by eye: shaping and line breaks are correct.

## Defects found by these tests and fixed

- Uploading several files at once to the editor replaced the first one.
- The phone preview in the Social Assistant would have crashed.
- Errors when starting an AI video were never shown.
- Khmer translations could contain Telugu letters without any warning.
- The Model Manager took 7 seconds to open.

## Later edits

After the full run, `app/assistant/translate.py` was still being changed (alphabet check, video title), so its tests were run again: 511 passed (all test files that mention the assistant, translation, configuration or model manager).

## Not tested

- Real publishing to YouTube, Facebook or TikTok, and a real Telegram approval: no uploads were made.
- The full Compose stack with your real data. The image was tested alone, with empty storage and publishing off.
- Voice cloning, voice cleaning, Whisper, AI images and AI video generation through the new pages. Those services were not running. Their pages load and their backend tests pass.
- Downloading a model through the Model Manager.
- Other browsers than Chrome, and real phones.
