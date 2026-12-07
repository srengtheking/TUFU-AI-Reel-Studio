# Telegram bot and publishing approval — test report

Date: 2026-12-07. Machine: Windows 11, Docker Desktop, CPU only.

## Summary

| Area | Result |
|---|---|
| Automated tests with a simulated Telegram (`tests/test_telegram.py`, 20 tests) | **Pass** |
| Existing tests touched by the change (`test_master.py`, `test_publish.py`) | **Pass** |
| Full suite at the time (2 stock tests deselected; they were later found to be real failures, not network problems, and fixed: see TEST_REPORT.md) | **413 passed**, 2 deselected (452 s) |
| `ruff check app tests` | **Pass** |
| Frontend build (`npm.cmd run build`) | **Pass** |
| Settings → Telegram Bot page in the browser (native dev server, port 8091, scratch data) | **Pass** (manual check) |
| Real Telegram: connection, pairing, test notification, video + approval card, commands | **Pass** (live, 2026-12-07) |
| Real Telegram: card buttons Details, Improve, Accounts, Reject + reason + note, Regenerate (male voice) | **Pass** (live) after 2 fixes |
| Real Telegram: Approve → real private YouTube upload → result notification | **Pass** (live, owner-authorized) |
| Real Telegram: Title edit + old button refused, 409 conflict, rate limits | **Not yet tested live** |
| Real publishing after a Telegram approval | **Pass** for YouTube (private upload, see below); Facebook and TikTok not connected, not tested |
| Docker `telegram` service | **Healthy**, state `connected` (bot paired) |

Rows marked *live* ran against the real Telegram servers and the owner's phone. All other Telegram rows are
*simulated*: a fake client records the Bot API calls the code makes and returns Telegram-shaped responses.
(Earlier drafts of this report said nothing was tested live; that was true only before the token was saved.)

## Commands

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests/test_telegram.py tests/test_master.py tests/test_publish.py
.\.venv\Scripts\python.exe -m pytest -q --deselect tests/test_visuals.py::test_one_click_with_stock_writes_credits --deselect tests/test_visuals.py::test_selection_rules_coverage_title_crop_and_trim
.\.venv\Scripts\ruff.exe check app tests
cd frontend; npm.cmd run build
```

## What the simulated tests cover (`tests/test_telegram.py`)

| Spec test case | Test |
|---|---|
| Token masked in API, redacted from logs and errors | `test_token_is_masked_and_never_returned`, `test_client_errors_do_not_leak_token` |
| Pairing code (one use, expiry); unauthorized user blocked and rate-limited reply | `test_pairing_and_unauthorized_users` |
| Video preview + card with all fields; Approve all queues the posts | `test_preview_and_approve_from_telegram` |
| Approve one platform → partial approval; web page shows the same state | `test_platform_specific_approval_and_web_sync` |
| Edit title after approval → approval invalidated; the old button is refused (replay) | `test_edit_invalidates_approval_and_old_buttons` |
| Worker re-verifies the approval before upload; mismatch blocks the upload | `test_publish_gate_blocks_unapproved_or_changed_posts` |
| `TELEGRAM_REQUIRE_APPROVAL=true` blocks automatic (policy) approval | `test_policy_approval_needs_a_person_by_default` |
| Reject with a reason cancels pending posts, keeps history | `test_reject_cancels_and_records_reason` |
| Reschedule, change cover, select accounts, expiry (never auto-approved), ask again | `test_reschedule_cover_accounts_and_expiry` |
| Regenerate → new revision, old approval not reusable | `test_regenerate_makes_new_revision_needing_new_approval` |
| Telegram outage: retries with backoff, `retry_after`, no duplicate messages | `test_outage_retries_and_dedup` |
| Only one poller per token (lease, 409 conflict state) | `test_single_poller_lease_and_conflict` |
| Update offset persisted, duplicate updates ignored after restart | `test_runner_processes_updates_and_offset` |
| Daily report ("unavailable" ≠ 0), `/report`, `/stop`, `/resume`, read-only money commands | `test_daily_report_and_commands` |
| `/approveall` lists a bounded set and needs confirmation | `test_approveall_requires_confirmation_of_listed_versions` |
| Plain-language edits map to fixed actions and need Yes | `test_conversation_intents_confirm_first` |
| Khmer card and buttons; >50 MB video sent as a compressed preview, original untouched | `test_khmer_card_and_preview_limits` |

## Browser check

On the native dev server with scratch data: the page loads without console errors; a dummy token was saved and shown
only as `id:••••••••xyz` (the `/api/telegram` response did not contain it); a pairing code was shown; **Disconnect bot**
removed it. Scratch data deleted afterwards.

## Docker

The `telegram` service (`python -m app.telegram`, no ports, health check on `/data/telegram.alive`) was built and
started with `docker compose up -d studio worker telegram`: studio, worker and telegram report healthy, `/api/health` ok, `/api/telegram` state `disabled`, `/api/approvals` ok, UI 200 on port 8090, existing 112 jobs kept. With no token
it stays in the `disabled` state and makes no network calls to Telegram (this was the first build, before the owner saved
the token; since then the state is `connected`).

## Live test with the real Telegram (2026-12-07)

Bot `@tufu_ai_reel_studio_bot`, token saved on the page (masked `9096400784:••••••••BZg`), studio in Docker on 8090.

| Step | Evidence |
|---|---|
| Test connection | `POST /api/telegram/test` → `ok: true`, bot username returned; status `connected` |
| Token never logged | `docker compose logs telegram studio` contain no token pattern (0 matches) |
| Stranger / group refused | update from a group chat recorded `unauthorized`, log line "refused user … in chat -…" |
| Pairing | `tg_updates` result `paired`; `tg_users` has the owner's private chat; bot replied "✅ Paired" |
| Test notification | `tg_outbox` `sent`, Telegram message id returned |
| Video + approval card | Khmer story reel `096f722c…/reel.mp4` sent as video, then the card (request `eaa96729…`, no accounts attached so nothing could publish); outbox `sent`, owner confirmed it arrived |
| Commands | `/help`, `/dashboard`, `/agent` answered (`command:*` results); the `/agent` button switched the content agent to `running` (owner's choice, logged as `Telegram telegram:<id>`) |

Problem found and fixed during the live test: tapping `/start` in Telegram sends only `/start` without the code, and
the "private bot" reply is rate-limited to once per hour, so the bot looked silent. Now the code alone (`NU5JTNLC`) or
`/start@bot CODE` pairs, unpaired private chats get a hint while a code is pending (every 15 s at most), and the page
shows a `https://t.me/<bot>?start=CODE` link that pairs with one tap. Test `test_pairing_with_bare_code_and_hint`.

### Card buttons (live, same day)

The owner pressed, on request `eaa96729…`: **Improve with AI** (refused: no account yet), **Accounts** → YouTube →
save (post created, `awaiting_approval`, privacy `private`, old approvals invalidated: decision `edit:accounts`),
**Details**, **Reject** → reason *other* + note "no sound", **Regenerate** → male voice. Results in `tg_updates`:
`action:details`, `action:reject_menu`, `action:reason`, `input:reason_note`, `action:regen_menu`, `action:regen`.
The rejection was correct: `ffprobe` shows the original reel has **no audio stream** (it was made with voice "none" and no music); the regenerated reel
`9fede49b…` has AAC audio (mean -25.7 dB) and arrived as a new request `aa1eadb9…` (new revision, parent
`eaa96729…`, YouTube target `pending`, privacy `private`). Nothing was approved or uploaded.

Bugs found and fixed:
1. Choosing accounts on a video that had none created a post with an **empty title, description and hashtags**.
   Now the first post takes the title/description/hashtags from the video's `metadata.json` (or the job title), and
   approving a YouTube post without a title is refused. Test
   `test_accounts_added_later_get_video_title_and_untitled_youtube_is_refused`.
2. After a successful regeneration the old request stayed `REGENERATING` forever; it is now closed as `REJECTED`
   (with `superseded_by`). The live record was corrected the same way.

### Approve and publish (live, owner-authorized)

The owner pressed **Approve** on request `aa1eadb9…` in Telegram. Decision `approve` by `telegram:<owner id>`,
metadata revision 1, fingerprint recorded; the worker re-verified it and uploaded to the connected YouTube channel as
**private** (`remote_id tVQuAKIutpU`, post status `published`, message "YouTube: private"); request status
`PUBLISHED`; the "published" notification was delivered (outbox `pub:…` sent). Afterwards `/settings` and `/agent`
answered and the agent buttons switched the content agent (now `paused`, by the owner).

## Not verified (needs you)

1. **Title edit live** (the old card's buttons must then be refused), a plain-language edit with Yes/No, Khmer
   rendering on the phone, the 22:00 report, a restart with an open request.
2. **Real publishing** to Facebook (draft) and TikTok (inbox): not connected yet. YouTube private publishing after a
   Telegram approval is verified (above).
3. **Restart recovery in a live run** (stop the `telegram` container while a request is open, start it again).

## Production autopilot additions (2026-12-07, simulated tests)

- `APPROVAL_CHANNEL=TELEGRAM_ONLY`: web approval refused; a web approval recorded earlier is refused by the worker
  right before upload after switching to Telegram only; no upload while the bot cannot reach Telegram
  (`test_telegram_only_channel_blocks_web_and_outage`, `test_web_approval_refused_at_upload_when_channel_switches`).
- A video that fails quality control is never sent as an approval card (the owner gets the reasons and a
  **📋 Quality report** button) and cannot be approved (`test_failed_quality_video_is_never_offered_for_approval`).
- Cards now show the QC result, audio measurements and repairs. `/health`, `/trial` and a Khmer command menu were
  added. Not yet seen live on the phone.

## Design decisions to know

- The Bot API is called directly with `httpx` (already a pinned dependency) instead of a Telegram library: fewer
  dependencies, full control over token redaction and retries. Only `getMe`, `getUpdates`, `sendMessage`, `sendVideo`,
  `sendPhoto`, `answerCallbackQuery`, `editMessageReplyMarkup` and `setMyCommands` are used.
- With `TELEGRAM_REQUIRE_APPROVAL=true` (default) the agent's autonomous mode and `AUTO_PUBLISH_*` rules no longer
  publish on their own: a person approves every post on the web page or in Telegram.
- Facebook posts created by the agent default to `DRAFT` (before, the YouTube privacy value was copied to Facebook).
- Card, buttons and the settings page are translated to Khmer; most command replies and notifications are English.
