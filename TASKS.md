# TUFU AI Reel Studio — Shared task board

Owned by Claude Code (lead). Codex (assistant) reads it but does not edit it. Evidence goes into `PROGRESS.md`.
Status: `todo` · `codex` (delegated, running) · `review` (Codex done, lead reviewing) · `done` · `blocked`.
Delegation: `scripts\codex_task.ps1` (see "Codex assistant workflow" in CLAUDE.md). Logs: `.codex-runs/`.

## Active

| # | Task | Owner | Sandbox / files | Status | Notes |
|---|---|---|---|---|---|
| T1 | Codex workflow setup: wrapper, docs, smoke test, guard test | Claude | — | done | 2026-12-06: read-only smoke test OK; dirty-file guard refused `app/assets.py` |
| T2 | Analyse stock relevance for loosely described / Khmer scenes | Codex | read-only | done | 55 s; claims verified by lead (variant-based coverage, top-4 cut, Pexels video untitled). Lead changed one proposal: metadata-free items demoted, not banned |
| T3 | Implement offline stock relevance improvement + unit tests | Codex → Claude review | workspace-write: app/providers/stock.py, app/visuals.py, app/providers/keywords.py, tests/test_visuals.py | done | Landed; both stock tests pass in the 2026-12-11 suite (575 passed) |
| T4 | New PC (MSI Thin 15, RTX 2050 4 GB): native env, hardware benchmarks | Claude | — | done | 2026-12-11, see PROGRESS.md |
| T5 | Local GPU video: ComfyUI portable + Wan 2.1 T2V 1.3B template, benchmark, production test | Claude | — | in progress | owner approved downloads 2026-12-11 |
| T6 | Local GPU images (imagegen native) + Ollama gemma3:4b Khmer writing benchmark | Claude | — | in progress | |
| T7 | Complete interface redesign | Claude | — | done | 2026-12-15, see docs/IMPLEMENTATION_PROGRESS.md |
| T8 | Review of the redesign and bug fixes | Claude + Codex (read-only) | — | done | 2026-12-15, see docs/CODEX_REVIEW_REPORT.md |

## Backlog (from PROGRESS.md "Next action")
- Footage cut per sentence inside a long scene (one-click pacing follow-up).
- Khmer word segmenter for caption line breaks (needs licence check + approval for any model/dictionary).
- (User) Optional Pexels/Pixabay keys → live-test providers.
- (User) Judge VoxCPM2 Khmer pronunciation from `data/bench/voxcpm/service/*.wav`.
- (Approval) ComfyUI + small CPU model for end-to-end AI images.
- Face tracking with a real talking-head clip; CI once a remote exists.

## Notes
- 2026-12-11: Codex CLI is not installed on the new PC, so nothing can be delegated until it is installed and logged in. `.codex-runs/codex.lock` (empty, 2026-12-06) is left over from the old PC.
- `app/assets.py`, `app/media/long.py` have uncommitted formatting-only changes from the user's editor (AST identical to HEAD, wrapped at ~88 cols while ruff uses 160). Left untouched; not delegated.
