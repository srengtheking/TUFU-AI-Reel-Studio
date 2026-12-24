# V7 report: movie dubbing quality

2026-12-24. Project "Drama full film", Episodes 1 to 3 only (32 minutes, 519 lines). Everything is a **review copy**.

## 1. Summary
- **Timing is clearly better.** One line starts more than half a second off, before 103. Thirty lines end more than half a second off, before 136.
- **The actors' own words are gone from the Khmer track**, except for one faint spot in Episode 3 (8:05.3), and half of the missing background sound is back.
- **The lead's voice jumps less often** (16 lines instead of 27), but it still jumps. Colleague did not improve.
- **Recognition of speakers is 94.5 %** on the two episodes used as a check. The goal of 95 % is not reached.
- **Slightly worse:** more lines are spoken a little faster (90 instead of 69, never above 1.15 times), and in Episode 2 short lines are understood slightly less well.
- **No Khmer speaker has listened yet.** Nothing here is approved, and no figure below says that the Khmer sounds natural.
- Production Mode is off. Episode 4 and later were not touched. Nothing was published, paid, committed or pushed. No actor is cloned.

## 2. Watch and listen
Folder: `data-scratch/phase3/review-v7/`

**Short clips** (`short-clips/`): the same scene three times, original, V6, V7. All eight are cut from the final episodes.

| File | What to listen for |
|---|---|
| `01-man-and-woman-talk.mp4` | male lead; 6:24 has a corrected translation |
| `02-two-women-talk.mp4` | female lead and friend |
| `03-older-father.mp4` | older man |
| `04-family-many-voices.mp4` | many people at dinner, who speaks |
| `05-strong-emotion.mp4` | angry male lead |
| `06-short-lines.mp4` | very short sentences |
| `07-party-music-and-voices.mp4` | music and effects |
| `08-lip-timing-long-pause.mp4` | start and end against the mouth |

**Episodes** (`episodes/`): `Drama_EP01_v7.mp4` (10:19), `Drama_EP02_v7.mp4` (10:41), `Drama_EP03_v7.mp4` (11:01), with Khmer subtitles and the quality data of every line. The second sound track is the original.

## 3. Root causes
| Problem | Cause |
|---|---|
| Late and early lines | Line times came from the English subtitle, on a grid of 0.4 s. The V6 figures (8 wrong starts, 162 wrong ends) were measured against the same inexact times, so they hid most wrong starts |
| Wrong speaker in short lines | The voice sample was cut with those times, so a one-word line often contained its neighbour |
| Actor speaks, Khmer missing | 37 spoken phrases had no line at all, and Khmer sentences were shorter than the original |
| Voice jumps of Qin Xu | A deep voice that starts with one or two words begins at a random pitch. The start value and the line decide it, not the feeling |
| Feelings changing the voice | The high voice becomes less like itself when a feeling is asked for. The deep voice hardly reacts |
| Original words audible, background missing | The switch between film sound and separated sound used subtitle times, not the real voice |

## 4. What was built
| Phase | Change | State |
|---|---|---|
| 1 Recognition | Voice cut again with exact times; voice, face and conversation weighed together; clear and doubtful lines separated | Works, 95 % not reached |
| 2 Voices | Doubtful lines get up to two more takes, compared on six sides; a new take must be better and worse on no side, otherwise the old one stays | Works; lead still varies |
| 3 Pronunciation | Own word list per character; an approved take is kept and used again for the same short words; lead-in for short lines of deep voices | Built; needs your ear |
| 4 Timing | Exact speech times from the burned-in subtitle and the voice; longer or shorter Khmer proposed by Gemini; neighbours give way | Works |
| 5 Sound | Tone per scene, room, distance, left/right, music gives way, repair of holes and leaks at their place | Works; see below |
| 6 Feelings | Lines without a real effect are spoken calmly when that keeps the voice; the editor says that VoxCPM2 hardly follows feelings | Honest limit |
| 7 Lip sync | Timing only. Picture stream is identical to the original. Changing mouths stays off | As ordered |
| 8 Repair | Only affected lines are spoken again: 192 doubtful, 92 improved, 100 kept as they were | Works |

Distance, left/right and telephone sound have almost nothing to do in this film: its speech is centred, there is no telephone line, and two lines count as "far". They are tested with artificial sound only.

## 5. Before and after
Both versions measured with the same tool against the exact times. V7 places its lines on those same times, so the **starts** show that the studio keeps its plan; whether the plan fits the mouth is for you to see. The exact times were checked by machine, not by a person.

| | EP1 V6 | EP1 V7 | EP2 V6 | EP2 V7 | EP3 V6 | EP3 V7 | All V6 | All V7 |
|---|---|---|---|---|---|---|---|---|
| Lines | 177 | 186 | 114 | 116 | 211 | 217 | 502 | **519** |
| Start off, middle (s) | 0.31 | 0.15 | 0.27 | 0.12 | 0.30 | 0.10 | | |
| Start over 0.3 s off | 93 | 12 | 52 | 11 | 102 | 13 | 247 | **36** |
| Start over 0.5 s off | 44 | 0 | 19 | 1 | 40 | 0 | 103 | **1** |
| End off, middle (s) | 0.29 | 0.28 | 0.34 | 0.28 | 0.28 | 0.22 | | |
| End over 0.5 s off | 50 | 8 | 33 | 9 | 53 | 13 | 136 | **30** |
| of these too late | 34 | 4 | 16 | 2 | 31 | 7 | 81 | **13** |
| Actor speaks, no Khmer (s) | 84.0 | 69.6 | 167.3 | 158.2 | 59.8 | 43.5 | 311 | **271** |
| Khmer while nobody speaks (s) | 116.0 | 90.2 | 51.4 | 42.2 | 130.2 | 101.1 | 298 | **234** |
| Faster than 1.05 | 21 | 32 | 17 | 22 | 31 | 36 | 69 | 90 (worse) |
| Fastest | 1.15 | 1.15 | 1.15 | 1.15 | 1.15 | 1.15 | | |
| Words understood, middle | 0.897 | 0.903 | 0.875 | 0.876 | 0.875 | 0.863 | | same |
| Hard to understand (< 0.7) | 19 | 12 | 16 | 16 | 31 | 27 | 66 | **55** |
| Short lines understood | 0.80 | 0.93 | 0.76 | 0.73 | 0.75 | 0.80 | | EP2 worse |
| Likeness to own voice, middle | 0.643 | 0.642 | 0.594 | 0.602 | 0.655 | 0.660 | | same |
| Low likeness (< 0.45) | 10 | 6 | 18 | 12 | 14 | 7 | 42 | **25** |
| Over 4 semitones off | 21 | 14 | 10 | 8 | 16 | 9 | 47 | **31** |
| Missing background (s) | 1.0 | 0.0 | 1.5 | 1.0 | 1.5 | 1.0 | 4.0 | **2.0** |
| Original words audible (quarter seconds) | 17 | 0 | 7 | 0 | 13 | 0 | 37 | **0** |
| Loudness follows the actor (1 = fully) | 0.75 | 0.74 | 0.79 | 0.76 | 0.68 | 0.66 | | slightly worse |

- "Actor speaks, no Khmer" counts everything louder than a limit in the separated voice, also **songs**, laughter and breath. It is much higher than the 44 s of the V6 report because that figure left the songs out and used a coarser method. The two cannot be compared.
- The 2 s of missing background are at EP2 4:27.0 and 9:42.5, and EP3 9:56.0 and 9:57.5.
- **One faint rest of the original stays in EP3 at 8:05.3** (about 0.75 s, 12 dB or more below the film). The studio's own check reported it; the comparison tool above missed it, so its 0 for EP3 is slightly too good. It may be background or a trace of the voice. Please listen there.

**Eight short scenes** (measured first, before any episode): starts over 0.5 s off 25 → 0, ends 32 → 9, short lines understood 0.61 → 0.84, low likeness 4 → 0, faster lines 10 → 20.

## 6. Speakers
379 lines with a known speaker. **The labels are by Claude, not by a person who speaks Chinese or Khmer.** The weights were chosen on Episode 1; Episodes 2 and 3 are the check. They are unseen for the weights, but not for me: I had labelled them earlier.

| | All | Episodes 2 and 3 | Shorter than 1.3 s |
|---|---|---|---|
| V6 | 87.1 % | 90.8 % | 171 of 201 (85 %) |
| **V7** | **91.6 %** | **94.5 %** (225 of 238) | **184 of 201 (92 %)** |

When the studio calls a line certain, it is right in 320 of 339 cases. That is not good enough to skip your check. Twelve lines without a label got another speaker, and 30 lines wait for confirmation (section 9). People who talk at the same time are marked, not separated.

## 7. Voices that are still abnormal
| Character | Lines over 4 semitones off, V6 → V7 | Spread (semitones), V6 → V7 |
|---|---|---|
| Qin Xu | 27 → **16** | 3.0 → 2.8 |
| Colleague | 2 → 3 | 2.2 → 2.4 (**not better**) |
| Rival streamer | 3 → 3 | 2.7 → 2.4 |
| Jiang Suihe | 2 → 3 | 1.3 → 1.3 |
| Friend | 3 → 3 | 1.8 → 1.7 |
| Zhou Cheng | 4 → 1 | 2.5 → 2.1 |
| Aunt | 3 → 2 | 1.9 → 1.6 |

**Engine:** all 519 lines are spoken by **VoxCPM2** on this PC with a designed voice per character. Piseth, Sreymom and other stock voices: 0 lines. Cloned actors: 0 lines.

## 8. Khmer: pronunciation and meaning
- **Pronunciation: not reviewed by a native listener.** Speech recognition finds the same words as before (about 0.88 of 1). It guesses at names and single words, so a low number there is a hint, not a verdict.
- Names stay weak: "Jiang Suihe" and "Qin Xu" are still among the least understood words.
- **Texts were changed** to fit the mouth. The second model had passed proposals that lost or added meaning. I read them and put six back: EP1 0:19.3 and 3:09.5, EP2 9:40.6, EP3 4:02.2, 6:53.3 and 11:00.6. This is my own reading, not that of a Khmer speaker.
- One older error is corrected: at EP1 6:24 the Khmer said "about you" instead of "about me".

## 9. Please check
Time in the episode.

**Who speaks?**
- EP1: 1:03.8, 8:31.0, 9:48.3, 9:50.9
- EP2: 2:38.3, 10:20.7
- EP3: 2:23.6, 8:15.3, 8:22.6, 9:17.9, 9:29.8, 9:31.0, 9:32.4, 9:34.3, 9:41.0, 9:42.3, 9:56.8, 10:08.6, 10:09.1, 10:10.0, 10:16.8, 10:18.3, 10:19.6, 10:27.9, 10:32.0, 10:34.8, 10:36.4, 10:39.1, 10:39.9, 10:41.3

**Voice jumps**
- EP1: Qin Xu 3:07.4, 3:09.5, 3:14.5, **4:58.7** (+7.0), 6:37.6 (+5.9), 7:12.8; Colleague 2:24.3, 7:41.8 (-6.0); Rival streamer 5:22.9, 5:41.8; Friend 1:36.9, 5:10.6; Jiang Suihe 1:46.4, 9:56.6
- EP2: Qin Xu 0:31.9, 1:00.2, 4:17.9, 4:20.1, 5:35.5 (+5.0), 8:42.2; Jiang Suihe 9:40.5; Friend 9:50.9
- EP3: Qin Xu 4:47.6, **4:49.6** (-6.3), 5:27.5, 9:04.1; Zhou Cheng 0:31.5; Colleague 1:18.5; Aunt 8:25.8, 9:29.8; Rival streamer 10:13.6

**Sounds like another person**
- EP1: 1:46.4, 2:11.3, 7:16.3, 7:47.3, 9:45.1, 10:05.2
- EP2: 0:31.9, 0:35.5, 0:58.2, 1:15.1, 2:35.5, 2:54.5, 4:55.1, 6:49.4, 6:50.7, 8:40.7, 8:42.2, 10:08.1
- EP3: 0:08.6, 0:24.1, 0:36.1, 5:29.6, 8:29.0, 8:33.8, 8:56.5

**Unclear words**
- EP1: 0:34.4, 0:39.8, 2:11.3, 8:44.5, 8:47.5, 9:07.8, 9:23.1, 10:05.2
- EP2: 0:35.5, 1:15.1, 1:55.0, 2:38.3, 2:40.9, 2:54.5, 8:42.2, 9:16.5, 9:50.9, 10:20.7
- EP3: 0:22.5, 0:34.7, 0:35.9, 1:22.5, 2:03.7, 2:10.0, 2:23.6, 3:34.6, 4:18.4, 4:53.8, 6:18.1, 7:28.4, 7:35.3, 8:33.8, 10:27.9

**A line may be missing:** EP1 5:56.4, probably "No.". At about ten other places somebody speaks but no subtitle can be read, for example EP1 1:54.5 and 9:06.2, EP2 1:09.9 and 5:03.6, EP3 0:07.1 and 7:53.

## 10. Tests
| Test | Result |
|---|---|
| Backend, all 79 files, final code | 981 passed, 1 skipped (Windows cannot replace an open file), 0 failed |
| Page logic | 43 passed |
| Pages in a real browser | 41 passed on the final code. **Correction:** the first version of this report named an edited test for "Match the length to the lips" that was not in the file. It now exists: cancelling sends nothing, accepting sends exactly one request, and the test fails when the question is removed |
| Build of the pages, `ruff` | ok |
| Finished files | picture identical in all three, two sound tracks, length equal to the picture, no clipping, no blocked and no missing line |

Faults found while making the episodes:
- **EP03 failed once at the very end**: the echo behind the last word made the sound 0.15 s longer than the picture. Fixed, with a test.
- **The voice program stopped once** at 13:51, when Windows ran short of virtual memory. One line stayed without a voice and was reported, not replaced. It was made again after the restart. The PC has 16 GB; rendering and other programs together are at the limit.

## 11. Computer
Measured every 16 seconds from 09:17 to 14:26.

| | Middle | Mostly below (95 %) | Highest |
|---|---|---|---|
| Processor | 49 % | 80 % | 100 % |
| Memory in use | 14.6 GB | 15.2 GB | 15.6 GB |
| Graphics card | 17 % | 98 % | 100 % |
| Graphics memory | 2.2 GB | 3.9 GB | 3.95 of 4 GB |
| Graphics temperature | 57 °C | 64 °C | 75 °C |

Rendering ten minutes of film takes 32 to 56 minutes when doubtful lines are spoken again, and 12 minutes when the finished takes are reused. Making the voices comes on top.

## 12. Not solved
- 95 % right speakers; people talking at the same time.
- Qin Xu and Colleague still jump in some lines. What would help: approve his best takes, or an authorised recording.
- VoxCPM2 cannot be told to whisper, shout or cry reliably.
- 30 lines still end more than 0.5 s off.
- The second model that checks changed texts overlooks lost meaning. Every proposal needs reading.
- The left/right, distance and telephone sound were not proven on a real film.

## 13. Next
1. You listen to the eight clips, then Episode 1, and note times.
2. You decide the speakers in section 9.
3. Only the lines you name are repaired.
4. After that you decide on commit, your own studio on port 8090, and Episode 4.
