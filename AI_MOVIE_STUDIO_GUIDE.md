# AI Movie Studio

**Status (2026-12-07): A10 and A11 done.** Built so far: movie projects, screenplays, story memory, a checked Khmer
translation, the cast with voices and reference sheets, storyboards and cached scene rendering with a rough cut.
Not built yet: final assembly with music and QC, trailers, posters, series and approval cards.
Until those phases exist, the older one-step **AI movie** page (`app/movie.py`, up to 3 minutes) is the way to get
an MP4. See FINAL_PRODUCTION_STATUS.md for the phase order.

## Movie projects (menu: AI Movie Studio → Movie projects)

1. **New movie project**: story idea, optional title, language (Khmer default, English), genre, visual style,
   audience, duration (1, 3, 5, 10, 15, 20, 30, 45, 60, 90 minutes; the API also accepts 1–180), narration and
   dialogue on/off. Thai cannot be chosen.
2. **Write screenplay** runs in the background (job kind `screenplay`) and keeps every earlier version.
3. The page shows title, logline, synopsis, ending, notes, the continuity check, story memory and every scene
   (act, chapter, place, characters, shot, camera, mood, length, narration, dialogue, visual prompt). **Edit**
   corrects one scene; the continuity check runs again.

## How the screenplay is written

| Step | What happens |
|---|---|
| Plan | duration → scenes and chapters: ≤5 min 20 s scenes / 3 chapters (3 min = 9 scenes); ≤20 min 30 s scenes; longer 45 s scenes, one chapter per 5 minutes (90 min = 120 scenes, 18 chapters). Act 1 / 2 / 3 ≈ 25 / 50 / 25 %. |
| Outline | one AI call: title, logline, synopsis, 2–5 original characters (look, personality, motivation, speaking style, voice type), relationships, places, main conflict, ending, chapters per act |
| Story memory | the outline is stored per *universe* (the project, or a shared series universe): characters, relationships, places, conflicts, ending |
| Chapters | one AI call per chapter. The prompt gets a short context from memory: the cast sheet, places, open conflicts and recent scene summaries (older scenes condensed). It never gets the whole film. After each chapter, the scene events go into memory and the scenes are saved as a checkpoint. |
| Khmer | the AI writes in English; `gemma3:4b` (when installed) translates narration and dialogue in small batches (≤6 lines, cached per line). Every line passes a quality gate: Khmer script only (no Thai, Devanagari, Korean... characters), no loops or repeated pieces, no stray Latin words that are not in the English source, sane length. A failing line stays in English and the notes count them. The English stays next to each line for review. |
| Re-translate | **Check and re-translate** re-checks a finished version with the current gate and translates failing or untranslated lines again; scenes edited by hand are kept. |
| Continuity | rule-based, measured, no AI judgement: unknown characters or speakers, repeated lines, empty scenes, total length vs target, spoken length vs duration, missing ending |
| Restart / resume | if the worker restarts, the job continues from the saved outline and finished chapters; a failed version shows **Continue version N** |
| No text AI | an offline three-act template in Khmer or English, labelled "offline template" |

Text AI is the configured order: an optional Gemini key, otherwise local Ollama (`qwen2.5:3b` on this PC). Nothing
is paid. The AI is told to write original fiction; historical genres must keep real facts and mark invented events.

## Cast and voices (character library)

Characters live in a library per story universe, so a series shares them; earlier versions' characters stay and are
marked "not in the latest version". Each character has a look, a voice type (female, male, child, elder, narrator), a
fixed seed and an Edge TTS voice with its own pitch (±40 Hz) and speed (±50 %). Khmer has two Edge voices (Sreymom,
Piseth), so characters with the same voice are spread out by pitch. **Listen** speaks the character's own line.
**Make reference sheets** draws the current cast with the local AI image service (labelled `ai_image (model)`), or a
labelled placeholder card when it is not running. Child characters get an explicit age and modest clothes in the
prompt; adults "fully clothed" — check every sheet anyway (AI images of people often have flaws) and use **New
reference sheet** (new seed) on a bad one. Edited looks or voices are kept when a new screenplay is written.

## Storyboard and scene rendering

**Make storyboard** (format 9:16, 16:9 or 1:1) creates a storyboard version from the latest finished screenplay:
one frame per scene with the shot, a camera move taken from the screenplay's camera words (dolly, zoom, pan, wide…;
editable), the characters in the scene and a prompt built from the scene and each character's fixed library look
(children always drawn as children in modest clothes, adults fully clothed). Frame images come from the local AI
image service (labelled `ai_image (model)`); without it, the reference sheet of a character in the scene, else a
labelled placeholder card. **New picture** redraws one frame with a new seed.

**Look at every picture before rendering.** The image model reads only the first ~77 tokens (about 55 words) of
a prompt, so frame prompts are short and always start with the safety words (a child is "a 10-year-old child with a
child's body, modest loose clothes"; "everyone fully clothed"), then the characters' looks, then the scene. Even so,
the CPU model is not reliable: in the first live test, prompts of 120–160 words lost the safety words and several
pictures were unsuitable (a child drawn with an adult body). Every new picture is therefore marked "not checked yet",
and **only pictures the owner approved are rendered** ("Looks right" per frame, or "I looked at all … pictures").

**Render scenes** (preview 720p or final 1080p) makes one clip per scene: the frame image animated with its camera
move — an animated still, **not AI video** — the narration in the narrator's voice, each dialogue line in its
speaker's voice (Edge TTS, online), burned-in captions (Noto Sans Khmer via libass) and a short fade through black.
Clips are cached by a hash of image, move, text, voices and size: an unchanged scene is never rendered again, every
spoken line is voiced once, and a failed, paused or restarted render continues from the finished scenes. **Render
this scene** redoes one scene. When every scene has a clip, they are joined into a **rough cut** (no music, no
re-encode). Files: frames in `data/movies/<project>/frames`, rough cuts in `data/movies/<project>`, clips in
`data/scene_cache/<project>` (cache: may be cleaned after 14 days and rendered again).

## API

`GET /api/movie-studio/options` · `GET|POST /api/movie-projects` · `GET /api/movie-projects/{id}` ·
`POST /api/movie-projects/{id}/screenplay` (202, new version) · `GET /api/movie-projects/{id}/screenplays/{v}` ·
`PUT /api/movie-projects/{id}/screenplays/{v}/scenes/{seq}` · `GET /api/movie-projects/{id}/memory` ·
`GET /api/movie-projects/{id}/continuity` · `POST /api/movie-projects/{id}/archive` (hides; nothing is deleted) ·
`POST /api/movie-projects/{id}/screenplays/{v}/resume` · `POST /api/movie-projects/{id}/screenplays/{v}/retranslate` ·
`GET /api/movie-projects/{id}/characters` · `PUT /api/movie-characters/{cid}` ·
`POST /api/movie-characters/{cid}/voice-preview` · `POST /api/movie-projects/{id}/characters/references`
(`{"ids": [...], "new_seed": true}` optional) · `GET /api/movie-characters/{cid}/reference` · `GET|POST /api/movie-projects/{id}/storyboards` ·
`GET /api/movie-projects/{id}/storyboards/{v}` · `PUT …/storyboards/{v}/frames/{seq}` (prompt, move, transition) ·
`POST …/storyboards/{v}/draw` (`seqs`, `new_seed`) · `POST …/storyboards/{v}/approve` (`seqs`, `approved`) · `POST …/storyboards/{v}/render` (`quality`, `seqs`) ·
`GET /api/movie-projects/{id}/frames/{file}` · `…/scene-clips/{file}` · `…/rough-cuts/{file}`.

Database: migration v19 `movie_projects`, `movie_screenplays` (versions), `movie_scenes`, `story_memory`;
v20 `movie_characters`; v21 `movie_storyboards` (frames and per-scene render state as JSON).

## Limits

- Story memory and the continuity checks catch name and structure problems. They do not understand plot logic: read
  the screenplay.
- Khmer quality depends on the local model's translation; review every line before voicing.
- Long screenplays take time on CPU. Measured on this PC: see MOVIE_GENERATION_TEST_REPORT.md.
