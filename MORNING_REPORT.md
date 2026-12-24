# Morning report: movie dubbing V6

Night of 2026-12-23 to 24 (Cambodia time). Project "Drama full film", Episodes 1 to 3 only (32 minutes). Everything is a **review copy**.

## 1. Summary
- **Episodes 1, 2 and 3 are dubbed again with V6.** 502 of 502 lines have a Khmer voice, none failed, none left out. The picture is identical to the original film.
- **What is really better:** the Khmer voice now follows how loud the actor speaks, every line has a chosen feeling, breath and room sound between words are kept, and drifting voices are found and spoken again.
- **What is not better:** how clearly the words are recognised, how much a take resembles its character, and how closely a line ends with the actor. These stayed about the same or became slightly worse (section 3).
- **Not done:** copying the actors' voices (no permission) and moving the actors' mouths (real people, and this graphics card is too small).
- **73 lines need your ear.** No Khmer speaker has listened yet, so nothing here is "professionally approved".
- Production Mode is off and the daily schedule is paused. Episode 4 and later were not touched. Nothing was published, pushed or paid. Nothing is committed yet.

## 2. Listen first
All files are in `D:\Sreng-personal\tools\tufu-ai-reel-studio\data-scratch\phase3\review-v6\`.

**Short clips** (`short-clips\`): each shows the same scene three times: original, before, new.

| File | Topic |
|---|---|
| `01-man-and-woman-talk.mp4` | mostly the male lead |
| `02-two-women-talk.mp4` | female lead and friend |
| `03-older-father.mp4` | older man |
| `04-family-many-voices.mp4` | six people at dinner |
| `05-strong-emotion.mp4` | angry male lead |
| `06-short-lines.mp4` | very short sentences |
| `07-party-music-and-voices.mp4` | music and effects |
| `08-lip-timing-long-pause.mp4` | timing against the mouth. The mouth itself is not changed |

**Whole episodes** (`episodes\`): `Drama_EP01_v6.mp4` (10:19), `Drama_EP02_v6.mp4` (10:41), `Drama_EP03_v6.mp4` (11:01). The second sound track is the original. Subtitles and the quality data of every line are beside them.

## 3. Before and after
Both versions measured with the same tool. "Before" is the last version made before V6.

| | EP1 before | EP1 now | EP2 before | EP2 now | EP3 before | EP3 now |
|---|---|---|---|---|---|---|
| Lines spoken | 177 | 177 | 114 | 114 | 211 | 211 |
| Passed / repaired / for a person | 142/10/25 | 138/13/26 | 90/11/13 | 84/14/16 | 171/10/30 | 157/23/31 |
| Loudness follows the actor (1 = fully) | 0.11 | **0.75** | -0.26 | **0.80** | 0.04 | **0.69** |
| Film sound missing in pauses | 4.5 s | **1.0 s** | 3.5 s | **1.5 s** | 3.0 s | **1.5 s** |
| Actor speaks, no Khmer at that moment | 17.0 s | 11.5 s | 15.5 s | 14.5 s | 19.0 s | 18.0 s |
| Lines ending over 0.5 s off | 53 | 57 | 36 | 39 | 58 | 66 |
| Lines starting over 0.5 s off | 1 | 3 | 2 | 3 | 1 | 2 |
| Lines faster than 1.05× (limit 1.15×) | 22 | 21 | 13 | 17 | 29 | 31 |
| Words recognised (1 = all) | 0.900 | 0.897 | 0.881 | 0.875 | 0.875 | 0.875 |
| Voice like its character, middle | 0.645 | 0.643 | 0.610 | 0.594 | 0.652 | 0.655 |
| Original words audible | 0 | 0 | 0 | 0 | 0 | 0.25 s, faint |

| Your question | Answer |
|---|---|
| Character recognition | On film the settings had not seen: 77 and 78 of 91 lines right (about 85 %). **The 95 % goal is not reached.** In Episodes 1 to 3, 379 hand-checked lines were already corrected earlier; tonight's changes broke none. 3 more speakers corrected |
| Voice cloning | No actor is cloned. Every line uses VoxCPM2 with an invented voice per character. No stock voice (Piseth, Sreymom) is used |
| Voice consistency | The male lead still varies most (spread 3.0 semitones, female lead 1.3) |
| Khmer pronunciation | Unchanged by the measurement. Only a Khmer listener can judge it |
| Emotional acting | 502 lines directed: 247 neutral, 79 angry, 63 happy, 41 excited, 26 calm, 19 surprised, 13 sad, 8 disgusted, 6 fearful. VoxCPM2 gets this as a written description. Strength, whispering or crying cannot be guaranteed |
| Dialogue timing | Starts are good. Ends are slightly worse, because acted lines are longer |
| Lip sync | Timing only (mode 1). Mouth movement (mode 2) is blocked |
| Cinematic sound | Room, breath, pauses and loudness are new. Loudness -17.6, -18.2 and -17.5 LUFS, no clipping |

### A correction
Earlier I told you that the eight abnormal lines of Qin Xu and Colleague were mostly a measuring error. **That was wrong.** Two independent methods show that about seven lines of Qin Xu in Episode 1 really jumped 6 to 8 semitones up. The studio now finds this and speaks the line again, up to three times. One line per episode is still about 6 semitones off in Episodes 1 and 2, two in Episode 3.

## 4. Phases
| Phase | Status | Note |
|---|---|---|
| 1 Tests and baseline | Completed and verified | |
| 2 Character intelligence | Implemented but unverified | About 85 % on unseen film. Overlapping speech is marked, not separated |
| 3 Original voice extraction | Completed and verified | Clean lines are ranked per character, for listening only. Mother has no clean line |
| 4 Cross-language cloning | Blocked | Needs the recorded permission of the person |
| 5 Voice consistency | Completed and verified | Cause found and repair works; the lead still varies |
| 6 Emotion and acting | Implemented but unverified | Needs listening |
| 7 Khmer translation | Implemented but unverified | Accepted texts reused. Needs a Khmer reader |
| 8 Dialogue timing | Completed and verified | No line skipped, nothing over 1.15× |
| 9 Lip sync | Mode 1 completed and verified; mode 2 blocked | See section 7 |
| 10 Sound restoration | Completed and verified | |
| 11 Mixing | In progress | Built: loudness, room, music lowered under speech, clipping check. **Not built:** filters per scene, distance, left/right |
| 12 Voice audition page | Completed and verified | Portrait, clean original, Khmer line, permission, new versions |
| 13 Project and episodes | Completed and verified | |
| 14 Gemini quota | Completed and verified | |
| 15 Development and Production Mode | Completed and verified | Production Mode is off |
| 16 Pages and Review Center | Completed and verified | English and Khmer |
| 17 Hardware | Completed and verified | Two memory problems fixed |
| 18 Restart recovery | Completed and verified | Six runs, each killed and restarted: 24 of 24 lines and 6 of 6 scenes finished each time |
| 19 Automatic checks | Completed and verified | They do not judge natural Khmer |
| 20 Short clips | Completed and verified | Lip sync clip shows timing only |
| 21 Episode 1 acceptance | Implemented but unverified | Technical checks pass; the listening is yours |
| 22 Episodes 1 to 3 | Implemented but unverified | Same |
| 23 Full tests | Completed and verified | Section 5 |
| 24 Guides | Completed and verified | |
| 25 This report | Completed and verified | |

## 5. Tests
| Test | Passed | Failed | Skipped |
|---|---|---|---|
| Backend, all files, on the final code | 966 | 0 | 1 (needs a file system that can replace an open file; Windows cannot) |
| Pages in a real browser | 40 | 0 | 0 |
| Page logic | 42 | 0 | 0 |
| Code check (`ruff`), build of the pages, container image | ok | | |
| Kill and restart, six runs | 6 | 0 | 0 |

The browser tests ran before the last changes in the backend. The pages themselves did not change after that.

Faults found and fixed tonight
- My first new sound mix let the actors' words back in at five places. Found by a second measurement; the studio's own check now looks everywhere.
- A sentence shortened to fit could lose a fact: "Head back to the office first" became "go back first". The second model often does not notice. Such a line is no longer used by itself, and both affected lines in Episode 2 are complete again.
- A line without room gets a third try, then one without its acting, before anything else. One dinner line in Episode 3 had blocked the whole render.
- Loading the voice model left only 73 MB of memory free for some seconds, which can freeze a PC. In the check after the fix at least 2.5 GB stayed free.
- After a lack of graphics memory the voice program starts clean once, instead of continuing on the very slow processor.
- One test failed only between midnight and one o'clock. The test was wrong, not the studio.

## 6. Computer and Gemini
| | Middle | Extreme |
|---|---|---|
| Processor | 38 % | 100 % |
| Free memory | 3.1 GB | 73 MB before the fix; 0.9 GB later, with tests and rendering together |
| Graphics card | 100 % in bursts | 3.96 of 4 GB, 72 °C |
| Free disk | D: 39 GB, C: 51 GB | |

- Time for 10 minutes of film, all lines new: voices 20 to 52 minutes, then rendering and checks 16 to 27 minutes. A second round that reuses finished lines takes 6 to 18 minutes.
- Gemini, free tier: 80 requests counted since 15:00 yesterday, 720 left of your own limit of 800. It resets at 15:00. Google's own count can be higher.

## 7. Open problems
| Problem | Cause | What helps |
|---|---|---|
| Khmer sounds unclear in some short lines and names (Chinese names above all) | VoxCPM2 is weak with one or two words; the recogniser guesses there too | Your ear; record single lines; pronunciation dictionary |
| Male lead varies | The model reads a feeling as a higher voice | Approve his best version, or an authorised recording |
| In 44 seconds of the 32 minutes an actor still speaks while the Khmer line is over | Khmer sentences have another length than Chinese ones | Longer Khmer texts at the marked places |
| 95 % speaker accuracy not reached | Lines under 1.3 s and people talking off screen | Decide the list below |
| Cloning | No permission of the actors | A recorded permission, or a hired voice |
| Mouth movement | It would change faces of real actors. The only suitable model takes one front-facing person for ten seconds on 4 GB | Not planned for this film |

## 8. Please check (time in the episode)
To open the Review Center, start the test studio, then open <http://127.0.0.1:8098/#/episodes> and choose "Drama":
```powershell
docker compose -f data-scratch\phase3\compose.yaml -f data-scratch\phase3\v6\ui.yaml up -d studio
```

**Who speaks?**
- EP1: 8:30.6, 9:13.8, 9:48.2, 9:50.2
- EP2: 10:20.4
- EP3: 5:56.3, 9:15.5, 9:17.9, 9:28.7, 9:31.5, 9:32.3, 9:38.7, 9:40.7, 9:41.9, 9:56.7, 10:08.3, 10:08.7, 10:09.9, 10:11.5, 10:16.7, 10:17.9, 10:19.5, 10:27.9, 10:31.9, 10:34.7, 10:36.3, 10:38.7, 10:39.5, 10:41.1

**Listen to the voice**
- EP1: 1:49.8 (unclear "good"), 3:15.4, 6:22.2 and 9:52.2 (fast), 6:37.0 (voice too high), 8:47.4 (laugh)
- EP2: 0:29.6, 1:33.6, 1:54.8 and 6:18.0 (names), 6:50.4 (voice low), 9:16.8 (question to Qin Xu)
- EP3: 0:35.9 (single "oh"), 4:49.1 (voice low), 9:18.7 (faint original), 9:28.7 ("Move, move!" voice high), 10:08 to 10:20 (dinner, six speakers)

**Read the Khmer**
- EP3 2:53.5: "big luxury flats" is now "villa".
- EP3 10:08.7: "Sit down and eat with us" is now "come and eat".

The other marked lines are in the Review Center. In total 26 + 16 + 31 = 73.

## 9. What comes next, in this order
1. You listen to the eight clips, then to Episode 1.
2. You decide the open speakers and the marked lines.
3. I repair what you name and render only those scenes again.
4. Then you decide: commit this work, update your own studio on port 8090 (backup first), and Episode 4.
5. Later: filters per scene, distance and left/right placement; better names in the pronunciation dictionary.
