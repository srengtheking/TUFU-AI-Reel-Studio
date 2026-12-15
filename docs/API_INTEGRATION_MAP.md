# API integration map

Which part of the interface uses which server address. The second table is generated from the source by `node frontend/tests/apimap.mjs` and matched with the live `/openapi.json`: every address used by the interface exists on the server (checked 2026-12-15, 292 paths on the server).

"Tested" says how the feature was checked during the redesign: **browser** = done through the interface with a real result, **page** = the page was opened and its requests succeeded, **suite** = backend tests.

## Features

| Feature | Page | Main addresses | Tested |
|---|---|---|---|
| Dashboard numbers | Dashboard | `GET /api/overview`, `/api/system/metrics` | browser |
| One-click reel | Reel Generator | `POST /api/generate` | browser: 1080×1920 MP4 with online voice, captions, music |
| Timeline editor | Video Editor | `POST /api/render/story`, `GET /api/assets/{id}/waveform` | browser: 1080×1350 (4:5) export with clip, image, split, sound effect |
| Long video to reels | Long Video | `POST /api/reels`, `/api/import` | page, suite |
| Translator | AI Video Translator | `POST /api/assistant/translate/draft`, `/render` | browser: English to Khmer with local gemma3:4b, burned subtitles |
| Script writer | AI Script Writer | `POST /api/storyboard` | browser: local gemma3:4b |
| Poster | AI Poster Generator | `POST /api/posters` | browser |
| Approvals | Approval Center | `/api/approvals` and its actions | browser: rejection with a test account; approval in suite |
| Publishing | Auto Publisher | `/api/publish/*` | page, suite. No real upload was made |
| Autopilot, Master Agent | Autopilot, Master | `/api/master/*` | page, suite |
| Models | AI Model Manager | `/api/models` and its actions | page, suite. No model was downloaded |
| Movies, sound design | Movie Studio, Sound Director | `/api/movie-projects/*` | page, suite |
| Voices | AI Voice Studio | `/api/voices/*`, `/api/voice-cleaner/*` | page, suite |
| Search | Top bar | `GET /api/search` | browser |

## Added for the redesign

`GET /api/system/metrics`, `GET /api/overview`, `GET /api/search`, `GET /api/assets/{id}/waveform`, `POST /api/posters`, `/api/models` (list, check, install, pause, load, unload, test, default, remove), `POST /api/assistant/translate/draft` and `/render`. Scenes also accept speed, rotation, fit, zoom, position and clip volume; render options accept sound effects and the 4:5 format. All existing addresses and fields are unchanged.

## Addresses by source file

| File (`frontend/src`) | Addresses |
|---|---|
| api.js | `GET/PATCH/DELETE /api/jobs/{jid}`<br>`POST/GET /api/assets` |
| components/AutoClone.jsx | `GET /api/assets/{aid}/content`<br>`GET /api/voice-cleaner/auto-clone/settings`<br>`GET/POST /api/voices/presets`<br>`PATCH/DELETE /api/voices/presets/{pid}`<br>`POST /api/jobs/{jid}/cancel`<br>`POST /api/tts/preview`<br>`POST /api/voice-cleaner/auto-clone` |
| components/JobPanel.jsx | `GET /api/jobs/{jid}/download.zip`<br>`GET/PATCH/DELETE /api/jobs/{jid}`<br>`POST /api/jobs/{jid}/duplicate` |
| components/Reel.jsx | `GET /api/assets/{aid}/thumbnail`<br>`GET /api/overview`<br>`POST/GET /api/jobs` |
| components/RenderSettings.jsx | `GET /api/capabilities`<br>`GET/POST /api/voices/presets`<br>`POST /api/music/{track_id}`<br>`POST /api/tts/preview` |
| components/SoundDirector.jsx | `POST/GET /api/movie-projects/{pid}/storyboards/{version}/sound`<br>`PUT /api/movie-projects/{pid}/storyboards/{version}/sound/{seq}` |
| components/StoryboardEditor.jsx | `GET /api/assets/{aid}/thumbnail`<br>`GET /api/capabilities`<br>`POST /api/ai/image`<br>`POST /api/captions/parse`<br>`POST /api/stock/import`<br>`POST /api/stock/search`<br>`POST /api/visuals/auto` |
| components/VoiceCleaner.jsx | `GET /api/voice-cleaner/cleanings/{cid}`<br>`GET /api/voice-cleaner/status`<br>`GET/PATCH/DELETE /api/assets/{aid}`<br>`GET/POST /api/voices/presets`<br>`POST /api/jobs/{jid}/cancel`<br>`POST /api/voice-cleaner/clean`<br>`POST /api/voice-cleaner/cleanings/{cid}/compare` |
| components/kit.jsx | `GET /api/assets/{aid}/waveform` |
| components/ui.jsx | `GET /api/assets/{aid}/thumbnail`<br>`POST/GET /api/assets` |
| editor/Inspector.jsx | `GET /api/assets/{aid}/content` |
| editor/Preview.jsx | `GET /api/assets/{aid}/content` |
| lib/live.js | `GET /api/capabilities`<br>`GET /api/overview`<br>`GET /api/system/metrics`<br>`POST/GET /api/jobs` |
| pages/AIImage.jsx | `GET /api/assets/{aid}/content`<br>`GET /api/capabilities`<br>`POST /api/ai/image` |
| pages/AIVideo.jsx | `DELETE /api/settings/keys/{name}`<br>`GET /api/settings`<br>`GET /api/text-ai`<br>`GET /api/video/generations`<br>`GET /api/video/providers`<br>`POST /api/text-ai/test`<br>`POST /api/video/colab-notebook`<br>`POST /api/video/estimate`<br>`POST /api/video/generate`<br>`POST /api/video/providers/{name}/enable`<br>`POST /api/video/providers/{name}/quota/reset`<br>`POST /api/video/providers/{name}/test`<br>`PUT /api/settings/keys` |
| pages/Agent.jsx | `GET /api/agent`<br>`POST /api/agent/mode`<br>`POST /api/agent/runs/{rid}/release` |
| pages/ApprovalCenter.jsx | `GET /api/approvals`<br>`GET /api/overview`<br>`GET /api/publish/accounts`<br>`GET /api/telegram`<br>`GET/PUT /api/approvals/{aid}` |
| pages/Assistant.jsx | `GET /api/assistant/export.zip`<br>`GET /api/assistant/posting-times`<br>`GET /api/assistant/preview`<br>`GET /api/assistant/status`<br>`GET /api/assistant/videos`<br>`GET /api/publish/platforms`<br>`GET/PUT /api/assistant/meta`<br>`POST /api/assistant/covers/text`<br>`POST /api/assistant/covers`<br>`POST /api/assistant/descriptions`<br>`POST /api/assistant/hashtags`<br>`POST /api/assistant/hook`<br>`POST /api/assistant/organic`<br>`POST /api/assistant/review`<br>`POST /api/assistant/revision`<br>`POST /api/assistant/titles`<br>`POST /api/assistant/translate-text`<br>`POST /api/assistant/translate`<br>`POST/GET /api/publish/jobs`<br>`POST/GET/DELETE /api/assistant/chat` |
| pages/Autopilot.jsx | `GET /api/supervisor`<br>`GET /api/trial`<br>`POST /api/supervisor/check`<br>`POST /api/trial/start`<br>`POST /api/trial/stop` |
| pages/Comments.jsx | `GET /api/comments/status`<br>`GET /api/comments`<br>`POST /api/comments/fetch`<br>`POST /api/comments/{cid}/ignore`<br>`POST /api/comments/{cid}/reply`<br>`POST /api/publish/oauth/{name}/start`<br>`POST/PUT /api/comments/{cid}/draft` |
| pages/CreateLong.jsx | `GET /api/assets/{aid}/content`<br>`GET /api/capabilities`<br>`POST /api/analyze`<br>`POST /api/render/long`<br>`POST /api/transcript/realign` |
| pages/CreateStory.jsx | `GET /api/capabilities`<br>`POST /api/render/story`<br>`POST /api/storyboard` |
| pages/Dashboard.jsx | `GET /api/approvals` |
| pages/Director.jsx | `GET /api/assets/{aid}/content`<br>`GET /api/director/options`<br>`GET /api/director/productions/{prod_id}`<br>`GET /api/publish/accounts`<br>`GET/POST /api/director/productions`<br>`GET/POST /api/movie-projects/{pid}/storyboards/{version}/reviews`<br>`GET/POST /api/movie-projects/{pid}/storyboards`<br>`GET/POST /api/movie-projects`<br>`POST /api/movie-reviews/{rid}/publish` |
| pages/Growth.jsx | `GET /api/assistant/analytics`<br>`GET /api/assistant/paid`<br>`GET /api/assistant/posting-times`<br>`GET /api/topics/categories`<br>`POST /api/assistant/paid/plans/{pid}/approve`<br>`POST /api/assistant/paid/plans/{pid}/cancel`<br>`POST /api/assistant/paid/plans`<br>`POST /api/assistant/strategy`<br>`PUT /api/assistant/paid/plans/{pid}` |
| pages/Hardware.jsx | `GET /api/hardware`<br>`GET /api/storage`<br>`POST /api/hardware/benchmark`<br>`POST /api/hardware/profile`<br>`POST /api/hardware/unload`<br>`POST /api/storage/cleanup` |
| pages/JobQueue.jsx | `GET /api/health`<br>`GET /api/overview`<br>`POST /api/jobs/{jid}/retry`<br>`POST/GET /api/jobs` |
| pages/Language.jsx | `GET /api/assistant/videos`<br>`GET /api/language/reviews`<br>`GET /api/lexicon/export.csv`<br>`GET/POST /api/lexicon`<br>`GET/PUT /api/language/captions`<br>`POST /api/captions/fix-timing`<br>`POST /api/language/review`<br>`POST /api/lexicon/import`<br>`POST /api/lexicon/spoken`<br>`POST /api/proofread`<br>`POST /api/tts/preview`<br>`PUT/DELETE /api/lexicon/{eid}` |
| pages/Manage.jsx | `GET /api/assets/{aid}/content`<br>`GET /api/assets/{aid}/thumbnail`<br>`GET /api/calendar.csv`<br>`GET /api/capabilities`<br>`GET /api/health`<br>`GET/PATCH/DELETE /api/assets/{aid}`<br>`GET/PATCH/DELETE /api/jobs/{jid}`<br>`POST /api/batch`<br>`POST /api/storyboard` |
| pages/Master.jsx | `GET /api/master/decisions`<br>`GET /api/master/readiness`<br>`GET /api/master`<br>`GET /api/notifications`<br>`GET /api/publish/accounts`<br>`GET /api/topics/categories`<br>`GET/POST /api/backups`<br>`GET/POST /api/payouts`<br>`GET/POST /api/reports/daily`<br>`GET/PUT /api/master/config`<br>`POST /api/master/run-now`<br>`POST /api/master/start`<br>`POST /api/master/state`<br>`POST /api/master/stop`<br>`POST /api/master/tasks/{tid}/{action}`<br>`POST /api/notifications/read`<br>`PUT /api/payouts/profile`<br>`PUT/DELETE /api/payouts/{pid}` |
| pages/Models.jsx | `GET /api/models/downloads`<br>`GET /api/models`<br>`POST /api/models/check` |
| pages/Money.jsx | `DELETE /api/money/entries/{eid}`<br>`GET /api/money/center`<br>`GET /api/money/export.csv`<br>`GET /api/money/summary`<br>`GET/POST /api/money/entries`<br>`POST /api/money/import`<br>`PUT /api/money/metrics` |
| pages/Monitor.jsx | `GET /api/health` |
| pages/Movie.jsx | `POST /api/movies` |
| pages/MovieStudio.jsx | `GET /api/movie-characters/{cid}/reference`<br>`GET /api/movie-projects/{pid}/characters`<br>`GET /api/movie-projects/{pid}/frames/{name}`<br>`GET /api/movie-projects/{pid}/memory`<br>`GET /api/movie-projects/{pid}/rough-cuts/{name}`<br>`GET /api/movie-projects/{pid}/scene-clips/{name}`<br>`GET /api/movie-projects/{pid}`<br>`GET /api/movie-studio/options`<br>`GET /api/music`<br>`GET/PATCH/DELETE /api/jobs/{jid}`<br>`GET/POST /api/movie-projects/{pid}/storyboards/{version}/reviews`<br>`GET/POST /api/movie-projects/{pid}/storyboards`<br>`GET/POST /api/movie-projects`<br>`GET/POST /api/voices/presets`<br>`POST /api/movie-characters/{cid}/voice-preview`<br>`POST /api/movie-projects/{pid}/characters/references`<br>`POST /api/movie-projects/{pid}/screenplay`<br>`POST /api/movie-projects/{pid}/storyboards/{version}/approve`<br>`POST /api/movie-reviews/{rid}/decision`<br>`POST/GET /api/assets`<br>`PUT /api/movie-characters/{cid}`<br>`PUT /api/movie-projects/{pid}/screenplays/{version}/scenes/{seq}`<br>`PUT /api/movie-projects/{pid}/storyboards/{version}/frames/{seq}` |
| pages/Planner.jsx | `GET /api/topics/categories`<br>`GET/DELETE /api/plans/{pid}`<br>`GET/POST /api/plans`<br>`PATCH /api/plan-items/{iid}`<br>`POST /api/plan-items/{iid}/prepare`<br>`POST /api/plan-items/{iid}/reel` |
| pages/Poster.jsx | `GET /api/assets/{aid}/content`<br>`POST /api/posters` |
| pages/ProductionAutopilot.jsx | `GET /api/approvals`<br>`GET /api/master`<br>`POST /api/master/start`<br>`POST /api/master/state`<br>`POST /api/master/stop` |
| pages/Projects.jsx | `GET /api/download.zip`<br>`POST/GET /api/jobs` |
| pages/Publisher.jsx | `DELETE /api/publish/jobs/{pid}`<br>`DELETE/PATCH /api/publish/accounts/{aid}`<br>`GET /api/analytics/status`<br>`GET /api/analytics`<br>`GET /api/publish/accounts/{aid}/creator_info`<br>`GET /api/publish/accounts`<br>`GET /api/publish/platforms`<br>`GET /api/reports/weekly/{week}/markdown`<br>`GET /api/reports/weekly/{week}`<br>`GET /api/settings`<br>`GET/PATCH/DELETE /api/jobs/{jid}`<br>`GET/POST /api/reports/weekly`<br>`POST /api/analytics/refresh`<br>`POST /api/publish/accounts/{aid}/test`<br>`POST /api/publish/jobs/{pid}/metrics`<br>`POST /api/publish/metadata`<br>`POST /api/publish/oauth/{name}/complete`<br>`POST /api/publish/oauth/{name}/start`<br>`POST/GET /api/jobs`<br>`POST/GET /api/publish/jobs` |
| pages/RealVideo.jsx | `GET /api/assets/{aid}/content`<br>`GET /api/realvideo/models`<br>`GET /api/realvideo/productions/{prod_id}/files/{name}`<br>`GET /api/realvideo/productions/{prod_id}`<br>`GET /api/realvideo/status`<br>`GET/POST /api/director/productions`<br>`GET/POST /api/movie-projects/{pid}/storyboards`<br>`GET/POST /api/movie-projects`<br>`GET/POST /api/realvideo/productions`<br>`POST /api/jobs/{jid}/resume`<br>`POST /api/realvideo/plan`<br>`POST /api/realvideo/productions/{prod_id}/shots/{shot_id}/review`<br>`POST /api/realvideo/productions/{prod_id}/start`<br>`POST /api/realvideo/qc` |
| pages/ReelStudio.jsx | `POST /api/generate`<br>`POST /api/storyboard`<br>`POST/GET /api/jobs` |
| pages/ReelsAuto.jsx | `GET /api/assets/{aid}/content`<br>`GET /api/download.zip`<br>`GET /api/imports`<br>`GET /api/jobs/{jid}/download.zip`<br>`GET /api/publish/accounts`<br>`POST /api/import/probe`<br>`POST /api/import`<br>`POST /api/reels/batch`<br>`POST /api/reels/{jid}/schedule`<br>`POST /api/reels` |
| pages/Research.jsx | `GET /api/research/audience`<br>`GET /api/research/gaps`<br>`POST /api/research/competitor`<br>`POST /api/research/discover`<br>`POST /api/research/keyword`<br>`POST /api/research/verify` |
| pages/Rights.jsx | `POST /api/assistant/rights`<br>`POST/DELETE /api/assistant/rights/confirm` |
| pages/Schedule.jsx | `GET /api/content-calendar`<br>`GET /api/publish/accounts`<br>`GET /api/topics/categories`<br>`GET/POST /api/schedules`<br>`POST /api/topics/suggest`<br>`PUT/DELETE /api/schedules/{sid}` |
| pages/ScriptWriter.jsx | `POST /api/storyboard` |
| pages/SoundStudio.jsx | `GET /api/assets/{aid}/content`<br>`GET /api/music`<br>`GET/POST /api/movie-projects/{pid}/storyboards`<br>`GET/POST /api/movie-projects`<br>`POST /api/music/{track_id}` |
| pages/Telegram.jsx | `DELETE /api/telegram/users/{uid}`<br>`GET /api/approvals`<br>`GET /api/telegram`<br>`POST /api/approvals/{aid}/approve`<br>`POST /api/approvals/{aid}/cancel`<br>`POST /api/approvals/{aid}/reject`<br>`POST /api/approvals/{aid}/resend`<br>`POST /api/telegram/pairing`<br>`POST /api/telegram/test-message`<br>`POST /api/telegram/test`<br>`PUT /api/telegram/config`<br>`PUT/DELETE /api/telegram/token` |
| pages/Translator.jsx | `GET /api/assets/{aid}/content`<br>`POST /api/analyze`<br>`POST /api/assistant/translate/draft`<br>`POST /api/assistant/translate/render`<br>`POST /api/captions/parse` |
| pages/Trends.jsx | `GET /api/trends/categories`<br>`GET /api/trends/status`<br>`POST /api/trends/ideas` |
| pages/VideoEditor.jsx | `POST /api/render/story`<br>`POST/GET /api/assets`<br>`POST/GET /api/jobs` |
| pages/Voices.jsx | `GET /api/capabilities`<br>`GET /api/voices/piper`<br>`GET /api/voices/status`<br>`GET/POST /api/voices/presets`<br>`PATCH/DELETE /api/voices/presets/{pid}`<br>`POST /api/tts/preview`<br>`POST /api/voices/piper/download`<br>`POST /api/voices/voxcpm/unload` |
| shell/Search.jsx | `GET /api/search` |
| shell/Topbar.jsx | `GET /api/notifications`<br>`POST /api/notifications/read` |
