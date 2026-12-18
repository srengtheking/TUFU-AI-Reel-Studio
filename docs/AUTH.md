# Studio accounts and recovery

## First start

Use the existing Studio service. The default Compose file listens on loopback. For an existing HTTPS installation on Windows, start with `scripts\start-studio.ps1 -Https` so the TLS mount and address are retained. Use a trusted certificate covering the hostname or IP. Do not expose the HTTP port on a network. Keep Windows Firewall restricted to trusted private subnets.

Open Studio. The initial administrator form asks for full name, username, email, a new password and confirmation. Choose English or Khmer above the heading. Usernames accept 3–48 ASCII letters, digits, periods, underscores or hyphens. Choose a unique password of 12 or more characters. Studio checks the ownership proof before creating the first Super Admin.

- Existing LAN installation with a mounted `studio.auth` verifier can use the previous Studio password for this single step. The old XML file remains unchanged. The new password is independent.
- To get a one-time ownership code from the host instead, run the following command in a private terminal in the project folder. Enter the code in the ownership field. The code expires in 15 minutes.

```powershell
docker compose exec studio python -m app.auth
```

For native Python use the same data directory as the server and run `.\.venv\Scripts\python.exe -m app.auth`. Keep codes private. Anyone controlling Docker or the host database can administer this application.

The first successful transaction closes setup. Sign in with your username or email. The account menu is the person icon beside Log out. Open **Account and security** to change your password, view recent sign-ins or administer users. Log out when sharing a PC. Use a separate browser profile for each person if drafts or downloaded files are private.

## Access in this workspace

Each enabled account joins the same project library. Membership grants access to shared projects and outputs. There are no per-project ACLs. Use separate installations for mutually confidential libraries.

| Role | Rights |
| --- | --- |
| Viewer | Browse the shared project library and preview generated media |
| Creator | Viewer rights, uploads, reel generation, translation, dubbing, consent-based voice workflows and requests for publishing approval |
| Admin | Creator rights, manage creators and viewers, cancel or duplicate jobs and review publishing activity |
| Super Admin | Full Studio, including providers, settings, approvals, users and roles |

## Trials and licenses

Create Account registers a Creator without a key. The default trial runs for exactly 168 hours from registration. Sign in to use production tools. Browser changes, password resets and restarts leave that deadline intact. The original owner has unlimited access. Disablement overrides every plan.

**Shared workspace** ? Anyone who can reach registration can join and see shared projects. Keep HTTPS and the trusted LAN firewall restrictions. Registration throttling and unique usernames and emails limit abuse. Without identity verification one person can still open multiple accounts. Existing provider quotas, costs, voice consent and publishing approval rules apply.

Under **Account and security ? License keys**, the Super Admin selects Viewer or Creator, duration and quantity. Copy each key immediately and deliver privately. Only its digest and masked identifier persist. Keep secrets out of internal notes. Unused keys remain available until revoked. A Viewer key restricts production. A Creator key cannot override a Viewer role or grant administration.

Under **My Subscription**, enter the key, review the calculated end date and confirm activation or renewal. Redemption binds the key once. Paid time starts at redemption or after the remaining trial and paid periods. Daily and weekly add 24 and 168 hours. Monthly and yearly add one UTC calendar month or year, clamping to the last valid day. Dates display in local time. In-app reminders appear on refresh at three days, one day and one hour remaining. The server checks access independently of that display.

Revoking a key removes that entitlement while preserving other valid access. Expired members can sign in, browse projects and outputs, manage passwords, contact the administrator and renew. New production and publishing stop, including queued work checked before execution. Running work can finish.

Set STUDIO_PUBLIC_REGISTRATION=0 to close signup or STUDIO_LICENSE_ACTIVATION_ENABLED=0 to pause activation independently. STUDIO_FREE_TRIAL_ENABLED=0 lets new members register without trial access. STUDIO_FREE_TRIAL_DAYS defaults to 7. Changes apply to future trials. The old STUDIO_LICENSE_REGISTRATION value is a fallback for signup only when STUDIO_PUBLIC_REGISTRATION is absent. Recreate the services with the same HTTPS configuration after changing settings.

## Recovery

Select **Forgot password?** and contact an administrator. After verifying identity, the administrator chooses **Generate reset code** for that account. Send the code privately. It signs out existing sessions and is valid once for 15 minutes. Supply the code and confirm a new password on the recovery screen. A reset clears the linked Google identity. Link it again if needed.

For an enabled owner who is locked out, run the following locally with the actual username in place of USERNAME, then use Forgot password.

```powershell
docker compose exec studio python -m app.auth USERNAME
```

## Optional Google sign-in

Create a Google web OAuth client. Use an exact HTTPS redirect URI, for example `https://localhost:8090/api/auth/google/callback`. Configure `STUDIO_GOOGLE_ID`, `STUDIO_GOOGLE_SECRET` and `STUDIO_GOOGLE_CALLBACK` in the private Compose environment and recreate Studio with the same HTTPS configuration. Keep social publishing credentials separate. The browser button appears on the matching origin only when all three fields are present and the client ID matches Google's format. Provider acceptance requires a real OAuth test.

Sign in locally first. Choose **Link Google account** in Account and security and select a Google account with a verified email matching the Studio account. Subsequent logins match the linked Google subject. The code exchange uses PKCE and a one-use browser-bound state. Google sign-in does not grant a role or automatically register users. Use a single Studio process for pending OAuth flows and rate limits. Do not log callback query strings in proxies.

## Database and clients

SQLite migration 29 adds studio_users, studio_sessions, studio_logins and studio_setup in the existing transaction. It leaves jobs, media, provider configuration and dictionary data intact. Back up the complete data directory before upgrading. For rollback stop the services, restore a matching database and application version from the same backup, then restart. Avoid overwriting later work. Protect backups like the database itself.

Migration 30 adds studio_licenses. It preserves all previous accounts and does not require the existing owner to register again. Migration 31 preserves unused and redeemed lifetime keys without expiration and retains existing disabled states. Redemption and subscription updates share one transaction. Older jobs without a user ID retain the internal automation path.

Before upgrading, stop Studio, worker and Telegram and copy the entire persistent data directory to private storage. On migration from an earlier versioned database the server also creates and checks before-subscriptions-v31-*.sqlite beside studio.db. To roll back, stop all three services, preserve the current directory separately, restore the matching pre-upgrade data directory and previous image, then restart with the same HTTPS settings. For a database-only restore use the checked snapshot as studio.db in a clean copy without stale WAL or SHM files. Later changes will be absent.

Argon2id stores salted password hashes. Random session and recovery tokens are stored as SHA-256 digests. Default cookies last for the browser session with a 12-hour server limit. Remember me sets 30 days. HTTPS uses a Secure HttpOnly host cookie with SameSite=Lax. Local HTTP supports loopback development. Password changes, disablement, role changes and resets revoke existing sessions. Sign-in history shows the last 25 events for the current account. Login attempts are limited per client and identifier over five minutes.

Use GET /api/auth/me for session state, GET /api/auth/setup-status for setup, and POST /api/auth/login with username, password and optional remember in JSON. Send the exact Studio Origin on modifying requests, and X-Tufu-Session set to 1 plus application/json for auth POSTs. Preserve cookies. POST an empty JSON object to /api/auth/logout. Anonymous GET /api/health returns a minimal readiness response. Worker and Telegram processes use their existing database and queue interfaces.

Run `python -m pytest -q tests/test_lan_login.py` and the frontend tests before release. Browser tests use a scratch database and create temporary credentials through real setup. Never run write tests against a production URL.
