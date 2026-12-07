# Telegram bot — setup (free, local, about 5 minutes)

The bot sends every finished video to your phone and lets you approve, reject, edit, regenerate or reschedule it,
and pause or stop the AI agent. It uses the official Telegram Bot API with **long polling**: no public address, no
open port, no VPS, no paid Telegram feature. Nothing is published without an approval.

**Status (2026-12-07):** connection, pairing, notifications, the video + approval card and commands tested live with
the real Telegram; the card buttons are covered by automated tests only so far. See TELEGRAM_BOT_TEST_REPORT.md.

## 1. Create the bot (in Telegram)

1. Open Telegram, search for **@BotFather** (blue tick) and send `/newbot`.
2. Choose a name (e.g. *TUFU Studio*) and a username ending in `bot` (e.g. `my_tufu_studio_bot`).
3. BotFather replies with a **token** like `123456789:AA…`. Treat it like a password: anyone with it controls the bot.
   Do not paste it into chats, screenshots or git.

## 2. Connect it to the studio

Start the services (the `telegram` service is new; it stays idle until you enable it):

```powershell
docker compose up -d --build
```

In the studio (http://localhost:8090) open **System → Telegram Bot**:

1. Paste the token into **Bot token** → **Save token** (stored encrypted in `data/`; the page only shows the bot ID
   and the last 3 characters). Or set `TELEGRAM_BOT_TOKEN=` in `.env` and restart.
2. **Test connection** → shows `@your_bot: OK`.
3. Switch on **Telegram integration on**.
4. **Create pairing code** → open the link the page shows and press **Start** in Telegram (or type the 8-character
   code in your private chat with the bot; valid 10 minutes, one use). Tapping a plain `/start` does **not** pair.
   The bot answers *Paired*. Your private chat now receives approvals and reports.
5. **Send test notification** → arrives within a few seconds.

Alternative to pairing: put your numeric Telegram user ID in `TELEGRAM_ADMIN_USER_IDS` (comma-separated) and send
`/start` to the bot from that account.

Only paired users (or `.env` admins) in their own chat (or `TELEGRAM_ADMIN_CHAT_ID`) can use the bot; anyone else
gets "This bot is private" (once per hour) and is logged.

## 3. Daily use

- **AI Master Agent** videos (and videos you request with `/generate`) arrive as a video + a card: title, video ID,
  revision, duration, resolution, language, measured quality score, copyright check, description, hashtags,
  accounts, schedule and the time the request expires.
- Videos above Telegram's 50 MB upload limit are sent as a compressed **preview**; the final video is not changed.
- Buttons: **Approve all**, **✅ YouTube / Facebook / TikTok** (only the platforms on that video), **Reject**,
  **Regenerate**, **Improve with AI**, **Title / Description / Hashtags** (send the new text as your next message),
  **Cover**, **Language**, **Schedule**, **Accounts**, **Details**, **Cancel publishing**.
- Or reply to a video's message in plain words: *"Change title to Khmer"*, *"Make the description shorter"*,
  *"Generate better hashtags"*, *"Improve the first three seconds"*, *"Change voice to female"*, *"Translate this
  video into English"*, *"Schedule tomorrow at 7 PM"*, *"Publish only to Facebook"*, *"Reject this video and create a
  new topic"*. The bot repeats which video and accounts it will change and waits for **Yes**.
- Any change (text, cover, schedule, accounts, a new render) cancels earlier approvals of that video and sends a new
  card. A regenerated or translated video is a new revision and always needs a new approval.
- Unanswered requests expire after `TELEGRAM_APPROVAL_TIMEOUT_HOURS` (default 24 h, reminder at half time) and are
  **never** approved automatically. Ask again from the web page (**Ask again**).

Commands: `/dashboard` `/pending` `/generate` `/approveall` `/schedule` `/published` `/analytics` `/revenue`
`/payout` `/report` `/agent` `/pause` `/resume` `/stop` `/settings` `/cancel` `/help`. Money commands are read-only:
no transfers, no payout changes.

## 4. What approval means

- Approvals are stored with the request ID, video revision, video content hash, metadata revision, platform,
  account, publishing settings, schedule, who approved (Telegram user ID or `web`) and when.
- Right before every upload the publishing worker checks again that an approval exists for exactly this video file,
  text, account and settings. If anything changed, nothing is uploaded and a new approval is requested.
- `TELEGRAM_REQUIRE_APPROVAL=true` (default) means a person must approve every post, on the web page or in
  Telegram. Automatic approval rules (`AUTO_PUBLISH_ENABLED`, the agent's autonomous mode) are blocked while it is true.
- Telegram approval does not replace the platform's own rules: YouTube posts default to private, Facebook posts to
  DRAFT, TikTok goes to your TikTok inbox where you finish the post. Without a connected account you get the video and
  text to post by hand.

## 5. Settings

On the page (saved values win over `.env`): message language (English / ខ្មែរ), time zone, daily report time
(default 22:00 Asia/Phnom_Penh), approval expiry, extra chat ID and which notifications you want (approvals are always
on). `.env` keys: see `.env.example` (`TELEGRAM_*`).

## 6. Troubleshooting

| Problem | Fix |
|---|---|
| Page says *Bot process: not running* | `docker compose up -d telegram`, then `docker compose logs --tail=50 telegram` |
| State *token_rejected* | The token is wrong or was revoked in BotFather: save the new one |
| State *conflict* | Another program polls the same token (an old copy, another PC). Stop it; only one may run |
| No messages arrive | Paired? Integration on? Check *Messages* counts on the page (pending / failed) |
| Video arrives without buttons | Normal for a video with no request; use `/pending` |

## 7. Disconnect

**Disconnect bot** on the page forgets the saved token, turns the bot off and unpairs everyone (history stays). To
revoke the token completely, send `/revoke` to @BotFather.
