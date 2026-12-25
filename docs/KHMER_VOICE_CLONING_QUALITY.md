# Khmer voice cloning quality

## Evidence and permission

The [VoxCPM2 model card](https://huggingface.co/openbmb/VoxCPM2) lists Khmer, Japanese, Chinese, English and Korean. This gives a reason to test these language pairs. It gives no local score for speaker similarity, pronunciation or acting.

Use the existing voice preset library. Get separate authorization for the recording, cross-language synthesis, the intended character and distribution. Record the permitted scope, owner and expiry in the consent field. A nonempty field is a software check only. Verify the record yourself. Use a designed voice or commissioned performance when rights are absent. Never derive a clone automatically from an episode.

The worker uses the existing reference conversion, preset delivery, pronunciation dictionary, VoxCPM2 cache and shared inference lock. A reference can be up to 30 seconds after conversion. Prefer a single clean speaker. A per-line emotion prompt can change delivery and prevent transcript continuation. Edge offers stock voices and rate adjustment. No automatic switch to Edge occurs if local generation fails.

## Evaluation protocol

1. Select an authorized 30-second Japanese scene with two voices, a pause, overlapping speech, different emotions, music and effects. Keep the original mix and an isolated music and effects track if available.
2. Have a bilingual reviewer annotate meaning, pronouns, names, emotion, onset and end for each turn. Review Khmer against that annotation before synthesis. Record omitted and mistranslated lines separately.
3. Compare an authorized reference, designed voice and recording using identical text. Blind the order. Ask native Khmer listeners to rate intelligibility, naturalness, emotion and identity separately from 1 to 5. Document mispronounced words, audible artifacts, residual Japanese and missing effects.
4. Compare decoded frames, audio durations, drift at beginning and end, peak levels and audible clipping. Record model version, settings, elapsed time, peak RAM and VRAM, CPU utilization and reviewer count. Recheck after changes. Only proceed to a 20–30 minute episode after short-scene review.

## Current results

Drama film, 2026-12-24: every dialogue line of Episodes 1 to 3 is spoken by VoxCPM2 with a designed (invented) voice per character. No actor was cloned: there is no permission. `references.py` finds clean original lines for listening (for example Qin Xu 17 good of 24 measured, Jiang Suihe 22 of 24, Mother none), but never makes a voice of them. Copying a voice across languages is therefore built and **not tested on a real, permitted voice**. Speaking with a transcript of the reference was tried on a designed voice and was not steadier.

**Short lines and feelings (V7, 2026-12-24).** Small tests with the designed voices of the two leads; no one has listened to them yet.

| Very short lines (six texts each, 2 to 5 syllables) | Off its own pitch | Words understood |
|---|---|---|
| Deep voice, spoken alone | 3.8 semitones | 0.73 |
| Deep voice, behind a sentence that is cut off | **0.2** | **0.92** |
| Deep voice, said twice and one kept | 3.6 | 0.52 |
| High voice, spoken alone | 1.4 | 0.78 |
| High voice, behind a sentence | 1.8 | 0.61 |
| High voice, said twice | 0.9 | 0.81 |

So only a deep voice gets the lead-in unasked. "Words understood" comes from speech recognition, which guesses at single words; half a second of silence around the take makes it more reliable.

| Feeling asked for (five real lines each) | Deep voice: likeness, brightness, loudness | High voice: likeness, brightness, loudness |
|---|---|---|
| none | 0.67, -19.6 dB, -15.4 dB | 0.67, -15.6 dB, -23.3 dB |
| angry | 0.70, -18.5 dB, -11.9 dB | 0.48, -13.7 dB, -21.3 dB |
| sad | 0.69, -19.7 dB, -12.1 dB | 0.60, -15.9 dB, -23.1 dB |
| whispering | 0.70, -22.0 dB, -12.7 dB | 0.60, -18.1 dB, -25.8 dB |

No take was really whispered or shouted. The deep voice still jumped up by 5 to 8 semitones in two of the five lines, with and without a feeling: this comes from the start value and the line, not from the feeling. Better choice between takes is the only cure found.

**What VoxCPM2 cannot do (V7.1, 2026-12-24, measured by machine only).**

- **It does not hold a deep voice at its pitch.** Takes of the same sentence differ by up to 11 semitones, only from the start value. Five lines, two takes each: spoken as now, behind a lead-in, or continuing the reference recording were off by 2.6, 2.8 and 3.5 semitones in the middle. No way of asking is clearly better, and the plain way keeps the best likeness (0.76 against 0.66 and 0.72).
- **Shifting the pitch afterwards makes another person.** The likeness fell from 0.62 to 0.32, and none of 31 lines got better. It is not used.
- So the cure is choosing: a line far from its voice gets up to four more takes, and the best one is kept only if it is worse on no side. Most lines off their pitch still have a good likeness: the same voice with a higher melody.
- **Takes shorter than one second** never had a likeness, so a good short take could not replace a bad long one. They are now played in a loop for the comparison: 95 % of short pieces are given to the right voice.
- Feelings remain a wish. There is no parameter for whispering, shouting or crying.

The owner found the first English-to-Khmer Sintel stock-voice review inadequate for naturalness, phrasing and emotion. A second stock-voice mix awaits review. Neither is a cloning benchmark. No explicit authorization to clone the Sintel performers was supplied. Translation accuracy, voice similarity, emotion fidelity and separation quality remain unscored.

The isolated tests in `tests/test_episode_voices.py` exercise track selection, grouping, consent and reference quality with harmonic audio and simulated ECAPA. After a frontend build, `node tests/episode_browser.mjs` checks extraction, preset creation and line assignment in Chrome. It uses a separate temporary data directory and never synthesizes a voice.

For text models consult [Gemini pricing](https://ai.google.dev/gemini-api/docs/pricing) and [model listing](https://ai.google.dev/api/models). Free-tier availability depends on model and project. Verify project billing independently of consumer subscriptions. Never submit private source recordings to a cloud model.
