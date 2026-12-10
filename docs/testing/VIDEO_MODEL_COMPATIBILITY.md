# Video model compatibility

Generated from `app/realvideo/catalog.py` (the same data the Model Manager shows). Every licence, VRAM and size
figure is **quoted from the official model card / README read on 2026-12-07**; "not stated" means the card gives no
number. Nothing here was measured on a GPU: this PC has none. No weights were downloaded; installing any model needs
the owner's approval with its size and licence shown first.

| Model | Tasks | Licence | VRAM (as stated on the card) | Native output | Fits a 4 GB GPU? | Route in the studio | Verified here |
|---|---|---|---|---|---|---|---|
| [LTX-Video 0.9.x 2B distilled (Lightricks)](https://github.com/Lightricks/LTX-Video) | t2v, i2v | LTX-Video open weights (OpenRail-M from v0.9.5; LTX-2.x community licence for newer weights) | no official number; 2B distilled 'light VRAM usage'; community LTX-VideoQ8 (not official): 720x480x121 in under a minute on RTX 4060 8 GB | works best under 720x1280; default 1216x704 at 30 fps (v0.9.6); fewer than 257 frames recommended | not stated | hfspace:ltx-fast / comfyui:ltxv-2b | 2026-12-06: real text-to-video through the free Hugging Face Space (832x480, 5.1 s, 153 frames); motion check: generative_motion |
| [LTX-2 19B (Lightricks)](https://huggingface.co/Lightricks/LTX-2) | t2v, i2v, audio_video | LTX-2 community licence agreement | not stated (tested env: CUDA > 12.7, PyTorch ~2.7) | examples 768x512, 24 fps, 121 frames; sizes divisible by 32, frames 8k+1 | not stated | not integrated | — |
| [Wan 2.1 T2V 1.3B](https://github.com/Wan-Video/Wan2.1) | t2v | Apache-2.0 | 'requires only 8.19 GB VRAM'; 5 s 480p in about 4 min on an RTX 4090 | 480p (720p 'less stable'); examples 81 frames, 16 fps | no (states 8.19 GB) | not integrated | — |
| [Wan 2.2 TI2V 5B](https://github.com/Wan-Video/Wan2.2) | t2v, i2v | Apache-2.0 | 'at least 24GB VRAM (e.g. RTX 4090)'; 5 s 720p in under 9 min on one consumer GPU | 720p (1280x704 / 704x1280) at 24 fps | no (states 24 GB) | comfyui:wan22-5b | — |
| [Wan 2.2 I2V A14B (MoE)](https://github.com/Wan-Video/Wan2.2) | i2v | Apache-2.0 | 'at least 80GB VRAM' for local inference | 480p and 720p | no (states 80 GB) | hfspace:wan22-fast | 2026-12-06: real image-to-video through the free Hugging Face Space (480x832, 3.06 s, 16 fps, 44.8 s); motion check: generative_motion |
| [CogVideoX 2B](https://huggingface.co/THUDM/CogVideoX-2b) | t2v | Apache-2.0 | diffusers FP16 'starting from 4GB*', INT8 'starting from 3.6GB*' (*not tested on devices other than A100/H100) | 720x480 only, 8 fps, 6 s (49 frames); English prompts, 226 tokens | stated ≤ 4 GB | not integrated | — |
| [Stable Video Diffusion img2vid-xt](https://huggingface.co/stabilityai/stable-video-diffusion-img2vid-xt) | i2v | Stable Video Diffusion community licence | not stated (about 180 s on an A100 80GB) | 576x1024, 25 frames, '<= 4sec'; cannot be controlled by text | not stated | not integrated | — |
| [AnimateDiff (SD 1.5 motion modules)](https://github.com/guoyww/AnimateDiff) | t2v, i2v | Apache-2.0 (repository) | SDXL beta ~13 GB; SD 1.5 not stated | 16 frames (SDXL beta 1024x1024) | not stated | not integrated | — |
| [LivePortrait](https://github.com/KwaiVGI/LivePortrait) | talking_head | not stated in the README (check the licence file and the face detector's licence) | not stated | portrait animated by a driving video (expressions, head pose); 1:1 crops recommended | not stated | not integrated | — |
| [MuseTalk](https://github.com/TMElyralab/MuseTalk) | lip_sync | code MIT; weights 'any purpose' with an HDTF dataset commercialisation note | inference tested on an 'RTX 3050 Ti Laptop GPU with 4GB VRAM' (8 s video in about 5 min, fp16) | face region 256x256, 25 fps input | stated ≤ 4 GB | not integrated | — |
| [SadTalker](https://github.com/OpenTalker/SadTalker) | talking_head, lip_sync | Apache-2.0 ('removed the non-commercial restriction') | not stated | 256 / 512 face models; one portrait + audio | not stated | not integrated | — |

## This PC (2026-12-07)

Profile **CPU_ONLY** (`nvidia-smi` not found). Local verdict for every model: "needs an NVIDIA GPU". Usable now:
LTX-Video 2B and Wan 2.2 I2V A14B, **only remotely** through free Hugging Face ZeroGPU Spaces (5 GPU-minutes per
24 hours with a free account token; the Space terms were not verified).

## Expected on the new NVIDIA PC — to be benchmarked, not promised

| GPU class | Profile | Candidates to benchmark first | Why |
|---|---|---|---|
| 4 GB (RTX 2050 class) | GPU_LOW_VRAM | CogVideoX-2B (INT8/FP16 with offload), MuseTalk (lip sync) | only cards with a 4 GB-class figure; CogVideoX's figure is "not tested" beyond A100/H100 |
| 8–12 GB | GPU_STANDARD | Wan 2.1 T2V 1.3B (8.19 GB stated), LTX-Video 2B distilled | stated or community figures in this range |
| 16 GB | GPU_HIGH_VRAM | the above at higher resolution / length | |
| 24 GB+ | GPU_ADVANCED | Wan 2.2 TI2V 5B (≥ 24 GB stated) | |

Wan 2.2 A14B (≥ 80 GB) and LTX-2 19B are not realistic locally on consumer GPUs; they stay remote-only.

## Motions (what to expect from general text/image-to-video models)

| Motion | Expectation |
|---|---|
| walking | prompt-driven (T2V/I2V); usually works for one character; check with the motion check and by eye |
| running | prompt-driven; legs often blur or distort at small model sizes |
| standing | works |
| sitting | prompt-driven; the act of sitting down is unreliable |
| turning | prompt-driven; identity may drift while turning |
| talking | mouth moves without sync in T2V/I2V; real lip sync needs MuseTalk/SadTalker (not installed) |
| fighting | unreliable: limbs and contact often distort; keep shots short |
| dancing | unreliable at this model size |
| crying | facial expression by prompt only; unreliable |
| laughing | facial expression by prompt only; unreliable |
| hand gestures | hands frequently distort |
| eye movement | not controllable |
| facial expressions | prompt-driven, unreliable |
| character interaction | two people in one shot often merge or swap details |
| object interaction | unreliable (hands and objects) |
| environment (wind, water, rain, fire, smoke, clouds) | the strongest point of these models (seen in the live clips) |

## Voices

| Ability | Status |
|---|---|
| Khmer male / female | Edge TTS km-KH Piseth (male) and Sreymom (female) — online, unofficial service |
| English male / female | Edge TTS en-US voices; Piper (offline) English voices |
| emotional speech, whisper, shout, laugh, cry | not supported natively by these voices: only speed and pitch change |
