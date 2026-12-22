# AI Anime Khmer Dubbing

This is a review workflow inside TUFU AI Reel Studio. It operates on library assets and produces new files. It never starts a model download or posts a video. Use recordings to work locally without an API key.

## Start from a link

Choose **Paste video link**, paste the public video URL, confirm reuse permission and select **Import video**. Studio downloads a local copy into the media library or reuses an existing import. Preview it and select **Use this** to change the episode video. Closing the dialog leaves the editor unchanged. A queued download continues in the background.

Direct video links, publicly shared Google Drive files and supported public platform links use the same [import rules](../URL_IMPORT.md) as Automatic Reels. Private, sign-in-only and protected videos require an authorized local copy. Voice cloning still requires separate permission.

## Fill the dialogue automatically

Select a video or import a link, confirm processing permission and click **Auto-detect & draft Khmer**. Confirm the text disclosure for Gemini. **Detect locally only** skips Gemini. Studio prefers a matching embedded text subtitle track, then falls back to local Whisper. Use the transcription checkbox to ignore subtitles. Choose the audio track under the track inspection controls for a multilingual file. The editor supports up to 5,000 cues and three hours per job.

The worker fills start, end, original, speaker, default voice and available emotion estimates. It processes Khmer drafts in batches of up to 12. If Gemini is unavailable, the source lines remain editable. Use the blank-line translation button to retry. S1 and S2 denote estimated speaker groups, not character identities. A question mark marks a line without a reliable assignment. Listening, rendering, online speech and authorized cloning remain separate actions.

## Check dialogue before rendering

Open **Anime → Dialogue checks**. The first ten issue links jump to their dialogue rows. Check the character, Khmer text, voice and time range. Overlaps are warnings because two characters may intentionally speak together. A review copy supports up to 5,000 lines.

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

* For non-overlapping 1–30 second preset lines, Studio can suggest the source emotion for this render when the emotion field is blank. A manually entered direction wins. A cloned voice needs its own consent-bearing preset. Likeness is measured against that voice reference, not against the actor in the film. The original track can contain music and other speakers.
* Generated takes get one additional attempt for a synthesis or decoding failure, near silence, a required speed over 1.15× or an ECAPA cosine below 0.25. This threshold is a retry heuristic. It has not been validated for cross-language identity. Among usable takes, the renderer prefers higher measured similarity. Recordings are never regenerated. Edge can receive another request only when online speech was enabled.
* The separate Gemini option allows up to three shortening requests per job for overlong generated lines. Gemini receives the disclosed text and timing data. Only shorter candidates that pass the text checks and preserve digit groups are eligible. The selected wording goes into the review subtitles and speech. The original editor draft stays intact.
* When local Whisper is ready, it listens to selected takes up to 30 seconds with vocabulary prompts and dictionary corrections disabled. Studio compares the transcript with expected spoken text after removing spaces and punctuation. A sequence match below 0.70 is flagged for listening. Recognition errors can cause false alarms. No model download is requested.

Open **quality.json** or expand lines under the completed job. The report uses editor line numbers and lists retry results, selected wording, spoken forms and available measurements. **Speech without a Khmer line** lists places where the analysis heard speech and no line covers it. Missing checks do not count as approval. If silence, unreadable audio, synthesis failure or an overlong line remains, the job returns a report only with `rendered: false`. Correct those lines before rendering again. Successful videos remain review-only.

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
- Limit of 5,000 lines per render. Speaker names and emotions are manual. The overlap report uses one-based chronological line numbers. The limiter uses the Sound Director ceiling. Listen for clipping after AAC encoding.
- Speaker suggestions require timed cues. Continuous diarization, cross-episode identification, scene translation direction, dedicated series glossary, native quality verdict, automatic repair, Telegram review and publishing are still pending. No full episode benchmark. Existing generic job retry may rerun the whole episode.

POST `/api/assistant/anime/voices` with `authorized`, `asset_id`, zero-based `audio_index` and `turns` containing start, end and speaker. The grouping result maps zero-based cue indices to speaker numbers. Add `character`, `consent: true`, a `statement` of at least 20 characters and optional `isolate` to prepare one reference. Review the resulting audio asset before saving it via `/api/voices/presets`. Use the preset ID on each matching line.

## Verification

Run `.\.venv\Scripts\python.exe -m pytest -q tests/test_anime.py` for the isolated FFmpeg tests. Test patterns and tones verify media handling only. The next acceptance test needs an authorized 30-second Japanese scene with two speakers, a native Khmer reviewer and authorized voice material. Measure time, peak RAM, CPU, VRAM, speech errors and synchronization before trying an entire episode.

## Movie dubbing V2 preview

Detection leaves voices unassigned. Verify speaker groups before casting. Pitch grouping is approximate and does not identify people. The character selector applies a voice to matching lines while keeping recordings and source-linked presets. Check each exception before export. Audio is mixed in groups of up to 20 lines with one-second stereo float blocks. Budget about 4.15 GB for the dialogue timeline alone at three hours plus intermediate files, separation, source and export space.

In Translator review, enter the same speaker name on related lines and select a voice to update matching lines. Blank names allow a single-line override. A line that still exceeds its slot after fitting blocks export. Edit the text or timing before retrying. A saved clone still requires recorded permission. These limits describe input validation, not a tested movie-length guarantee.

A scene group begins after a silence of at least two seconds, a 30-second span between cue starts or 20 lines. These are processing boundaries. Audio may overlap across groups. For an unsaved Anime job, the worker stores generated takes under the private job directory using the line position, resolved voice settings and text. A requeued job can reuse completed readable takes after normal permission checks. Successful movie export removes the take cache. A failed job can retain takes until job cleanup. For saved movie jobs, use the project controls described below.

The default worker deadline is 3,600 seconds. Check available storage and JOB_TIMEOUT_S before trying a long render. Local tests covered 30-second and five-minute tone tracks. Movie-length performance and Khmer delivery still need real review.

## Saved projects

1. In Anime or Translator select a library video. In Anime choose the audio track before saving. Give the movie a name and select **Save project**. To work on another version use **Save a copy**. A copy has separate processing records.
2. Save before switching editors. Choose **Saved movies** and **Open** to restore a document. Anime accepts Khmer projects. Other target languages open in Translator. Saving an old revision returns a conflict. Save a copy to retain your edits before reopening the newer version.
3. In Anime select **Detect locally only** for a local draft. A saved project uses one speaker registry for the analysis pass. The worker reads one minute of mono audio at a time and looks for activity and potential speaker changes independently of subtitle times. Rebuild the optional local voice cleaner for ECAPA feature support. Use an already installed speaker model. Without one the fallback estimates pitch. Detection can miss a quiet voice or group music with speech. The displayed similarity score is an estimate. Pitch scores are capped below 50 percent. A new group has no prior match and starts at zero.
4. Inspect **Check speaker changes** on each disputed line. The display includes proposed time spans, signal level, pitch where measured, energy peaks and pauses. These are acoustic estimates. A subtitle containing several speakers keeps its original text and a list of proposed turns. Overlapping subtitle intervals require review. The analyzer cannot isolate two voices talking at the same time, establish identity from a face or reliably distinguish crying, laughter and breathing. For a mid-line change enter the time in **Character registry**, split the interval and move the words into the appropriate line. Assign a speaker to each line.
5. **Character registry** supports renaming, moving one dialogue line, splitting a new character out of a group and merging a whole character. A merge removes source voice overrides from the moved lines. Recordings remain attached. Check the result before saving. Separate permission is required for any reference voice. A saved project points to a voice preset. The worker checks that preset again before reusing a take. Speaker analysis never creates a consent record.
6. In **Story and pronunciation** enter the plot, tone, genre, scene summaries and readings. In the registry enter relationships, Khmer pronouns, personality and delivery. Save before requesting dialogue. With explicit sharing enabled, Anime sends at most 12 source lines, relevant character details and a bounded excerpt of story, glossary and recent dialogue to the existing Gemini review pipeline. The first Translator draft uses its own prompts with nearby lines. Use the scene list to draft with the story memory. No background request sends your entire project to a model. Project pronunciation entries affect Khmer synthesis and Anime preview. Captions retain their written spelling.
7. Choose **New take on next render** or **New character takes on next render** to increment a generation number. Save and render again. The worker skips unchanged takes when the matching files are available. A voice design or an authorized VoxCPM2 preset can use delivery instructions. Edge uses voice and speed controls. Recordings play as supplied, with fit limits when mixing. Always listen to a sample before a long run.

### Scenes, direction and voices

Open **Scenes, dialogue and voices** in either editor (Khmer projects). The table describes the last saved version. Each action saves first.

- **Draft story notes** (Gemini, asks first) reads the source dialogue once, in parts of about 9,000 characters. Only a short recap goes from one part to the next. The result is a proposal for plot, genre, tone, scene summaries and character notes. It fills empty fields only.
- **Draft missing Khmer** (Gemini, asks first) sends at most 12 lines per request, never across a scene, with short story, character and glossary notes and up to four earlier Khmer lines. A line refused by the checks is written once more with the reason; the other lines stay. A failed batch is listed and the next scenes continue. Three failures in a row or a quota limit stop new requests. Run it again for the remaining lines.
- **Review the Khmer** (Gemini, asks first) compares the finished lines with their source, using another model than the translator. It lists wrong meaning, missing meaning, pronouns, names, tone and unnatural wording. For a line whose take is too long it proposes a shorter one. Nothing changes until you choose **Use correction**, and then only that line. The review can be wrong.
- **Names** get one Khmer spelling for the whole film. Suggestions go into the pronunciation list with **Use suggestion**; a spelling you saved is never replaced.
- **Time of a line**: speech may run up to 0.5 s into the pause behind a line, and a single word gets up to 1.5 s when the pause is long enough. It never runs into the next line. Silence around a take is cut and all generated voices get one speech level.
- **Designed voices** speak one sentence once. All lines are made from that recording, so the character stays one person.
- **Translation memory** keeps one Khmer text per character and source line. Text you saved replaces a machine draft. A line of at least four words (or 24 characters) is reused for the same character. Short answers are only shown to Gemini as an earlier wording, because their meaning depends on the scene.
- **Create missing voices** speaks missing or changed lines scene by scene. A line that fails or needs more than 1.15x is marked and the film continues. **Retry failed lines** repeats only those. Five synthesis errors in a row stop the job. Anime and Translator renders use the same takes.
- **Character voice** and **Listen to this voice** speak a real line of that character. A clone without recorded permission cannot be selected, and permission is read again for every take.
- **Line emotion**, intensity, manner and pace: VoxCPM2 receives them as a description. It has no pitch, pause or breath parameter, so the result can differ from the request. Edge uses pace only. Recordings use none. The editor names the settings a voice cannot use. **Suggest from the original** compares loudness and pace with the same character's median and reads notes such as [sobbing]. Crying and laughing are only suggested from such notes.
- **Two voices in one heard line** are split between two clauses only when both voices are clear and different. Doubtful lines stay whole and are marked for you.
- **Invented text**: Whisper sometimes writes video credits or repeats itself where nobody speaks. Such lines are left out. Chinese is transcribed with a hint for simplified characters and punctuation.
- **Names in Latin letters** are refused in a Khmer line and written once more. Abbreviations such as CEO may stay.
- **Sums of money and other amounts from 1,000** are compared with the source, because "30K" easily becomes ៣០ ម៉ឺន (ten times too much). A clear difference is refused, never reused from the translation memory, and reported by the film review. Vague amounts ("tens of millions") are not checked.
- **Read the corrections of the film review.** Some of them are wrong themselves, for example the male លោក for a woman. Accept them one by one.
- **Songs and laughter**: separation removes them with the speech. Where nobody speaks for 3 s or longer, the film keeps its own sound. Speech without a Khmer line stays covered.
- **Three online lines at a time** are spoken beside the local voices. When Edge refuses requests, the app goes back to one.
- **Edge voices** may speak up to 20 % faster when that makes a line fit. An Edge request that hangs is stopped early and repeated.
- **Loudness**: with a separated background the Khmer track follows the loudness of the original film (at most 6 dB change, between -24 and -14 LUFS).
- **Saved quality reports** stay in the project after a job folder was cleaned up (last ten).

A new speaker analysis starts from the voices already linked to your characters, when it uses the same method (ECAPA or pitch). Recognised characters keep their name, ID and voice. Merged characters keep the detected voices of both. A split character has no voice profile of its own until the next analysis finds one. An interjection under one second between two turns of one speaker is proposed as that speaker's, with 50 percent, and stays in review.

### Recovery and local storage

Open **Processing and reports** to inspect the last 30 linked jobs. Pause takes effect at the next worker cancellation check. Wait for the queued hold before resuming. Retry a failed job to process its original inputs. After editing a line submit a fresh render to use the new inputs. Both paths can reuse completed scene mixes. Job checkpoints include the selected source transcript, local analysis windows, successful Anime translation batches, generated takes, background chunks, compatible speech checks and scene mixes. Some checks, final assembly and encoding run again. A failed in-flight chunk must be recomputed. A worker interruption has been simulated in isolated tests. A container kill and restart passed with a small generated film. A Docker Desktop restart with a real movie still requires verification.

Database migration 32 adds owner-scoped dubbing documents and checkpoints separately from screenplay projects. Migration 33 adds the translation memory and the state of each take. For a saved project the job time limit counts from the last finished piece of work. The project routes are under `/api/assistant/dubbing-projects`. Back up the SQLite database together with library assets, presets, `data/jobs`, `data/dubbing` and `data/cache/translator` while workers are stopped. Treat the database and backups as private. They may contain voice features, text and character relationships. Project files remain until explicitly managed. A three-hour stereo float timeline uses about 4.15 GB, and scene caches and temporary exports require additional space. Check free space before rendering. The three-hour and 5,000-line bounds are input limits. They are not a real-time or feature-length quality guarantee.

Measured results and limits: [DUBBING_ACCEPTANCE.md](DUBBING_ACCEPTANCE.md).

## Recovery check
`powershell -ExecutionPolicy Bypass -File scripts\dubbing_restart_check.ps1` kills and restarts an isolated container while it dubs a small test film. It uses no network, no ports and nothing from `data/`, and removes only its own container. The voice is a tone, so it proves recovery, not speech quality.
