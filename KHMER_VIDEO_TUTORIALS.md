# Khmer Video Tutorials

Seven step-by-step lessons for the redesigned interface, recorded 2026-12-25 (they replace the eight lessons of 2026-12-08).
Each one is a screen recording of the running program with the Khmer interface: the clicks, uploads and jobs are real. It has
Khmer narration, burned Khmer subtitles, and separate Khmer and English SRT files. Long waits are shortened, and the narration says so.

Files are in `data/tutorials/` (not in git). `00-full-walkthrough.mp4` holds all lessons with one chapter each.

| # | File | Shows |
|---|------|-------|
| 1 | `01-start.mp4` | menu, quick buttons, language, job queue, system monitor |
| 2 | `02-reel.mp4` | own Khmer text to a finished reel (real job) |
| 3 | `03-shorts.mp4` | long video to two vertical clips (real job) |
| 4 | `04-film.mp4` | choose a film, permission, automatic translation, check the lines, save |
| 5 | `05-voices.mp4` | one voice per character, original line, describe a voice, lock, consent |
| 6 | `06-episode.mp4` | plan an episode, correct the script, speak and mix it, watch, approve (real jobs) |
| 7 | `07-publish.mp4` | download, accounts, publishing queue, Approval Center |

## Record again

Never record the real studio: it would show private films and accounts. Use a separate empty one (here on port 8199) with its own
data folder and publishing switched off, then fill it with the sample film.

```powershell
docker run -d --name tufu-tutorial -p 127.0.0.1:8199:8090 -v "${PWD}/data-scratch/tutorial/data:/data" -v "${PWD}/data/models:/data/models:ro" -e DATA_DIR=/data -e WORKER_MODE=embedded -e AUTO_PUBLISH_ENABLED=false -e TELEGRAM_BOT_ENABLED=false -e EDGE_TTS_ENABLED=true -e OLLAMA_URL=http://127.0.0.1:9 -e VOXCPM_GPU_URL=http://127.0.0.1:9 -e WHISPER_MODEL=base -e WHISPER_ALLOW_DOWNLOAD=false tufu-reel-studio:local
.\.venv\Scripts\python.exe -X utf8 scripts/tutorials/seed.py http://127.0.0.1:8199
node scripts/tutorials/recorder.mjs all --base http://127.0.0.1:8199 --out data-scratch/tutorial/out
```

Rendering needs the Khmer font and runs in a container that sees the recordings as `/work`:

```powershell
docker run --rm -v "${PWD}/data-scratch/tutorial/out:/work" -v "${PWD}/scripts/tutorials:/t:ro" --entrypoint python tufu-reel-studio:local /t/render.py /work
docker run --rm -v "${PWD}/data-scratch/tutorial/out:/work" -v "${PWD}/scripts/tutorials:/t:ro" --entrypoint python tufu-reel-studio:local /t/render.py /work join
```

- `scripts/tutorials/tutorials.json` is the script: per step `say` (Khmer), `en` (English subtitle) and the `actions`. Targets are found by
  visible text, label or CSS, never by screen position. A changed text is spoken again; unchanged ones are reused.
- `seed.py` needs the sample files in `tests/sintel-review/` (not in git). Lesson 3 uploads `data-scratch/tutorial/Sintel-part.mp4`, 80 seconds
  cut from the same film.

## Limits

- The narration is the online Edge voice Sreymom. It needs internet.
- The Khmer wording passed the built-in rules only. The Gemini check was off (the studio was set to the local text AI), so a Khmer
  speaker should review it.
- The two characters of the sample use online stock voices. Designing voices with the local program is explained, not performed.
- Automatic translation with Gemini is shown, not run. Nothing is published.

Sample film: Sintel, © Blender Foundation, www.sintel.org, CC BY 3.0. The credit is shown in lessons 3, 5 and 6; keep it when sharing.
