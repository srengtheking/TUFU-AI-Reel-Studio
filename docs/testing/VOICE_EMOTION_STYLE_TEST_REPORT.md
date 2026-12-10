# Voice emotion and style — test report

Date: 2026-12-08. Machine: Windows 11, Docker Desktop, CPU only (no CUDA device visible to the containers).
Scope: automatic emotion detection, speaking-style detection, voice characteristics and the automatic VoxCPM2 cloning
workflow (VOXCPM2_AUTO_CLONE_GUIDE.md).

**Status: implemented and unit-tested. Live acceptance tests with the owner's own authorized recordings are PENDING.**
No emotional speech recordings were available. The owner declined downloading datasets and will provide their own
recordings. Nothing below claims accuracy for real emotional speech, or for Khmer.

## Models

| Step | Model | Licence | Size | Source |
| --- | --- | --- | --- | --- |
| Emotion | SpeechBrain `emotion-recognition-wav2vec2-IEMOCAP` (wav2vec2-base + linear head, 4 labels) | Apache-2.0 code/weights; IEMOCAP training data is research-only: verify before commercial use | 378 MB | owner-approved 2026-12-08 |
| Speaker similarity | SpeechBrain ECAPA `spkrec-ecapa-voxceleb` | Apache-2.0 | 85 MB | approved earlier |
| Acoustics | librosa pyin F0, onsets, RMS, spectral measures | ISC | – | in the image |
| Language/transcript | faster-whisper base + whisper-small-khmer-v2-ct2 | MIT / Apache-2.0 | installed | existing |

The IEMOCAP network is rebuilt locally with `transformers` 5.27.0 (`Wav2Vec2Model` from the wav2vec2-base config) and
the checkpoint weights. The repository's `custom_interface.py` is not executed. The preprocessing matches SpeechBrain's
wrapper: normalized input, then layer norm on the input and on the output, mean pooling, linear layer and softmax.

## Measured on the existing test audio (CPU, voiceclean container)

The 8 test cases are Edge-TTS narrations mixed with music, traffic or fan noise, two-speaker mixes and a video. This is
**TTS speech, not real emotional speech.**

| Case | Emotion per segment (model label, top score) | Time |
| --- | --- | --- |
| 1 Khmer + music | happy 0.50, happy 1.00 | 127.8 s (first call: includes the 378 MB download + load) |
| 2 Khmer + traffic | happy 0.50, happy 1.00 | 2.7 s |
| 3 English + music | angry 0.86–1.00 in 8 of 10 segments, neutral 0.99 in 2 | 2.6 s |
| 4 English + fan | neutral 0.68, then angry 0.96–1.00 in 8 of 9 segments | 2.3 s |
| 5 two speakers | happy 0.50, angry 0.64, neutral 0.58, happy 1.00 | 4.4 s |
| 5b Khmer + English | happy 0.50, angry 0.79/1.00, neutral 0.83/1.00, angry 1.00, happy 1.00 | 3.3 s |
| 6 English video | neutral 0.68, angry 0.94–1.00 in 8 segments | 2.2 s |
| 7 Khmer clean | happy 0.50, happy 1.00 | 2.5 s |

**Finding: the model is overconfident on this audio.** Calm English cooking narration gets *angry* at up to 1.00, and
Khmer narration gets *happy* at 1.00. The 0.60 score and 0.15 margin rule removes the 0.50–0.58 cases (they become
*Unknown*), but it cannot fix confident wrong labels. Consequences in the product:

* *Preserve original emotion and style* is the default. No detected emotion is applied unless the owner chooses
  *Detected*.
* Every result says the label describes how the voice sounds to the model, not what the speaker feels.
* Khmer results always carry the note that they are untested.
* Labels the model does not have (fearful, surprised, disgusted, calm, excited) are listed as *not supported*. They are
  never guessed.

Acoustic analysis took 3.1–7.3 s per recording (21.8 s on the first call, which includes loading librosa/numba). The
service's memory reached about 1.5 GB RSS with emotion, ECAPA and the analysis loaded.

| Measure (normal narration) | Khmer cases | English cases |
| --- | --- | --- |
| F0 median | 125.7–127.9 Hz | 162.0 Hz |
| Pitch variation | 3.23–3.42 st | 4.23–4.34 st |
| Syllable-onset rate | 4.71–5.02 /s | 4.91–4.98 /s |
| Voiced fraction | 0.81–0.85 | 0.71 |
| High/low band energy | −20.1…−20.2 dB | −12.9…−13.1 dB |
| Pauses | 2.8 /min | 23.7–24.0 /min |

## Style rules (thresholds)

| Style | Rule | Basis |
| --- | --- | --- |
| fast speech | onset rate > 6.0 /s | outside the measured 4.7–5.0 /s of normal-pace narration |
| slow speech | onset rate < 3.0 /s | same |
| whispering | voiced fraction < 0.20 | normal speech 0.71–0.85 |
| expressive pitch | pitch variation > 5.0 st | normal 3.2–4.3 st |
| flat pitch | pitch variation < 1.5 st | same |
| loud / high effort | high/low energy > −6 dB | normal −12.9…−20.2 dB |
| soft / low effort | high/low energy < −26 dB | same |
| energetic | fast + expressive pitch, not soft | combination |

All 8 normal narrations get no style label, as intended. The thresholds are **estimates**: they have not been checked on
whispered, shouted, fast or slow recordings (pending). Genre styles (storytelling, documentary, cinematic, dramatic,
conversation, professional narration) have no validated detector. They are reported as *unknown* and can be set as a
custom delivery.

## VoxCPM2 emotion and style control

* Verified from the installed VoxCPM2 2.0.3 code: the control text is passed as a "(…)text" prefix, and the official CLI
  refuses a control text together with prompt continuation. The provider now sends either continuation (*Preserve*) or
  reference + control (*Detected*/*Custom*), never both. A unit test covers this.
* **Not measured yet:** how strongly a control text changes the emotion of a cloned voice, and whether identity holds
  (ECAPA similarity) under strong deliveries such as "fearful, tense, hushed". Pending the owner's recordings.

## Automated tests (mocked models)

`tests/test_voice_autoclone.py` has 10 tests, all passing:

* emotion label threshold and margin, *Unknown* handling
* per-segment changes, the not-supported list and the Khmer note
* style rules, including whisper overriding the pitch rules
* control text for preserve, auto and custom; Director delivery per emotion and genre
* main-speaker share and the *needs speaker* stop; manual segment; language rules (unsupported language → English with a note)
* preview validation
* the provider rule (no control text together with a prompt)
* the full job via the API: consent required, custom delivery requires text, needs_speaker saves nothing, a chosen
  speaker gives a complete saved profile (transcript, Khmer, emotion with the Khmer note, acoustics, model versions,
  authorization, preview asset, quality and similarity), and delivery overrides in `voices.resolve`
* old presets keep their emotion
* Director lines use the saved voice with a per-scene delivery, and the cache key changes with the delivery
* a character voice can be a saved VoxCPM2 voice, and it survives a language change

## Pending live acceptance tests (owner's authorized recordings)

| # | Test | Status |
| --- | --- | --- |
| 1 | Khmer clean recording → auto clone, transcript, language, preview similarity | pending |
| 2 | English clean recording → same | pending |
| 3 | Recording with background music → Demucs + clone quality vs original | pending |
| 4 | Noisy recording (fan/traffic) → DeepFilterNet + clone | pending |
| 5 | Two speakers → *needs speaker*, then clone each | pending |
| 6 | Emotion accuracy on the owner's acted emotions (neutral/happy/sad/angry), **English and Khmer reported separately** | pending |
| 7 | Style rules on deliberately fast, slow, whispered and loud speech | pending |
| 8 | VoxCPM2 control texts (sad, angry, fearful, whisper) on a cloned voice: audible change + ECAPA similarity | pending |
| 9 | Movie Director scene with a cloned character voice (horror and documentary genres) | pending |
| 10 | GPU run (needs an NVIDIA GPU; this machine has none visible) | pending |
