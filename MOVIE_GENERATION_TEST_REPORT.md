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

## Not tested yet (not built)

Storyboards, scene rendering, character animation, audio mix, assembly, QC of a movie, posters, trailers, reels,
series and Telegram movie approval. No movie video has been produced; no AI video model runs on this PC.

## Recommendations

1. For publishable Khmer, write or correct the Khmer lines by hand (editor: Edit scene), or use Gemini (free key,
   online) when its quota is available — Gemini was returning HTTP 503 during these tests and was skipped.
2. Re-test with a larger local model (e.g. `gemma3:12b`) on the new NVIDIA PC; needs owner approval for the download.
