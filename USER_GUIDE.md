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

## Good practice
- Check facts, names and dates in AI scripts before approving posts.
- Keep *Label as AI-generated content* on for AI visuals or voices.
- Use only media you own or that is licensed (stock items keep author/licence in the library and CREDITS.txt).
- Back up `data/` including `data/secret.key`.
