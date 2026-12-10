# Auto Publisher and Content Calendar

## Publishing one video
1. Finish a reel (One-click, Text/Image to Video, editor, Long video).
2. Project → **Prepare for publishing** (or Auto Publisher → *Publish a finished video*).
3. Review the preview and thumbnail; edit title, description, hashtags (*Suggest with AI* uses Ollama when
   installed, otherwise a template). Keep *Label as AI-generated content* on for AI content.
4. Choose accounts and per-platform options (privacy, TikTok settings), optionally a time.
5. **Publish/Schedule** (asks for confirmation, counts as your approval) or **Save for approval**.

Each account gets its own publish job: `awaiting_approval → queued → uploading → processing →
published | scheduled | draft | sent_to_inbox`, or `retry` (network/5xx/429: backoff 1, 2, 4, 8 min … up to 1 h,
4 attempts) / `failed` (permission, validation) / `cancelled`. One platform failing never changes the others.
The same video is never queued twice for the same account (idempotency key), and an interrupted upload resumes
(YouTube resumable session, Facebook video id, TikTok chunk index) instead of creating a second post.

The background publisher runs inside the worker every 10 s. YouTube and Facebook hold scheduled posts on their
side; TikTok posts at the scheduled time only while the studio runs.

## Schedules (Content Calendar)
Defaults: time zone **Asia/Phnom_Penh**, publish at **07:00, 12:00, 19:00**, **3 videos/day**, generation starts
90 min before each slot. Per schedule: daily or weekly (weekdays), times, videos/day, category (Cambodian history,
world history, education, facts, technology, travel, motivation, nature, science, storytelling, custom list),
language (km/en), duration, visual source, Edge voice, caption style, target accounts.

- Every slot runs at most once (unique schedule + slot key), also with several workers.
- Missed slots (studio off) are still generated within the catch-up window (default 120 min after the slot);
  older ones are recorded as *missed* — there is no backlog after downtime.
- `DAILY_VIDEO_LIMIT` (default 3) caps scheduler generations per day; extra slots are *skipped*.
- Topics are never repeated (normalised text + similarity check against the topic history). Ollama suggests
  evergreen, factual subjects (no invented trends); without Ollama a curated offline list is used.
- Pause/resume per schedule.

**Approval mode (default):** videos are generated automatically and their posts wait in Auto Publisher as
*Awaiting approval* — review the facts in the script and approve. Fully automatic publishing needs all three:
`AUTO_PUBLISH_ENABLED=true`, `REQUIRE_PUBLISH_APPROVAL=false` and *Publish automatically* on the schedule.
Scheduled TikTok targets use inbox (draft) mode.

## History and analytics
Publishing History lists finished posts with links. *Fetch statistics* calls the official API: YouTube returns
views, likes, comments (`videos.statistics`). Facebook and TikTok statistics need permissions the studio does not
request (`read_insights`, `video.list`), so they are reported as unavailable — numbers are never estimated.
