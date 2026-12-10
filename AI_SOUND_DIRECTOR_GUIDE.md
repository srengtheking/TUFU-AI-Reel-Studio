# AI Sound Director — guide

The AI Sound Director gives every rendered movie scene its own sound: voice acting, sound effects, ambience and an
original score. It mixes them on separate tracks with ducking, checks the result and repairs it automatically, then
the finished movie can use these scene mixes. Everything runs on this PC, on the CPU. It uses no paid API and
downloads nothing.

## What it does

| Part | How it works now | Honest limits |
|---|---|---|
| **Voice acting** | Each line spoken by a saved VoxCPM2 voice gets an emotion from the Director, worked out from the line and the scene mood. The emotion sets a delivery text (the VoxCPM2 style control), the speaking speed and energy the plan records, and the pause after the line. A character keeps one voice preset in every scene. | VoxCPM2 is steered by its style text only. There is no direct pitch or energy control. Edge TTS lines keep their rate and pitch. |
| **Sound effects** | Words in the screenplay set the effects, in English and Khmer (រត់, ដើរ, ទ្វារ, ផ្គរ…). There are 21 effect types: footsteps, running, door, knock, thunder, whoosh, impact, sword, explosion, bird, dog, horse, vehicle, horn, gasp, sigh, breathing, heartbeat, sting and more. Each effect is synthesised from scratch. | Effects are timed from the screenplay and the real dialogue timing. The picture is not analysed for motion. Animal and vehicle sounds are approximations. |
| **Ambience** | 13 synthesised stereo beds: rain, wind, forest, night, water, ocean, fire, city, temple, cave, horror, magic and room. Up to 4 play at once. | — |
| **Music** | An original rule-based score in 11 moods: calm, happy, sad, romance, suspense, horror, action, wonder, epic, opening and ending. The mood comes from the scene emotion and the genre. Each seed gives a new variation (key, tempo, where the progression starts). | It is not a neural music model. It works well as underscore but is simple compared with a composer. |
| **Reactions** | A frightened line gets a gasp before it, and a sad line gets a sigh after it. Running is followed by breathing. | These are synthesised breath, not the character's own voice. |
| **Mixer** | Eight tracks: dialogue, narration, music, ambience, sfx, foley, opening and ending. The mixer handles gain per track, mute, solo and equal-power stereo positions (two speakers sit ±0.3 apart). A sidechain ducks music by 10 dB, ambience by 6 dB, effect tails by 10 dB and foley by 4 dB while someone speaks. Dialogue gets an 80 Hz high-pass. Beds fade in and out over 0.5 s. A look-ahead limiter holds −1.5 dBFS. The movie master is loudness-normalised to −16 LUFS. | Noise reduction is for voice references only (AI Voice Cleaner). Scene speech comes from TTS, so it is clean already. |
| **QC + repair** | Checks for: missing dialogue, voice less than 10 dB above the background, distorted voice (crest factor or clipped samples), voice identity (ECAPA similarity to the saved voice, < 0.25), overlapping lines, dialogue running past the picture (A/V sync), clipping, more than 2 s of silence, and effects on a voice or outside the scene. Repairs are tried up to 3 times. They lower the beds by the amount needed, deepen the ducking, move effects into pauses or mute them, raise the ambience over silence, and make new takes of bad lines. | A/V-sync problems and overlapping lines cannot be fixed in the mix. They are reported as *needs attention*, and the scene has to be rendered again. |
| **Lip sync** | Adapters are prepared for MuseTalk, LatentSync and Wav2Lip (see below). | It is **not available**: this PC has no NVIDIA GPU, and no model has been tested on real video yet. |

## Voice references stay clean

- A voice clone uses the AI Voice Cleaner's cleaned reference when the original recording had music or noise.
- Music and ambience are never written into a voice reference or into a stored voice. They are added only in the
  scene mix.
- The dialogue stem contains only the voices.

## Using it (Movie Studio → a project → Storyboard)

1. Approve and render the scenes as usual.
2. Under **AI Sound Director**, press **Design the sound**. The `sound_design` job plans, synthesises, mixes and checks
   every rendered scene.
3. The table shows each scene's check result, music mood, ambience, effect count and a mix player.
4. Press **Edit timeline** on a scene to open its timeline:
   - **Tracks:** a waveform per track, a volume slider, mute, solo and a player for each stem.
   - **Music:** change the mood or ask for a **New music variation**.
   - **Ambience:** switch the beds on or off.
   - **Dialogue:** each line with its emotion, speed and energy. **New take** asks VoxCPM2 for a new take with a new
     seed. The take is time-fitted to the line (±15 %). If it differs more than that, re-render the scene.
   - **Sound effects:** replace the kind, move the start, trim the length, change the volume, mute, or ask for a
     **New variation**. **Add an effect** adds a new one.
   - **Save and mix again** keeps your edits. Later automatic runs keep them too, until you press **Forget my edits**.
   - **Automatic mix** puts the default volumes and ducking back.
5. Under **Finish the movie**, set **Sound → AI Sound Director scene mixes**:
   - The title card gets the opening theme and the credits get the ending theme.
   - The scenes use their checked mixes.
   - The whole movie is loudness-normalised.
   - If a scene has no sound design for its current clip, the step stops and says which scene.

API (all local):

- `POST /api/movie-projects/{pid}/storyboards/{v}/sound` with body `{quality, source, seqs?, reset?}`
- `GET  …/sound` returns the scenes, plans, results and file URLs.
- `PUT  …/sound/{seq}` saves edits to tracks, events, music mood and ambience.
- `POST …/sound/{seq}/regenerate` with body `{what: dialogue|music|sfx|automix, line?, event?}`
- `GET  …/sound/{seq}/files/{stem}.wav|png`
- `GET  /api/sound/models` returns the model registry and lip-sync status.

Files are stored in `data/sound/<project>/v<version>/s<scene>/`:

- `dialogue.wav`, `narration.wav`, `music.wav`, `ambience.wav`, `sfx.wav`, `foley.wav` and `mix.wav`
  (48 kHz, 16-bit stereo), each with a PNG waveform.
- The plan and result are kept in the `movie_sound` table.

## Hardware

- The Sound Director reuses the Hardware Manager.
- The synthesiser and the mixer use numpy on the CPU. A 10 s scene takes a few seconds, plus VoxCPM2 time for new
  lines.
- VoxCPM2 and the voice-identity check (SpeechBrain ECAPA) run one after the other under the heavy-model lock
  (`app/heavy.py`). VoxCPM2 is unloaded before the identity check, and the cleaner is unloaded after it.
- Music renders are cached per scene, and speech is cached per line. Nothing is downloaded automatically.

## Prepared models for the GPU computer (not downloaded)

Set these in `.env` once a model is installed **and** tested. Create `data/models/sound/<key>/TUFU_TESTED` only after
a real test has passed. Until then the original synthesiser and "no lip sync" are used, and `/api/sound/models` says
why.

| Key | Use | Licence (check again at install time) | Needs |
|---|---|---|---|
| `SOUND_MUSIC_MODEL=procedural` | **Default.** Original synthesiser. | Our own code and output. | CPU |
| `stable-audio-open` | Effects and textures, music up to 47 s. | Stability AI Community License: free commercial use under USD 1M annual revenue, enterprise licence above that. Gated download with your own Hugging Face account. | NVIDIA GPU, about 5 GB |
| `ace-step` | Full music cues. | Apache-2.0. The output must still not imitate copyrighted songs or artists. | NVIDIA GPU with 8 GB+ VRAM, about 8 GB |
| `LIPSYNC_MODEL=none` | **Default.** | — | — |
| `musetalk` | Real-time mouth inpainting. | MIT code, but it depends on third-party models with their own terms. Review them before commercial use. | NVIDIA GPU |
| `latentsync` | Sharper diffusion lip sync. | Apache-2.0. | About 18 GB VRAM for 512 px |
| `wav2lip` | Comparison only. | **Non-commercial.** Not for commercial reels. | NVIDIA GPU |

The inference adapters (`app/sound/models.py` → `generate_music`, `lipsync`) refuse with a clear message until they
have been run on real hardware. Lip sync must never be claimed to work before a real video test passes.

## Rules

- No paid APIs and no cloud hosting.
- No Thai.
- Voices are cloned only with a recorded consent statement. The designed voices are original.
- No downloaded or copyrighted songs or effects. Every sound here is synthesised by this code.
