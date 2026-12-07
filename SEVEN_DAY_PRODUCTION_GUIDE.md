# Seven-day production trial

A trial is simply seven real days of the autopilot with a daily scoreboard. It does not speed anything up or simulate
anything: if the agent made one video on a day, the trial shows one.

## Start

1. Connect accounts, Telegram (TELEGRAM_BOT_SETUP.md) and set **Who may approve publishing → Telegram only**.
2. **AI Master Agent → Setup**: languages, niches, accounts. Default 3 videos/day, posting 07:00, 12:00, 19:00.
3. **AI Master Agent → Control → Start**.
4. On the same page, **Seven-day production trial → Start 7-day trial** (counts from today, local time).

Stop it any time with **Stop trial**; after day 7 it finishes by itself and keeps its numbers.

## What is counted each day

| Column | Source |
|---|---|
| Videos | Master Agent render decisions |
| QC passed / held / repairs | Master Agent quality decisions (`app/qc.py`) |
| Approved (Telegram), rejected | approval records (`approval_decisions`) |
| Published / post failed | publishing jobs on the platforms' official APIs |
| Views (official) | analytics fetched from the platforms that day; *unavailable* if none were fetched |
| Revenue (recorded) | entries you added or official reports you imported; *none recorded* otherwise (never 0 by default) |
| AI cost | provider usage recorded by the app (0 with FREE_ONLY) |
| Resources | latest supervisor snapshot (memory, CPU, disk) |

Audience retention and follower counts appear only where the platform's API returned them (see the Growth and
Business reports pages); the trial never estimates them.

The Telegram daily report (22:00) includes a "Trial day N/7" line; `/trial` shows it on demand. API:
`GET /api/trial`, `POST /api/trial/start`, `POST /api/trial/stop`.

## Status

The trial feature is built and covered by automated tests (`tests/test_supervisor.py`). **No real seven-day trial has
been run yet**; results will exist only after the owner starts one.
