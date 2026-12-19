# AI Anime Khmer Dubbing

This is a review workflow inside TUFU AI Reel Studio. It operates on library assets and produces new files. It never starts a model download or posts a video. Use recordings to work locally without an API key.

## Start from a link

Choose **Paste video link**, paste the public video URL, confirm reuse permission and select **Import video**. Studio downloads a local copy into the media library or reuses an existing import. Preview it and select **Use this** to change the episode video. Closing the dialog leaves the editor unchanged. A queued download continues in the background.

Direct video links, publicly shared Google Drive files and supported public platform links use the same [import rules](../URL_IMPORT.md) as Automatic Reels. Private, sign-in-only and protected videos require an authorized local copy. Voice cloning still requires separate permission.

## Fill the dialogue automatically

Select a video or import a link, confirm processing permission and click **Auto-detect & draft Khmer**. Confirm the text disclosure for Gemini. **Detect locally only** skips Gemini. Studio prefers a matching embedded text subtitle track, then falls back to local Whisper. Use the transcription checkbox to ignore subtitles. Choose the audio track under the track inspection controls for a multilingual file. The editor supports up to 1,000 cues and two hours per job.

The worker fills start, end, original, speaker, default voice and available emotion estimates. It processes Khmer drafts in batches of up to 12. If Gemini is unavailable, the source lines remain editable. Use the blank-line translation button to retry. S1 and S2 denote estimated speaker groups, not character identities. A question mark marks a line without a reliable assignment. Listening, rendering, online speech and authorized cloning remain separate actions.

## Check dialogue before rendering

Open **Anime → Dialogue checks**. The first ten issue links jump to their dialogue rows. Check the character, Khmer text, voice and time range. Overlaps are warnings because two characters may intentionally speak together. A review copy supports up to 1,000 lines.

Confirm performance rights, select a local preset or explicitly enable online speech, then use **Preview voice**. Online speech sends the line to Edge. Recordings play directly. The duration shown compares the take with its time slot. A generated preview can differ from a fresh performance. Shorten the line or extend its end if the required speed exceeds 1.15×. The renderer measures each final take and stops before background separation if it cannot fit.

Listen for pronunciation, natural phrasing, emotion and similarity to the authorized reference. Timing checks cannot verify these qualities.

## Review one performance

1. Select a video and the correct audio track. Set the character and cue times. Confirm processing permission, then use **Listen to original** to hear up to 30 seconds of that track.
2. For a clear solo line of 1–30 seconds, choose **Estimate emotion**. A supported suggestion can be applied to the line. Listen first, especially where music or multiple voices are present. The optional IEMOCAP model learned from acted English. Its output is an estimate and can be unavailable. An emotion hint guides Gemini and VoxCPM2. It does not change a supplied recording.
3. Choose an authorized cloned preset, confirm rights again after editing, then use **Compare clone** under the original player. Play the original and Khmer preview in turn. When the local ECAPA model is available, Studio also shows the cosine between their speaker embeddings. This is a relative measure, never an identity check or a percentage. The comparison uses the selected track including any music. These actions do not create a new voice preset.
4. Add pronouns, relationships and register under **Character notes**. Notes are saved in this browser's episode draft, keyed by character name. They clear when switching to another video. Only notes for the requested speakers accompany the Gemini dialogue request.
5. Use **Suggest shorter Khmer** for a generated line. Preview first to include measured timing. Review the proposal against the source, then choose **Use shorter line** or **Keep current line**. Preview the accepted wording again because character count cannot establish speech duration. Gemini receives the confirmed text and context without video or audio.

## Check an episode automatically

After assigning speakers and reviewing the translation and authorized voices, turn on **Khmer dubbing quality** near the bottom of the Anime page. This applies to the next render. Check the background selection as usual. Dialogue-only output omits music. Choose a supplied music and effects track or installed Demucs for background audio.

* For non-overlapping 1–30 second preset lines, Studio can suggest the source emotion for this render when the emotion field is blank. A manually entered direction wins. A cloned voice needs its own consent-bearing preset. The original track can contain music and other speakers.
* Generated takes get one additional attempt for a synthesis or decoding failure, near silence, a required speed over 1.15× or an ECAPA cosine below 0.25. This threshold is a retry heuristic. It has not been validated for cross-language identity. Among usable takes, the renderer prefers higher measured similarity. Recordings are never regenerated. Edge can receive another request only when online speech was enabled.
* The separate Gemini option allows up to three shortening requests per job for overlong generated lines. Gemini receives the disclosed text and timing data. Only shorter candidates that pass the text checks and preserve digit groups are eligible. The selected wording goes into the review subtitles and speech. The original editor draft stays intact.
* When local Whisper is ready, it listens to selected takes up to 30 seconds with vocabulary prompts and dictionary corrections disabled. Studio compares the transcript with expected spoken text after removing spaces and punctuation. A sequence match below 0.70 is flagged for listening. Recognition errors can cause false alarms. No model download is requested.

Open **quality.json** or expand lines under the completed job. The report uses editor line numbers and lists retry results, selected wording, spoken forms and available measurements. Missing checks do not count as approval. If silence, unreadable audio, synthesis failure or an overlong line remains, the job returns a report only with `rendered: false`. Correct those lines before rendering again. Successful videos remain review-only.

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
- Limit of 1,000 lines per render. Speaker names and emotions are manual. The overlap report uses one-based chronological line numbers. The limiter uses the Sound Director ceiling. Listen for clipping after AAC encoding.
- Speaker suggestions require timed cues. Continuous diarization, cross-episode identification, scene translation direction, dedicated series glossary, native quality verdict, automatic repair, Telegram review and publishing are still pending. No full episode benchmark. Existing generic job retry may rerun the whole episode.

POST `/api/assistant/anime/voices` with `authorized`, `asset_id`, zero-based `audio_index` and `turns` containing start, end and speaker. The grouping result maps zero-based cue indices to speaker numbers. Add `character`, `consent: true`, a `statement` of at least 20 characters and optional `isolate` to prepare one reference. Review the resulting audio asset before saving it via `/api/voices/presets`. Use the preset ID on each matching line.

## Verification

Run `.\.venv\Scripts\python.exe -m pytest -q tests/test_anime.py` for the isolated FFmpeg tests. Test patterns and tones verify media handling only. The next acceptance test needs an authorized 30-second Japanese scene with two speakers, a native Khmer reviewer and authorized voice material. Measure time, peak RAM, CPU, VRAM, speech errors and synchronization before trying an entire episode.
