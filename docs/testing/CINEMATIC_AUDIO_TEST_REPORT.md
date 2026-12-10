# Cinematic audio test report: AI Sound Director

Date: 2026-12-08.

Machine:
- Windows 11, Docker Desktop, CPU only. No NVIDIA GPU: `nvidia-smi` is not found.
- VoxCPM2 2.0.3 runs on the CPU (int8 LM, 4 threads).

Every number below was measured. Nothing is estimated unless it says so.

## Acceptance scene (live, real VoxCPM2)

`scripts/sound_acceptance.py` ran inside the worker container:

```powershell
docker compose cp scripts/sound_acceptance.py worker:/tmp/sound_acceptance.py
docker compose exec -T -e PYTHONPATH=/studio worker python /tmp/sound_acceptance.py <vannda_preset> <designed_preset>
```

**Scene:** "Storm at the wooden house", Khmer, genre drama.

- **Location:** ផ្ទះឈើចាស់ក្បែរវាលស្រែ ពេលយប់.
- **Visual:** heavy rain, strong wind and thunder.
- **Action:** Vannda runs to the house and knocks; Sreypov opens the door.
- **Mood:** suspense, then relief.

**Voices (both authorised):**
- **Vannda:** the owner's own voice, cloned in VoxCPM2. Consent was recorded on 2026-12-06 and the cleaned reference
  was used.
- **Sreypov (designed):** an original VoxCPM2 voice made from the text description "A young Cambodian woman in her
  twenties, warm and clear voice…" (seed 4242). There is no reference recording: nobody's voice was copied.

Outputs are in `data/sound-acceptance/20261208-083006/` (gitignored local data):

- `dialogue.wav`, `narration.wav`, `music.wav`, `ambience.wav`, `sfx.wav`, `foley.wav`, `mix.wav` and
  `master-16lufs.wav`. All are 48 kHz, 16-bit stereo, 20.04 s.
- Waveform PNGs, spectrogram PNGs and `report.json`.

### Result (run 2, after the fixes listed below)

| Check | Result |
|---|---|
| QC status | **ok**. Round 0 found `background_too_loud`. Repair: music/ambience −4 dB, effects −2 dB, ducking 3 dB deeper. Round 1 was clean. |
| Line 1, Vannda | fear: "fearful, tense, hushed", slightly fast, pause 0.25 s, panned L 0.3. 0.40–5.28 s |
| Line 2, Sreypov | fear. The line itself is neutral ("come in quickly"), so the scene mood decided. Panned R 0.3. 5.53–8.69 s |
| Line 3, Vannda | **sadness**: "sad, soft", slow, pause 0.6 s. 8.94–14.94 s |
| Line 4, Sreypov | **calm**: "calm, gentle, warm", slightly slow. 15.54–19.34 s |
| Dialogue level after mixing | −26.2, −26.0, −26.3, −26.2 dB RMS: the two voices match within 0.3 dB |
| Voice over everything else | +15.2, +17.9, +16.0, +16.3 dB (target ≥ 10 dB): music never covers a line |
| Voice identity (ECAPA) | Vannda: 0.662 and 0.775 cosine to the reference (threshold 0.25). Sreypov: not applicable (no reference). |
| Effects | Door 0.0 s (named in line 1); running 0.1 s plus breathing 1.3 s (lead-in); thunder 0.13 s and 15.14 s (in pauses); footsteps 4.73 s (named in line 2) |
| Ambience | rain 0 dB, wind −3 dB and night −4 dB layers. Track at −24 dB, ducked −9 dB under speech |
| Music | "suspense" mood, original synthesis, track at −20 dB, ducked −13 dB under speech |
| Loudness | Mix −23.0 LUFS, LRA 3.3, true peak −5.1 dBTP. **Master −16.4 LUFS, true peak −1.5 dBTP.** No clipped samples in any stem. |
| Time | 377.9 s in total; almost all of it is VoxCPM2 CPU synthesis of the 4 lines. Synthesis, mix and QC take about 3 s. |
| Memory and CPU | Worker process peak 205 MB. VoxCPM2 container 3.6–3.8 GB while synthesising (`docker stats`), at about 160–390 % CPU. Load average up to 4.75. |

### Problems found by the live test and fixed

Run 1 (`data/sound-acceptance/20261208-081718`) also passed QC, but listening data showed four real defects:

1. **Every line was acted as "fear".** The scene mood ("suspense") overruled the line text. Now each line's own words
   decide first, and the scene mood is used only for a neutral line (`moviedirector.line_emotion`). More Khmer emotion
   words were added: ស្តាយ, យំ, ភ័យ, ស្ងប់, កុំបារម្ភ, សុវត្ថិភាព…
2. **The two voices were about 10 dB apart** (clone −26.6 dB vs design −17.5 dB). Every line is now levelled to
   −20 dB speech RMS before mixing (`mixer.level`, boost capped at +15 dB).
3. **A gasp overlapped the end of the previous line.** Reactions are now placed only in a real pause (≥ 0.05 s after
   the previous line, and room for a sigh). In run 2 the pauses were 0.25–0.6 s, so no reaction was added.
4. **The acceptance script measured the background before gains.** It now measures exactly what the listener hears:
   the voice-only and background-only renders after gains, ducking and the limiter.

Bug found by the unit tests: the music seed did not change the music, so "New music variation" would have returned the
same cue. Each seed now changes the key, the tempo (±6 %) and where the progression starts.

## Second live test: a whole storyboard (job `sound_design`)

"The Guardian of the Forgotten Temple", storyboard v4, final renders, 9 scenes. The voices are Edge TTS lines already
cached from the scene renders.

- Job `0e60eab1…`: **done in 93.1 s**. All 9 scenes have status **ok** with 0 remaining issues. 6 scenes needed one
  automatic repair round.
- The Movie Studio "AI Sound Director" table and the timeline editor show these scenes (recorded in tutorial 05).

## Automated tests

- `tests/test_sound_director.py` has 16 tests:
  - synthesis is deterministic and bounded
  - Khmer and English planning
  - per-line pauses
  - ducking and the limiter ceiling
  - mute and solo
  - QC repair of a loud background, an effect on a voice, and missing dialogue / voice identity
  - the scene pipeline with mocked voices, checked with ffprobe
  - honest model status
  - API edit, regenerate and file serving
  - the assembly option
  - worker dispatch
  - dialogue levelling
  - line emotion and reaction placement
- Full suite before the live fixes: **572 passed** (`pytest -q`, 1131 s). It was re-run after the fixes; see
  TEST_REPORT.md.

## Not verified / limitations

- **Not checked by ear.** Nobody listened critically. Spectrograms show clear speech harmonics over the rain/wind bed,
  with thunder transients in the pauses. The owner should listen to `master-16lufs.wav` and the stems.
- **Picture motion is not analysed.** Effects are timed from the screenplay and the real dialogue timing only.
- **Approximate effects.** Animal and vehicle effects are approximations. Reactions are synthesised breath, not the
  actor's voice.
- **No lip sync.** It needs an NVIDIA GPU. MuseTalk, LatentSync and Wav2Lip are only prepared, not tested. Wav2Lip
  is not for commercial use.
- **Prepared, not downloaded.** Stable Audio Open and ACE-Step are not downloaded or tested.
- **Limited VoxCPM2 control.** Its expressive control is the style text only, so "energy" and "speed" are directions
  given to the model, not guaranteed measurements.
- **Full movie export not run.** A full-movie assembly with `sound=director` is covered by the unit tests only; it
  was not run live in this session.
