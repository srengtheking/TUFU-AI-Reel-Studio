# AI engine guide

## Where AI code lives

| Layer | Location | Rule |
| --- | --- | --- |
| Inventory (read-only) | `app/ai/registry.py`, `GET /api/ai/providers[?capability=]` | One shape for every provider. Never loads models or runs inference. |
| Text / story | `app/providers/llm.py` (chain), `ollama.py`, `gemini.py` (user key, optional), `script.py` | Ollama first; Gemini only with the owner's own key. |
| Speech synthesis / cloning | `app/providers/tts.py` (Edge TTS), `piper.py`, `voxcpm.py` + `services/voxcpm` | Cloning only with a recorded consent statement. |
| Speech recognition | `app/providers/transcribe.py` (faster-whisper; Khmer fine-tune optional) | Downloads only with `WHISPER_ALLOW_DOWNLOAD=true`. |
| Voice cleaning, speaker and emotion detection | `app/voiceclean/` + `services/voiceclean` (Demucs, ECAPA, emotion model) | Emotion model is trained on acted English; report Khmer results separately. |
| Images | `app/providers/aiimage.py`, `comfyui.py`, `imagegen.py` + `services/imagegen` | Label AI images as AI. |
| Video generation | `app/videogen/` (providers, policy, quotas), `app/realvideo/` (director, production chain) | Fallbacks (animated stills, stock) only when the request chose one, and always labelled as NOT generative video. |
| Music, effects, lip sync | `app/sound/models.py`, `synth.py` | GPU models count as installed only with a `TUFU_TESTED` marker after a real test. |
| Media | `app/media/ffmpeg.py`, `render.py`, `captions.py` | Argument arrays, generated paths, ffprobe verification. |

## Inventory record

```json
{"key": "voxcpm2", "label": "...", "capabilities": ["speech_synthesis", "voice_cloning"],
 "languages": ["en", "km"], "runs": "local service (compose profile voxcpm)", "hardware": "...",
 "license": "Apache-2.0", "model": "openbmb/VoxCPM2", "version": "", "state": "ready|unavailable|disabled|error",
 "available": true, "reason": "why not ready", "details": {}}
```

Capabilities: `text_generation`, `story_generation`, `image_generation`, `video_generation`, `speech_synthesis`,
`voice_cloning`, `speech_recognition`, `voice_cleaning`, `emotion_recognition`, `speaker_detection`,
`music_generation`, `sound_effects`, `lip_sync`, `media_processing`.

`ready` means configured and reachable according to the adapter's own status check. It is **not** a live
inference test; live evidence stays in the feature test reports. A provider that is not ready always gives a reason.
One adapter failing its status check is reported as `error` and never hides the others.

## Adding or changing a provider

1. Implement it next to the existing adapters of its modality (not a new framework); expose a `status(settings)`.
2. Add its entry to `app/ai/registry.py` with honest capabilities, languages, licence and hardware.
3. Wrap heavy inference in `with heavy(settings, "name")` (`app/heavy.py`) so only one heavy model runs at a time.
4. Load lazily, unload when idle, keep weights under `data/models` (or the service volume); no download without an
   explicit setting the owner turned on.
5. Raise `ProviderError` with an actionable message; `app/errors.py` maps it to a failure category.
6. Tests mock the network/model; live runs are separate (`-m online`, `-m ollama`) and recorded in the reports.
