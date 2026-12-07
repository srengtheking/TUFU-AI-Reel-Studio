# Telegram bot and publishing approval — test report

Date: 2026-12-07. Machine: Windows 11, Docker Desktop, CPU only.

## Summary

| Area | Result |
|---|---|
| Automated tests with a simulated Telegram (`tests/test_telegram.py`, 18 tests) | **Pass** |
| Existing tests touched by the change (`test_master.py`, `test_publish.py`) | **Pass** |
| Full suite (2 network-dependent stock tests deselected, as in earlier sessions) | **413 passed**, 2 deselected (452 s) |
| `ruff check app tests` | **Pass** |
| Frontend build (`npm.cmd run build`) | **Pass** |
| Settings → Telegram Bot page in the browser (native dev server, port 8091, scratch data) | **Pass** (manual check) |
| Real Telegram Bot API (send, buttons, pairing, 409 conflict, rate limits) | **Not tested — no bot token** |
| Real platform publishing after a Telegram approval | **Not tested** (no authorized publishing during tests) |
| Docker `telegram` service | **Healthy**, state `disabled` (no token) |

Nothing in this report was run against the real Telegram servers. "Simulated" means a fake client that records the
Bot API calls the code makes and returns Telegram-shaped responses.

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
it stays in the `disabled` state and makes no network calls to Telegram.

## Not verified (needs you)

1. **Real Telegram.** Create a bot with @BotFather, save the token on the page (not in chat), pair, then check: a
   video arrives with buttons, Approve/Reject/Edit work, Khmer text renders on your phone, the daily report arrives.
2. **Real publishing** after an approval (YouTube private / Facebook draft / TikTok inbox) on your own accounts.
3. **Restart recovery in a live run** (stop the `telegram` container while a request is open, start it again).

## Design decisions to know

- The Bot API is called directly with `httpx` (already a pinned dependency) instead of a Telegram library: fewer
  dependencies, full control over token redaction and retries. Only `getMe`, `getUpdates`, `sendMessage`, `sendVideo`,
  `sendPhoto`, `answerCallbackQuery`, `editMessageReplyMarkup` and `setMyCommands` are used.
- With `TELEGRAM_REQUIRE_APPROVAL=true` (default) the agent's autonomous mode and `AUTO_PUBLISH_*` rules no longer
  publish on their own: a person approves every post on the web page or in Telegram.
- Facebook posts created by the agent default to `DRAFT` (before, the YouTube privacy value was copied to Facebook).
- Card, buttons and the settings page are translated to Khmer; most command replies and notifications are English.
