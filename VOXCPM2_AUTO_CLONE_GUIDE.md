# VoxCPM2 Auto Clone — guide

Automatic voice cloning in **Voices → AI Voice Cleaner → Auto Clone (VoxCPM2)**. One click turns a recording into a
saved voice in the Voice Library, with its language, transcript, emotion, speaking style and measured voice
characteristics stored as a **voice profile**. Everything runs locally and free. Only clone **your own voice** or a voice
whose owner gave you permission. A consent statement is always required and is saved with the voice.

## Requirements

| Part | Needed for | Start / install |
| --- | --- | --- |
| VoxCPM2 service | cloning and preview (required) | `docker compose --profile voxcpm up -d` (weights ≈5 GB, opt-in) |
| AI Voice Cleaner service | music and noise removal, speech detection, speakers, emotion, acoustics, similarity | `docker compose --profile voiceclean up -d --build voiceclean` |
| Whisper (worker) | language and transcript | already in the worker; Khmer uses `whisper-small-khmer-v2-ct2` when installed |

Without the cleaner service, cleaning falls back to FFmpeg (no music removal). Emotion, acoustics and similarity are then
reported as unavailable, never guessed.

## The workflow (job `voice_auto_clone`)

1. **Extract** the audio (48 kHz mono WAV). The upload is never changed.
2. **Remove music** (Demucs htdemucs) and **noise** (DeepFilterNet3) when measurements show they are needed. **Echo** is
   measured and reported, not removed (no dereverberation model installed).
3. **Detect speech** (Silero VAD) and **speakers** (SpeechBrain ECAPA embeddings).
4. **Pick one speaker.** If several voices are found and none has at least 70 % of the speech, the job stops with
   *needs speaker* and lists them (seconds and share). Choose one and the job runs again for that speaker. Nothing is
   saved before you choose.
5. **Select the reference**: the cleanest single-speaker segments (no speaker changes or overlap), at most 30 s, at
   VoxCPM2's sample rate. Turn off *Auto Select Reference* to give the start and end yourself.
6. **Language + transcript**: Whisper on the reference (auto detect, or the language you choose). Only Khmer and English
   voices are supported. Thai is refused.
7. **Emotion** (SpeechBrain IEMOCAP, per segment), **style** (rules on measured acoustics), **pitch/speed/pauses/loudness**
   (librosa). See *Honesty rules* below.
8. **Save** the voice (preset + profile) with your consent statement.
9. **Preview** in the detected language with VoxCPM2, then **validate**: duration, measurable speech, clipping and ECAPA
   speaker similarity between the reference and the preview.

Heavy models run one at a time (shared heavy lock): the cleaner models unload before Whisper and VoxCPM2 load, and
VoxCPM2 unloads before the similarity check.

## Delivery: emotion and style when the voice speaks

| Mode | What VoxCPM2 receives | When to use |
| --- | --- | --- |
| **Preserve** (default) | reference + its transcript, **no control text** (continuation cloning) | keep the voice's own emotion and style |
| **Detected** | reference + control text from the detected emotion/style, e.g. `(sad, soft, speaking slowly)` | the detection looked right to you |
| **Custom** | reference + your text, e.g. `(calm, warm storytelling)` | any delivery you describe |

VoxCPM2 2.0.3 cannot combine a control text with transcript continuation (its own CLI refuses the pair), so a controlled
request clones from the reference audio only. Identity always comes from the reference. Change the saved delivery in the
panel (*Preview Voice*, then *Save Voice with this delivery*) or with `PATCH /api/voices/presets/{id}` `{"delivery": …}`.
Presets made before voice profiles behave exactly as before.

## AI Movie Director

In **Movie Studio → Cast**, choose **Saved voice (VoxCPM2)** for a character or the narrator. That one voice speaks
every scene, in any language. For each line the Director derives an emotion from the line and the scene mood
(fear, anger, sadness, joy, determination, wonder, calm, neutral), and the project genre adds a style (horror:
whispering, fearful; action: energetic, urgent; romance: gentle, warm; documentary: clear narration; fantasy: cinematic
storytelling; drama; comedy). A neutral line keeps the voice's saved delivery. The delivery is part of the scene's cache
key, so changing it re-renders only the affected scenes. If VoxCPM2 is not running, the scene fails with a clear
message: it never silently switches to another voice.

## API

```text
POST /api/voice-cleaner/auto-clone          {asset_id, consent, consent_statement, name?, lang: auto|km|en, speaker?, clean?,
                                             emotion?, style?, segment?, ref_text?, delivery?: preserve|auto|custom,
                                             custom_delivery?, preview_text?}  -> job
GET  /api/jobs/{id}                          result: status done | needs_speaker | unsuitable, preset_id, validation …
GET  /api/voice-cleaner/auto-clone/settings  switches, thresholds, emotion model
GET  /api/voices/presets                     each preset has profile {…} and delivery
POST /api/tts/preview                        {preset_id, delivery?, emotion?, text, lang, provider: "voxcpm"}
PUT  /api/movie-characters/{id}              {voice: {preset_id}}
```

## Settings (`.env`)

`VOICE_AUTO_CLONE_ENABLED`, `VOICE_AUTO_CLEAN_ENABLED`, `VOICE_AUTO_EMOTION_DETECTION`, `VOICE_AUTO_STYLE_DETECTION`,
`VOICE_AUTO_LANGUAGE_DETECTION`, `VOICE_AUTO_TRANSCRIBE`, `VOICE_AUTO_REFERENCE_SELECTION`, `VOICE_PRESERVE_IDENTITY`,
`VOICE_PRESERVE_EMOTION` + `VOICE_PRESERVE_STYLE` (both true = new voices use *Preserve*), `VOICE_REQUIRE_SPEAKER_CONSENT`
(always enforced), `VOICE_ENGINE=VOXCPM2`, `VOICE_DEVICE=AUTO`, `VOICE_EMOTION_MODEL`, `VOICECLEAN_EMOTION_MODEL`,
`FREE_ONLY`, `LOCAL_ONLY`. The panel's checkboxes can turn detection off per run; they cannot turn on what the server
settings turned off.

## Honesty rules

* **Emotion** says how the voice *sounds to the model*, not what the speaker feels. IEMOCAP has four labels (neutral,
  angry, happy, sad). Fearful, surprised, disgusted, calm and excited are reported as *not supported*. A label is shown
  only when the top score is at least 0.60 and leads by at least 0.15; otherwise the result is **Unknown**. Scores are
  the model's softmax values, not calibrated on your audio.
* **Khmer emotion results are untested.** The model was trained on acted English speech. Every Khmer result carries
  this note. On our TTS test audio the model was overconfident (see VOICE_EMOTION_STYLE_TEST_REPORT.md), which is why
  *Preserve* is the default.
* **Style** labels (fast/slow, whispering, expressive/flat pitch, loud/soft effort, energetic) come from fixed rules on
  measured values. The thresholds are estimates, shown next to each value. Genre styles (storytelling, documentary,
  cinematic, dramatic, conversation, professional narration) have no validated detector: they are reported as unknown,
  and you can set them yourself as a custom delivery.
* **Similarity** is the ECAPA cosine between the reference and the preview. The 0.25 line shown with it is SpeechBrain's
  default verification threshold, not a validated clone-quality score.

## Licences

VoxCPM2: Apache-2.0. Demucs: MIT. DeepFilterNet: MIT/Apache-2.0. Silero VAD: MIT. SpeechBrain ECAPA and IEMOCAP emotion:
Apache-2.0 code and weights. The ECAPA model was trained on VoxCeleb. **IEMOCAP** (the emotion model's training data) is
released for research. Verify the permission before using the emotion results in a commercial product; the emotion step
can be turned off (`VOICE_AUTO_EMOTION_DETECTION=false`) without affecting cloning. Generated audio is labelled
AI-generated in the media library.

## Troubleshooting

* *needs speaker*: choose the speaker, or trim the upload to one voice.
* *unsuitable*: under 5 s of clean single-speaker speech, heavy clipping, or loud background after cleaning. Record
  again closer to the microphone.
* *preview failed*: check the VoxCPM2 service (`docker compose --profile voxcpm ps`) and the Hardware panel.
* Emotion looks wrong: use *Preserve* or *Custom*. Results on non-acted or Khmer speech are not reliable yet.
