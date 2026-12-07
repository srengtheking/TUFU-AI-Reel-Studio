# Thai removal — test report (2026-12-07)

## What Thai support existed before

Found with a search of `app/`, `frontend/src/`, `tests/` for `th`, `th-TH`, `tha`, `Thai` and Thai letters:

| Place | Before | Now |
|---|---|---|
| `app/assistant/common.py` LANGS (AI Video Translator targets, `/api/assistant/status` languages) | Thai listed | built from `app/languages.py`, no Thai |
| `app/providers/tts.py` VOICES | 2 Thai Edge voices | removed |
| `app/api_assistant.py` language fields | regex allowed `th` | registry validator, clear 422 message |
| `app/assistant/translate.py` | accepted any LANGS code | `languages.check`, refuses Thai |
| `app/assistant/chat.py` | "translate into Thai" proposed a Thai dub | refuses any Thai request |
| `app/assistant/metadata.py` | Thai location/language hashtags | removed |
| `app/assistant/review.py`, `hook.py` | Thai reading-speed rules | removed |
| `app/telegram/handlers.py` | an AI reading of "Thai" fell back to English | refused, never guessed |
| `app/master.py`, `app/assistant/planner.py` | silently dropped unknown languages | Thai rejected with a message |
| `app/providers/transcribe.py` | Thai speech transcribed | stops with "Thai speech detected … not supported" |
| Frontend | no Thai options (menus are EN/KM; translator list comes from the server) | test guards it |

Kept on purpose: Thai-letter detection (to clean Khmer narration and to report Thai), the "TH" trend region
(country, not language).

## Automated tests

`tests/test_languages.py`: 20 tests covering:

- every Thai identifier refused by the registry; the env variable cannot re-enable Thai;
- `/api/languages` and `/api/assistant/status` list no Thai;
- `/api/assistant/translate` returns 422 "not supported" for `th`, `th-TH`, `tha`, `Thai`, and still accepts Khmer;
- the AI assistant chat refuses Thai;
- the Master Agent config and `/api/plans` reject Thai;
- the Telegram language setting returns 422; Telegram replies mentioning Thai are refused;
- the Telegram AI intent reader never turns Thai into English;
- Whisper Thai detection raises the policy error;
- no Thai strings or codes in `frontend/src`.

Result: **20 passed** (`.venv/Scripts/python.exe -m pytest -q tests/test_languages.py`). `tests/test_assistant.py`
now asserts there is no Thai dub voice. Full-suite result: see TEST_REPORT.md.

## Not changed

No historical job, video or record was modified or deleted. No model weights were removed.
