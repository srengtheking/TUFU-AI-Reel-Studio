# Production status and feature audit

Updated 2026-12-07. Status words: **Live** = tested with real services on this PC; **Implemented** = built, covered
by automated tests, not live-tested; **Partial** = some of the requested scope exists; **Missing** = not built;
**Blocked** = needs something only the owner can provide.

This is not a "ready" statement. The AI Movie Studio brief (2026-12-07) is partly built; the rest follows the phase
order in IMPLEMENTATION_PLAN.md. NVIDIA work is prepared but **not tested** (the RTX 2050 PC has not arrived).

## Existing features

| Feature | Status | Notes |
|---|---|---|
| Text to Reel, Image to Reel, One-click reel | Live | many renders; 1080×1920 H.264/AAC |
| Long Video to Reels (uploads, direct links) | Live | Khmer + English, 30-min source tested |
| AI Video Translator (subtitles + dub) | Implemented | Thai removed; 8 targets via Edge TTS |
| AI Social Media Assistant (titles, hashtags, review, chat) | Implemented / partly Live | |
| AI Master Agent (daily research → plan → script → fact check → render → QC → metadata → approval) | Live (one agent video 2026-12-07) | garbled Khmer topics fixed: topics are written in English, translated, and must pass the Khmer script check (tested with fakes; not yet seen live) |
| Telegram approval (pairing, cards, buttons, approve → publish) | Live | TELEGRAM_ONLY set on this install |
| Production autopilot: QC, auto repair, supervisor, 7-day trial | QC + loudness repair Live; supervisor Live checks; trial Implemented (not run) | |
| YouTube publishing + analytics | Live (private uploads) | public needs explicit approval per video |
| Facebook, TikTok publishing | Implemented, **Blocked** | developer apps + accounts not connected |
| Growth engine, content memory, planner | Partial | uses real analytics; no controlled experiments |
| Monetization center, payouts, revenue records | Implemented | revenue only from owner entries / imports; none recorded |
| Backups (SQLite + data) | Implemented | `scripts/backup.ps1` / `restore.ps1`; daily backup in agent; restore test not repeated |
| Windows startup | Implemented | `scripts/start-studio.ps1` (waits for Docker, CPU/verified-GPU choice), `install-autostart.ps1` (login task, no password); not installed on this PC |
| Language registry, Thai removed | Implemented | `app/languages.py`, 20 regression tests |

## AI Movie Studio brief (sections 7–66)

| Area | Status | What exists today |
|---|---|---|
| Short AI movie (premise → characters → scenes → MP4) | Implemented, Live once | `app/movie.py`, page *AI movie*: up to 180 s / 12 scenes, character sheet in every prompt, one seed, AI clips from free providers when available, otherwise labelled animated stills (Ken Burns, dolly, 2.5D parallax) |
| Movie projects DB, wizard, durations 1–90 min (API 1–180) | Implemented, Live | migration v19; page AI Movie Studio → Movie projects |
| Screenplay (acts, chapters, dialogue), story memory, continuity check | Implemented, Live (3-minute Khmer) | chapter checkpoints, resume after restart or failure, translation cache, Khmer quality gate + re-translate; live: 18 of 37 lines clean Khmer, 19 kept in English (local CPU model); see MOVIE_GENERATION_TEST_REPORT.md |
| Character library, reference sheets, character voices | Implemented, Live | library per story universe, Edge TTS voice + pitch/speed per character, voice preview (live), AI reference sheets via the local image service (live, CPU ~1 min each) or labelled placeholder cards; child characters drawn age-appropriate after a live fix. Not yet: VoxCPM per character, uploaded voice clips |
| Storyboard versions, scene-level render cache and regeneration | Implemented, Live | A11: versions, cached scene renders, single-scene redo, owner approval gate |
| Trailer, posters and promotional reels | Implemented, Live | A14: cut from the finished, quality-checked movie (strongest scenes by deterministic score, ending kept out, whole spoken lines, title card, the movie's music ducked, −16 LUFS, English subtitle track); 9:16 + 1:1 posters with Khmer + English title; up to 3 reels with a "watch the full movie" card. Never published; a new cut of the movie removes them |
| Owner review per movie piece (Telegram / web) | Implemented, Live (sending) | A14 part 2: movie, trailer, each reel and poster sent with Approve / Reject; review bound to the file's SHA-256, withdrawn by any change (new cut, QC repair, promo made again); QC must not have failed; same approval-channel rule as publishing. Approving does not publish. Live: 3 pieces delivered to the owner's Telegram; the owner's button press not yet observed |
| Movie QC and automatic scene repair | Implemented, Live | A13: streams, length (vs plan, never trimmed), loudness, black/frozen picture and silences per scene, subtitles, Khmer gate, stale scenes; safe repairs (re-render + re-assemble, loudness, subtitle timing), everything else an owner action |
| AI Movie Director (vision, camera, acting, dialogue, lighting, sound, continuity direction) | Implemented, Live (plan only) | `app/realvideo/moviedirector.py`: 15 styles, auto/assisted/manual, per-shot direction written into the video prompt (no camera-control API, no lip sync), revision history, single shot/scene edit/improve/regenerate, objective review vs "not assessed"; web + Telegram control with confirmation; never publishes. Live: 59-shot plan made and restyled; **generation acceptance blocked** (no NVIDIA GPU, free quota used) — DIRECTOR_ACCEPTANCE_REPORT.md |
| Movie workflow chain (Master Agent → Director → video → editor/QC → movie/poster/trailer/reels → Telegram → platforms) | Implemented, tested (not run live) | `app/realvideo/chain.py`: one existing job at a time, stops with the reason on any failure, logs every step in the Master Agent decisions; a project without storyboard is prepared first (screenplay, character sheets, storyboard, plan); publishing an approved piece only by a separate request whose posts wait for publishing approval. Live run needs generated shots (blocked: no GPU, quota) |
| CPU animation engine | Partial | camera moves, parallax, transitions, grade/grain/flicker; no character animation, no lip sync |
| Real AI video (Wan 2.2 / LTX) | Partial, **not on this hardware** | only via free remote Hugging Face Spaces / ComfyUI when reachable; no local GPU |
| Movie audio (dialogue, SFX, ducking) | Partial | narration, music, loudness normalisation; no dialogue mix / SFX library |
| Trailers, posters, movie-to-reels | Missing (movie-specific) | Long Video to Reels can cut any MP4 |
| Series / episodes | Missing | |
| Telegram movie approval (movie, trailer, each reel separate) | Partial | per-video approval exists; no movie-specific card / segmented review copies |
| Production time estimator | Partial | measured benchmark store (`data/hardware/benchmarks.jsonl`) and screenplay timings; per-scene estimates come with scene rendering |
| Storage management dashboard | Implemented | Hardware page: per-category usage vs budgets, MIN_FREE_DISK_GB pause, safe cleanup |

## New NVIDIA computer brief (continuation, 2026-12-07)

| Area | Status | Notes |
|---|---|---|
| Hardware Manager + profiles (AUTO, CPU_ONLY, NVIDIA_LOW/STANDARD/HIGH_VRAM) | Implemented | CPU_ONLY selected on this PC (verified); RTX 2050 → NVIDIA_LOW_VRAM tested with recorded `nvidia-smi` output only |
| GPU Compose override, CUDA PyTorch / Whisper / Ollama / NVENC | Prepared, **not GPU-tested** | `compose.gpu.yaml`; NVIDIA_GPU_SETUP_GUIDE.md |
| Low-VRAM image settings (fp16, slicing, tiling, offload, OOM → CPU) | Prepared, not GPU-tested | `services/imagegen/server.py` |
| NVENC with libx264 fallback | Implemented; NVENC not tested | real test encode decides; here it fails (no libcuda) → libx264 |
| Shared AI resource manager | Partial | heavy lock + unload + benchmarks; no GPU task queue/reservations beyond the lock, no continuous resource history |
| Storage budgets and free-space guard | Implemented | jobs pause below 30 GB free |
| Hardware dashboard | Implemented | AI & system → Hardware |
| Migration scripts (encrypted, checksums, no duplicate publishing) | Implemented, sample-tested | NEW_COMPUTER_MIGRATION_GUIDE.md |
| Movie modes (animated / cinematic / real AI video / hybrid) | Implemented (strict) | REALISTIC_VIDEO default: generated motion only, motion-checked, repair then owner review, hold instead of stills; HYBRID and IMAGE_MOTION labelled. Real AI video only from free remote services; no local video model |
| Phase B (new PC) | **Blocked** until the PC arrives | |

## Realistic AI Video Engine brief (2026-12-07/08)

| Area | Status | Notes |
|---|---|---|
| Strict realistic mode + config | Implemented, tested | never silently replaced by stills/slideshow; job held with reasons and options |
| Hardware profiles AUTO … GPU_ADVANCED | Implemented | GPU_* aliases; GPU behaviour not tested (no GPU) |
| Model catalogue / Model Manager | Implemented | model-card facts, verdicts per hardware; nothing downloaded |
| Cinematic Director | Implemented, tested | shot plans with actions, speakers, lip-sync flags, continuity |
| Motion QC (detects slideshows) | Implemented, calibrated | VIDEO_GENERATION_BENCHMARK.md |
| Automatic repair (≤ 3) + owner review | Implemented, tested | |
| Long-movie shot pipeline (cache, pause/resume) | Implemented | quota pause tested; a full movie not run (free quota) |
| Character consistency | Partial | same look words + last-frame continuity; not verified automatically |
| Dialogue / lip sync | **Missing** | no lip-sync model installed (MuseTalk candidate, GPU) — shots labelled |
| Low-VRAM local workflows | **Blocked** | no NVIDIA GPU, no ComfyUI here (Phase B) |
| UI "Realistic AI Video Studio" | Implemented | en/km, backed by the API |
| Live acceptance | Test 1 passed checks (stylised look); 2–5 not run; 6 passed (automated) | REALISTIC_MOVIE_TEST_REPORT.md |

## AI Voice Cleaner for VoxCPM2 cloning (2026-12-08)

| Area | Status | Notes |
|---|---|---|
| Upload WAV/MP3/M4A/AAC/FLAC/OGG/MP4/MOV/WebM, original preserved | Implemented, tested | existing upload validation; audio extracted with FFmpeg |
| Music removal (Demucs htdemucs) | Implemented, live-tested | CPU; ≈30–50 s per 23–32 s recording |
| Noise removal (DeepFilterNet3 binary) | Implemented, live-tested | FFmpeg FFT denoiser fallback without the service |
| Speech detection (Silero VAD) | Implemented, live-tested | energy fallback without the service |
| Echo | **Measured only** | no dereverberation model installed; never reported as removed |
| Silence trim, loudness, model sample rate from config.json | Implemented, tested | 16 kHz from `data/models/VoxCPM2/config.json` |
| Quality inspector (measured values) | Implemented | levels, background in pauses, tonal hint, clipping, echo decay, speech amount |
| Speaker selection | Implemented (approximate) | SpeechBrain ECAPA embeddings: all 8 test cases grouped correctly incl. two similar male voices; overlap not detected; pitch fallback |
| Clean reference by default for new cloned voices | Implemented, tested | original on request |
| Original vs cleaned clone comparison | Implemented, tested with a stand-in synthesiser | **live run waits for the owner's recording** |
| Sequential RAM with VoxCPM2 | Implemented, live-checked | heavy lock + unload both ways; malloc_trim frees memory |
| GPU for the cleaner | Prepared, **not tested** | compose.gpu.yaml cu128 image, device AUTO |
| UI (Voices → AI Voice Cleaner, en/km) | Implemented, browser-checked | every control backed by the API |

## VoxCPM2 auto voice cloning, emotion and style (2026-12-08)

| Area | Status | Notes |
|---|---|---|
| One-click auto clone (job `voice_auto_clone`) | Implemented, unit-tested with mocked models | clean → speaker → reference → Whisper → emotion → acoustics → preset → VoxCPM2 preview → validation; **live run pending the owner's recordings** |
| Consent | Enforced | statement ≥20 characters required by the API; stored on the voice and in its profile |
| Speaker choice | Implemented | stops with *needs speaker* when no voice has ≥70 % of the speech; nothing is saved before the choice |
| Language + transcript | Implemented (reuses Whisper) | Khmer through the Khmer model; only km/en voices; Thai refused |
| Emotion (SpeechBrain IEMOCAP, modular registry) | Implemented; **accuracy not established** | 4 labels; *Unknown* below 0.60 score / 0.15 margin; overconfident on TTS test audio; **Khmer untested**; IEMOCAP data is research-only: check before commercial use |
| Style (acoustic rules) + voice characteristics | Implemented; thresholds are estimates | F0, pitch range/variation, onset rate, pauses, loudness, effort, harmonicity, phrase endings |
| VoxCPM2 delivery: preserve / detected / custom | Implemented | preserve = continuation without control text (default); control text is never sent together with a prompt |
| Voice profiles (migration v26) | Implemented, tested | `voice_presets.profile` JSON + `delivery`; old presets unchanged |
| AI Movie Director | Implemented, unit-tested | character `voice.preset_id`; per-line delivery from emotion + scene mood + genre; delivery in the scene cache key |
| UI (Auto Clone panel, Cast saved voice; en/km) | Implemented | toggles: Auto Clean / Emotion / Style / Language / Reference; Preserve identity (always); Preserve / Detected / Custom delivery; Preview Voice; Save Voice |
| GPU | **Not tested** | no NVIDIA GPU on this PC; the cleaner and VoxCPM2 run on CPU, one model at a time |

## AI Sound Director (2026-12-08)

| Area | Status | Notes |
|---|---|---|
| Voice acting (VoxCPM2 saved voices) | Implemented, live-tested | per-line emotion → style text, pause, speed/energy direction; one voice per character; new takes time-fitted ±15 % |
| Sound effects (21 kinds) and ambience (13 beds) | Implemented, live-tested | original numpy synthesis (commercially ours); timed from the screenplay and dialogue timing, **not** from picture motion; animals/vehicles approximate |
| Music (11 moods, opening/ending themes) | Implemented, live-tested | rule-based original score; new seed = new variation; no copyrighted material |
| Mixer (8 tracks) | Implemented, live-tested | levelling, ducking, pan, fades, limiter, −16 LUFS master; noise reduction only for voice references (AI Voice Cleaner) |
| Audio QC + repair (≤3) | Implemented, live-tested | missing/loud-background/distorted/identity/timing/clipping/silence/SFX placement/A-V sync |
| Timeline editor | Implemented, browser-recorded (tutorial 05) | waveforms, volume, mute/solo, effects replace/move/trim, regenerate line/music/effect, automatic mix |
| Stable Audio Open, ACE-Step | Prepared, **not downloaded** | licence notes in AI_SOUND_DIRECTOR_GUIDE.md; GPU PC |
| Lip sync (MuseTalk, LatentSync, Wav2Lip) | Prepared, **not available** | needs an NVIDIA GPU and a real video test; Wav2Lip non-commercial |

## Next phases (dependency order)

1. Movie project database + screenplay generator + story memory (scene-by-scene, Ollama, offline template fallback).
2. Character library + per-character Edge TTS voices.
3. Storyboard with versions; scene-level rendering with cache and single-scene regeneration.
4. Movie assembly (titles, credits, dialogue + narration + music mix), QC per scene and per movie.
5. Trailer, poster and promotional reels from a finished movie; Telegram movie/trailer/reel approvals.
6. First acceptance movie: 3-minute Khmer short (two characters), measured production time and resources.
7. Windows autostart scripts, storage dashboard, production time estimator.


## 2026-12-10 migration candidate

These classifications cover the implementation in the candidate. Historical live provider evidence remains in the feature-specific reports.

| Feature | Candidate status |
| --- | --- |
| AI Story Writer and AI Poster Studio | Implemented. The storyboard and promotional poster paths are covered by offline tests. Live provider quality varies by service. |
| AI Movie Director | Implemented. Offline orchestration and generation-chain coverage. Full live realistic-movie acceptance remains partial. |
| AI Cinematic Sound Director | Implemented and covered by synthetic audio, mixing and QC tests. See CINEMATIC_AUDIO_TEST_REPORT.md for earlier listening checks. |
| AI Video Generator | Implemented. Local NVIDIA generation is hardware blocked on this machine. Free hosted generation remains quota dependent. |
| AI Voice Cleaner | Implemented. Local processing and comparison paths have offline coverage. Speaker-embedding quality on new sources is unverified. |
| VoxCPM2 automatic voice cloning, emotion and style detection | Implemented. Offline consent and provider tests. Live cloning and voice quality require the model and consented test audio. |
| Long video to reels and video translation | Implemented. Manual splitting and translation workflow have offline coverage. Real Khmer transcription and translation quality require human review. |
| Social Media Assistant, AI Master Agent and Monetization Center | Implemented with offline coverage. Live account data and platform metrics require credentials. |
| Telegram approval and Auto Publisher | Implemented with offline approval and duplicate prevention coverage. Fresh setup selects Telegram-only. Live polling and platform publishing were disabled during release tests. |
| Hardware Manager | Implemented. CPU configuration and hardware detection exercised. NVIDIA execution remains hardware blocked. |
| Khmer video tutorials | Partial. Guide, tutorial descriptions and generation scripts are present. Generated tutorial videos are distributed separately. |
| Backup, restore and one-command setup | Implemented. Synthetic ZIP and encrypted archive round trips, fresh CPU image, and CPU and GPU setup configuration validation. Full model and production backup restoration remain open. |
