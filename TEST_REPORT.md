# TUFU AI Reel Studio test report

## Collaboration bridge

Live tests used Claude Code 2.1.337 and Codex CLI 0.174.0 on Windows with the existing sign-ins.

| Check | Result |
| --- | --- |
| Claude question and Codex answer | Codex explained the difference between an exclusive lock and checking whether a lock file exists. |
| Codex question and Claude answer | Codex asked how a retry should recognize work already completed. Claude described checks against durable completion records. |
| Delegation and implementation | Claude assigned a disposable Python probe. Codex created only the allow-listed file and reported passing the script and lint checks. |
| Code review and correction | Claude reviewed the actual Git diff and identified that Python optimization removes bare assertions. Codex added a negative-input check and retained validation under optimization. The probe passed independent normal, optimized, and Ruff runs. |
| Conflicting edits | A live delegation targeting already-dirty `app/assets.py` was refused before the Codex CLI launched. The automated suite also rejects a changed correction target and a second bridge worker. |
| Interruption recovery | The automated suite verifies that a live process blocks recovery and a terminated process is marked interrupted. Windows process ownership was tested with a separate process that continued running when the owned process exited. |
| Shared progress | Claude used an excerpt from `PROGRESS.md` to identify a stock retry improvement. The relevant stock code already had work in progress, so its files were preserved. |

Claude's text-only review claimed to have run tools. That claim was excluded from the evidence. The normal, optimized, and lint checks were executed separately. The corrected probe was moved to the Git-ignored bridge folder.

```powershell
./.venv/Scripts/python.exe -m pytest -q tests/test_ai_collaborate.py --basetemp .ai-bridge/pytest-bridge-4 -p no:cacheprovider --tb=short
./.venv/Scripts/ruff.exe check app tests scripts/ai_collaborate.py
```

The bridge suite passed 11 tests. Existing interactive terminals and account usage-limit behavior were not live-tested.

## Studio baseline

- `docker compose ps` listed the existing studio, worker, image generator, and VoxCPM services as healthy. Ollama was up.
- `curl.exe --silent --max-time 5 http://localhost:8090/api/health` reported version 0.4.7 and a live external worker.
- `npm.cmd run build` in `frontend/` passed.
- `./.venv/Scripts/python.exe -m pytest -q --tb=short -p no:cacheprovider --basetemp .ai-bridge/pytest-baseline` passed 115 tests and failed two stock tests in the pre-existing working tree. `test_one_click_with_stock_writes_credits` did not produce `CREDITS.txt`. `test_selection_rules_coverage_title_crop_and_trim` returned a search variant for a generic-only query.

## AI Social Media Assistant (Claude, 2026-12-06)

- `.venv\Scripts\ruff.exe check app tests`: passed.
- Full suite, with the two known stock tests deselected: 299 passed. `tests/test_assistant.py` alone: 48 passed after the hashtag fixes.
- Mock-tested, with text AI and TTS mocked on a real reel rendered from a fixture:
  - prompt-injection quoting;
  - paid promotion disabled by default, exact-budget approval, and no ads API calls;
  - chat never publishes or schedules;
  - analytics distinguish missing metrics from zero;
  - posting times;
  - translation and revision jobs leave the original unchanged;
  - cover → YouTube thumbnail and TikTok timestamp.
- Live-tested in Docker on real reels:
  - Gemini and gemma3 vision review;
  - EN→KM translation with a live Edge TTS dub (Khmer captions checked visually);
  - hook revision;
  - covers;
  - Facebook preview;
  - chat, including refusal of an injected "publish" command;
  - organic plan;
  - paid promotion returning 403.
- Not tested: real publishing, real analytics, or paid activity (no connected accounts, not authorised).

## Creator business platform (Claude, 2026-12-06 to 2026-12-07)

Commands, run from the repository root:

```powershell
.\.venv\Scripts\ruff.exe check app tests
.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider --deselect tests/test_visuals.py::test_one_click_with_stock_writes_credits --deselect tests/test_visuals.py::test_selection_rules_coverage_title_crop_and_trim
cd frontend; npm.cmd run build
```

- Ruff passed. Frontend build passed. Full suite: **366 passed, 2 deselected** (the two stock tests above, which belong to the open Codex stock-relevance work in `tests/test_visuals.py`).
- New test files: `test_weekly_report.py` (5), `test_trends.py` (9), `test_comments.py` (8), `test_research_planner.py` (14), `test_rights.py` (7), `test_money.py` (5). Platform and Wikimedia HTTP calls are mocked in these tests; nothing is posted.

| Feature | Live-tested | Mock-tested only | Not tested / blocked |
| --- | --- | --- | --- |
| Weekly report + automatic analytics refresh | Docker: auto report for 2026-11-23; real YouTube metrics for 2026-11-30 | Week-over-week maths, Markdown en/km | Facebook/TikTok metrics (extra permissions not requested) |
| Trend Finder | Docker: KH trending (49 videos), keyword search (24 videos), quota ledger 104/1000, AI ideas from Ollama (~3.5 min) | Quota budget, cache | — |
| Comment replies | Docker: Google returned 403 with `youtube.readonly`, which led to the `youtube.force-ssl` "Allow comment access" design | Fetch, triage, drafts, reply confirm/caps/quota | Reading real comments and posting a reply (waits for you to grant comment access) |
| Content research | Native, real Wikimedia: Khmer and English top lists, "Angkor Wat" interest (14,997 views/7 days), Khmer keyword អង្គរវត្ត, fact check (a wrong province flagged as partial, decimals kept), Research page in the browser | Public channel analysis (3 units), YouTube options | Live public channel analysis (needs your API key) |
| Content planner | Native: plan with Wikipedia sources at 07:00/12:00/19:00, offline script from the source, browser checked | Make reel → `auto` job with script and schedule | AI-written plan scripts (Ollama not running); rendering a plan item (uses the earlier live-tested `auto` pipeline) |
| Rights & monetization | Native, dev data: long-video reel blocked until rights confirmed; confirm/withdraw in the UI; story reel 16 frames hashed, no duplicates | Licence classes, NC/ND, publish gate (approve and auto-approve hold), duplicate vs different FFmpeg clips | Real uploaded music licences; platform AI labels inside the apps |
| Monetization & revenue | Native: numbers entered in the UI (lower tier "one of" met, rest unknown); revenue entry added; test data removed | Unknown ≠ zero, actual/reported/estimate kept apart, per-currency totals, formula-safe CSV export, CSV import dry-run | A real YouTube Studio revenue export |

- Docker Desktop was not running on 2026-12-07, so the research, planner, rights and money checks ran on the native dev server (`http://localhost:8091`, separate `data-dev` folder), not on `http://localhost:8090`.
- Policy and requirement sources were checked on 2026-12-07 and are linked inside the app; they change over time, so re-check before relying on exact thresholds.
