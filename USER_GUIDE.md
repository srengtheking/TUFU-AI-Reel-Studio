# TUFU AI Reel Studio — user guide

Open http://localhost:8090 (after `docker compose up -d`). Switch English/ខ្មែរ at the bottom of the sidebar.

## Make a reel
- **One-click AI Reel**: type a topic, pick language and length, press *Generate reel*. Optional *Real AI video
  clips*: *Auto mixed* uses AI video where a free provider is ready and other visuals elsewhere (each scene is
  labelled), *AI video only* fails with the reason instead of substituting.
- **Text to Video / Image to Video** (or the *Generate Video* button): one real AI clip from a prompt or an image.
  The box under the form says which provider/model will run and what it costs before you press Generate.
  If no provider can run you can pick an explicit fallback (animated still or stock footage, labelled as such).
  Finished clips are saved in the Media Library; *Add to storyboard* opens them in the Video Editor.
- **AI movie**: write a premise, optionally add characters with a fixed *look* and a reference image, then pick
  the length and number of scenes and press *Create movie*.
  - Each scene gets a free AI video clip when a provider has quota left. Otherwise it gets a still image animated
    with dolly or pseudo-parallax camera moves; the result labels which kind each scene is.
  - *When free quotas run out*: **Finish with cinematic stills**, or **Pause until the quota resets**. A paused job
    waits in the queue and continues by itself.
  - Character consistency is best effort: the same descriptions and seed are used in every scene, and the reference
    image is the start frame.
- **AI Image Generator**: still images from the local model or ComfyUI.
- **Text to Speech**: voices, previews and voice presets (VoxCPM2 cloning requires a consent statement).
  **Piper** voices run offline on the CPU. Download one on the Voices page and read its licence card. Piper has no
  Khmer voice.
- **Long Video to Shorts**: highlight detection, trimming, vertical crop, captions.
- **Video Editor**: storyboard, scene order, timing, captions, music, brand.

## Providers and keys
**Text AI** (top of AI Providers): paste a free Gemini API key from Google AI Studio → *Save* → *Test connection*.
Scripts, topic ideas, titles and hashtags are then written by Gemini first; local Ollama is used when Gemini fails
or when you choose *Ollama only*. The storyboard shows which AI wrote it. Gemini's free tier lets Google use the text
you send to improve its products, so do not put private information in topics.

**AI Providers** shows each AI video provider, its cost class (Free / Free trial / Paid / Unknown), today's usage,
last success/error, an enable switch, *Test connection* (no generation) and a key field. Free providers also show
their tracked free quota (used / left / reset time). Hugging Face Spaces must be switched on first, and the
*Google Colab* card downloads a notebook you run yourself on Colab's free GPU. Keys are encrypted and
cannot be read back. **Settings** holds the publishing app credentials and shows the current `.env` flags.
See FREE_VIDEO_API_SETUP.md.

## Publish
1. **Social Accounts** → enter your developer app credentials → **Connect** (SOCIAL_MEDIA_SETUP.md).
2. Open a finished project → **Prepare for publishing** → review text, thumbnail, privacy → Publish, Schedule or
   Save for approval.
3. **Auto Publisher** shows every post per platform with Approve / Cancel / Retry and links.
4. **Content Calendar** → *New schedule* for automatic daily/weekly reels (default 07:00, 12:00, 19:00,
   Asia/Phnom_Penh). By default every post waits for your approval.
5. **Publishing History** and **Analytics** (YouTube statistics from the official API).
See AUTO_PUBLISHER_GUIDE.md.

## AI Assistant (review → metadata → hook → cover → translate → preview → approve)
Workflow: *Shorts first, translation second, publishing last.* Open **AI Assistant** (or the round chat button at the
bottom-right of every page), pick a finished reel, then use the tabs:
1. **Review** — verified checks (resolution, 9:16, duration per platform, codecs, loudness, silence, black/frozen
   frames, subtitle speed/sync/language, rights, Facebook/TikTok/YouTube limits) plus an optional text-AI opinion of
   the hook, story and clarity. The 0–100 score is an *estimate of quality*, never a prediction of views. Frames are
   judged by AI only if a vision model (e.g. `gemma3`) is installed in Ollama and you tick the option.
2. **Title & text** — titles in 9 styles and 10 languages (Khmer is written as natural Cambodian Khmer), separate
   Facebook / TikTok / YouTube descriptions, grouped hashtags (main, niche, language, location). Nothing is called
   “trending” (no verified trend data). Source attribution and the AI label are added automatically. Edit, then **Save**.
3. **Hook** — measures the first seconds (silence, black, first subtitle) and suggests better openings and on-screen
   text. **Preview** renders 6 s at 720p; **Create improved video** makes a NEW video (trim + text); the original stays.
4. **Cover** — the sharpest well-exposed frames (faces preferred), optional Khmer/English text. YouTube can use it as a
   custom thumbnail (verified channel); TikTok only uses a frame time; Facebook covers are set in Facebook itself.
5. **Translate** (also the **AI Video Translator** page) — new version with translated subtitles and an Edge TTS voice
   in km/en/th/vi/zh/ja/ko/fr/es/id. Reels cut from a long video are re-rendered so the old captions are not underneath.
   Check the translation before publishing.
6. **Preview & schedule** — simulated Facebook Reels / TikTok / YouTube Shorts layouts with your text, compatibility
   problems, rights confirmation and AI label. **Save for my approval** queues it; approve it in **Auto Publisher**.
7. **Organic Boost** — free improvement plan from the review, your saved text and real analytics.

Chat examples: “Analyze this video”, “Generate a better title”, “Translate the description into Khmer”, “Improve the
first three seconds”, “Prepare this video for TikTok”, “Schedule three videos tomorrow”, “Recommend which video I
should promote”. The chat only reads; anything that creates something shows a button you must click, and it never
publishes or deletes.

**Organic Boost page** — official metrics per post (missing ≠ zero), best platform/language/hour/length once there are
at least 3 measured posts, posting times from your data after 10 measured posts (otherwise the default 07:00, 12:00,
19:00), and a daily/weekly content plan that skips used topics.

**Paid Promotion page** — off by default (`PAID_BOOST_ENABLED=false`). When enabled it only prepares a plan; you type
`APPROVE <amount> USD` for that exact plan, then create and pay for it yourself in Meta Ads Manager, TikTok Ads Manager
or Google Ads. The app never creates, activates or funds campaigns, and any budget change needs a new approval.

## Good practice
- Check facts, names and dates in AI scripts before approving posts.
- Keep *Label as AI-generated content* on for AI visuals or voices.
- Use only media you own or that is licensed (stock items keep author/licence in the library and CREDITS.txt).
- Back up `data/` including `data/secret.key`.
