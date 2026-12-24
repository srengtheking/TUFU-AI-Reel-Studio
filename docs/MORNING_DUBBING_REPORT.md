# Morning report: movie dubbing and episodes

Work started 2026-12-23 00:49 (Cambodia time). Written while the work goes on. Last update: 07:06.

## 1. Summary
- **30-minute film: complete.** All 457 lines have a Khmer voice, 47 were missing before. No line was cut or left out. File: `data-scratch/phase3/review-30min/v3/review.mp4`.
- **New: Movie to Episodes.** One film becomes episodes: from the original, from a finished Khmer film, or one Khmer episode after the other.
- **New: Review center.** Play each Khmer line next to the original, then accept or reject it.
- **New: subtitles in the picture** can be read from the app (English), or an own subtitle file used.
- **Full film (2 h 54 min): partly done.** It is planned as 17 episodes. EP01 to EP09 are finished (1 h 33 min). EP10 to EP17 wait for Khmer texts because the free Gemini quota refused requests from about 03:25.
- Everything is a **review draft**. No Khmer speaker has listened. Nothing was published or pushed. No paid service was used.
- **67 Khmer lines of the full film (EP03 to EP09) were written or shortened by Claude, not by Gemini.** No second model has checked them. See section 5.

## 2. Progress
| Phase | State | What |
|---|---|---|
| 1 Audit, backup, hardware | done | `backups/v3-20261223/` |
| 2 Missing lines | done | 47 of 47 |
| 3 Speakers and registry | partly | registry existed. New: suggestions from the dialogue raise the right speakers from 321 to 343 of 379 labelled lines (84.7 to 90.5 %). The target of 95 % is not reached. Where the voice and both models agree: 142 of 144 right |
| 4 Khmer translation | partly | existed; new: shorter versions that are spoken and measured |
| 5 Voices | partly | new: one more take for unclear lines in local voices. Cloned actors: not done, no permission exists |
| 6 Subtitles in the picture | done for English | Windows' own text reader, about 7 times faster than the film plays. Whisper stays weak for Chinese without subtitles |
| 7 Sound | done before | nothing new |
| 8 Quality classes | done | per line and per scene |
| 9 Workspace | partly | new: film status, review center, time left for voices, Gemini requests |
| 10 Full film | partly | EP01 to EP09 of 17 have complete texts; see section 5 |
| 11, 12 Episodes | done | |
| 13 Social preparation | done | titles, descriptions and hashtags as proposals, checked against the dialogue; Telegram question per episode (words only). Tested with a simulated bot, nothing was sent |
| 14 Hardware | partly | texts are written beside a render; sound separation on the graphics card is 6 times faster, so far as a separate script |
| 15 Tests | done | section 6 |

Bugs found and fixed
- Episodes of films with B-frames started 0.09 s late in the picture. Now 0 ms.
- Supplied recordings were not counted as finished lines after a render.
- Sound parts written by another FFmpeg version were dropped silently when joined. The studio now checks the length and repairs it.
- When the speaker analysis failed, nobody saw why. The reason is now shown.
- The story of a long film described only its end. It is now built from all parts.
- Pieces of one sentence from subtitles were too short for a voice. The analysis now joins them.
- The new page showed an error instead of the list. Found by its browser test.

My mistake: at about 01:12 I read the test database from Windows while the test studio used it. That stopped one render with "disk I/O error". The database is intact (`quick_check` ok) and the render was repeated.

## 3. The 30-minute film
| Check | Result |
|---|---|
| Lines spoken | 457 of 457 |
| Speech without a Khmer line | 0 |
| Automatic checks | 398 passed, 59 for a person, 0 failed |
| Why those 59 | 58 not clearly recognised (41 of them short lines, where recognition often guesses), 1 spelling |
| Speed | 337 lines normal, 95 at 1.05×, 13 at 1.10×, 12 at 1.15×, none faster |
| Sound against the picture | 2 ms at 14 of 14 places |
| Picture | identical to the original |
| Loudness | Khmer -17.0, original -15.5 LUFS |
| Time to make | 11 min 5 s |

These are technical checks. They do not say that the Khmer is natural.
One shortened line lost a word: "annual party" became "party".

## 4. Episodes
| Test on the real film | Result |
|---|---|
| Full film, 10 minutes fixed | 18 episodes in 19 s, 262,038 of 262,038 pictures, same order |
| Full film, 15 minutes fixed | 12 episodes in 18 s, 262,038 of 262,038 pictures |
| Full film, smart, about 10 minutes | 17 episodes, 8.8 to 11.3 minutes, no end inside speech (fixed: 2) |
| Khmer episodes 1 to 3 from the 30-minute project | 177, 114 and 166 lines; made in 227, 164 and 225 s (time to make them, not their length: each is about 10 minutes long); pictures and both sounds identical to the 30-minute film |
| The same three from the finished film | 2 to 3 s each, identical |

## 5. The full film
| Step | Result |
|---|---|
| Dialogue | 2,784 English lines, read from the picture |
| Speakers | 9 known characters found again, 12 new voices, 2 collecting voices for unclear lines. 970 lines still need a look at the speaker |
| Plan | 17 episodes, about 9 to 11 minutes each |
| Khmer texts | EP01 to EP09 complete. EP10: 50 lines open. EP11 to EP17: not started |

| Episode | Lines | Automatic checks: passed / repaired / for a person | Lines by Claude | Speaker or text marked in the project |
|---|---|---|---|---|
| EP01 | 177 | 151 / 2 / 24 | 0 | 0 |
| EP02 | 114 | 103 / 1 / 10 | 0 | 0 |
| EP03 | 211 | 179 / 4 / 28 | 3 | 23 |
| EP04 | 153 | 129 / 3 / 21 | 13 | 67 |
| EP05 | 153 | 118 / 1 / 34 | 8 | 93 |
| EP06 | 198 | 167 / 1 / 30 | 14 | 92 |
| EP07 | 141 | 128 / 3 / 10 | 13 | 48 |
| EP08 | 164 | 151 / 1 / 12 | 6 | 61 |
| EP09 | 153 | 131 / 3 / 19 | 10 | 60 |

EP09 was held three times before it was finished at 07:04. The voice program spoke one short line with a long pause, and the line after it no longer fitted. The studio then makes no video instead of cutting speech. Another wording solved it.

In all nine episodes the pictures are identical to the film, the original sound is exactly in place, no line is missing and no check failed. The Khmer sound was not compared again with a second copy, as was done for the 30-minute film.

Please check these points when you listen
- **Lines by Claude.** Gemini left one line open, and its shorter versions were not available once the quota was used up. I wrote or shortened 67 lines so that no line is cut or spoken too fast. This differs from the rule that Khmer comes from Gemini only. Some lost a detail: "ruined my floor heating" became "ruined my floor", "indirectly hurting customers' trust" lost "indirectly". The list with old and new words: `data-scratch/phase3/drama/byhand.txt`. No second model has judged them. They are marked in the movie project, but the number "lines are marked for listening" on an episode card does **not** include them.
- **Joined lines.** From EP07 on, 130 very short pieces were joined with the neighbouring line of the same speaker.
- **One guessed speaker.** At 53:49 "Come on." and the next line had two different speakers in the project. I joined them and gave both to the father. Please check it.
- Voices called "Voice S.." and "Unclear voice" belong to people nobody has named yet.

## 6. Tests
| Suite | Result |
|---|---|
| Backend, final code (04:29 to 04:43) | 299 + 347 + 243 = 889 passed, 1 skipped, 0 failed |
| Ruff | clean |
| Frontend unit tests and build | 36 passed, build ok |
| Browser suite, final interface | 38 of 38 passed |
| Kill and restart during a render (`dubbing_restart_check.ps1`) | passed: 24 takes for 24 lines, none twice |
| Database update 33 to 35 on a copy of your data | integrity ok, 87,503 rows unchanged |
| New image, isolated without network | starts, health ok, episodes answer, speech recognition included |

Not tested: Khmer by a native listener, Telegram with the real bot, your own studio with the new image, a restart of Docker Desktop.

## 7. Performance and cost
| | |
|---|---|
| Render of a 10-minute episode with listening check | 9 to 16 min, or 4 min when the takes were checked before |
| Voices of an episode | 11 to 14 min for 140 to 200 new lines |
| Sound separation | 3 to 4 s per 30 s on the graphics card, about 25 s on the processor |
| Memory, highest | worker 2.0 GB, sound separation 2.3 GB, studio 0.4 GB, graphics card 3.9 of 4 GB |
| Gemini, free quota, since 15:00 yesterday | about 820 requests |
| Money | nothing |

The slowest part is the voice program, then the listening check. The film is limited by the free Gemini quota, not by the PC.

## 8. Files
- 30-minute film: `data-scratch/phase3/review-30min/v3/`
- Episodes of the full film: test studio, page Episodes, project "Drama" (or as ZIP from there)
- Backup of all changes: `backups/v3-20261223/`
- Docker images: `tufu-reel-studio:local` is the new one, `tufu-reel-studio:before-v3` the one before
- Changed code: 36 files changed, 22 new files, nothing committed. Main new files: `app/assistant/timing.py`, `episode_split.py`, `episodes.py`, `dub_review.py`, `picture_text.py`, `frontend/src/pages/Episodes.jsx`, `frontend/src/components/ReviewCenter.jsx`

## 9. What is next
You
1. Let a Khmer speaker listen: the 59 marked lines of the 30-minute film first, then the episodes.
2. Decide if the changes may be committed.
3. If actors shall sound like the original: give written permission and recordings. Without them the voices stay designed ones.
4. Optional, needs your yes: a larger Whisper model (download), sound separation on the graphics card inside the studio (installs packages), Codex (not installed).

Open problems
- The right speaker is found in 90.5 % of the labelled lines, the target was 95 %.
- EP10 to EP17 need Khmer texts, voices and rendering. The quota should come back at about 15:00.
- The check before a render can say that a line fits, and the render still holds the episode: the listening check may choose another, longer take. Nothing is lost, but the line must be shortened by hand and the episode made again.
- The test studio first showed the old interface, because it was started before the new version was built. Fixed at 06:03.
- The `oracle12c` container was already stopped (exit code 137) when I started. I did not touch it.

Look at the results (test studio, only on this PC)
```powershell
docker compose --project-directory D:\Sreng-personal\tools\tufu-ai-reel-studio\data-scratch\phase3 up -d
```
Then open http://127.0.0.1:8098, page Episodes. In the movie project, the review center plays each marked line next to the original.

Start your own studio with the new version. This also teaches the Windows helper to read subtitles. It updates your database to version 35.
```powershell
powershell -ExecutionPolicy Bypass -File D:\Sreng-personal\tools\tufu-ai-reel-studio\scripts\start-studio.ps1
```
