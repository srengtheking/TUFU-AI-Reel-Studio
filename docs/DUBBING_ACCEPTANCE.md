# Movie dubbing: acceptance measurements

Measured 2026-12-22 on the owner's PC (i5-12450H, 15.7 GB RAM, RTX 2050 4 GB, Docker 8 CPUs / 10.5 GB) in a separate Compose project with a copy of the database.
Three kinds of evidence are kept apart: **measured** on real media, **synthetic** (automated tests with tones and made-up vectors) and **not verified**.
Nothing here says that the Khmer dub is of professional quality. Only native listeners can say that, and nobody has listened yet.

Material: *Elephants Dream* (10:54, two actors, English, open licence). It has shouting, music and machine noise, but only two characters.

## Speakers

Truth: 82 lines labelled by reading the dialogue (52 Proog, 30 Emo). 11 mixed or unclear lines are left out.

| | first version | now |
|---|---|---|
| voices found for two actors | 126 | 7 |
| lines assigned with confidence | 0 | 41, all correct |
| assigned lines that are correct | - | 71 of 76 (93.4 %) |
| all lines correct | - | 71 of 82 (86.6 %), 94.4 % by time |
| wrong lines marked for review | - | 5 of 5 |

- The dialogue is separated from the music first. The voices of the whole film are grouped at once (`app/assistant/diarize.py`).
- Known characters in another part: profiles learned on one half and tested on the other gave 48 of 78 samples the right name, 4 a wrong one (1 of them with confidence) and left 26 open.
- The limits were chosen on this film. Another film can score lower. One actor can still appear as several groups: merge them in the editor.
- Speech of two people at the same moment is not detected from the sound, only from overlapping lines.

## Khmer translation

86 lines, live Gemini, checked by a second model and by the word rules. The Khmer was read by the developer AI, not by a native speaker.

| | first version | now |
|---|---|---|
| lines delivered | 72 of 86 (14 refused) | 86 of 86 |
| spelling of a name | chosen again in each part | one glossary for the film |
| "Let's go" | "go home" | "come, let us go" |
| time | 94 s | 284 s |

- The 14 lines were refused because "Emo" is in no Khmer dictionary. The names of the film are known now.
- Each character gets notes on pronouns, also when a relationship changes. Emo changes from respectful to rude in scene 6, but two of the rude lines came back respectful.
- **Review the Khmer** finds single lines and proposes corrections. Of 7 mistakes planted on purpose it found 6. On the unchanged text it made 7 remarks: some fair (the two respectful lines), some wrong. Read each one.
- Gemini use of one full translation: 22 requests, about 31,000 input and 22,000 output tokens. Story notes: 1 request. Review: 7 requests, about 9,800 tokens. Every job now stores these numbers in `gemini_usage`.

## Voices

Ten lines, 0.7 to 6.7 s, the same Khmer text for each voice.

| | cloned (owner's voice, with consent) | designed, before | designed, now | Edge |
|---|---|---|---|---|
| likeness to the reference, lines over 2 s | 0.69 to 0.73 | - | - | - |
| likeness of the lines to each other (median) | 0.52 | 0.34 | 0.59 | 0.55 |
| words recognised by Khmer Whisper (median) | 0.80 | 0.80 | - | 0.86 |
| lines that fit their time, before and after trimming | 5 and 7 of 10 | - | - | 2 and 6 of 9 |

- Likeness is the cosine of ECAPA voice vectors. Under 1.5 s the value is unreliable (0.31 to 0.59 for the clone).
- A designed voice was a new person on every line. It now speaks one sentence once, and all lines are made from that recording.
- Edge adds 0.25 s of silence before and 0.8 s after each line. Takes are now trimmed and brought to one speech level.
- **Acting instructions are weak.** "Shouting" did not make a line louder, and one shouted line became hard to understand (0.29 instead of 0.62). "Sad" made a line slower and lower. For strong scenes use a recorded performance.
- The pitch of the clone moves between lines (124 to 271 Hz). Listen for this.
- Speed on the RTX 2050: about 3 to 10 s of work for 1 s of speech, 35 to 65 s on the CPU. The service now frees its GPU cache after every line; before, it grew past 4 GB and slowed down three times.
- A failed cloned voice stops with an error. It is never replaced by another voice.
- Cloning from a reference in another language was not tested: the only reference with clear consent is Khmer.

## Sound

Review film: the whole 10:54, 75 of 86 lines, Proog with the clone, Emo with Edge, separated music and effects.

- The picture is bit-identical to the original. Two audio tracks: Khmer (default) and the original.
- The background of the Khmer track is 2 ms from the original at the start, in the middle and at the end.
- Khmer track -21.0 LUFS, peak -3.4 dBFS, no clipping. The original is -16.7 LUFS with peaks over 0 dBFS, so the dub is 4 LU quieter.
- Whisper found no English words in four 30-second parts of the background. In the separated voice it found clear dialogue in three of them, and only "Mm-hmm" in one that has more dialogue.
- Words recognised in the chosen takes (median): Edge 0.90, clone 0.68. 24 of 75 lines are flagged for listening. Whisper is weak on one-word lines.
- Separated voice and background add up to the original within -17.6 dB. Inside dialogue the voice is 9.6 dB above the remaining background (median). The background does not follow the rhythm of the voice in a typical line, but does in the worst tenth (0.53).
- Every chunk after the first was 21 ms late (one AAC frame). Chunks are now cut from decoded audio and are exact to the sample.
- A supplied music and effects track is still better than separation.

## Timing and repair

| | lines ready of 86 |
|---|---|
| first takes | 32 |
| speech may use the pause behind a line, repeated takes for babbling | 61 |
| 9 shorter lines accepted (by the developer AI, as a stand-in for the owner) | 68 |
| single words get up to 1.5 s | 75 |

- The clone sometimes went on after a very short line: "Tired?" became 10 s of sounds. Such a take is repeated up to two times with another seed, then reported.
- 11 lines are still too long. They are not in the review film. Its report lists 23 places where speech was heard and no line covers it; some are shouts or noises.
- A shorter line can lose something: "You... I mean we..." became "We".

## Time, memory and restart

| step for the 10:54 film | time |
|---|---|
| analysis (separation, transcription, speakers) | 528 s |
| story notes, translation | 11 s, 284 s |
| voices, 53 of 86 lines cloned | about 20 min |
| review film with all checks | 945 s |

- Peaks: worker 3.2 GB, voice cleaner 3.1 GB, GPU 3,955 of 4,096 MB, about 4 CPU cores each for Whisper and Demucs. Windows had about 1.2 GB free while the clone ran.
- Files: 290 MB project data, 340 MB job results.
- Estimate for a two-hour film, not measured: 11 times these numbers, roughly 10 hours, most of it cloned speech and separation.
- The worker container was killed while real voices were made. After 44 s the job went on as attempt 2 with the finished line kept. A restart of Docker Desktop itself was not tried.

## Second film: Chinese drama, 5 and 30 minutes (2026-12-22)

Eleven speakers, lines from the English subtitles in the picture, Edge for the two leads, designed voices for nine others. No actor was cloned. The cast was set from 379 hand labels, most of them made from the dialogue and not from the picture.

| | 5 min | 30 min |
|---|---|---|
| lines / dubbed / too long | 77 / 62 / 15 | 457 / 410 / 47 |
| lines whose voice failed | 0 | 0 |
| speakers: confident lines right | 35 of 36 | 155 of 161 |
| speakers: all labelled lines right once the groups are named | - | 317 of 379 (84 %) |
| lines marked for a person after the analysis | - | 281 |
| flagged takes in the final report | 9 | 55 |
| Khmer track / original | -17.4 / -15.9 LUFS | -17.1 / -15.5 LUFS |
| picture | identical | identical |
| offset of the background | - | 2 ms at 14 of 14 places |

- **Recognition of Chinese is weak**: Whisper `small` got 78 % of the characters of the subtitles. A film without subtitles needs a larger model.
- **Khmer**: 453 of 457 lines in the first pass. The film review reported 96 lines, 45 as errors, mostly "you" for the wrong sex. 8 of its 45 corrections were wrong and were taken back by the developer AI, not by a Khmer speaker.
- **Amounts were ten times too high** in 4 of 5 sums ("30K" as 300,000). They are now compared with the source.
- **Songs, laughter and murmurs were removed with the speech**: up to 28 dB quieter where nobody speaks. The film now keeps its own sound there (64 places, 591 s). Correlation with the original at 14 places: 0.09 to 0.94 before, 0.96 to 1.00 after.

| step, 30 minutes of film | time |
|---|---|
| analysis | 1,788 s |
| story notes, translation, review, shorter lines | 40, 857, 203 and 175 s |
| voices, one online line at a time | 7,454 s, of which 92 min waiting for Edge |
| voices again for 84 lines, three online lines at a time | 390 s |
| film with all checks / again with checked takes | 2,034 s / 559 s |

- Online lines per minute: 2.7 before and 7.5 with three at a time (25 lines, one short measurement).
- About 200 Gemini requests on the free quota. The main writing model had no quota left; `gemini-3.1-flash-lite` wrote the Khmer.
- Peaks: worker 2.4 GB, voice cleaner 3.0 GB, GPU 3,952 of 4,096 MB. Files: 0.9 GB.
- **Estimate for all 2 h 54 min, not measured**: 13 to 21 hours, about 1,200 Gemini requests, 5 to 6 GB, and about 1,600 lines whose speaker a person has to check.

## The 30 minutes again, and episodes (2026-12-23)

| | 2026-12-22 | now |
|---|---|---|
| lines with a Khmer voice | 410 of 457 | 457 of 457 |
| lines passed / for a person / failed | - | 398 / 59 / 0 |
| speed 1.0 / 1.05 / 1.10 / 1.15 | - | 337 / 95 / 13 / 12 |
| labelled lines with the right speaker | 317 to 321 of 379 (84 to 85 %) | 343 of 379 (90.5 %) after the `speakers` task |
| film with checked takes | 559 s | 665 s |

- The missing lines came back through placing the whole film at once (40), shorter wording that was spoken and measured (6) and one line by hand. None is faster than 1.15.
- Speaker suggestions: 142 of 144 agreeing lines right, 33 of 51 moved lines right, 13 of 23 undecided lines right as they were. The limit of 95 % is not reached.
- Episodes of the whole film from the original: 262,038 of 262,038 pictures in the same order, in 10 and 15 minute parts. Khmer episodes 1 to 3: pictures, original sound and Khmer sound equal to the 30-minute film (0 ms, correlation 1.0), 177 + 114 + 166 = 457 subtitles.
- Separating the sound on the RTX 2050 instead of the processor: 3 to 4 s per 30 s instead of 25 s, result 33 to 40 dB apart. Scratch script, not yet in the app.

### Who speaks: voice and dialogue together (2026-12-23)
The same 379 hand-labelled lines (first 30 minutes). Settings were chosen on other parts of the film than the one measured.

| Way | Right |
|---|---|
| First assignment by voice groups | 321 (84.7 %) |
| Both models read the dialogue (already built in) | 342 (90.2 %) |
| Voice compared with each character alone | 303 (79.9 %) |
| Best mix of voice, models and neighbouring lines | 343 to 344 (90.5 to 90.8 %) |
| Only lines where voice and dialogue name the same person | **129 of 131 (98.5 %)** |

The target of 95 % is not reached. Most mistakes are lines under 1.3 s, and people without one certain line (mother, Jiang Hao).
So the studio closes a line by itself only in the last case (`line_voices`, `sure`). All others wait for a person.
In the full film the voice alone is much weaker (268 of 379) because 14 unnamed voice groups compete. 103 lines were settled there; no speaker was changed.
Outside the first 30 minutes there are no hand labels, so accuracy there is not known.

## Characters by face, voice and conversation (V4, 2026-12-23)

Labels: made by Claude from picture strips and the dialogue, not by a person. Lines nobody could tell were left out. Faces were named by Claude in the test studio, as the owner would do on the page.

| Way | EP04, 144 lines (settings were chosen here) | 2501 to 2801 s, 91 lines (labelled before looking at any result) |
|---|---|---|
| Saved assignment before | 110 (76.4 %) | 44 (48.4 %) |
| Voices alone, with the right labels of all other lines | 86 % | not measured |
| Faces, mouths and voices, faces not named | 79 % | 67 % |
| The same with the conversation, faces not named | not measured | 72.5 % |
| Faces named, voices learned from the settled first 30 minutes and EP04, conversation read by a lite model | - | **78 (85.7 %)** |
| The same evidence read by the stronger Gemini model | 137 (95.1 %) | not measured: its free daily limit was used up |
| Certain lines: measurement and conversation agree, clear lead | 113 of 115 | **53 of 55 (96.4 %)** |

**The target of 95 % is reached only on EP04, where the settings were chosen, and only with the stronger model. On the unseen part it is not reached.** The largest group of errors there (41 to 49) is one scene in which the father pulls the two leads apart and speaks behind the camera. Agreement without a clear lead was right in only 64 of 71 lines, so the rule was made stricter; that choice was made with these labels.

**Second run on the same unseen part (afternoon of 2026-12-23, answered by `gemini-3.1-flash-lite`): 77 of 91 right (84.6 %), certain lines 59 of 63 (93.7 %).** The certain lines are therefore right in about 94 to 96 % and still need a person for important scenes. The stronger model did not answer this run, so its result on unseen film is still not measured.

Time: 120 s of film in about 45 s on the processor inside the container. Gemini: one request for 40 lines.

### EP04 in four versions

Same measurement for all four (`data-scratch/phase3/ep04/compare.py`). The picture stream of all four has the same MD5. Speech in the original was found by the separated voice track, so small errors of that track are in every row.

| | 1 before | 2 characters corrected | 3 and own voices | 4 and new times |
|---|---|---|---|---|
| Lines | 153 | 153 | 153 | 162 |
| Right speaker, 144 labelled lines | 106 | 139 | 139 | 140 |
| Start off, median / lines over 0.5 s | 0.20 s / 13 | 0.20 s / 14 | 0.18 s / 16 | **0.10 s / 4** |
| End off, median / lines over 0.5 s | 0.31 s / 34 | 0.28 s / 34 | 0.26 s / 34 | 0.29 s / **39** |
| Speech without Khmer | 6.2 s | 3.1 s | 5.1 s | 3.6 s |
| Khmer while nobody speaks | 12.2 % | 12.5 % | 12.4 % | 10.9 % |
| Lines spoken faster than 1.05 | 21 | 31 | 32 | 39 |
| Original speech still loud (over -12 dB) | 3.5 s | 4.5 s | 4.0 s | 3.5 s |
| Background level | +2.1 dB | +2.1 dB | +2.1 dB | +2.0 dB |

**The right speakers in versions 2 to 4 come from the labels, so that row shows the repair and not the accuracy of the recognition.** Only the starts became clearly better. The ends did not: more lines end more than 0.5 s off than before, and more lines are spoken faster. Own voices alone changed no timing figure clearly. In version 3 one shout is said twice instead of four times, because the voice did not stop after the longer text. No figure here says how the voices sound; nobody who speaks Khmer has listened yet.

## Episodes 1 to 3 with V6 (2026-12-24)
502 lines, 32 minutes, all spoken by VoxCPM2 with designed voices. None failed or missing, picture stream identical, 73 lines for a person. The full table, before and after, is in [MORNING_REPORT.md](../MORNING_REPORT.md).

| Better | Same or slightly worse |
|---|---|
| Loudness follows the actor: 0.69 to 0.80 instead of -0.26 to 0.11 | Words recognised: 0.875 to 0.897 |
| Room sound missing in pauses: 1.0 to 1.5 s per episode instead of 3.0 to 4.5 s | Lines ending more than 0.5 s off: 162 instead of 147 |
| Actor speaks without Khmer: 44 s instead of 51.5 s | Likeness of a voice to its character: 0.594 to 0.655 |

- The check of the finished track must also search the moments the mixer changed. It once skipped them and missed the actors' words in five places.
- An older statement that the high lines of the male lead were a measuring fault was wrong. Two methods confirmed about seven of them.
- The second model that judges shorter texts overlooks lost facts. Do not rely on its answer alone.

## Speakers with exact times and the conversation (V7, 2026-12-24)
379 labelled lines of Episodes 1 to 3. **The labels were written by Claude, not by a Khmer or Chinese speaker**, and some short lines are doubtful. The method starts from the first groups of the machine, not from corrected speakers. The weights were chosen where Episode 1 is best; Episodes 2 and 3 are the check.

| Method | All | Episodes 2 and 3 | Shorter than 1.3 s |
|---|---|---|---|
| V6 rule | 87.1 % | 90.8 % | 171 of 201 |
| Voice cut again with exact times | 87.6 % | 91.6 % | 173 of 201 |
| Conversation alone (Gemini, text only) | 85.5 % | 86.6 % | 176 of 201 |
| **All together, conversation at weight 0.10** | **91.6 %** | **94.5 %** (225 of 238) | **184 of 201** |
| Conversation at weight 0.20 | 90.0 % | 92.4 % | 183 of 201 |

Lines with a clear lead: 320 of 339 right (94 %). 95 % is close and **not reached**.

## Episodes 1 to 3 with V7 (2026-12-24)
519 lines, all spoken by VoxCPM2 with designed voices; none failed or missing, picture stream identical. Both versions measured with one tool against the exact speech times. Per episode and per scene: [V7_REPORT.md](../V7_REPORT.md).

| | V6 | V7 |
|---|---|---|
| Starts over 0.5 s off | 103 | 1 |
| Ends over 0.5 s off | 136 | 30 |
| Actor speaks (or sings) without Khmer | 311 s | 271 s |
| Lines faster than 1.05 (limit 1.15) | 69 | 90 |
| Over 4 semitones off the own voice | 47 | 31 |
| Low likeness to the own voice (< 0.45) | 42 | 25 |
| Missing background | 4.0 s | 2.0 s |
| Original words audible | 9.3 s | one faint spot |

- Measure against the voice, never against subtitle times: the V6 report found 8 wrong starts where 103 were wrong.
- V7 places lines on the same exact times it is measured with. Whether they fit the mouth needs an eye.
- Nobody who speaks Khmer has listened yet.

## Episodes 1 to 3 with V7.1 (2026-12-24)
519 lines, all VoxCPM2 with designed voices, none blocked, picture stream identical. Per episode, with all timestamps: [V7_1_REPORT.md](../V7_1_REPORT.md).

| | V7 | V7.1 |
|---|---|---|
| Starts over 0.5 s off | 1 | 1 |
| Ends over 0.5 s off | 31 | 22 |
| Lines faster than 1.05 (limit 1.15) | 90 | 81 |
| Over 4 semitones off the own voice | 31 | 20 |
| Hard to understand (< 0.7) | 55 | 42 |
| Low likeness (< 0.45), 436 lines measured in both | 25 | 22 |

- Low likeness over all measured lines rises from 25 to 53, because V7.1 also measures 80 very short lines that V7 left out. Compare only what both versions measured.
- Speakers on 47 newly labelled lines (labels by Claude): 83.0 % automatic. The known set (91.6 %) looks better than new material. 95 % is not reached.
- The trace of the original at EP3 8:05.3 is quieter (14 to 24 dB below the film), not gone.
- **The owner listened and did not accept it:** voices not good in 7 of 7 judged clips, timing in 6, words in 4, background in 2 (better than V7 in 5). Better figures did not mean a better result.

## Not verified

- Real crying, whispering, fighting and people talking at the same time.
- A complete two-hour film.
- Cloning from a reference in another language, and more than one cloned character.
- The Khmer itself: meaning, naturalness, pronunciation and emotion, by a native listener.
