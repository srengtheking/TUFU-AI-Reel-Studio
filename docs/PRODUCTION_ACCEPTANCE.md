# AI production: acceptance tests

Measured on 2026-12-16 on this computer (i5-12450H, 15.7 GB, RTX 2050 4 GB, Docker VMM, hybrid mode). Everything below is real
inference in an isolated studio (own data folder, port 8098, publishing and Telegram off), unless a line says otherwise.
Voices are computer-designed; no real person was cloned.

## Video: Wan 2.1 1.3B, one clip, 9:16

| Setting | Length | Native size | Total time | Peak VRAM | Motion check |
|---|---|---|---|---|---|
| High (official: 30 steps) | 2 s | 480×832 | 471 s | 3.9 GB | generated motion |
| **Balanced (30 steps, EasyCache 0.1)** | 2 s | 480×832 | **295 s** | 3.9 GB | generated motion |
| Fast (20 steps, EasyCache 0.1) | 2 s | 320×576 | 95 s | 3.4 GB | generated motion |
| Balanced, through the app | 4 s | 480×832 | 796 s | 3.9 GB | accepted at the first try |
| Balanced, through the app | 5 s | 480×832 | 1,031 s | 3.9 GB | accepted at the first try |

- Balanced takes 37 % less time than the official setting. Same prompt and seed compared frame by frame: no visible loss.
- Rejected: EasyCache 0.2 (hands break up), and 20 steps at full size (the motion check saw layers sliding, not motion).
- Time grows faster than length: 1.97 × the frames took 2.75 × the sampling. The estimates in the app use this.
- A profile is used only when it is chosen. A request without one keeps the official setting.
- 480×832 is enlarged to 720×1280 or 1080×1920 afterwards. The app says so.

## Voice: VoxCPM2

| | CPU before | CPU, threads fixed | Windows GPU (int8 language model) |
|---|---|---|---|
| Work per second of speech, warm | about 80 s | about 19 s | **2.5 to 3.5 s** |
| Loading the model | not measured | 65 s | 11 to 22 s |
| Memory | 4.8 GB RAM | 4.7 GB RAM | 3.6 GB VRAM and 2.5 GB RAM; 4.5 GB VRAM while cloning (part of it is shared memory) |

- The first call after starting the Windows service also loads Python packages: 87 to 150 s.
- The CPU service used 8 threads in a container limited to 4 cores. That alone made it about four times slower.
- The same Khmer line, recognised by Whisper: error 0.27 from the GPU voice, 0.31 from the CPU voice. No measurable loss.
- The same designed voice in two lines of one scene: similarity 0.53. Two different characters: 0.19.
- Naturalness and pronunciation need a Khmer listener. They are **not** verified.

## Voice cleaner

A designed Khmer voice (17 s) mixed with music 5 dB below it, and with wind, hiss and hum:

| Recording | Distance to the clean voice (SI-SDR), before → after | Speaker similarity, before → after |
|---|---|---|
| Music | 5.1 → 19.5 dB | 0.86 → 0.97 |
| Noise | 11.7 → 21.1 dB | 0.88 → 0.89 |
| Music and noise | 4.5 → 18.1 dB | 0.83 → 0.89 |
| Already clean | left as it was | 1.00 |

- Clone from the dirty recording: similarity 0.59 to the true voice. Clone from the cleaned one: **0.82**. Other voices: 0.19 to 0.24.
- 27 to 37 s per recording on the CPU. The uploaded files stayed identical, byte for byte.
- A voice saved from a cleaned recording uses the cleaned reference by itself.

## Khmer speech recognition

Local Khmer Whisper, 16 real recordings (Google FLEURS, CC BY 4.0, 13 men and 3 women). Share of wrong characters:

| | First 6 recordings | 10 recordings not used for tuning | Time |
|---|---|---|---|
| Before: fixed 6 s windows, text carried over | 0.53 | 0.41 | 127 s |
| Now: cut in pauses, each piece on its own | 0.38 to 0.47 | 0.32 to 0.36 | 81 s |

- Repeated runs differ, so ranges are given. Times are for the 10 recordings.
- Speech is cut at its quietest moment instead of in the middle of a word. A piece that falls into a repetition loop is decoded again in
  smaller parts.
- Silence around each piece did not help, and neither did evening out the volume.
- Long audio (4 min 15 s in one file): 152 s, 43 pieces, no overlaps, none across two recordings, valid Khmer Unicode.
  A recording 40 dB quieter than its neighbours was missed.
- About one character in three is still wrong on real speech. Captions made from a *script* do not depend on this; captions made from
  *recognised* Khmer need your check, which the studio already demands before publishing.

## Sound Director

Original scene (storm, river, father and daughter): narration, three spoken lines with fear and sadness, rain, wind, river, night, thunder,
door, footsteps and music.

- Its own check found the background too loud under two lines, lowered it, and the second check was clean.
- Voices are 14 to 19 dB above the background. Master: −16.3 LUFS, true peak −1.5 dB.
- 237 s for the scene, of which nearly all is speech.

## Short film, from idea to review

"ចង្កៀងលើទន្លេ" (The lantern on the river), an original story written for this test: a father rows through the fog, his daughter raises a
lantern, he comes home. Three 5 s shots, all AI video; three designed Khmer voices; Khmer and English subtitles; title, credits, music, effects,
two posters, a trailer and two reels. 30 s in total, of which 15 s are scenes, 4.5 s title and 10 s credits. Files: `data/acceptance/2026-12-16/film/`.

| Step | Time |
|---|---|
| Character sheets and storyboard pictures | 85 s |
| Three video shots | 49 min |
| Sound Director mix (voices already made) | 22 s |
| Assembly, quality check, trailer, reels and posters | about 25 s |

- Every shot passed the motion check at the first try. Frames were inspected; the characters keep their clothes and look within a shot.
- Final file: 720x1280 H.264 and AAC, -14.9 LUFS, peak -2.2 dB, subtitles start with their lines. Quality check: 11 passed, 1 warning
  (shorter than the minute that was planned), 0 failed.
- The first version showed faults that are now fixed: a man standing instead of rowing, a truck on the river, wrong voice credits, and a
  scene cut short because its line was short. Only the faulty shots were made again; the good one was reused.
- Paused in the middle of a shot: stopped in 2 s, finished shots kept. Pressing resume was stopped again by the paused job; fixed.
- No lip sync. Without an image-to-video model the same person can look different from shot to shot.
- It waits for review in the isolated studio. Nothing was published.

## Master Agent

One real run in the isolated studio (one Khmer reel, no accounts, approval required):

- Started while a video shot was running: its text request waited in the queue, then everything finished in under 4 minutes.
- A second start on the same day was refused. The reel was 1080x1920, passed the technical check and waits for approval. Nothing was published.
- **The content was not good enough to publish.** The local text model (gemma3:4b) wrote Khmer with invented words and a false claim, and the
  stock pictures did not fit. Six more Khmer scripts: all six contain nonsense (my reading, not a native reader's), for example the Tonle Sap as an "ocean". Writing in English first
  and translating was worse: whole lines in Telugu, with Thai and Korean mixed in.
- Added because of this: the agent checks its Khmer script for impossible spelling, writes it once more, then waits for your correction. This finds
  broken spelling, not wrong meaning (it caught one of the six). Khmer from the local model, and videos whose fact check could not run, are never
  approved automatically.
- Fact checks need `WIKIMEDIA_CONTACT` in `.env`; Wikipedia refused the studio without it.

## What this PC can make in a day

| Product | Work per piece | Realistic per day |
|---|---|---|
| AI video shot, 5 s, Balanced | 15 to 17 min | `VIDEO_DAILY_LIMIT=20` shots = 100 s of video = about 5.5 h of GPU |
| AI film of 30 s with 15 s of scenes | about 55 min | 1 to 3, with your review in between |
| AI film with 1 min of scenes (12 shots) | about 3.5 h | 1 |
| Reel with stock pictures and online voice | 2 to 4 min | `DAILY_VIDEO_LIMIT=3`; the limit is your checking, not the PC |

A 30-minute AI film would need about 360 shots: roughly 95 hours of GPU time. Not practical on this card.

## AI queue

- Tested with real containers: served in order; a killed task released its place at once; a frozen one was replaced after two minutes.
- Waiting has its own limit and no longer uses up the job's time limit. A waiting job can be cancelled.

## Sleep

Closing the lid puts Windows to sleep. After one such sleep (25 minutes) a container with a CPU limit stayed at 0 % for ever; not even
`docker kill` ended it. Setting the limit again released it at once. `scripts\host-helper.ps1` now does that for the studio's own containers
after every sleep. Generation still stops while the PC sleeps: keep the lid open, or set "When I close the lid: do nothing" for mains power.
