# TUFU AI Reel Studio — Shared task board

Owned by Claude Code (lead). Codex (assistant) reads it but does not edit it. Evidence goes into `PROGRESS.md`.
Status: `todo` · `codex` (delegated, running) · `review` (Codex done, lead reviewing) · `done` · `blocked`.
Delegation: `scripts\codex_task.ps1` (see "Codex assistant workflow" in CLAUDE.md). Logs: `.codex-runs/`.

## Active

| # | Task | Owner | Sandbox / files | Status | Notes |
|---|---|---|---|---|---|
| T1 | Codex workflow setup: wrapper, docs, smoke test, guard test | Claude | — | done | 2026-12-06: read-only smoke test OK; dirty-file guard refused `app/assets.py` |
| T2 | Analyse stock relevance for loosely described / Khmer scenes | Codex | read-only | done | 55 s; claims verified by lead (variant-based coverage, top-4 cut, Pexels video untitled). Lead changed one proposal: metadata-free items demoted, not banned |
| T3 | Implement offline stock relevance improvement + unit tests | Codex → Claude review | workspace-write: app/providers/stock.py, app/visuals.py, app/providers/keywords.py, tests/test_visuals.py | codex | Lead must not edit these files while running |

## Backlog (from PROGRESS.md "Next action")
- Footage cut per sentence inside a long scene (one-click pacing follow-up).
- Khmer word segmenter for caption line breaks (needs licence check + approval for any model/dictionary).
- (User) Optional Pexels/Pixabay keys → live-test providers.
- (User) Judge VoxCPM2 Khmer pronunciation from `data/bench/voxcpm/service/*.wav`.
- (Approval) ComfyUI + small CPU model for end-to-end AI images.
- Face tracking with a real talking-head clip; CI once a remote exists.

## Notes
- `app/assets.py`, `app/media/long.py` have uncommitted formatting-only changes from the user's editor (AST identical to HEAD, wrapped at ~88 cols while ruff uses 160). Left untouched; not delegated.
