# Language support

One registry decides which languages the app may use: `app/languages.py`. The backend validates every language
target against it, and the frontend reads the same rules from `GET /api/languages`.

| Use | Languages |
|---|---|
| App interface | English (default), Khmer |
| Content: scripts, reels, movies, captions, Master Agent, planner, Telegram | Khmer (default), English (secondary) |
| AI Video Translator targets (machine translation + Edge TTS dubbing) | Khmer, English, Vietnamese, Chinese (Simplified), Japanese, Korean, French, Spanish, Indonesian |
| **Not supported** | **Thai** (`th`, `th-TH`, `tha`, "Thai", "ภาษาไทย") |

Other languages named in the product brief (German, Malay, Filipino, Hindi, Arabic, Portuguese, Russian) are **not
offered** yet: they have not been tested in this app. Only verified languages are listed.

## Thai policy

- Thai cannot be chosen as a generation, translation, dubbing, voice, subtitle, planner, Master Agent or Telegram
  language. Requests get a clear message: "Thai … is not supported by TUFU AI Studio".
- `DISABLED_LANGUAGES` (default `th,th-TH,tha`) lists disabled languages; Thai stays disabled even if the variable
  is emptied.
- Whisper: if an upload's speech is detected as Thai, transcription stops with "Thai speech detected: Thai
  transcription and translation are not supported".
- Telegram: "translate into Thai" (or the local AI reading a reply as Thai) is refused, never silently turned into
  English.
- Historical data is not changed: old jobs, videos and records stay as they are.
- Detecting Thai letters stays in the code on purpose (e.g. removing stray Thai words from Khmer narration).
- The policy is about application language only. Content may still discuss Thailand or Thai people as subjects;
  the YouTube trend region "TH" stays available for research.

Defaults: app language English, content language Khmer, secondary content language English, timezone
Asia/Phnom_Penh.
