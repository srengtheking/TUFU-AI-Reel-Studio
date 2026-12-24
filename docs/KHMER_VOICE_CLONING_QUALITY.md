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

The owner found the first English-to-Khmer Sintel stock-voice review inadequate for naturalness, phrasing and emotion. A second stock-voice mix awaits review. Neither is a cloning benchmark. No explicit authorization to clone the Sintel performers was supplied. Translation accuracy, voice similarity, emotion fidelity and separation quality remain unscored.

The isolated tests in `tests/test_episode_voices.py` exercise track selection, grouping, consent and reference quality with harmonic audio and simulated ECAPA. After a frontend build, `node tests/episode_browser.mjs` checks extraction, preset creation and line assignment in Chrome. It uses a separate temporary data directory and never synthesizes a voice.

For text models consult [Gemini pricing](https://ai.google.dev/gemini-api/docs/pricing) and [model listing](https://ai.google.dev/api/models). Free-tier availability depends on model and project. Verify project billing independently of consumer subscriptions. Never submit private source recordings to a cloud model.
