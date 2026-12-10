# AI Voice Cleaner (for VoxCPM2 voice cloning)

The Voice Cleaner turns a recording with background music, noise or long pauses into a clean voice reference for
VoxCPM2 cloning. Everything runs locally with free models; nothing is sent to the internet. The uploaded file is never
changed.

Where: **Voices → AI Voice Cleaner** (English and Khmer UI).

## Models (all free, local)

| Step | Model / tool | Licence | Size |
|---|---|---|---|
| Speech detection | Silero VAD 6.3 (inside the `silero-vad` wheel) | MIT | ~2 MB |
| Music / background separation | Demucs 4.1.0, model `htdemucs` (Hugging Face `adefossez/HTDemucs`) | MIT | ~81 MB, downloaded once on first use into `data/models/hf-cache` |
| Noise removal | DeepFilterNet3, standalone `deep-filter` 0.5.6 binary (model built in) | MIT / Apache-2.0 | ~20 MB |
| Extraction, trimming, loudness | FFmpeg (`loudnorm` I=-20 LUFS, TP -2 dB) | LGPL/GPL | in the image |
| Voice grouping | SpeechBrain 1.1.2 ECAPA-TDNN speaker embeddings (`speechbrain/spkrec-ecapa-voxceleb`) + clustering; voice pitch as fallback | Apache-2.0 | ~85 MB, downloaded once into `data/models/hf-cache` (approved 2026-12-08) |

Not installed: UVR/MDX-Net (Demucs covers music separation), a dereverberation model.
`deepfilterlib` (the Python package) has no wheel for Python 3.12, so the official standalone binary is used instead.

## Start it

```powershell
docker compose --profile voiceclean up -d --build voiceclean
curl.exe http://localhost:8090/api/voice-cleaner/status
```

The service runs in its own container (`infrastructure/docker/services/voiceclean`, internal port 8120, never published on the host). The
VoxCPM2 service is unchanged. Without the service the studio falls back to FFmpeg only (energy-based speech detection,
FFT denoiser, loudness): background **music cannot be removed** in that mode, and the result says so.

GPU (new computer): `docker compose -f compose.yaml -f compose.gpu.yaml up -d --build voiceclean` builds a CUDA
PyTorch image; `VOICE_CLEANER_DEVICE=AUTO` then uses CUDA when PyTorch sees a GPU, otherwise the CPU. Not tested yet
(no NVIDIA GPU on this computer). DeepFilterNet's binary always runs on the CPU.

## Pipeline

1. Validate the media library item (audio, or video with sound) and free disk space (stops below 1 GB free).
2. Extract the audio to 48 kHz mono WAV (optional "Use from / until" trim). The upload stays unchanged.
3. Find speech (Silero VAD) and measure the recording (levels, background in pauses, tonal/music hint, clipping, echo decay).
4. **Music:** in automatic mode only when the measurements show a loud or tonal background; Demucs separates the
   voice. If Demucs finds almost no background (more than 30 dB below the voice), the separation is not used.
5. **Noise:** DeepFilterNet3 (delay-compensated so timing stays aligned). Skipped in automatic mode for quiet recordings.
6. **Echo:** measured (approximate decay time) and reported. No dereverberation model is installed; DeepFilterNet
   attenuates some reverberation. Echo is never reported as removed.
7. Measure the cleaned audio again; group the speech segments by voice.
8. Choose the reference: clean single-voice segments of at least 1 s, best measured signal first, up to
   `VOICE_REF_MAX_SECONDS` (30 s). Segments touching a change of voice are left out (possible overlapping speech).
   You can choose another voice or type a manual segment.
9. Trim silence (segments joined with 0.25 s pauses), normalise loudness.
10. Convert to the sample rate the installed model reads, taken from `data/models/VoxCPM2/config.json`
    (`audio_vae_config.sample_rate` = 16000 here; never hardcoded).
11. Validate the reference (length, speech amount, sample rate via ffprobe, no clipping) and save it to the media
    library as "… (clean voice reference).wav" (source `voice-cleaner`, licence copied from the original).
12. Results: original / cleaned / removed sound / reference / "same moments from the original" players, waveforms,
    measurements before and after, steps, warnings, download WAV.

A recording that is already clean is left alone (≈4 s instead of ≈40–75 s). An identical recording with identical
settings reuses the earlier result. If too little clean speech remains, the result is "Not suitable" with the reason.

## Cloning

- **Save to Voice Library** creates a VoxCPM2 preset. With `VOICE_CLONE_USE_CLEAN_REFERENCE=true` the cleaned
  reference is used automatically when music or noise was removed; tick *Use the original audio* to keep the original.
- **Compare original vs cleaned clone** synthesises one test sentence from both references (same moments) and
  measures the background in each result.
- Both need the consent box and a written consent statement (at least 20 characters). Only clone your own voice or a
  voice whose speaker gave permission.
- RAM: the heavy-AI lock lets only one heavy model run at a time. Cleaning unloads VoxCPM2 first; VoxCPM2 synthesis
  unloads the cleaner's models first (memory is handed back to the system on unload).

## Settings (`.env`)

| Setting | Default | Meaning |
|---|---|---|
| `VOICE_CLEANER_ENABLED` | true | the feature on/off |
| `VOICE_AUTO_CLEAN_ENABLED` | true | automatic mode (skip steps a clean recording does not need) |
| `VOICE_REMOVE_BACKGROUND_MUSIC` | true | Demucs step |
| `VOICE_REMOVE_BACKGROUND_NOISE` | true | DeepFilterNet step |
| `VOICE_REDUCE_ECHO` | AUTO | AUTO / true / false (measured and reported; no dereverberation model) |
| `VOICE_TRIM_SILENCE` | true | join speech segments with short pauses |
| `VOICE_NORMALIZE_AUDIO` | true | loudness normalisation |
| `VOICE_SPEAKER_SELECTION_ENABLED` | true | voice grouping + speaker choice |
| `VOICE_CLONE_USE_CLEAN_REFERENCE` | true | new cloned presets use the cleaned reference when interference was removed |
| `VOICE_PRESERVE_ORIGINAL` | true | the upload is never changed (always true in practice) |
| `VOICE_CLEANER_DEVICE` | AUTO | AUTO / CPU / CUDA for the service |
| `VOICE_REF_MAX_SECONDS` | 30 | longest reference |
| `VOICECLEAN_URL` | http://voiceclean:8120 | empty = FFmpeg-only fallback |
| `VOICECLEAN_ALLOW_DOWNLOAD` | true | allow the one-time Demucs download (approved 2026-12-08) |
| `VOICECLEAN_MEM_LIMIT` | 4g | container memory limit |
| `FREE_ONLY`, `LOCAL_ONLY` | true | only free local models are used |

## API

`GET /api/voice-cleaner/status` · `POST /api/voice-cleaner/clean` · `GET /api/voice-cleaner/cleanings[?asset_id=]` ·
`GET /api/voice-cleaner/cleanings/{id}` · `GET /api/voice-cleaner/cleanings/{id}/files/{name}[?download=true]`
(fixed file list only) · `POST /api/voice-cleaner/cleanings/{id}/compare` (consent required). Jobs: `voice_clean`,
`voice_clone_compare` (cancel / retry through `/api/jobs/{id}`; restart-safe).

## Limits (measured, not guessed)

- **Voice grouping is approximate.** With ECAPA embeddings (threshold 0.45, `VOICECLEAN_SPEAKER_THRESHOLD`) all 8 test
  recordings were grouped correctly: one voice merged at ≤ 0.40 (short 1–2 s segments vary most), two similar male
  voices split at 0.53, Khmer vs English voices at 0.87. The margins are modest: very short segments, whispering,
  shouting or phone audio may still be split or merged wrongly. Without the model it falls back to voice pitch, which
  only separates clearly different voices. Overlapping speech is not detected. When several people speak, check the
  chosen segments and listen.
- Separation is never perfect: listen to the cleaned audio and the removed sound before cloning.
- Silero merges speech without pauses into one long segment, so a change of voice inside a segment cannot be cut out.
- Step details and warnings come from the server in English (UI labels are translated).
- Test speech was synthetic (Edge TTS) mixed with CC0 music and synthetic noise; real microphone recordings are not tested yet.
