# TUFU AI Reel Studio — User Guide (English)

ភាសាខ្មែរ: [USER_GUIDE_KM.md](USER_GUIDE_KM.md)

TUFU AI Reel Studio makes short vertical videos (reels) on your own computer, in English and Khmer, for free.
Open **http://localhost:8090** after starting the studio. Switch the interface language with **English / ខ្មែរ**
at the bottom of the left menu.

Workflow in one line: **make the short first, translate second, publish last.**

---

## 1. Start and stop

```powershell
docker compose up -d
```
Open http://localhost:8090. The **System** page shows whether FFmpeg, the worker, the AI models and the disk are OK.

```powershell
docker compose down
```
Your videos, settings and accounts stay in the `data/` folder. Back up `data/` **including `data/secret.key`**
(without it, saved keys and connected accounts cannot be read and must be entered again).

---

## 2. The menu (in order)

The left menu has five groups; click a group to open it. **Dashboard** is always at the top.

| Group | Menu | What it is for |
|---|---|---|
| Workspace | **AI Master Agent** | Daily workflow: plan → script → video → checks → posts → report (section 11) |
| | AI Assistant | Review, titles, hashtags, hook, cover, preview, posting kit, chat |
| | Language check | Check Khmer/English captions, scripts and translations; dictionary; Khmer check before publishing |
| Content | Content research, YouTube Trend Finder, Content planner | Real topics with sources; daily/weekly plans |
| | One-click reel, Video Editor, Text/Image to Video, AI movie, AI Image Generator | Make reels and clips (section 3) |
| | Long Video to Shorts, AI Video Translator, Text to Speech | Cut long videos, translate, voices |
| | Media library, Batch, Brand kit | Uploads with source and licence; many reels at once; colours, fonts, logo |
| Social | Social Accounts, Auto Publisher, Content Calendar | Connect accounts; approve posts; schedules and the content agent controls |
| | Comment replies, Organic Boost, Analytics, Publishing History | Replies you approve; free growth plan; official statistics; what was posted |
| Business | Copyright checker | Rights and licences of each video (same as the Assistant's Rights tab) |
| | Monetization & revenue | Program requirements vs your numbers; revenue ledger |
| | **Payout Center** | Where to set up payouts, thresholds, your payout records (no money moves here) |
| | **Business reports** | Daily reports from the agent |
| | Paid Promotion | Off by default; plan only, you pay in the official ads tool |
| System | AI Providers, Job manager, System, **Backup**, **Telegram Bot**, Settings | Free AI services and keys; all jobs; health; database backups; approvals on your phone (section 12); app credentials |

The round **chat button** at the bottom-right of every page opens the AI Assistant.

---

## 3. Make a reel

### One-click reel
1. Type a topic (Khmer or English), choose language and length (e.g. 30 s), press **Generate reel**.
2. The studio writes a script, chooses visuals, adds a voice and captions, and renders 1080×1920 MP4.
3. Optional **Real AI video clips**: *Auto mixed* uses AI video where a free provider is ready and other visuals
   elsewhere (each scene is labelled); *AI video only* stops with the reason instead of substituting.
4. Check the facts, names and dates in the script before you publish.

### Text to Video / Image to Video
- One real AI clip from a prompt, or an animation of your picture. The box under the form says **which provider and
  model will run and what it costs** before you press **Generate**.
- If no free provider can run, you may pick an explicit fallback (animated still or stock footage). It is labelled as
  such — a still image with camera movement is never called "AI video".
- Finished clips go to the **Media library**; **Add to storyboard** opens them in the Video Editor.

### AI movie
- Write a premise, optionally add characters with a fixed *look* and a reference image, choose length and number of
  scenes, press **Create movie**.
- When free quotas run out: **Finish with cinematic stills**, or **Pause until the quota resets** (the job continues
  by itself later). Character consistency is best effort.

### AI Image Generator
Still images from the local model or your own ComfyUI.

### Text to Speech
- Edge TTS voices (online, free, unofficial) for Khmer and English and more languages; preview before use.
- **Piper** voices run offline on your CPU (download one on the page and read its licence; Piper has no Khmer voice).
- VoxCPM2 voice cloning needs a consent statement: only clone your own voice or a voice you have permission for.
- You can always upload your own recorded audio instead.

### Long Video to Shorts
1. Give the source: upload a file, choose from the Media library, or paste a link (direct MP4/MOV/WEBM, a Google
   Drive file shared "Anyone with the link", or one YouTube/Facebook/TikTok/Vimeo video). **Validate link** shows the
   title, duration and platform without downloading.
2. Confirm that **you own the video or have permission**. Private, login-only, paid, live and DRM videos are refused.
3. **Generate reels**: transcription (Khmer or English), highlight detection, vertical crop, captions. You can edit
   the start/end, choose 15/30/60/90 s, center or fit crop, and turn captions/music on or off.
4. Scores are estimates of quality, never a promise of views.
5. Khmer transcripts are often wrong: in our test on real Khmer speech about half of the characters were wrong
   (names, numbers, similar-sounding spellings). Correct the captions in **Language check** before publishing.

### Video Editor
Edit the storyboard: scene text, order, duration, visuals, transitions, captions (SRT/VTT), voice, music volume,
brand colours and watermark. **Render preview (720p)** for a quick check, then **Render final (1080p)**.

### Batch, Projects, Brand kit
- **Batch**: several topics at once.
- **Projects** / **Publishing History**: everything you made and posted; download, retry, delete.
- **Brand kit**: colours, fonts, logo/watermark used in new reels.

---

## 4. AI Assistant (review → text → hook → cover → translate → preview → approve)

Open **AI Assistant**, pick a finished video, then use the tabs:

1. **Review** — measured checks (resolution, 9:16, length per platform, codecs, loudness, silence, black/frozen
   frames, subtitle speed/sync/language, rights) plus an optional AI opinion of the hook, story and clarity.
   The **0–100 score is an estimate of quality, not a prediction of views.** Tick the vision option only if a
   vision model (e.g. `gemma3`) is installed; it takes several minutes on CPU.
2. **Title & text** — titles in 9 styles and 10 languages, separate Facebook / TikTok / YouTube descriptions, and
   hashtag groups (main, niche, language, location). Nothing is called "trending" without real trend data.
   Source credit and the AI label are added automatically. Edit, then **Save**.
3. **Hook** — measures the first seconds and suggests a better opening. **Preview** shows 6 s; **Create improved
   video** makes a **new** video. The original is never changed.
4. **Cover** — sharpest frames (faces preferred), optional Khmer/English text. YouTube can use it as a thumbnail
   (verified channel only); TikTok uses a frame time; Facebook covers are set in Facebook.
5. **Translate** (also the **AI Video Translator** page) — new version with translated subtitles and an Edge TTS voice
   in km/en/th/vi/zh/ja/ko/fr/es/id. Check the translation before publishing.
6. **Preview & schedule** — simulated Facebook / TikTok / YouTube layouts (a simulation, not the real app), problems
   to fix, rights confirmation. **Save for my approval** queues the post; you approve it in **Auto Publisher**.
   Accounts set to the video's language are listed first. **Download posting kit** gives a ZIP for posting by hand:
   the video, captions (SRT/VTT), cover, `CREDITS.txt`, and per platform a `post.txt` with title, description,
   hashtags, the labels to switch on and the upload steps. Nothing is uploaded.
7. **Rights & monetization** — **Check rights & monetization** lists the licence of every asset (commercial use,
   credit needed), music, AI-disclosure items, reused-content risk and per-platform checklists with the policy link.
   Reels cut from imported footage are **blocked** until you click **Confirm my rights** (own footage, licensed, or
   public domain). Tick *Compare with my other videos* to find near-duplicates. It is a checklist, not legal advice.
8. **Organic Boost** — free improvement ideas from the review, your text and real statistics.

**Chat examples:** "Analyze this video", "Generate a better title", "Translate the description into Khmer",
"Improve the first three seconds", "Prepare this video for TikTok", "Is this video ready to publish?",
"What is the best time to post?", "Schedule three videos tomorrow". The chat only reads; anything that creates
something shows a button you must click. It never publishes or deletes, and it ignores instructions hidden inside
video transcripts.

---

## 5. Language check (Khmer and English text)

Machine-made Khmer is often wrong: scripts from the text AI, voices that mispronounce names, and speech recognition
(about half the characters wrong on real Khmer speech in our test). **Language check** has three tabs:

1. **Review & captions**
   - The list shows your Khmer videos and their status: *not checked*, *checked*, *needs changes*, *changed since
     check*. **Open** a video, or pick any video (English and translations too) under *Edit captions of any video*.
   - Edit the text and start/end of each caption. Click a time to play the video from there. Problems are listed
     under each caption with **Apply** for certain fixes; *Repeated syllables* marks a recognition loop.
   - For a translated video, the original-language caption is shown above each line, so you can fix the translation.
   - **Fix timing** removes overlaps and lengthens captions too short to read (the number in brackets is how many it
     can fix). **Save captions** updates the SRT/VTT files used for uploads and posting kits; the first save keeps a
     copy of the original. Captions burned into the picture and dubbed audio do not change: render again for that.
   - **Text checked: OK** or **Needs changes** (with a note).
2. **Proofread & listen** — paste a script or transcript, choose the language, **Check**. Rule checks run on your
   computer (Khmer: sign typed before the vowel, broken or doubled signs, repeated words, `.` instead of `។`;
   English: repeated words, spacing, capitals; both: dictionary spellings). **Use this text** applies the certain
   fixes. *Also ask the text AI* adds AI suggestions; they can be wrong, especially for Khmer, and are never applied
   by themselves. **Listen** plays the text with the voice, using your dictionary.
3. **Dictionary** — your names and words, one entry each:
   - *Correct spelling*: shown in captions and scripts.
   - *Say it as* (optional): how the voice should read it, e.g. `TUFU` → `ទូហ្វូ`. Captions still show the
     correct spelling.
   - *Wrong forms*: misspellings or what speech recognition writes, separated by `|`. They are corrected in new
     transcripts and flagged in proofreading and the caption editor.
   - **CSV** downloads the dictionary; choose a file and **Check CSV** shows what would change before **Import now**.

**Khmer check before publishing:** a Khmer video cannot be approved in Auto Publisher or exported as a posting kit
until you mark it **Text checked: OK**. If you edit its captions afterwards, check it again. To turn this off, set
`REQUIRE_KHMER_REVIEW=false` in `.env` and restart.

---

## 6. Publish (official APIs only, your approval required)

### Connect an account
1. Create your own free developer app for the platform (steps in [SOCIAL_MEDIA_SETUP.md](SOCIAL_MEDIA_SETUP.md)).
2. **Settings** (or **Social Accounts → developer app**): paste the client ID and secret → **Save**.
   They are stored encrypted and never shown again.
3. **Social Accounts → Connect** → sign in on the platform's own page → you return to the studio.
4. Optional: tick **Posts in: ខ្មែរ / English** on an account card. Khmer videos then suggest your Khmer accounts first,
   and accounts set to another language are marked. Reconnecting keeps this setting.

YouTube notes (tested): while your Google project is in *Testing*, add your Gmail under **Test users**, enable
**YouTube Data API v3**, and choose the account **that has the channel**. Uploads stay **private** until Google
audits your project. Facebook and TikTok are built but not yet live-tested.

### Post
1. AI Assistant → **Preview & schedule** (or a project → **Prepare for publishing**): check text, privacy, AI label.
2. **Save for my approval**, **Schedule**, or **Publish**.
3. **Auto Publisher**: **Approve**, **Cancel**, **Retry**, open the link. Nothing is posted without approval.
4. **Content Calendar → New schedule**: automatic daily/weekly reels. Default times 07:00, 12:00, 19:00
   (Asia/Phnom_Penh), up to three per day; every post waits for your approval by default.
5. No direct publishing for a platform yet? Use **Download posting kit** (AI Assistant → Preview & schedule) and post
   by hand.

### Content agent (top of Content Calendar)
- **Running**: schedules make videos at their times. Each finished video is checked: a generic offline template
  script, too little narration or a rights problem puts it under **Held for your review** instead of creating posts.
  **Reviewed: create posts for approval** releases it; the posts still wait for your approval.
- **Pause**: no new scheduled videos start; videos already rendering finish; approved posts still upload.
- **Emergency stop**: cancels scheduled renders, starts and retries no uploads, and asks uploads in progress to stop.
  Nothing is deleted. Press **Resume** to start again. You can type a reason; it is shown on the card.

### Comment replies
Reads comments of your YouTube videos through the official API (click **Allow comment access** once and approve it on Google). Comments are
sorted into questions, complaints, praise and spam, with a draft reply. A reply is posted only when you press
**Post reply** on that comment.

---

## 7. Grow

Nothing here guarantees views, followers or income.

- **Content research**: *Discover* (what people read yesterday on Khmer and English Wikipedia, optional YouTube
  trending), *Keyword* (interest over the last 7 days vs the 7 before), *Public channel* (official API), *Content
  gaps*, *Your audience* (from your own statistics) and *Fact check* (is each sentence of a script found in the source;
  names that are not found are listed). Every result keeps its sources and retrieval time; a number that could not be
  fetched is shown as unavailable, not 0. "Found in source" does not mean proven.
- **Content planner**: daily/weekly plans with topic, hook, script, visuals, platforms and time slot, with duplicate
  warnings. **Make reel** renders an item; publishing still needs your approval. Without a text AI the script is
  built from the source text; rewrite it in your own words.
- **YouTube Trend Finder**: trending videos by region and keyword search through the official YouTube API (free API key
  or the connected account), with a daily quota budget. Use it for ideas; never copy titles or videos.
- **Monetization & revenue**: *Monetization Center* shows each program's official requirements (YouTube Partner
  Program, TikTok Creator Rewards, Facebook programs) with the source link and the date checked, next to numbers you
  copy from the platforms. Unknown numbers stay unknown; the platform still reviews you. *Revenue* records income and
  costs as actual, platform-reported or estimate (never added together), per currency, with CSV export/import.
- **Weekly report** (Analytics): statistics refresh every 12 hours; every Monday a report compares the week with the
  one before, with recommendations.
- **Analytics** / **Organic Boost**: statistics come only from the official platform APIs. A missing number is shown
  as *missing*, never as 0. Best platform/language/hour/length appear after at least 3 measured posts; suggested
  posting times from your own data after 10 measured posts (before that: 07:00, 12:00, 19:00 defaults).
- **Content plan**: daily/weekly topics that do not repeat used topics.
- **No fake engagement**: no bought views, likes, followers, bots or spam comments.
- **Paid Promotion**: off by default (`PAID_BOOST_ENABLED=false`). When on, it only prepares a plan; you type
  `APPROVE <amount> USD` for that exact plan, then create and pay for the ad yourself in Meta Ads Manager, TikTok Ads
  Manager or Google Ads. The studio never creates, activates or funds campaigns.

---

## 8. AI providers and keys (all optional, free)

- **Text AI**: paste a free Gemini key (Google AI Studio) → **Save** → **Test connection**. Gemini writes first;
  local Ollama is used when Gemini fails or when you choose *Ollama only*. Gemini's free tier lets Google use what
  you send, so do not put private information in topics.
- **AI Providers** page: each AI video provider with cost class (Free / Free trial / Paid / Unknown), today's usage,
  free quota left, enable switch, **Test connection** (no generation) and key field. Hugging Face Spaces must be
  switched on first; the Google Colab card gives a notebook you run yourself; Kaggle weekly GPU hours can be set
  there. Unknown pricing is never treated as free. See [FREE_VIDEO_API_SETUP.md](FREE_VIDEO_API_SETUP.md).

---

## 9. Good practice

- Use only media you own or that is licensed. Stock items keep author/licence in the library and `CREDITS.txt`.
- Keep **Label as AI-generated content** on for AI visuals or voices.
- Check facts, translations and hashtags before approving a post. Check Khmer captions in **Language check**.
- Add recurring names (people, places, brands) to the **Dictionary** once; they are spelled and pronounced right after.
- Do the first post on a new platform as **private** or **draft**.

## 10. Troubleshooting

| Problem | What to do |
|---|---|
| Page does not open | `docker compose ps`; start Docker Desktop; `docker compose up -d` |
| AI text is slow or fails | Gemini free limit reached → it falls back to Ollama; check **AI Providers** |
| Khmer captions look wrong | **Language check → Review & captions**: fix the text, **Fix timing**, **Save captions**; burned-in captions need a new render |
| "Khmer text not yet checked by a person" | Open the video in **Language check**, check it, press **Text checked: OK** |
| A name is misspelled or mispronounced every time | Add it to **Language check → Dictionary** (correct spelling, *Say it as*, wrong forms) |
| Posting kit / approval refused: "Built from imported footage" | AI Assistant → **Rights & monetization** → **Confirm my rights** |
| A scheduled video is "Held for your review" | Check it, fix the script or rights, or press **Reviewed: create posts for approval** |
| Nothing is generated or uploaded any more | Content Calendar → Content agent may be paused or stopped → **Resume** |
| Google "Error 403: access_denied" | Add your Gmail as a **Test user** in the Google project |
| "YouTube … 403" after sign-in | Enable **YouTube Data API v3** in the same Google project |
| "This Google account has no YouTube channel" | Pick the channel (Brand Account) at sign-in, or create a channel |
| A job is stuck | **Projects** / **Auto Publisher** → Cancel, then Retry |

---

## 11. AI Master Agent

**Workspace → AI Master Agent** runs the daily workflow for you with the studio's own tools. It is off until you press
**Start agent**.

1. Open **Setup wizard** and go through the 8 steps: accounts, monetization links, categories, languages, videos per
   day, publishing times and platforms, permission mode and allowed accounts, then the readiness check.
2. Choose a mode: **Manual** (you press Make reel for each planned video), **Assisted** (videos made automatically,
   every post waits for your approval — the default) or **Autonomous** (posts approved automatically only for accounts
   you tick, and only when `.env` allows it; TikTok always waits).
3. Press **Start agent**. The **Control center** shows today's plan: each video's status, Release (held video),
   Continue (after you rewrote a script), Retry and Skip.
4. **Pause**, **Resume** and **Emergency stop** are at the top. Emergency stop cancels unfinished agent work and
   deletes nothing.
5. **Business reports** shows the daily report; **Payout Center** records payouts (last 4 characters only, never
   passwords or codes); **Backup** makes a copy of the database.

Without a text AI (Ollama or a free Gemini key) the agent plans topics but does not make generic filler videos: it
asks you for a script instead. More in AI_AGENT_GUIDE.md, MONETIZATION_GUIDE.md and SOCIAL_ACCOUNT_SETUP.md.

---

## 12. Telegram bot (approve from your phone)

1. In Telegram, send `/newbot` to **@BotFather** and copy the token it gives you (keep it secret).
2. In the studio open **System → Telegram Bot**, paste the token, press **Save token**, then **Test connection**, and
   switch **Telegram integration on**.
3. Press **Create pairing code** and send `/start CODE` to your bot. It answers *Paired*.
4. From now on every finished video arrives in Telegram with its title, text, hashtags, accounts and schedule. Press
   **Approve all** (or one platform), **Reject**, **Regenerate**, **Improve with AI**, edit the text, or change the
   cover, language, schedule or accounts. You can also reply in plain words, e.g. *"Schedule tomorrow at 7 PM"*; the
   bot asks **Yes/No** first.
5. A change after approving (text, schedule, accounts, a new version) means the video must be approved again. Requests
   not answered within 24 hours expire and are never approved automatically.
6. `/pause`, `/resume` and `/stop` control the AI agent; `/report`, `/analytics`, `/revenue` and `/payout` show your
   real numbers (read-only). The daily report arrives at 22:00.

The **Publishing approvals** list at the bottom of the same page shows the same decisions as Telegram. Details:
TELEGRAM_BOT_SETUP.md.

---

## 13. Autopilot: quality checks, repairs, health and the 7-day trial

- **Telegram only approvals**: System → Telegram Bot → *Who may approve publishing* → **Telegram only**. Then only
  your phone can approve; the web page shows the requests but cannot approve them.
- Every video is checked before you see it (sound, loudness, picture, length, subtitles, title, licences). The card
  shows the result and a **📋 Quality report** button. A video that fails is not sent for approval: the agent tries to
  fix it (up to 3 times) and otherwise sends you the reasons. A video made with voice "none" is silent on purpose and is
  not failed for that.
- **AI Master Agent → Control** shows **System health** (checked every 5 minutes) and the **Seven-day production
  trial**: press *Start 7-day trial* after starting the agent; each day's real numbers appear in the table and in the
  22:00 Telegram report. `/health` and `/trial` work in Telegram too.
- More: PRODUCTION_AUTOPILOT_GUIDE.md, QUALITY_CONTROL_GUIDE.md, SEVEN_DAY_PRODUCTION_GUIDE.md.
