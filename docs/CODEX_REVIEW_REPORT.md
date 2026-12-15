# Review of the interface redesign

Date: 2026-12-15. Reviewed: `6ad25a3..580ebaf` against `MASTER_UI_UX_PROMPT.md`, plus the fixes made during this review.

**Result:** no gradients, invented data or lost functions were found. 16 bugs were confirmed and fixed. Publishing to real accounts, Telegram decisions on a real phone and several AI models were not exercised.

**Who reviewed:** Claude Code wrote the redesign and also did this review, so that part is not independent. OpenAI Codex made a separate read-only review of the code (2 minutes, no tests, not every file). It found nine defects; all nine were checked in the code and fixed.

## Checks

| Topic | Result | Evidence |
|---|---|---|
| No gradients | Pass | No gradient, shadow or blur in the source or the built files; every element on 52 pages checked in the browser |
| Consistent interface | Pass | Shared colours and components; 12 pages compared by eye in dark/English and light/Khmer. Older pages are restyled, not redesigned |
| Backend connections | Pass | 235 of 292 server routes used directly, no unknown address. The rest are not all meant for the interface |
| No invented data or AI results | Pass after a fix | Numbers come from measurements or stored records. Drafts were shown as "Published" (fix 1) |
| Existing functions | Pass | All 591 earlier backend tests still pass; all pages also opened read-only on the running studio with real data |
| English and Khmer | Pass, with a limit | Same keys in both languages, no Thai. Messages written by the server are still English |
| Hardware | Pass after a fix | Profile, encoder and memory are detected. Free space for models was measured on the wrong drive (fix 4) |
| Memory and storage | Pass after a fix | Four rounds through all pages: memory about 7 to 8 MB, no added listeners or page elements. Preview sounds were not released (fix 13) |
| Credentials | Pass | No secret found in the reviewed changes; tokens are masked; no `.env` in the Docker image; no known weakness in the npm packages of the interface |
| Access protection | Pass after a fix | Other websites could send changes to the studio (fix 2). There is still no login |
| Responsive layout | Pass | 1920×1080, 1440×900, 1366×768, 1280×720 and 390×844: nothing wider than the window |
| Contrast | Pass | Main text and state colours reach 4.5:1 in both themes |
| Video editor | Pass after fixes | Upload, split, trim, undo, redo, title, captions, sound, 4:5 export checked with a real render (fixes 6, 9) |
| Telegram approval | Backend tested, not live | Simulated bot tests pass; a decision made elsewhere now appears on the open page (fixes 3, 5) |
| Social publishing | Backend tested, not live | Upload is blocked without a matching approval. Nothing was published |

## Bugs fixed

| # | Severity | Problem | Found by |
|---|---|---|---|
| 1 | High | Facebook drafts, TikTok inbox uploads and posts scheduled on the platform were shown as "Published". They are now "Delivered, not public yet" | Codex |
| 2 | High | Any website open in the same browser could send changes to the studio, for example upload a file or cancel an approval. Such requests now get error 403 | Claude |
| 3 | High | After one platform was approved and then posted, scheduled or failed, the other platforms of that request could not be approved any more (older bug) | Claude |
| 4 | Medium | Free space for AI models was measured on the studio's data drive instead of where Ollama stores models | Both |
| 5 | Medium | An open approval did not show a decision made in Telegram | Claude |
| 6 | Medium | The editor lost changes made less than 0.4 s before leaving the page, and said "Saved" even when the browser could not save | Both |
| 7 | Medium | "Start over" kept the old reel on screen and could leave the Translator busy for good | Both |
| 8 | Medium | A retried job stayed at "queued" on the page until a reload | Claude |
| 9 | Medium | A short clip that keeps its own sound was played backwards against forward sound | Codex |
| 10 | Medium | The Translator ignored the "show subtitles in the picture" switch for reels cut from long videos | Codex |
| 11 | Medium | Translation corrections were lost without a question; choosing the video also removed an imported, translated subtitle file | Both |
| 12 | Medium | If the second try for wrong letters failed, the whole translation failed | Claude |
| 13 | Low | Voice previews stayed in browser memory | Claude |
| 14 | High, rare | When a model exists in two Ollama servers, the wrong copy could be deleted. The confirmed server is now named and used | Codex |
| 15 | Low | Pausing a model download was reported as finished too early | Codex |
| 16 | Low | Long translations could be drafted (5,000 lines) but not rendered (2,000); some texts were not translated | Both |

## Tests run

| Check | Result |
|---|---|
| `pytest -q`, full run with the fixes | 626 passed, 0 failed |
| `ruff check app tests scripts` | passed |
| `npm.cmd test` | 23 passed |
| `npm.cmd run build` | passed |
| Browser workflows and regressions on Windows | 15 passed |
| Memory check on Windows | passed |
| All browser tests against a separate Docker container with empty storage and publishing off | 22 passed, container healthy |
| 52 pages at 6 sizes on the running studio, before the fixes, all changing requests blocked | passed |

The larger line limit (part of fix 16) was set after the full run; the affected test files were run again.

## Remaining issues

1. **No login.** Anyone who can reach the address can use the studio. Keep it on this computer (`STUDIO_BIND=127.0.0.1`). A specially prepared website that points its own name at this computer (DNS rebinding) is not blocked.
2. **Dashboard differs from the brief.** Quick actions for pasting a link, cloning a voice, making a poster and starting the autopilot, and the Master Agent status, are only in the menu.
3. **Editor limits.** Scenes play one after another; there are no overlapping video tracks. The live view has no voice or transitions.
4. **Server messages are English** in the Khmer interface.
5. **Khmer quality.** gemma3:4b makes mistakes; a person must check the text.
6. **Model space in Docker** assumes that Docker's disk is on drive C:.
7. **Model download percentage** may go back while Ollama announces more parts (not confirmed).
8. **Not tested:** real YouTube, Facebook and TikTok posts, a real Telegram decision, voice cloning and cleaning, Whisper, AI pictures and video through the new pages, model downloads, browsers other than Chrome and Chromium, real phones.
