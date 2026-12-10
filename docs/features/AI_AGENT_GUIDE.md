# AI Master Agent — guide

The Master Agent runs one daily workflow with the studio's own tools: research → plan → script → fact check →
video → quality and rights check → titles and hashtags → posts → daily report. It is **off by default**
(`AGENT_ENABLED=false`) and you start it in **Workspace → AI Master Agent**.

## Start in 8 steps (Setup wizard)

| Step | What you set | Notes |
|---|---|---|
| 1 Social accounts | Connect YouTube / Facebook Page / TikTok | See [SOCIAL_ACCOUNT_SETUP.md](../guides/SOCIAL_ACCOUNT_SETUP.md). Not required: without accounts the agent still makes videos and you post with the posting kit. |
| 2 Monetization & payouts | Links to **Monetization Center** and **Payout Center** | See [MONETIZATION_GUIDE.md](MONETIZATION_GUIDE.md). |
| 3 Content preferences | Categories (Cambodian history, world history, education, technology, science, nature, facts, storytelling, custom) | Topics are never reused. |
| 4 Languages | Khmer (default) and/or English | Khmer videos need your **Language check** approval before publishing. |
| 5 Production | Videos per day (default 3), length, quality, text AI, Wikipedia sources | `DAILY_VIDEO_LIMIT` in `.env` is the hard cap for schedules and agent together. |
| 6 Publishing | Times (default 07:00, 12:00, 19:00, Asia/Phnom_Penh), platforms, YouTube privacy (default Private) | |
| 7 Automation & permissions | Mode and allowed accounts | Below. |
| 8 Start | Readiness checks, then **Start agent** | "note" items reduce automation; "blocked" items (e.g. less than 3 GB disk) must be fixed. |

## Permission modes

| Mode | Videos | Posts |
|---|---|---|
| Manual | Planned and scripted; each video waits until you press **Make reel** in Content planner, then **Continue** on the agent page | Always wait for approval |
| Assisted (default) | Made automatically | Always wait for approval in **Auto Publisher** |
| Autonomous | Made automatically | Approved automatically **only** for accounts you ticked *Publish automatically*, **and** only if `.env` has `AUTO_PUBLISH_ENABLED=true` and `REQUIRE_PUBLISH_APPROVAL=false` |

Even in autonomous mode these always wait for you: TikTok (sent as a draft to your TikTok inbox — per-post consent),
videos held by the quality or rights check, Khmer videos not yet approved in Language check, and videos whose fact
check is below the threshold you set. Paid promotion, money, new account permissions, voice cloning without documented
consent and deleting anything are never done by the agent.

## The daily run

- One run per local day (`agent_runs.day` is unique). If it is too late for today's slots (less than 75 minutes left),
  the run is for tomorrow. Slots that have passed are not caught up.
- Tasks are stored in `agent_tasks` and processed one at a time by the worker (one heavy AI model at a time). Each is
  claimed atomically, retried with backoff (1, 2, 4 minutes; renders once), recovered after a restart (a task left
  running for 45 minutes is retried), and skipped when the task before it failed.
- **No filler:** if no text AI is reachable, the agent does not render the generic template. A script built from the
  Wikipedia source waits for your rewrite (item status *needs your script*, notification); press **Continue** after
  you rewrote it and pressed **Make reel**.
- **Held videos:** the quality gate (filler script, too little narration, technical failures such as missing audio)
  and the rights check (imported footage not confirmed, non-commercial or no-derivatives licences) hold a video.
  A video is also held when the fact check found Wikipedia evidence for **none** of its statements (a script with
  no checkable statements, or a fact check that could not run, is not held).
  **Release** continues with titles and posts; posts still follow your approval rules.
- Strategy uses only official metrics of your published posts. Until a category has at least 3 measured posts it
  keeps your order. Nothing is "viral" or guaranteed.

## Controls

- **Start agent / Turn agent off**: the agent creates no new runs or tasks while off.
- **Pause / Resume** (shared with Content Calendar schedules): paused = no new work; renders already started finish.
- **Emergency stop**: cancels the agent's pending tasks and unfinished renders, scheduled renders, and asks uploads in
  progress to stop. Nothing is deleted. **Resume** is a deliberate click.
- **Decision history**: every decision and external action (plans, skips, holds, posts prepared, configuration
  changes, backups). **Notifications**: in-app only (held videos, posts to approve, failed tasks, low disk,
  accounts to reconnect, daily report).

## Specialized agents (what they really are)

| Agent | Code |
|---|---|
| Strategy | `growth.posts/summary`, planner times |
| Research | Wikimedia top articles + Wikipedia sources (`assistant/research.py`) |
| Script | `planner.prepare` (Ollama / free Gemini; offline source text) |
| Fact check | `research.verify` (evidence match, not proof) |
| Video | `planner.make_reel` → one-click render job |
| Quality & copyright | `agent.gate` + `review.review` + `rights.blockers` |
| Marketing | `topics.metadata` → saved for the Assistant |
| Publishing | `publish.service.create` (official APIs, idempotent per video and account) |
| Analytics / Community / Growth | existing background refresh of official metrics, comment reader (replies need approval), Organic Boost |
| Reports | daily report (`daily_reports`) + existing weekly report |
| System | disk, worker heartbeat, failed jobs, heavy-model lock, accounts to reconnect |

The agents cannot run shell commands, read other files, call paid services or act on instructions found in
transcripts, web pages or comments.

## Settings (.env)

```
AGENT_ENABLED=false          # default for a fresh install; the page's Start button overrides it
DAILY_VIDEO_TARGET=3
DAILY_VIDEO_LIMIT=3          # hard cap per day (schedules + agent)
APP_TIMEZONE=Asia/Phnom_Penh # TIMEZONE is accepted as an alias
FREE_ONLY=true
DAILY_AI_BUDGET_USD=0
AUTO_PUBLISH_ENABLED=false
REQUIRE_PUBLISH_APPROVAL=true
PAID_BOOST_ENABLED=false
ORGANIC_BOOST_ENABLED=true
```

## Known limits

- Translating finished reels is not automatic: pick the reels in **AI Video Translator** (the spec's default:
  "translate only selected reels").
- Facebook and TikTok posting are implemented but not live-tested; see the status in SOCIAL_ACCOUNT_SETUP.md.
- With no text AI the agent produces no videos (by design). Start Ollama (Docker) or add a free Gemini key.
