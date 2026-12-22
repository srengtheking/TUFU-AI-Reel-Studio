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

## Not verified

- Real crying, whispering, fighting and people talking at the same time.
- A complete two-hour film.
- Cloning from a reference in another language, and more than one cloned character.
- The Khmer itself: meaning, naturalness, pronunciation and emotion, by a native listener.
