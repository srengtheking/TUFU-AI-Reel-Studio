# Live integration status

What has been verified against the real services, what only has automated (simulated) tests, and what needs you.
Updated 2026-12-07. "Live" = done with real accounts on this PC; "simulated" = automated tests with fakes.

| Integration | Status | Evidence / what is missing |
|---|---|---|
| Telegram bot: connection, pairing, notifications, video + approval card, commands | **Live** | TELEGRAM_BOT_TEST_REPORT.md |
| Telegram: Details, Improve, Accounts, Reject + reason, Regenerate | **Live** | same report (2 bugs found and fixed) |
| Telegram: Approve → publish | **Live** (YouTube, private) | request `aa1eadb9`, YouTube video `tVQuAKIutpU` |
| Telegram: Title edit + old button refused, plain-language edit, expiry, rate limits, 409 conflict, restart with open request, emergency stop/resume, TELEGRAM_ONLY gate | **Simulated** | `tests/test_telegram.py`; live checks still open (below) |
| Telegram: Khmer rendering on the phone | **Not verified** | needs the owner to switch Message language to ខ្មែរ and look |
| Telegram: daily report delivery | **Not verified live** | first 22:00 report pending |
| YouTube: OAuth connection | **Live** | 1 connected account |
| YouTube: private upload | **Live** | 2 private uploads (`W6EoTnPd3tE`, `tVQuAKIutpU`) |
| YouTube: analytics (views, likes, comments) | **Live** | YouTube Data API v3 metrics stored (e.g. 1 view on the first upload) |
| YouTube: metadata editing after upload, scheduled publishing, public publishing | **Not tested** | public publishing needs your explicit approval per video |
| Facebook Pages / Reels | **Not connected** | needs a Meta app + Page (SOCIAL_ACCOUNT_SETUP.md); publishing code is covered by simulated tests only |
| TikTok | **Not connected** | needs a TikTok developer app; direct posting needs TikTok's audit; inbox upload is the default |
| Ollama (local AI) | **Live** | Master Agent run produced a reel earlier (TEST_REPORT.md); models qwen2.5:3b, gemma3:4b |
| Edge TTS (online, unofficial, free) | **Live** | regenerated video has AAC narration |
| Quality control + automatic repair | **Live** (one agent video) | job 250cac56: -20.3 → -14.3 LUFS by automatic repair, original kept; held for the owner (fact evidence missing, Khmer text unchecked), no card sent |
| Supervisor, 7-day trial | **Simulated** | `tests/test_supervisor.py`; runs in the rebuilt worker |
| Revenue | **None recorded** | no revenue entries; earnings are never estimated |

## Owner actions needed

1. Choose **Telegram only** under System → Telegram Bot → *Who may approve publishing* (or confirm it is already set).
2. Facebook / TikTok: create the developer apps and connect the accounts (SOCIAL_ACCOUNT_SETUP.md).
3. Live Telegram checks still open: edit a title and press an old button; reply in plain words; switch to Khmer and
   look at a card on the phone; wait for the 22:00 report; `/stop` then `/resume`.
4. Start the AI Master Agent and, when ready, the seven-day trial (SEVEN_DAY_PRODUCTION_GUIDE.md).
