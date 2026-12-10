# Production autopilot

What runs by itself, what needs you, and how to keep it running on a Windows PC.

## Your part (only these)

1. Connect your social accounts (**Social → Accounts**). YouTube is connected and live-tested; Facebook and TikTok
   are not connected yet (see LIVE_INTEGRATION_STATUS.md).
2. Record official payout methods (**Business → Payout Center**, last 4 digits only; withdrawals stay on the
   platforms' own sites).
3. Connect the Telegram bot (**System → Telegram Bot**, see TELEGRAM_BOT_SETUP.md) and choose
   **Who may approve publishing → Telegram only**.
4. Choose content preferences in **AI Master Agent → Setup** (languages, niches, accounts, 3 videos/day at
   07:00, 12:00, 19:00 Asia/Phnom_Penh by default).
5. Press **Start** on the AI Master Agent.
6. Approve or reject each video in Telegram.
7. Read the 22:00 daily report and the trial/analytics pages.

## The daily loop (AI Master Agent)

| Step | What happens | Where it can stop |
|---|---|---|
| Research | free/official sources (Wikipedia, YouTube Data API with your key or account, your own analytics) | no source: uses your saved niches |
| Plan | original topics, duplicate check against content memory | |
| Script + fact check | local Ollama (or templates), Wikipedia evidence | no evidence for any claim: held for you |
| Generate | render with voice, captions, music | render failure: retried, then reported |
| Quality check | QUALITY_CONTROL_GUIDE.md | failed: automatic repair (max 3) |
| Auto repair | re-render / loudness / re-encode / title | still failing: held + Telegram alert |
| Copyright review | licences on record, imported footage confirmation, identical-video check | blocker: held |
| Metadata | title, descriptions, hashtags per platform | |
| Telegram approval | video + card; only passing videos | no answer: expires, never published |
| Publish | official APIs only, re-verified approval right before upload | approval changed/expired/rejected: not uploaded |
| Analytics / revenue | official metrics only; revenue only from your entries or official reports | unavailable is shown as unavailable |
| Strategy | the next plan uses what performed (Growth page) | |

Approval rules with `APPROVAL_CHANNEL=TELEGRAM_ONLY` (choose it on the Telegram page; saved choice wins over .env):
only your paired Telegram account can approve; web approval buttons are refused; posts created "approved" on the
web wait for Telegram; the worker refuses any approval that did not come from Telegram; while the bot cannot reach
Telegram for 10 minutes (`TELEGRAM_OUTAGE_BLOCKS_S`) no upload starts (approved posts wait and continue later).
Telegram approval does not replace the platforms' own consent rules (TikTok inbox, YouTube private default, etc.).

## Self-healing (supervisor)

`app/supervisor.py`, every 5 minutes in the worker (deep database check hourly). Watches: database, worker heartbeat,
Telegram bot, Ollama, disk, memory, CPU load, failed jobs (24 h), accounts needing reconnection, Master Agent state,
heavy-model lock, stuck renders/agent steps/uploads. Safe automatic recovery: render jobs whose worker vanished are
re-queued (at most 6 recoveries per day); stuck agent steps are retried by the agent itself. **Uploads with an
uncertain result are never repeated**: they are reported to you ("Upload needs checking"). Alerts go to Telegram
and the notification centre, deduplicated per hour/day. Status: **AI Master Agent → Control → System health**,
`GET /api/supervisor`, Telegram `/health`.

Docker restarts crashed containers (`restart: unless-stopped` on every service) and checks the worker and the bot with
health checks; the supervisor itself never restarts containers, so it cannot cause restart loops.

## After a Windows restart

1. Docker Desktop → Settings → General → **Start Docker Desktop when you sign in** (on).
2. Containers with `restart: unless-stopped` start again with Docker. If you stopped them yourself, run:

```powershell
cd D:\tools\tufu-ai-reel-studio
docker compose up -d
```

3. Check: http://localhost:8090 → AI Master Agent → System health, or `/health` in Telegram. Jobs, approvals and agent
   runs are stored in `data/studio.db` and continue where they stopped; open approval requests stay open (and expire
   normally).

## Free-only

`FREE_ONLY=true`, `DAILY_AI_BUDGET_USD=0`, `PAID_BOOST_ENABLED=false`: no paid APIs, no credits, no ads spending. AI runs
locally (Ollama on CPU, one heavy model at a time through `app/heavy.py`). The daily report shows the AI cost recorded
by the app (0 with free-only).
