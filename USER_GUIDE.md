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

| Menu | What it is for |
|---|---|
| Dashboard | Recent jobs, quick buttons, system status |
| Long Video to Shorts | Cut a long video (file or link) into reels |
| AI Video Translator | New version of a video in another language (subtitles + voice) |
| Text to Video / Image to Video | One AI video clip from a prompt or an image |
| Video Editor | Storyboard, scenes, timing, captions, music, brand |
| Media library | All your uploads, AI clips and stock items with source and licence |
| AI Assistant | Review, titles, descriptions, hashtags, hook, cover, preview, chat |
| Auto Publisher | Every post: approve, cancel, retry, open link |
| Social Accounts | Connect YouTube, Facebook Page, TikTok (official login) |
| Content Calendar | Automatic daily/weekly schedules |
| Organic Boost | Free growth plan from real statistics |
| Paid Promotion | Off by default; plan only, you pay in the official ads tool |
| Analytics | Official statistics of published posts |
| AI Providers | Free AI services, keys, quotas, test buttons |
| Settings | Publishing app credentials and current flags |
| One-click reel, AI movie, AI Image Generator, Text to Speech, Projects, Publishing History, Batch, Brand kit, System | Extra tools (below) |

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
7. **Organic Boost** — free improvement ideas from the review, your text and real statistics.

**Chat examples:** "Analyze this video", "Generate a better title", "Translate the description into Khmer",
"Improve the first three seconds", "Prepare this video for TikTok", "Is this video ready to publish?",
"What is the best time to post?", "Schedule three videos tomorrow". The chat only reads; anything that creates
something shows a button you must click. It never publishes or deletes, and it ignores instructions hidden inside
video transcripts.

---

## 5. Publish (official APIs only, your approval required)

### Connect an account
1. Create your own free developer app for the platform (steps in [SOCIAL_MEDIA_SETUP.md](SOCIAL_MEDIA_SETUP.md)).
2. **Settings** (or **Social Accounts → developer app**): paste the client ID and secret → **Save**.
   They are stored encrypted and never shown again.
3. **Social Accounts → Connect** → sign in on the platform's own page → you return to the studio.

YouTube notes (tested): while your Google project is in *Testing*, add your Gmail under **Test users**, enable
**YouTube Data API v3**, and choose the account **that has the channel**. Uploads stay **private** until Google
audits your project. Facebook and TikTok are built but not yet live-tested.

### Post
1. AI Assistant → **Preview & schedule** (or a project → **Prepare for publishing**): check text, privacy, AI label.
2. **Save for my approval**, **Schedule**, or **Publish**.
3. **Auto Publisher**: **Approve**, **Cancel**, **Retry**, open the link. Nothing is posted without approval.
4. **Content Calendar → New schedule**: automatic daily/weekly reels. Default times 07:00, 12:00, 19:00
   (Asia/Phnom_Penh), up to three per day; every post waits for your approval by default.

---

## 6. Grow

- **Analytics** / **Organic Boost**: statistics come only from the official platform APIs. A missing number is shown
  as *missing*, never as 0. Best platform/language/hour/length appear after at least 3 measured posts; suggested
  posting times from your own data after 10 measured posts (before that: 07:00, 12:00, 19:00 defaults).
- **Content plan**: daily/weekly topics that do not repeat used topics.
- **No fake engagement**: no bought views, likes, followers, bots or spam comments.
- **Paid Promotion**: off by default (`PAID_BOOST_ENABLED=false`). When on, it only prepares a plan; you type
  `APPROVE <amount> USD` for that exact plan, then create and pay for the ad yourself in Meta Ads Manager, TikTok Ads
  Manager or Google Ads. The studio never creates, activates or funds campaigns.

---

## 7. AI providers and keys (all optional, free)

- **Text AI**: paste a free Gemini key (Google AI Studio) → **Save** → **Test connection**. Gemini writes first;
  local Ollama is used when Gemini fails or when you choose *Ollama only*. Gemini's free tier lets Google use what
  you send, so do not put private information in topics.
- **AI Providers** page: each AI video provider with cost class (Free / Free trial / Paid / Unknown), today's usage,
  free quota left, enable switch, **Test connection** (no generation) and key field. Hugging Face Spaces must be
  switched on first; the Google Colab card gives a notebook you run yourself; Kaggle weekly GPU hours can be set
  there. Unknown pricing is never treated as free. See [FREE_VIDEO_API_SETUP.md](FREE_VIDEO_API_SETUP.md).

---

## 8. Good practice

- Use only media you own or that is licensed. Stock items keep author/licence in the library and `CREDITS.txt`.
- Keep **Label as AI-generated content** on for AI visuals or voices.
- Check facts, translations and hashtags before approving a post.
- Do the first post on a new platform as **private** or **draft**.

## 9. Troubleshooting

| Problem | What to do |
|---|---|
| Page does not open | `docker compose ps`; start Docker Desktop; `docker compose up -d` |
| AI text is slow or fails | Gemini free limit reached → it falls back to Ollama; check **AI Providers** |
| Khmer captions look wrong | Report the video; Noto Sans Khmer is used — check line breaks in the preview |
| Google "Error 403: access_denied" | Add your Gmail as a **Test user** in the Google project |
| "YouTube … 403" after sign-in | Enable **YouTube Data API v3** in the same Google project |
| "This Google account has no YouTube channel" | Pick the channel (Brand Account) at sign-in, or create a channel |
| A job is stuck | **Projects** / **Auto Publisher** → Cancel, then Retry |
