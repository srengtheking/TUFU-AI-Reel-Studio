# Social media setup (official APIs only)

The studio publishes with **your own developer apps** through each platform's official API and OAuth. It never
uses passwords, browser automation or unofficial endpoints. Tokens are stored encrypted in `data/jobs.db`
(key: `data/secret.key` or `TOKEN_ENCRYPTION_KEY`), refreshed automatically and never returned by the API.
Back up `data/secret.key` together with the database, or you will need to reconnect accounts.

**Status:** YouTube was live-tested on 2026-12-06: connect + one private upload + statistics fetch. Facebook and
TikTok are implemented and mock-tested only (no live post). Do the first real test with a private/draft post.

## YouTube (YouTube Data API v3)
1. https://console.cloud.google.com/ → create a project → enable **YouTube Data API v3**.
2. OAuth consent screen: External, add yourself as a test user, scopes `youtube.upload` and `youtube.readonly`.
3. Credentials → OAuth client ID → *Web application*. Authorised redirect URI:
   `http://localhost:8090/api/publish/oauth/youtube/callback` (Google allows `http://localhost`).
4. Studio → **Settings** (or Social Accounts → YouTube → developer app): `GOOGLE_CLIENT_ID`,
   `GOOGLE_CLIENT_SECRET`; `GOOGLE_REDIRECT_URI` only if you used a different URI.
5. Social Accounts → YouTube → **Connect** → sign in → you return to the studio.

Limits: unverified API projects (created after 28 July 2020) can upload only **private** videos until the
project passes Google's audit; default quota ≈ 100 uploads/day; custom thumbnails need a verified channel.
Privacy defaults to *private*. A scheduled time sets `publishAt` (YouTube keeps the video private until then).
YouTube decides whether a vertical/square video ≤ 3 min becomes a Short — `#Shorts` does not guarantee it.

Troubleshooting (seen in the first live setup):
- **Google page "Error 403: access_denied"** → the app is in *Testing* and the Google account you signed in with
  is not a test user. Google Auth Platform → Audience → Test users → add that exact Gmail; keep status *Testing*.
- **"Connection failed: YouTube … 403"** after sign-in → YouTube Data API v3 is not enabled in the same project
  (or a permission box was unticked). Enable it, wait a few minutes, connect again.
- **"This Google account has no YouTube channel"** → you picked an identity without a channel. If the channel is
  a Brand Account, choose the channel on Google's second picker; otherwise create a channel on youtube.com.
  To get the picker again, remove the app at https://myaccount.google.com/permissions and reconnect.

## Facebook Page Reels (Graph API v27.0)
1. https://developers.facebook.com/ → create an app (type *Business*) → add **Facebook Login for Business**.
2. Permissions: `pages_show_list`, `pages_read_engagement`, `pages_manage_posts`. With Standard Access only
   people with a role on the app can connect; others need App Review + Business Verification.
3. Valid OAuth redirect URI — **HTTPS is required**. Options:
   - `https://localhost/tufu-callback` (nothing needs to run there): after sign-in the browser shows an error
     page; copy the full address and paste it in the studio's *Finish connecting* box; or
   - an HTTPS reverse proxy to the studio (e.g. Caddy with a local certificate) using
     `https://<host>/api/publish/oauth/facebook/callback`. Do not expose the studio to the internet.
4. Studio: `META_APP_ID`, `META_APP_SECRET`, `META_REDIRECT_URI` (exactly as registered).
5. Social Accounts → Facebook → Connect → choose the Pages. Each Page becomes an account (Page tokens obtained
   from a long-lived user token do not expire, but are revoked when you change your password or remove the app).

Reels requirements checked before upload: 9:16, ≥ 540×960, 24–60 fps, 3–90 s. Max 30 API Reels per Page per 24 h.
Privacy: *Draft* (default, not visible) or *Published*; a time 10 min–29 days ahead schedules on Facebook.

## TikTok (Content Posting API)
1. https://developers.tiktok.com/ → create an app → add **Login Kit** and **Content Posting API**
   (enable *Direct Post* if you want direct publishing). Scopes: `user.info.basic`, `video.publish`, `video.upload`.
2. Redirect URI: **HTTPS, registered exactly** (same options as Facebook, e.g. `https://localhost/tufu-callback`
   with paste-to-finish).
3. Studio: `TIKTOK_CLIENT_KEY`, `TIKTOK_CLIENT_SECRET`, `TIKTOK_REDIRECT_URI`.
4. Social Accounts → TikTok → Connect.

Until TikTok audits your app: posts are **private (SELF_ONLY)** and at most 5 users can post per 24 h; the TikTok
account may need to be set to private. Direct Post follows TikTok's UX rules: creator info is loaded first, there
is no default privacy, comment/duet/stitch are off unless you switch them on, commercial-content disclosure, and
the "By posting, you agree to TikTok's Music Usage Confirmation" consent. *Inbox* mode uploads a draft that you
finish in the TikTok app (used for scheduled TikTok posts). Not live-tested: the token endpoint
(`https://open.tiktokapis.com/v2/oauth/token/`) docs page could not be fetched during verification.

## Security notes
- OAuth `state` is random, single use, expires in 15 minutes and is bound to the platform; Google uses PKCE.
- Provider error messages are redacted (tokens, keys, `access_token=` patterns) before they are stored or shown.
- Disconnecting deletes the tokens locally; also remove the app in the platform's account settings to revoke it.
- The studio port is bound to 127.0.0.1. Keep it that way; use an HTTPS proxy only on your own machine/LAN.
