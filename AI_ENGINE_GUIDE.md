# AI engine guide

Text, image, speech and transcription adapters live in `app/providers/`. Video generation has provider contracts and quota handling in `app/videogen/`. Independent model services live under `services/` with Compose profiles. The worker dispatches jobs into existing feature pipelines. The Master Agent and production chain persist workflow state and delegate inference.

Use existing provider status and metadata, the shared hardware profile, and `app/heavy.py` for heavy model coordination. Preserve provider failure and fallback labels. Keep model discovery and loading close to the runtime that owns the model cache. Document capability, language, license and hardware claims in [providers](PROVIDERS.md) or in the runtime guide, with live evidence where available.

Provider contracts vary by modality. A cross-provider inventory with normalized license and availability fields is a remaining task. Keep live performance and quality evidence distinct from mocked provider tests.
