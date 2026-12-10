# AI Movie Director guide (អ្នកដឹកនាំរឿង AI)

The AI Movie Director sits on top of the existing Realistic AI Video engine (`app/realvideo/production.py`) and the
Cinematic Director (`app/realvideo/director.py`). It does not replace them: it reads a movie storyboard, decides a
creative vision, writes a full direction for every shot, and then hands the shots to the same generator, motion check,
subject check, repair budget and owner review that realistic productions already use.

Code: `app/realvideo/moviedirector.py`, API `app/api_director.py`, Telegram `app/telegram/director_cmds.py`, page
*AI Movie Studio → AI Movie Director* (`frontend/src/pages/Director.jsx`), tests `tests/test_moviedirector.py`.

## What it really does (and does not)

| Part | Status |
|---|---|
| Story reading, genre/style choice, vision (palette, lighting, lens, depth of field, camera moves, pacing, music) | Implemented; deterministic rules, no paid AI |
| 15 styles: realistic, action, horror, romance, drama, fantasy, sci-fi, adventure, comedy, historical, Khmer folklore, documentary, mystery, thriller, custom | Implemented |
| Cinematographer: shot distance, angle, movement, lens, depth of field, focus, composition per shot | Implemented — **written into the video prompt only**. The available video models take a text prompt and an optional start picture; there is no camera-control parameter, so the model may ignore it |
| Acting director: per character start/end position, body movement, expression, emotion, interaction | Implemented as prompt direction; whether the model follows it is judged by the owner, not claimed |
| Dialogue director: emotion → delivery (rate %, pitch Hz, pauses) for the existing TTS voices | Implemented; whisper/shout are only approximated by rate/pitch. **No lip sync** (no lip-sync model installed); dialogue shots are labelled |
| Lighting director: one lighting key per location and time of day, kept across shots | Implemented |
| Sound director: dialogue, music mood, ambience, planned SFX, silences, transitions | Planned per shot; per-event sound effects are **planned only**, not mixed |
| Continuity director: lighting/time-of-day changes inside a scene, missing cast, missing references (plan); colour jumps at cuts between generated clips (objective, mean RGB) | Implemented |
| Shot plan with revision history (last 30 changes, who and what) | Implemented, stored in the production |
| Review: objective checks (motion check, subject check, continuity) kept apart from a "not assessed" list (acting quality, emotion, lip sync, story) — no invented scores | Implemented |
| Automatic repair: up to `video_repair_attempts` (default 3) per shot, then owner review | Reuses the realistic engine |
| Film editor: edit / regenerate / improve one shot or one scene; only those shots go back to *planned* | Implemented |
| Cut of the finished movie | Reuses Movie Studio: *Finish the movie* with the realistic source |
| Publishing | Never automatic. Approved movie/trailer/reels can be *requested* for publishing; each post then waits for the separate publishing approval |

`DEFAULT_MOVIE_MODE=REALISTIC_VIDEO` and `REQUIRE_GENERATIVE_VIDEO=true` apply: with no usable video provider the
production is **held with the reason** — never turned into stills or a slideshow.

## The movie workflow (chain)

```
AI Master Agent (logs every decision)
  → AI Movie Director (vision)
  → Story Writer · Screenwriter · Character Designer · Cinematographer · Acting · Dialogue · Lighting · Video Generator · Sound
  → AI Film Editor & Quality Inspector (finished movie, movie QC with safe repairs)
  → Full Movie · Poster · Trailer & Reels
  → Your Telegram approval (creative approval, per piece, bound to the file's SHA-256)
  → YouTube · Facebook · TikTok (only on a separate publishing request + publishing approval)
```

`app/realvideo/chain.py` runs in the worker's background loop (every 30 s) for directed productions whose
**automatic workflow** is on (automatic mode: on from the start; assisted/manual: the owner switches it on in the
page). One step at a time, each an existing job: generate shots (`real_video`) → finish the movie with the accepted AI
video (`movie_assemble`, source real) → movie QC with safe repairs (`movie_qc`) → trailer, posters, reels
(`movie_promo`) → send every piece for the owner's review (Telegram). A failed job, a failed QC, a held shot or a
missing input **stops** the chain with the reason (in-app + Telegram notification); switching it on again continues.
It never skips a step, never repeats a finished one, survives restarts, and never publishes. Each step is written
to the Master Agent's decision log (agent `movie_director`).

**Projects without a storyboard**: choose any movie project (storyboard "none yet"), or on *Realistic AI Video* →
Movie storyboard pick a project without one and press *Prepare*. The production starts as `preparing` and the
workflow first writes the screenplay (`screenplay` job), draws the character reference sheets (`character_refs`),
makes and draws the storyboard (`storyboard`), then plans and directs every shot. Automatic mode goes straight on to
generation; assisted/manual stop with a notification "the directed plan is ready". A screenplay that cannot be written
stops the workflow (no endless retries).

**Publishing** (`app/moviestudio/publishing.py`, `POST /api/movie-reviews/{id}/publish`): only a movie, trailer or reel
whose exact current file you approved (posters are pictures and are not posted). A byte-identical copy becomes the
output of a finished `movie_export` job, so the normal publisher is used unchanged: every post waits for the
**publishing approval** (Telegram/web per `APPROVAL_CHANNEL`), YouTube starts private and Facebook as a draft, and a
second request for the same account is refused as a duplicate. The 20-step pipeline shows the real post status.

## Modes

- **Automatic** (default): plans and starts generating at once (uses the free video quota).
- **Assisted**: plans, then waits for you to review the plan and press Start.
- **Manual**: plans, then you edit each shot before Start.

## Web page

*AI Movie Studio → AI Movie Director*: engine and hardware card (mode, generative video required, slideshow fallback
off, repair budget, GPU status), **Direct a movie** (project, storyboard, style, mode, aspect), then for each directed
movie: Start, Pause, change style, Review complete movie, progress with ETA (only from measured shot times, otherwise
"unknown"), the vision, characters and relationships, emotional arc, review, the 20-step pipeline, and per scene /
per shot: details, edit, regenerate, improve (cinematic, acting, camera, dialogue, lighting, consistency, action).
Edits are refused while the production is generating (pause first).

## API

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/director/options` | styles, modes, improve aspects, engine and hardware notes |
| GET / POST | `/api/director/productions` | list / direct a storyboard (`project_id`, `version`, `genre`, `mode`, `aspect`, …) |
| GET | `/api/director/productions/{id}` | production + review + pipeline + progress |
| POST | `…/{id}/start`, `…/{id}/pause` | generate / stop after the current shot |
| POST | `…/{id}/style` | change style for all shots (resets them to planned) |
| POST | `…/{id}/improve` | `{aspect, scene?, shot?}` |
| POST | `…/{id}/regenerate` | `{scene}` or `{shot}` (one is required) |
| POST | `…/{id}/review` | review of the complete movie |
| POST | `…/{id}/workflow` | `{on, quality}` automatic workflow on/off (on again = continue after a stop) |
| POST | `/api/movie-reviews/{rid}/publish` | `{account_ids, title, …}` publishing request for an approved piece (waits for publishing approval) |
| PUT | `…/{id}/shots/{shot_id}` | `{changes:{…}}` for editable fields only |

## Telegram

`/director` (status, or a request in English or Khmer, e.g. "regenerate scene 2", "make scene 3 more cinematic", "style horror"),
`/directmovie` (Plan only / Plan and generate buttons), `/scenes`, `/shots`, `/reviewscene N`, `/regeneratescene N`,
`/movieprogress`. Every change asks for a button confirmation first; requests that do not match a supported action
are refused with the list of what is possible. Nothing on Telegram publishes.

## Hardware

Uses the existing Hardware Manager. On this PC: `CPU_ONLY` (no NVIDIA GPU), so real video comes only from the free
Hugging Face ZeroGPU Spaces (a few 5-second clips per day). Long movies are therefore slow by days, not minutes; the
ETA says "unknown" until real shot times exist. On an NVIDIA PC see NVIDIA_GPU_SETUP_GUIDE.md — no model is called
usable locally until benchmarked there.

## Known limits

No lip sync; no camera-control API (prompt only); acting and emotion are not measured; per-event SFX not mixed; free
quota limits how many shots a day can be generated; a project drawn in 2D animation keeps its owner-chosen style in the
prompt.
