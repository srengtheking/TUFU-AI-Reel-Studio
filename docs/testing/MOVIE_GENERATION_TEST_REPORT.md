# Movie generation test report

Live tests of the AI Movie Studio on the current PC (Intel i5-13500H, Docker Desktop WSL2 VM with 7.8 GB RAM and
4 threads, **CPU only**, no NVIDIA GPU). All numbers below were measured; nothing is estimated.

Project: `cd31354d45df415eb0db771b7d137508` — original 3-minute Khmer fantasy ("a young Khmer girl guards a forgotten
jungle temple with a talking stone lion against a greedy treasure hunter"), 2D animation style.
Plan: 9 scenes in 3 chapters, about 20 s each.

## What was tested

| Step | Result | Measured |
|---|---|---|
| v1 screenplay (qwen2.5:3b writes English and translates to Khmer) | ready, but the Khmer was looping, meaningless text in several lines | ~880 s total |
| v2 screenplay, first attempt | outline + 3 chapters written; **failed** while translating (one Ollama call hit the HTTP timeout) | outline ~4 min; Ollama model load ~3 min with 1.8 GB free host RAM |
| Fix: batched translation (≤6 lines / ≤300 chars), split on failure, per-line cache, bounded `num_predict`, `repeat_penalty` 1.15, Khmer model `gemma3:4b` | — | — |
| v2 resumed from saved chapters ("Continue version 2") | ready; 27 of 37 lines translated, 10 kept in English | 1054 s (translation only) |
| Manual review of those 27 lines | **many contained other scripts**: Thai (เพื่อ, ลูก, สถานที่), Devanagari (रक्षक), Korean (건, 능력), Cyrillic, Arabic, CJK, Telugu, Greek, stray `{` | — |
| Fix: quality gate rejects any character outside ASCII, Khmer and common punctuation; new "Check and re-translate" action | — | — |
| Re-translate #1 (letters-only check) | 14 lines failed the stricter gate and were translated again; 20 of 37 lines Khmer, 17 English | 390 s |
| Manual review | 2 lines still slipped (Telugu vowel signs `ౌ ా ం` are combining marks, Devanagari danda `।`); gate switched to a whitelist | — |
| Re-translate #2 (whitelist gate) | 2 more lines rejected and retried; 18 of 37 lines Khmer (all pass the gate), 19 kept in English with a note | 355 s |
| Manual review of the 18 accepted lines | most still wrong or unnatural: "this **is** your world" for "this is not your world", "វត្តអារក្ស" (demon temple) for "the temple", nonsense in 1·D0 and 4·D1, a stray English "Light" | — |
| Khmer rewritten by hand (Claude Code, via the scene editor API) | **all 37 lines Khmer**, English original kept next to each, all pass the gate, all 9 scenes marked edited; a leftover v1 name ("Khima") in 7·D1 corrected to Srey; old version backed up in `data/backups/movie-cd31354d-v2-before-khmer-rewrite.json` | — |

## Findings

- **Local Khmer translation is the weak point.** On CPU, `gemma3:4b` writes readable Khmer for short dialogue lines,
  but often slips into other scripts (Thai most often — this is filtered, Thai is not supported) and invents words.
  The gate keeps only clean lines; the rest stay in English, each with a note, so nothing broken is silently used.
- English story writing with qwen2.5:3b is coherent: 9 scenes, named characters (Srey, Lao, Thong), narration and
  dialogue in every scene after the "spoken text required" retry.
- A failed translation no longer loses the story: chapters are checkpointed and a failed version can be continued.
- Even Khmer that passes the gate can mean the wrong thing: the gate checks script and form, not meaning. For this
  project every line was rewritten by hand; it has **not been reviewed by a native Khmer speaker** yet.
- Even the accepted Khmer is a **draft**: some words are odd or invented. A Khmer speaker should review every line
  before voice-over (the English original is kept next to each translated line).
- Scenes edited by hand are never re-translated.

## Cast, voices and reference sheets (live)

| Check | Result |
|---|---|
| Character library filled from story memory | 6 characters + Narrator; v1's cast (Khima, Stone Lion, Jungle Hunter) stays in the story library, v2's (Srey, Lao, Thong) is listed first, others are marked "not in the latest version" |
| Voices | Srey (child): Sreymom +17 Hz/+6 %; Lao (elder): Piseth −20 Hz/−12 %; Thong: Piseth −8 Hz; Narrator: Piseth −4 Hz/−6 %. Previews: 200 OK, 4.9–13.4 s MP3s. The pitch differences were not checked by ear. |
| Reference sheets (local AI image service running) | 6 AI images in 433 s, labelled `ai_image (SimianLuo/LCM_Dreamshaper_v7)` |
| **Problem found:** child character Srey was drawn with an adult body, cleavage and a sheer dress; villain Thong bare-chested | fixed: child characters get an explicit age, child proportions and modest clothes in the prompt (the CPU model ignores negative prompts); humans get "fully clothed, shirt closed"; "New reference sheet" uses a new seed |
| After the fix (viewed) | Srey and Khima: age-appropriate, modest dresses; Thong: fully clothed (but two outfit variants on one sheet). The model still adds garbled pseudo-text in corners. |
| v1 sheets not redone | Stone Lion came out as a lion-man, Jungle Hunter carries a rifle — both are only in v1 |

The owner must look at every reference sheet before it is used; the page says so.

## A11 — storyboard and scene rendering (live, 2026-12-07)

Project cd31354d…, screenplay v2 (37 hand-written Khmer lines), 9 scenes, local CPU image model
(SimianLuo/LCM_Dreamshaper_v7), Edge TTS online, Docker on this PC (CPU only).

| Check | Result |
|---|---|
| **Safety incident, storyboard v1** | Some frames were sexualised / near-nude even though the prompt asked for a child in modest clothes. Cause: the CLIP text encoder reads only ~77 tokens, so the long prompt's safety words were cut off, and this model ignores negative prompts. The images and their cached copies were **deleted** (not shown or used). |
| Fixes | Safety words first, prompt capped at 55 words; "everyone fully clothed" always; characters named only in the scene text are found too; **owner approval gate**: a scene cannot be rendered (API 409 and worker check) until its picture is marked "Looks right"; a new picture resets the approval. v2 and v3 were cancelled while the prompt was tuned (no images). |
| Storyboard v4 frames | 9 AI frames in 523 s (~58 s each) |
| v4 review (each frame viewed) | 8 suitable. **Frame 4 not suitable** (young-looking figure in sheer clothes, despite the safe prompt): not approved, redrawn with a new seed in 60 s → child in a long modest dress. The bad image and its 2 cache copies were deleted. |
| Approval | all 9 approved for this test by Claude after viewing; **the owner should still look at them** before using the movie |
| Preview render, 1st run | failed in scene 2: Edge TTS closed the connection (code 1006) — 1 scene saved |
| 2nd run (resume) | scene 1 from cache; failed again in scene 6 (same Edge TTS error) after 392 s — 5 scenes saved |
| TTS check | every line of scenes 6–9 synthesised one by one in the worker: all ok → the errors were temporary service failures |
| 3rd run (resume) | **done in 53 s**: 5 scenes from cache, 4 new; rough cut joined |
| Rough cut (ffprobe) | 720×1280, H.264 yuv420p 30 fps, AAC 48 kHz stereo, 272.7 s, 28.2 MB; audio mean −25.5 dB, max −7.3 dB. Scene clips 20.6–41.6 s. |
| Length | 272.7 s for a "3-minute" screenplay: the Khmer lines read slower than planned. Not trimmed (A12/A13 topic). |
| Khmer captions (viewed) | Noto Sans Khmer through libass: subscript consonants and vowels shaped correctly, lines break between words, 2 lines max |
| Single-scene redo | camera move of scene 3 changed (pan_right → zoom_in), render of scene 3 only: 22 s, new cache key, other scenes untouched, rough cut re-joined |
| Notes shown | "Scene 2: speaker The Mystic Being is not in the cast; used the narrator's voice" |
| UI (in-app browser) | Storyboard panel: rough-cut player (273 s), 9 clips, "from cache" labels, approved badges, camera-move selects, Not right / New picture / Render this scene; media URLs 206, deleted frame 404, `..%2F` traversal 404 |

Honest labels: every clip is an **animated still** (zoom/pan of one AI picture) with voices and captions — not AI
video, and no character animation. Nothing was listened to by ear; voice pitch differences remain unchecked.

## A12 — finished movie: titles, credits, music, ambience, subtitles (live, 2026-12-07)

Same project, storyboard v4, Docker on this PC (CPU only). Music "matched to the mood" → built-in "Cinematic swell"
(CC0, generated by TUFU), volume 22 %, ducking on, ambience on (60 %).

| Check | Result |
|---|---|
| Preview movie (720×1280) | assembled in 59–61 s (4 runs); 288.9 s = 4.5 s title + 272.7 s scenes + 11.7 s credits |
| ffprobe | H.264 yuv420p 30 fps (picture copied, not re-encoded), AAC 48 kHz stereo, 2 mov_text subtitle tracks `khm` + `eng` |
| Loudness (EBU R128, measured on the result) | −15.8 LUFS integrated, −1.4 dBTP (target −16 / −1.5) |
| Subtitle files | Khmer 77 cues (max 2 lines, shortest 0.94 s), English 76 cues (42-char lines, shortest 0.89 s); SRT + VTT; served as `text/vtt` / `application/x-subrip` |
| Title card (viewed) | blurred first frame, Khmer title shaped correctly, English title below |
| Credits (viewed) | Khmer labels and values shaped correctly; honest sources: "AI draft (ollama:qwen2.5:3b) · edited by hand", 4 voices (Edge TTS), "AI images (LCM_Dreamshaper_v7) with camera moves — not AI video", music + CC0 licence, ambience |
| Final 1080p | scene render of all 9 scenes 216.6 s (TTS from cache), assembly 67.6 s; 1080×1920, same codecs, 288.9 s, −15.8 LUFS / −1.4 dBTP, 57.0 MB; Khmer captions viewed at 1080p |
| UI (in-app browser) | Finish the movie panel: music list (auto, none, 4 built-in, library audio), volumes, toggles, player with both subtitle tracks, MP4/SRT/VTT downloads |

Live findings fixed:
- Ambience was chosen from all scene words, so jungle scenes became "magic" ("glowing") or "water"; now the location
  decides, whole words only ("star" no longer matches "stark"). Result: jungle ×4, temple ×3, magic ×2 (New World).
- English subtitle lines were as narrow as the burned-in Khmer captions and left a 0.39 s one-word cue; now 42-char
  lines and short leftovers join the previous cue.
- The credits' model name "SimianLuo/LCM_Dreamshaper_v7" broke mid-word; now the short name. Credits text larger with
  a gap before every section.

**Not judged by ear:** music level, ducking, ambience textures and voices. The ducking is a standard side-chain
compressor (same settings family as the reels), but nobody has listened to the result yet. No per-event sound effects
(door, footsteps): ambience beds only.

## A13 — movie QC (live, 2026-12-08)

Same project, storyboard v4, Docker on this PC, `POST …/storyboards/4/qc` with repair on.

| Movie | Time | Result |
|---|---|---|
| Preview 720×1280, 288.9 s | 13.5 s | 11 pass, 1 warn, 0 fail; no repair needed |
| Final 1080×1920, 288.9 s | 20.0 s | 11 pass, 1 warn, 0 fail; no repair needed |

Passed: H.264 yuv420p + AAC + 2 subtitle tracks; length adds up (288.9 s); −15.8 LUFS / −1.4 dBTP; no black or frozen
picture inside the scenes; no silence over 2.5 s in speaking scenes; Khmer 77 cues and English 76 cues with clean
timing; 37 of 37 Khmer lines pass the gate (script and form only — not reviewed by a Khmer speaker); all scene
renders current. **Warning:** scenes 273 s for a 3-minute plan (+51 %); longest scenes 3 (42 s), 7 (37 s), 9 (35 s) —
reported, not trimmed. The repair paths (loudness, subtitle timing, stale scene re-render) were tested on test movies,
not on this one.

## A14 — trailer, posters and reels (live, 2026-12-08)

Same project, storyboard v4, Docker on this PC, `POST …/storyboards/4/promo` (30 s trailer, 3 reels, posters).

| Piece | Preview 720×1280 | Final 1080×1920 |
|---|---|---|
| Trailer | 29.1 s, −16.0 LUFS | 29.1 s, −16.0 LUFS, −3.5 dBTP |
| Reels (scenes 4, 6, 8) | 31.1 / 27.5 / 32.3 s | same, −16.1 / −16.5 / −15.7 LUFS |
| Posters | 1080×1920 + 1080×1080 | same |

Trailer moments: scenes 2, 3, 4, 6, 8 in story order (the last scene, 9, is kept out); scene 3 had no spoken line
short enough and was cut by time (the job reports it). Streams: H.264 yuv420p, AAC, English mov_text track. Viewed:
trailer frames, the title card ("ឆាប់ៗនេះ" / coming soon), the reel end card and both posters — the Khmer title is
shaped correctly. **Not listened to.** Final job time 50 s.

Owner review (A14 part 2): trailer, reel 1 and the 9:16 poster sent to the owner's Telegram (3 messages delivered);
the decisions are the owner's and were not yet observed.

## Not tested yet (not built)

Character animation, per-event sound effects, series. No AI video model runs on this PC. A safety checker for the image model is not
installed (it needs a ~1.2 GB download: owner approval required); until then the owner approval gate is the safeguard.

## Recommendations

1. For publishable Khmer, write or correct the Khmer lines by hand (editor: Edit scene), or use Gemini (free key,
   online) when its quota is available — Gemini was returning HTTP 503 during these tests and was skipped.
2. Re-test with a larger local model (e.g. `gemma3:12b`) on the new NVIDIA PC; needs owner approval for the download.
