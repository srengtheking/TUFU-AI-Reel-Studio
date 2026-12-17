# AI Anime Khmer Dubbing

This is a review workflow inside TUFU AI Reel Studio. It operates on library assets and produces new files. It never starts a model download or posts a video. Use recordings to work locally without an API key.

## Check dialogue before rendering

Open **Anime → Dialogue checks**. The first ten issue links jump to their dialogue rows. Check the character, Khmer text, voice and time range. Overlaps are warnings because two characters may intentionally speak together. A review copy supports up to 300 lines.

Confirm performance rights, select a local preset or explicitly enable online speech, then use **Preview voice**. Online speech sends the line to Edge. Recordings play directly. The duration shown compares the take with its time slot. A generated preview can differ from a fresh performance. Shorten the line or extend its end if the required speed exceeds 1.15×. The renderer measures each final take and stops before background separation if it cannot fit.

Listen for pronunciation, natural phrasing, emotion and similarity to the authorized reference. Timing checks cannot verify these qualities.

## Start on Windows

After the initial setup in SETUP_GUIDE.md, run from the repository root.

```powershell
docker compose up -d --build studio worker
curl.exe http://localhost:8090/api/health
```

For native development with dependencies already installed, use the following instead.

```powershell
Push-Location frontend
npm.cmd run build
Pop-Location
$env:WORKER_MODE = 'embedded'
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8090
```

Open http://localhost:8090/#/anime under AI Video Translator. Use the existing asset library for authorized MP4, MOV, MKV or WebM files. Browser playback depends on container and codec support. The episode page does not fetch URLs.

## Make a review copy

1. Name the episode, select the video and confirm processing rights. Inspect its tracks. Pick an audio track and import an embedded text subtitle track if available. Bitmap subtitles require external OCR. The worker extracts up to eight text tracks, at most 2 MB each.
2. Enter Khmer and a character name for each line. Alternatively, load the current Khmer draft for an uploaded video from Video Translator. Check its sentence boundaries against the original speakers. Importing replaces the editor contents. Only the current draft persists in the browser.
3. Choose a Khmer recording per line, a local VoxCPM2 preset or an Edge voice. See [voice checks](KHMER_VOICE_CLONING_QUALITY.md). Edge is unofficial and sends dialogue text online only with the checkbox enabled. The episode endpoint makes no Gemini requests. Translation in Video Translator is a separate action subject to its provider settings. Check API project access and billing before using it.
4. Choose an authorized, full-length music and effects mix aligned to zero, or select installed Demucs. Without either, the Khmer track is dialogue only. Demucs estimates one combined background in 30-second sections. Listen for seams, lost effects, singing and residual speech. No automatic residual dialogue score is available.
5. Set background gain. Reconfirm permission after edits. Render MP4 or MKV. If the selected source codecs cannot be copied into MP4, try MKV. No picture re-encoding fallback is used. For MP4, compare the preview to the source. Download MKV to switch tracks in a compatible player.
6. Review the whole episode and correct timing or recordings as needed. The mixer allows overlaps and rejects lines needing more than 1.15× speed. Each render creates a new job. Publishing review outputs is blocked.

## Use voices from the video itself

1. Choose the audio track and import timed dialogue. Confirm permission to process the video. Under **Voices from this video**, choose **Suggest speakers**. The worker uses the installed local ECAPA service when available. Otherwise it groups similar pitches. Groups are guesses within the current job. The same label in a different episode does not establish identity.
2. Fill unassigned characters, then check each line against the video. Correct names, timings and speaker changes. Use one name per character. Leave contaminated lines unassigned until you have the reference. A cue containing multiple voices can fool the detector. Cues shorter than one second and cues with overlapping timestamps are excluded.
3. Reconfirm processing rights after edits. Choose one character whose voice owner authorized cross-language dubbing. Record who authorized it, scope and date. If music is audible, select installed Demucs. Without Demucs the worker only filters noise. Prepare the sample. No separate audio upload is needed.
4. Listen to the sample. Reject it if another person, distortion or music is audible. Adjust the lines and prepare again. Saving creates a reusable Khmer VoxCPM2 preset and assigns it to matching lines, preserving uploaded performances. Changing character, video or track removes automatic links. Repeat individually for each authorized character. For other characters choose a designed preset or a recording.
5. Render to synthesize the actual Khmer dialogue. The speaker suggestions and reference preview do not run VoxCPM2. The preview is extracted source audio. Review references are retained locally as audio assets. Permission to create a reference never grants distribution rights.

The worker uses up to three seconds per cue for speaker grouping. Reference selection examines up to ten seconds per eligible cue and stops after about one minute of candidates per request. It keeps at most 30 seconds, checks the configured minimum (normally five seconds), and rejects weak, noisy or clipped samples. Review all results manually.

## ប្រើប្រាស់ជាភាសាខ្មែរ

ជ្រើសវីដេអូដែលអ្នកមានសិទ្ធិប្រើ ហើយបញ្ជាក់ការអនុញ្ញាត។ ជ្រើសខ្សែសំឡេងដើម និងទាញយកចំណងជើងរង។ បញ្ចូលឈ្មោះតួអង្គ កំណត់ពេលចាប់ផ្ដើម និងពេលបញ្ចប់ រួចសរសេរសន្ទនាជាភាសាខ្មែរ។ ជ្រើសសំឡេងថតសម្រាប់តួអង្គនីមួយៗ។ បន្ថែមភ្លេង និងសំឡេងបរិយាកាស រួចបង្កើតច្បាប់សម្រាប់ពិនិត្យ។ ស្ដាប់សំឡេងដើម និងសំឡេងខ្មែរឆ្លាស់គ្នា ដើម្បីពិនិត្យអារម្មណ៍ ការបញ្ចេញសំឡេង និងពេលវេលា។

## API and limits

POST `/api/assistant/anime/tracks` with `asset_id` and `authorized: true`. POST `/api/assistant/anime` with the fields in `app/assistant/anime.py`. Both return a job. Poll `/api/jobs/{id}` and use its downloads map. Outputs are in `data/jobs/<id>/out/` by default.

- review.mp4 or review.mkv contains the copied video, default Khmer AAC and copied selected original audio.
- original.m4a is an AAC listening copy. khmer.m4a contains the mix. khmer.srt and khmer.ass are sidecars. Complete source text also produces dual.srt.
- Limit of 300 lines per render. Speaker names and emotions are manual. The overlap report uses one-based chronological line numbers. The limiter uses the Sound Director ceiling. Listen for clipping after AAC encoding.
- Speaker suggestions require timed cues. Continuous diarization, cross-episode identification, scene translation direction, dedicated series glossary, native quality verdict, automatic repair, Telegram review and publishing are still pending. No full episode benchmark. Existing generic job retry may rerun the whole episode.

POST `/api/assistant/anime/voices` with `authorized`, `asset_id`, zero-based `audio_index` and `turns` containing start, end and speaker. The grouping result maps zero-based cue indices to speaker numbers. Add `character`, `consent: true`, a `statement` of at least 20 characters and optional `isolate` to prepare one reference. Review the resulting audio asset before saving it via `/api/voices/presets`. Use the preset ID on each matching line.

## Verification

Run `.\.venv\Scripts\python.exe -m pytest -q tests/test_anime.py` for the isolated FFmpeg tests. Test patterns and tones verify media handling only. The next acceptance test needs an authorized 30-second Japanese scene with two speakers, a native Khmer reviewer and authorized voice material. Measure time, peak RAM, CPU, VRAM, speech errors and synchronization before trying an entire episode.
