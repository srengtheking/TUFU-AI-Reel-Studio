# AI Movie Director — acceptance report (2026-12-08)

**Result: acceptance test NOT passed — blocked, not failed.** The director's planning, editing, review and Telegram
control were tested automatically and live; the Khmer cinematic short (short clip → 30–60 s → 3 min) could not be
generated because no video provider is usable today. Nothing was substituted with stills or a slideshow.

## Blockers (measured, not assumed)

| Blocker | Evidence |
|---|---|
| No local video model | Hardware Manager: `CPU_ONLY — nvidia-smi not found (no NVIDIA driver visible here)` |
| Free remote quota used up | The only usable provider (free Hugging Face ZeroGPU Spaces, ~5 GPU-min / 24 h) is used up by the Test 3 re-run (production 0dda9beb…, job 77af32be), which resumes by itself about 2026-12-09 00:07 |
| No lip sync | No lip-sync model installed; dialogue shots are labelled "not available" |

## What was tested

| Check | Method | Result |
|---|---|---|
| Unit/integration | `tests/test_moviedirector.py` | 5 passed: genre detection incl. negation ("not historical") and Khmer folklore; vision + full per-shot direction (camera, performances, dialogue delivery, lighting, sound, continuity); edit / improve / regenerate change only the chosen shot (fake video provider, revision history); with no provider the production is held — no slideshow, no still clips; Telegram commands ask for confirmation before changing anything |
| Full suite / lint / build | `pytest -q`, `ruff check app tests`, `npm.cmd run build` | see TEST_REPORT.md |
| Live plan (Docker) | project cd31354d…, storyboard v4, mode assisted | production 9c9de9f19c2044f5b11fa43c27ec07ea: 59 shots, 6 characters all with reference sheets, relationships (Lao ↔ Srey 7 shared scenes), emotional arc calm → wonder → calm → fear ×5 → calm, empty continuity plan |
| Live style change | `POST …/style {"genre":"fantasy"}` | palette "rich saturated colours, magical glow", volumetric light, angles eye level 42 / low 11 / high 6, moves mostly crane / dolly / push in; revision `{"by":"owner","change":"style fantasy"}` recorded |
| Web page | in-app browser, localhost:8090/#/director | engine card (REALISTIC_VIDEO, generative required, slideshow fallback false, 3 repairs, CPU_ONLY), vision, characters, arc, review, controls; no console errors |
| Generation, repair, review of real clips, cut, Khmer captions | — | **not run** (blocked above). Time, RAM and VRAM for the short/30–60 s/3 min runs: **no measurements exist** |
| Workflow chain | `tests/test_movie_chain.py` | 3 passed: a project without storyboard is prepared (screenplay → sheets → storyboard → directed plan); generate → movie → QC → promo → review with real jobs (fake video), Master Agent decisions logged, publishing request waits for publishing approval; failure stops the chain. Not run live (needs generated shots) |

## Notes

- The project's own style is `2d_animation`, so the director's prompts start with "2D animated film" — the owner's
  choice is kept; a realistic look needs the project style changed by the owner.
- Camera, lens and lighting direction reach the model only as prompt text; whether it is followed must be judged by
  eye per clip.

## To pass

1. After the quota resets (and the Test 3 re-run is done): Start the directed production for a few shots of one scene
   (short clip), check motion/subject results and frames by eye.
2. Then a 30–60 s Khmer cut via *Finish the movie* (realistic source), Khmer captions checked by eye.
3. A 3-minute movie realistically needs the NVIDIA PC or many days of free quota; record time, RAM and VRAM there.
