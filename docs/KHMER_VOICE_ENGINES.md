# Khmer voice engines for film dubbing

2026-12-24. Started after the owner did not accept the V7.1 voices. Test material: clip 01 only (EP1 5:58.3 to 6:26.3, two people, 14 phrases). **No episode is rendered until the owner accepts a voice.** Nothing below is a listening result; no figure proves natural Khmer.

## The owner's choice: version A (2026-12-24, blind)
| Version | Engine | Khmer | His voice | Her voice | Feeling | Lips and pauses |
|---|---|---|---|---|---|---|
| **A, best** | **VoxCPM2 new voices 2** | good | good | acceptable | good | acceptable |
| B | Gemini, Charon and Leda | acceptable | acceptable | acceptable | acceptable | acceptable |
| C | Microsoft | acceptable | not good | not good | acceptable | acceptable |
| D | Gemini, Algenib and Erinome | acceptable | not good | not good | not good | acceptable |
| E | VoxCPM2 new voices 1 | acceptable | not good | not good | not good | not good |
| F | Gemini, Orus and Kore | acceptable | not good | not good | acceptable | acceptable |

- **The engine was not the main fault.** A and E are both VoxCPM2 with the same text; only the voice descriptions differ. V7.1 used other voices, spoke line by line and ignored the actor's pauses.
- The figures pointed the wrong way: A had the lowest score for words understood (0.80) and pitch jumps of 8.7 semitones, and still won.
- His voice A: "A young man, smooth baritone voice, calm, slightly arrogant, expressive actor", start value 11, all lines in one go.

## Engines
| Engine | Khmer | Own voice per character | Acting | Runs here | Licence and cost |
|---|---|---|---|---|---|
| VoxCPM2 | listed | description or permitted recording | weak, see limits | yes, 4 GB card | Apache 2.0, free |
| **Gemini 3.8 Flash TTS** | [listed](https://ai.google.dev/gemini-api/docs/speech-generation) | 30 ready voices, designed voices | direction per phrase, pauses, sighs | cloud | [free of charge on the free tier](https://ai.google.dev/gemini-api/docs/pricing); Google may use the text to improve its products; daily limit not published in what I read |
| Microsoft Piseth, Sreymom | yes | one man, one woman | none | cloud | benchmark only, by the owner's decision |
| [VoxPocket Khmer](https://huggingface.co/muyleanging/VoxPocket-TTS-Khmer) | trained for Khmer | permitted recording or description | some styles | probably (3.6 GB download, **not tested, needs approval**) | Apache 2.0. Its author reports 3.7 % letter errors against 4.8 % for VoxCPM2 |
| [F5-TTS Khmer demo](https://huggingface.co/spaces/sarunvisoth/khmer-tts-demo) | about 1,000 hours | recording | unknown | online demo | non-commercial only |
| [OmniVoice](https://huggingface.co/k2-fsa/OmniVoice) | listed | recording or description | unknown | probably (3.3 GB, not tested) | licence to be checked |
| Fish Drama 3, ZONOS3 | listed | recording | strong claims | no, far too large for 4 GB | Fish: own licence |

Copying a permitted native Khmer voice could not be tested: there is no such recording yet.

## Limits of VoxCPM2
- A [study with native listeners](https://arxiv.org/abs/2606.26618) says Khmer is rare in its training: it mispronounces some words and has unnatural melody. Khmer scored 3.85 of 5, and 4.23 after extra training on a 25.5-hour Khmer and Korean corpus. The trained version was not found for download. More takes of one badly chosen voice do not remove this; another designed voice did (version A).
- No pitch control. Even with all lines spoken in one go, version B jumped by 8.7 semitones in two phrases.
- The description steers the voice only weakly: two different descriptions of a woman with the same start value gave nearly the same voice.
- Feelings are a wish, not a control.

## Why the timing felt wrong
The studio speaks one subtitle line as one block. The actor pauses **inside** the line, for example 1.4 s after "Miss Jiang" and 0.95 s after "Once I commit". The Khmer paused 0.4 and 0.2 s there, so it talked while his mouth was closed. The timing figures looked only at the start and end of a line and missed it. The Khmer sentences were also too long: the first one needs about 2.5 s at natural speed, the actress speaks for 2.0 s.

In the test every phrase starts with the actor's own phrase, and the text is written for that length. Both changes are only in the test scripts, not yet in the studio. Lip shapes are not matched.

## Clip 01 measured
Speech recognition guesses; "same voice" compares four parts of the man's speech.

| Version | Words understood | Same voice (middle) | Fastest | Phrases over 1.05 |
|---|---|---|---|---|
| Gemini, Orus and Kore | 0.87 | 0.66 | 1.04 | 0 |
| Gemini, Charon and Leda | 0.81 | 0.75 | 1.12 | 3 |
| Gemini, Algenib and Erinome | 0.85 | 0.68 | 1.00 | 0 |
| VoxCPM2 new voices 1 | 0.90 | 0.81 | 1.01 | 0 |
| VoxCPM2 new voices 2 | 0.80 | 0.79 | 1.01 | 0 |
| Microsoft (benchmark) | 0.90 | 0.77 | 1.10 | 3 |

VoxCPM2 is not worse in these figures. That is why the ear decides. Expressive speech lowers "same voice".

The new Khmer text comes from Gemini; four phrases were shortened or put back by Claude where the meaning had changed. A native speaker must read it.

Listening page: `data-scratch/phase3/review-voices/index.html` (blind, letters A to F).

## Second round: does voice A hold? (2026-12-24)
EP1 5:58.3 to 6:48.4 and 3:56 to 4:16 only. Page: `data-scratch/phase3/review-voices-2/index.html`; which letter is which: `data-scratch/phase3/v8/key2.json`.

- His approved recording A is given to VoxCPM2 as the reference for new lines. Likeness to A: 0.83 to 0.89 in three calm takes (0.89 used), 0.76 to 0.83 in three angry takes. That is a measurement, not a verdict.
- For her: five newly described voices, and one that continues the voice the owner called acceptable.
- Phrases are at most 10 % slower or faster than spoken. In part 1 two to four of 23 phrases still end 0.35 to 0.5 s before or after the actor.
- Words understood: her six voices 0.71 to 0.94, the angry takes 0.64 to 0.80. The shouted takes are the weakest point.

### The owner's verdict on round two
Her voice **4** ("A young woman, gentle natural voice, tired and offended, expressive actress", start value 25): voice, Khmer, feeling and timing all good. Voice 1 was also good everywhere. He "stays the same man: yes". Angry: Z is the best of three, feeling and voice acceptable, timing not good. All six versions had the same fault at 0:33.

- **0:33** was his line "ញ៉ាំបាយល្ងាចអត់?". The word "អត់" was not said clearly in this voice. It is now "ញ៉ាំបាយជាមួយគ្នាទេ?".
- **Three phrases had the wrong speaker** (6:18.5, 6:20.5 and 6:24.6). The actor's voice there is 254 to 327 Hz and like hers, not his. The studio had marked the lines as certain, although its own analysis had stored a second voice inside the line. One subtitle can belong to two people.

### Probably wrong speakers in Episodes 1 to 3
Corrected in the test project on 2026-12-24 after the owner accepted the corrected scene: 6:18.5, 6:24.6, 8:57.1, 8:58.9 and 11:18.9. A second measurement did not confirm 11:06.1 and 31:37.3; they are unchanged.

| Time | Line | Now | Voice heard |
|---|---|---|---|
| 6:18.5 to 6:21.9 | "pick and choose, hop straight to the next" | Qin Xu | Jiang Suihe |
| 6:24.6 | "Is that supposed to be about me?" | Qin Xu | Jiang Suihe |
| 8:57.1 | "Quality's absolutely guaranteed" (first half) | Qin Xu | Jiang Suihe |
| 8:58.9 | "didn't you study jewelry design?" (second half) | Qin Xu | Jiang Hao |
| 11:06.1 | "I thought you were a male escort." (one part) | Jiang Suihe | Qin Xu |
| 11:18.9 to 11:24.4 | "Stay in line; keep your nose clean…" | Qin Xu | Jiang Suihe |
| 31:37.3 | "Sir, these hairy crabs look delicious!" | Qin Xu | not clear, not Jiang Suihe |

This search compared voice height first and voice likeness second. It measured 460 lines, and it misses lines with only one measurable phrase, so the list is not complete.

## Round three and the studio
- `app/assistant/turns.py`, switch `DUB_WHOLE_TURNS` (off): one person says the neighbouring lines of a scene in one recording with one tone, and the recording is cut in its pauses. When the pauses do not fit the texts, the lines are spoken one by one. A recording in which a man's voice jumps to a woman's height is made again, at most three times, and the best is kept.
- `scene_sound.rests`: the Khmer can now wait at every pause of the actor and not only at one.
- An approved voice is kept as a fixed recording (`data/dubbing/designed`), so every new line comes from the same recording.
- The studio made the corrected scene (5:57.5 to 6:46.7) with both approved voices: 16 of 16 lines from three whole recordings, none blocked, picture stream unchanged. In the first run three of his lines jumped to 239 to 258 Hz; since the new check they are at 128 to 195 Hz.
- Not solved: in two lines he does not wait where the actor waits, because the recording has no pause there. One trace of the original voice is measured near 6:19. Words understood are 0.62 in "Or do you want a three-year prison experience?". Angry takes: 0.29 (S), 0.79 (R), 0.66 (P).

### The owner's verdict on round three
Accepted: scene 2 (all good), angry S (good, although recognition understood 29 %), and the studio's own version (voices, Khmer and feeling good; timing and background acceptable). Not good: the words at 6:31.0 ("ញ៉ាំបាយជាមួយគ្នាទេ?") in both versions; four other wordings are in `review-voices-4`.

Round four: three voices for each of eight further characters. Four of 24 voices came out as the other sex and were made again, so a designed voice must be measured before it is offered.

### The owner's choices of round four
Mother 2, Aunt 3, Friend 2, Zhou Cheng 1, Jiang Hao 1, Colleague 1 (both marks good, no best named). Father 2 was the best of three, but his present voice is locked since the owner approved it in version 6; the lock stays until the owner has heard both side by side. Rival streamer: none; voice 3 is used for the test and new ones are made. Words at 6:31.0: no choice; "ញ៉ាំបាយជាមួយខ្ញុំ?" is used for now.

A pause at a comma now also counts when the voice makes only a short dip there (0.04 s). Before, two lines of the accepted scene ran over the actor's pause.

## The eight clips with the chosen voices (2026-12-25)
Seven renders in the test studio with `DUB_WHOLE_TURNS=true`: 102 lines, none blocked, picture stream unchanged in all seven. No line was flagged for the height of the other sex. The accepted scene now has 4 lines that wait where the actor waits (before 2). Page: `data-scratch/phase3/review-voices-5/index.html`.

- The "trace of the original voice" at 6:19 is a false alarm: the separated background is at -61 dB there, and the Khmer voice has the same pitch as the actress (about 320 Hz). The check can mistake a voice of equal pitch for the actor.
- Weak: very short words ("មែន។" 0.12 and 0.40 understood, "ក្រោកឡើង!" 0.50) and "ញ៉ាំបាយជាមួយខ្ញុំ?" (0.50). The friend's height differs between clips (222 to 330 Hz).
- The angry scene is a new recording made from the accepted take S, not take S itself.

### Verdict of the owner on the eight clips (2026-12-25)
The new version is better than V7.1 in all eight. Voices good in 5 and acceptable in 3 (03 father, 04 family, 05 angry); Khmer good in 4 and acceptable in 4; lips and pauses good in 4 and acceptable in 4; background good in 3 and acceptable in 5. Nothing was "not good". Words at 6:31.0 accepted. Father: new voice 2 (set and locked). Rival: new voice 3 on the page (`rival-4.wav`, set). Note on 04: "voice mom change".

**Why the mother changed:** the lines at 31:10.6, 31:13.5 and 31:25.8 were given to the rival streamer. The sound of the actress does not settle it (likeness 0.13 to 0.38 between these short lines), but all three were marked as unsure and the words are those of the host of the meal ("Fresh crabs today", "Sit, sit", "Sui Sui"). They are now the mother's. This is a judgement from the words, to be confirmed by the owner.

## Episode 1 with the chosen voices (2026-12-25)
`DUB_WHOLE_TURNS=true`, 188 of 188 lines spoken, none blocked, picture stream unchanged, 618.64 s, decodes without an error. First render 53 minutes; the second, with reused takes, 11 minutes.

Against V7.1 on the same meters:

| | V7.1 | now |
|---|---|---|
| start off, median | 0.15 s | 0.10 s |
| starts more than 0.3 s off | 10 | 11 |
| ends more than 0.5 s off | 8 | **21** (14 too early, 7 too late) |
| words understood, median | 0.90 | **0.86** |
| lines understood below 0.7 | 10 | **33** |
| voice likeness, median | 0.62 | 0.70 |
| lines more than 4 semitones off the own voice | 9 | 5 |
| actor speaks, no Khmer | 70.4 s | **81.1 s** |
| Khmer over silence | 87.9 s | 76.7 s |
| loudness follows the actor | 0.70 | **0.62** |
| background missing | 0 | 0 |

- Worse figures are in bold. Early ends: the new voices speak faster, and a voice is slowed to 0.92 at most.
- The first render kept one line at 246 Hz for a man of 167 Hz (2:52.5), because a line out of a turn was only spoken again for lost words. Now also for the height of the other sex (`dub_quality.keeps_turn`).
- Three possible traces of the actors. 4:40.0 and 6:19.0 are false alarms (film without the actor at -46.6 and -44.3 dB, the Khmer voice has the same pitch, no trace beside it). 8:04.75 most likely too: what is left of the film sits at a fixed 2.0 ms, this one does not. The owner should listen there.

## Episode 2 with the chosen voices (2026-12-25)
116 of 116 lines, none blocked, picture stream unchanged, 641.24 s. First render 43 minutes, second 12.

| | V7.1 | now |
|---|---|---|
| start off, median | 0.15 s | 0.05 s |
| starts more than 0.3 s off | 10 | 3 |
| ends more than 0.5 s off | 6 | **19** (all too early) |
| lines sped up more than 1.05 | 21 | 8 |
| words understood, median | 0.88 | **0.84** |
| lines understood below 0.7 | 13 | **23** |
| voice likeness, median | 0.60 | 0.67 |
| more than 4 semitones off the own voice | 7 | **13** (12 of them deeper) |
| loudness follows the actor | 0.75 | 0.77 |

- **Fault found and fixed:** the friend was six semitones too high for a whole scene (348 Hz for a voice of 246 Hz, 20:09 to 20:44). The choice between recordings of a turn only looked for the height of the other sex. Now a voice that sounds like somebody else of the same sex counts too (`take_check.away`), a turn gets up to five recordings while a line in it is off, and recordings from before this check are measured again and replaced only when bad. After it: 262 to 286 Hz.
- Reading error: 12:55 is reported as 241 Hz ("register"). A second method gives 127 Hz, like the lines around it. The studio read double the height; the voice is right.
- The four "missing background" places are breaths of the actors at -39 to -63 dB. The trace at 10:54.6 is marked for listening.

### Early endings: test on one clip (668.5 to 699.8 s, 2026-12-25)
- Cause: 34 lines of Episodes 1 and 2 stop more than 0.5 s early; the Khmer lasts about half as long as the actor (median 0.56).
- "Speaking slowly" in the description changes almost nothing (her 8.9 to 8.3 syllables a second, him 10.8 to 10.7). The voice copies the pace of its **sample**: the same sample at 0.7 of its speed gave 7.3 and 9.2 (18 and 16 % slower), same height within a semitone. Two recordings each, so a direction, not a measured law.
- In the clip, slower samples only for the five early lines, one longer text ("ចាស" in front) and two commas: ends -0.59 to +0.11, -2.05 to -1.17, -0.87 to -0.61, -0.35 to -0.25, -1.09 to -1.19 s ("យល់ទេ?", two words, not solved). Actor speaks without Khmer 9.8 to 8.0 s. Words understood went up in three of the changed lines (0.89 to 0.97, 0.82 to 0.96, 0.97 to 0.99) and down in the two shortest (0.80 to 0.63, 1.00 to 0.80).
- A longer text for the longest line was refused as unnatural by the second model. "យល់អត់?" was proposed because it lasted 2.5 s; three syllables cannot last that long, so I refused it. The fit step should refuse such takes itself.
- Only in the test project (presets "Test slower - ..."); app code unchanged. State before: `data-scratch/phase3/v8/project-before-early.json`.

**Owner on this clip:** B better than A, same voices, lips and pauses acceptable, but B speaks too slow; "ចាស" is taken out again.

**Correction (same day):** the effect of the slower sample was overstated, from two recordings each. With four each, syllables a second over the whole recording: him 6.8 / 6.4 / 6.0 and her 5.4 / 5.0 / 4.8 for a sample at 1.0 / 0.92 / 0.85. Single recordings of the same setting differ by up to 20 % and more, and his first line became slow with the normal sample too. Part of B is chance. What can be set exactly is the playback speed of a finished recording.
- In the code, uncommitted and not final: lines with fewer than 5.8 syllables a second for their time (found 30 of 34) get their own turn and a sample at 0.92 (`turns.give_turns`, `anime.slower`; never made of a recording of a real person). To be kept or removed after the owner chose a speed.
- Listening test: the same recordings played 8 % (C) and 16 % (D) faster than the studio would. Her long line ends 1.9 s early in A, 1.0 in B, 1.1 in C and 1.4 in D.

**Speed C chosen (2026-12-25).** Built in as `timing._liven`: a recording slower than 6.6 syllables a second is played up to 8 % faster; quicker ones stay as they are, because playing everything faster would bring back the early ends. The words of the owner: "she is drunk" in this scene. 48 of her lines (9:54 in the film to 17:08, and the repeated line at 18:28) have the new style "drunk" (`voice_director.STYLES`), chosen from the scene notes and the dialogue. Four ways to say it, all from her own designed voice: `data-scratch/phase3/review-drunk/index.html`, key in `v8/key-drunk.json`.

**Drunk voice, round 1: none of four accepted** (her sample with a description, and three samples of her voice asked to be drunk). Round 2, five versions in `review-drunk-2`, key in `v8/key-drunk2.json`: broken phrases from her own sample (likeness to her 0.87), the same with a sinking and swaying pitch (0.84, and a stronger one), and a voice designed drunk whose acting is continued with her sample (0.59 to 0.60). The words are the same; only pauses ("...") were added.

**Drunk voice, round 2: the owner keeps her normal voice.** Nine attempts in two rounds were not accepted, so this engine does not act drunk convincingly in Khmer in her voice. The style "drunk" was removed from the code and from the 48 lines. Other ways left, not started: a permitted recording of a Khmer actress.

**Episodes with speed C: three faults found by the checks (2026-12-25).**
- The first render of Episode 1 was refused: two lines were far too long for their place. A turn was recorded again for a strange voice, never for a line without a place. `turns.give_turns` now works out the longest recording `timing.arrange` can place for every line, and `anime._spoken_in_turn` tries again when a line is longer.
- In the first render of Episode 2 one woman stood 4.5 semitones above her voice for eight lines, as high as the friend she talks to. Each line alone was within the limit. `take_check.turn_away` now judges the middle of three or more lines (3 semitones; a man only upwards). After it: 2.3 semitones.
- The voices job did not hand on which lines get the calmer sample, so the render spoke those lines a second time. `turns.GIVEN` names everything that must be handed on, with a test. A render of Episode 1 went from 45 to about 15 minutes; part of that is that fewer lines were new.
- Kept recordings are measured once more when `anime.MEASURED` is raised; only the bad ones are made again.
