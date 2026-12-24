# Full movie and episodes: review report

State of 2026-12-23, morning. Follows [MORNING_DUBBING_REPORT.md](MORNING_DUBBING_REPORT.md).
**Everything is a review draft.** No Khmer speaker has listened yet. Nothing was published, pushed or committed. No paid service was used.

## 1. Where the film stands
Film: 2 h 54 min 41 s, 17 episodes, 2,653 lines. 1,606 lines have Khmer text, 1,047 do not.

| Episode | Length | Lines | With text | For a person | Not checked by a second model | Speaker not certain | State |
|---|---|---|---|---|---|---|---|
| EP01 | 10:19 | 177 | 177 | 24 | 0 | 0 | finished |
| EP02 | 10:41 | 114 | 114 | 10 | 0 | 0 | finished |
| EP03 | 11:02 | 211 | 211 | 30 | 3 | 22 | finished |
| EP04 | 9:40 | 153 | 153 | 32 | 13 | 60 | finished |
| EP05 | 10:17 | 153 | 153 | 39 | 8 | 81 | finished |
| EP06 | 10:09 | 198 | 198 | 41 | 14 | 82 | finished |
| EP07 | 10:26 | 141 | 141 | 22 | 13 | 42 | finished |
| EP08 | 10:34 | 164 | 164 | 17 | 6 | 58 | finished |
| EP09 | 9:31 | 153 | 153 | 28 | 10 | 52 | finished |
| EP10 | 10:45 | 192 | 142 | | | 71 | text incomplete |
| EP11 | 10:36 | 154 | 0 | | | 53 | waits for text |
| EP12 | 9:45 | 115 | 0 | | | 44 | waits for text |
| EP13 | 10:54 | 137 | 0 | | | 55 | waits for text |
| EP14 | 10:12 | 138 | 0 | | | 45 | waits for text |
| EP15 | 10:09 | 172 | 0 | | | 93 | waits for text |
| EP16 | 8:52 | 144 | 0 | | | 48 | waits for text |
| EP17 | 10:52 | 137 | 0 | | | 47 | waits for text |

- **Boundaries:** the 17 parts follow each other without a gap, end with the film and cut through no line.
- **EP01 to EP09 against the film** (measured in the night, files unchanged since): same pictures in the same order, original sound 0 ms apart, no line missing, no failed line.
- **Voices:** each of the 25 characters keeps one voice in all episodes. No line has an exception. No voice is cloned.
- **"227, 164 and 225 seconds"** in the morning report was the time needed to *make* three episodes of the 30-minute test, not their length. Episodes are about 10 minutes long.

## 2. What changed today
- **A take is chosen only if it fits.** EP09 failed three times because the final choice took a longer take than the one measured. Now all takes of a passage are placed together before one is chosen. If they do not fit, the studio looks for a shorter complete take. Lines are never cut or sped up beyond the limit.
- **Lines written by Claude stay pending.** The 67 lines are counted in the review center (243 lines pending instead of 188) until a second model has judged exactly that text.
- **Speakers.** The voice of a line is now compared with the certain lines of every character. If voice and dialogue name the same person, the line is settled. That closed 103 lines; no speaker was changed. 853 stay open.
- **Sound separation on the graphics card** is connected: 3.3 s instead of 24.9 s per 30 s of film. Without its program the container does the work as before.
- **Daily Gemini limit.** The studio names the reset time and stops asking until then.

## 3. Speaker recognition: 95 % is not reached
Measured on 379 hand-labelled lines of the first 30 minutes: 84.7 % from the voice groups, 90.2 % with the dialogue, 90.5 to 90.8 % with everything combined.
Lines where voice and dialogue agree: 129 of 131 right (98.5 %). Outside the first 30 minutes nothing is labelled, so accuracy there is unknown.
Most mistakes are lines shorter than 1.3 s and people without one certain line. Faces were not used: that needs another package and a model.

## 4. Data and deployment
| Check | Result |
|---|---|
| Real database | backed up to `backups/v3-20261223/real-data/`, not changed. It is at version 33 |
| Upgrade 33 to 35 on a copy | no row lost, integrity ok, a second start changes nothing |
| Pages of the studio on that copy | answer normally |
| Another network address | refused (403) |
| New image (`tufu-reel-studio:local`) with a copy of the real database, no network | version 35, integrity ok, 12 of 12 old videos play, wrong host name refused (403), speech recognition and the new pages are inside |
| Port of the studio | bound to 127.0.0.1 only |

## 5. Tests
Run on the code of 2026-12-23, 09:20 to 09:42, after the restart.

| Suite | Result |
|---|---|
| Backend, three parts | 307 + 347 + 244 = 898 passed, 1 skipped, 0 failed |
| Browser | 38 of 38 passed |
| Frontend unit | 39 passed |
| `ruff check app tests services scripts` | clean |

## 6. What stops the work
1. **Gemini's free daily limit.** All models refuse until about 15:00. Then: check the 67 lines, finish the text of EP10 to EP17.
2. Docker works again since the restart at 09:18.
3. **A native Khmer speaker** has to listen. The checks measure timing and clearness, not natural speech.

## 7. Limits of quality
- 182 lines were not clearly recognised by the listening check. Many are short; recognition often guesses there.
- 853 lines may have the wrong speaker, and then the wrong voice.
- The 67 lines by Claude may have lost details. One example from the 30-minute film: "annual party" became "party".
- Characters have designed or online voices. They do not sound like the actors; no permission for cloning exists.
