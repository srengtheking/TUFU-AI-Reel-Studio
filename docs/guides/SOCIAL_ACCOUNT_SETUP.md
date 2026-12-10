# Social account setup — connect once, then let the agent prepare posts

Short checklist. The full developer-app steps for each platform (redirect URIs, scopes, app review) are in
[SOCIAL_MEDIA_SETUP.md](SOCIAL_MEDIA_SETUP.md); this page is the order to do them in and what the studio does with
each account.

**Status (2026-12-07):** YouTube is live-tested (connect, one private upload, statistics). Facebook Page Reels and
TikTok are implemented against the official APIs and covered by mocked tests only — no live post yet. An account is
shown as *connected* only after the platform's official login returned a valid token.

## 1. Create the developer apps (free)

| Platform | Where | You need | Notes |
|---|---|---|---|
| YouTube | Google Cloud Console → OAuth client (Web) + YouTube Data API v3 enabled | `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | While the app is in *Testing*, add your own Gmail as a test user. Redirect `http://localhost:8090/api/publish/oauth/youtube/callback`. |
| Facebook | developers.facebook.com → app with Facebook Login | `META_APP_ID`, `META_APP_SECRET`, HTTPS `META_REDIRECT_URI` | Page Reels need `pages_manage_posts`, `pages_read_engagement`, `pages_show_list`; posting to Pages other than your own needs Meta App Review. |
| TikTok | developers.tiktok.com → app with Login Kit + Content Posting API | `TIKTOK_CLIENT_KEY`, `TIKTOK_CLIENT_SECRET`, HTTPS `TIKTOK_REDIRECT_URI` | Unaudited apps can only post privately (SELF_ONLY); the studio uses the inbox/draft mode for agent posts so you finish each post in TikTok. |

Put the values in `.env` (never in chat, screenshots or git) or on **Settings**, then restart:

```powershell
docker compose up -d
```

## 2. Connect in the studio

**Social** → **Social Accounts** → *Connect*. You log in on the platform's own page; the studio stores only the
tokens it receives, encrypted with `data/secret.key`. Set **Posts in** (ខ្មែរ / English) per account so the agent
picks the right account for each video's language.

Disconnect any time on the same page (the stored tokens are deleted). To revoke access completely, also remove the
app in your Google / Facebook / TikTok account settings.

## 3. Allow accounts for the AI Master Agent

**Workspace** → **AI Master Agent** → **Setup wizard** → step 7 *Automation & permissions*:

- **Allowed accounts**: the agent prepares posts only for accounts you tick here.
- **Publish automatically** (autonomous mode only): per account, and only effective when `.env` has
  `AUTO_PUBLISH_ENABLED=true` and `REQUIRE_PUBLISH_APPROVAL=false`. TikTok is never published automatically.
- New YouTube posts default to **Private** until you change the privacy in step 6.

Everything else waits in **Auto Publisher** for your **Approve**.

## 4. Check before the first real post

1. Make one reel, open **AI Assistant → Preview & schedule**, check the text and the Rights tab.
2. For a Khmer video, approve it in **Language check** (required by default).
3. Approve the post in **Auto Publisher** with privacy *Private* (YouTube) / *Only me* (TikTok) / an unpublished
   test Page (Facebook) and open the link it returns.

## What the studio will not do

- No unofficial APIs, browser automation, scraping or password logins.
- No fake engagement, follow/like bots, mass comments or reposting other people's videos.
- No new permissions requested without you starting the login yourself.
