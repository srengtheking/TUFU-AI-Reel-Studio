# AI Movie Khmer Dubbing

Called "AI Anime Khmer Dubbing" before 2026-12-25. Below, "Anime" means this page; its address stays `#/anime`.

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

After assigning speakers and reviewing the translation and authorized voices, turn on **Khmer dubbing quality** near the bottom of the dubbing page. This applies to the next render. Check the background selection as usual. Dialogue-only output omits music. Choose a supplied music and effects track or installed Demucs for background audio.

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

1. Name the episode, select the video and confirm processing rights. For a saved movie project this is asked once, see [Project permissions](PROJECT_PERMISSIONS.md). Inspect its tracks. Pick an audio track and import an embedded text subtitle track if available. Bitmap subtitles require external OCR. The worker extracts up to eight text tracks, at most 2 MB each.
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
- **Suggest speakers from the dialogue** (Gemini, asks first) helps with lines whose voice was unclear. Two models read the conversation separately; only when both name the same known character the line is proposed for that character. Confident voices are not questioned. **Use suggestion** moves the lines and they stay marked for review; lines where the voice and both models agree lose the mark. Measured on 379 lines of one drama labelled by hand: right speakers 84.7 % before and 90.5 % after, agreeing lines 98.6 % (142 of 144), moved lines 65 % (33 of 51).
- **Draft missing Khmer** (Gemini, asks first) sends at most 12 lines per request, never across a scene, with short story, character and glossary notes and up to four earlier Khmer lines. A line refused by the checks is written once more with the reason; the other lines stay. A failed batch is listed and the next scenes continue. Three failures in a row or a quota limit stop new requests. Run it again for the remaining lines.
- **Review the Khmer** (Gemini, asks first) compares the finished lines with their source, using another model than the translator. It lists wrong meaning, missing meaning, pronouns, names, tone and unnatural wording. For a line whose take is too long it proposes a shorter one. Nothing changes until you choose **Use correction**, and then only that line. The review can be wrong.
- **Names** get one Khmer spelling for the whole film. Suggestions go into the pronunciation list with **Use suggestion**; a spelling you saved is never replaced.
- **Time of a line**: the whole film is planned at once. A voice may begin up to 0.4 s early and run into the pause behind its line. When the same character goes on speaking (gap up to 0.5 s) the parts of one sentence are joined and may shift up to 0.9 s. Speed is 1.00, 1.05, 1.10 or 1.15×, never more. Two voices never run into each other. A take that still does not fit is reported and its text must become shorter; nothing is cut or left out. Subtitles follow the voice.
- **Shorten lines that are too long** (Gemini, asks first) writes up to five shorter versions of each line that does not fit. A second model checks meaning and wording, the versions are really spoken and measured, and one that fits is proposed. You accept each one. Lines without a good version are listed.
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
- **Songs and laughter**: separation removes them with the speech. Where nobody speaks for about a second or longer, the film keeps its own sound. **Music and effects** keep the level they have in the film and are not lowered under the voices; the background volume (0 to 1) is a share of that level. Speech without a Khmer line stays covered.
- **Three online lines at a time** are spoken beside the local voices. When Edge refuses requests, the app goes back to one.
- **Edge voices** may speak up to 20 % faster when that makes a line fit. An Edge request that hangs is stopped early and repeated.
- **Loudness**: with a separated background the Khmer track follows the loudness of the original film (at most 6 dB change, between -24 and -14 LUFS).
- **Saved quality reports** stay in the project after a job folder was cleaned up (last ten).

A new speaker analysis starts from the voices already linked to your characters, when it uses the same method (ECAPA or pitch). Recognised characters keep their name, ID and voice. Merged characters keep the detected voices of both. A split character has no voice profile of its own until the next analysis finds one. An interjection under one second between two turns of one speaker is proposed as that speaker's, with 50 percent, and stays in review.

### Recovery and local storage

Open **Processing and reports** to inspect the last 30 linked jobs. Pause takes effect at the next worker cancellation check. Wait for the queued hold before resuming. Retry a failed job to process its original inputs. After editing a line submit a fresh render to use the new inputs. Both paths can reuse completed scene mixes. Job checkpoints include the selected source transcript, local analysis windows, successful Anime translation batches, generated takes, background chunks, compatible speech checks and scene mixes. Some checks, final assembly and encoding run again. A failed in-flight chunk must be recomputed. A worker interruption has been simulated in isolated tests. A container kill and restart passed with a small generated film. A Docker Desktop restart with a real movie still requires verification.

Database migrations: 32 adds owner-scoped dubbing documents and checkpoints separately from screenplay projects, 33 adds the translation memory and the state of each take. For a saved project the job time limit counts from the last finished piece of work. The project routes are under `/api/assistant/dubbing-projects`. Back up the SQLite database together with library assets, presets, `data/jobs`, `data/dubbing` and `data/cache/translator` while workers are stopped. Treat the database and backups as private. They may contain voice features, text and character relationships. Project files remain until explicitly managed. A three-hour stereo float timeline uses about 4.15 GB, and scene caches and temporary exports require additional space. Check free space before rendering. The three-hour and 5,000-line bounds are input limits. They are not a real-time or feature-length quality guarantee.

Measured results and limits: [DUBBING_ACCEPTANCE.md](DUBBING_ACCEPTANCE.md).

## Review center

Open **Review center** in a saved project. It lists each line of the newest finished copy (film or episode) with one class:

| Class | Meaning |
|---|---|
| Passed automatic checks | sound, length and recognised words are as expected |
| Repaired | the same after a second take or a shorter text |
| Needs human review | recognition understood other words, the voice differs from its reference, or the spelling check objects |
| Unverified | nobody and nothing has compared the spoken words |
| Failed | silent, unreadable, too long or not spoken |

Each line also shows why the studio thinks this person speaks, how much later or earlier the Khmer ends than the speech, and on request both sounds on one time axis. **Who speaks** changes the character of this one line and remembers it; **Speak again** makes a new take of this line only.

Play the Khmer line and the original with 0.5 s around it, then accept or reject it with a note. The decision is saved for this voice and this text and ends when one of them changes. Automatic classes never count as acceptance. Speech recognition guesses at single words, so many short lines are listed without a real fault.

During a render an unclear line of at least about four syllables in a local voice is spoken once more with the same voice (at most 24 per copy). The new take is used only when recognition finds clearly more of the words.

## Movie to Episodes

Open **AI Video Translator → Movie to Episodes** (`#/episodes`).

1. Choose a dubbing project or any library video, a title and how to split: **Smart** (pauses, scene changes and dark pictures near the wanted length), **Fixed length**, **Manual** or **Whole film**.
2. Reading a film of three hours takes about 20 s outside Docker, longer inside. Afterwards other lengths are tried at once.
3. Confirm permission and choose the source: the original film (copied, not translated), a finished Khmer film (copied with both sound tracks and subtitles), or the project itself, one Khmer episode after the other. An episode starts only when every line in it has a fitting voice.
4. Watch, approve or reject each episode, move its end, join it with the next one, make it again. An episode whose two ends stay in place keeps its file, texts and review.
5. **Ask on Telegram** (optional, needs the paired bot) sends a card with title, description and the number of marked lines, with Approve and Reject. The video itself is never sent. A card about an older version decides nothing.
6. Download single files or everything as ZIP. Names are `Title_EP01.mp4`.

Facts: the picture is always copied, never encoded again, so an episode can only begin at a keyframe (every 3 to 4 s in the tested film). The end of one episode is the beginning of the next: nothing is missing or doubled. All episodes of a project use the same characters, voices, glossary, story notes and finished takes. Titles and descriptions are Gemini proposals from the dialogue of their episode and are sent only after you agree. A second model compares each text with the dialogue; statements the episode does not show are written once more and then noted at the text. Approving an episode publishes nothing.

Routes: `/api/assistant/episodes`. Database: migration 34 (episode plans) and 35 (line decisions).

### Daily production

A long film has more dialogue than Gemini's free daily limit allows. **Daily production** in an episode plan of a movie project makes some episodes a day by itself (default three).

1. The project needs its dialogue, speakers and a voice for each character. Plan the episodes from that project.
2. Choose episodes per day, start time, and most Gemini requests per day. Allow **Movie** and **Gemini** once under [Project permissions](PROJECT_PERMISSIONS.md). **Save settings**, then **Start**. Without a start time the day begins just after Google's reset (15:05 in Cambodia in winter, 14:05 in summer).
3. For each episode the worker writes the missing Khmer lines, lets a second model compare them with the original, prepares the voices, shortens lines that do not fit, renders, and checks the file: every picture, length, both sound tracks, no lost line. The result waits for your review. It is never published.

How it works:
- **Limit reached:** only texts wait. Voices, separation and rendering of translated episodes go on. Every answered batch is saved. Texts continue at the time Google named, or at the daily reset when it named none. A temporary error is tried again after 1, 2, 5, 15, 30 and 60 minutes, then the episode is shown as failed. **Try this episode again** starts it anew and keeps what is finished.
- **Your own limit** (default 800 a day) counts every request answered to any job of this studio, but it only stops the daily production. Google's own count can be higher; its refusal always wins.
- **Pause** holds the running steps, **Resume** continues them. **Stop** cancels them; finished lines, takes and episodes stay. **Process next episode** adds one episode to today.
- **What is left alone:** finished episodes, and every line that already has a text. A questioned line is marked for a person, not rewritten. Only a voice that is too long for its place gets shorter words, which the second model has compared with the original.
- **Voices off:** when VoxCPM2 does not run, texts go on and the voices wait.
- **Restart:** settings, queue, counters and job numbers are in SQLite (`episode_schedules`, `gemini_requests`, migration 36). After a restart the same jobs are found again; an episode is not made twice.
- A failed episode uses up its place of that day, so a common cause cannot spoil the whole film overnight.
- "Days left" is an estimate from the open episodes and the measured requests per line.

Routes: `GET/PUT /api/assistant/episodes/{id}/schedule`, `POST …/schedule/{start|pause|resume|stop|next|retry|revoice}`. Code: `app/assistant/production.py`, `app/gemini_quota.py`. Tests: `tests/test_production.py`.

## Who is who

Open **Who is who** in a saved project (`app/assistant/recognition.py`, `faces.py`, `who_speaks.py`, job `dub_people`).

1. The film is looked at 12.5 times a second. YuNet finds faces, SFace gives each one a vector, and faces that belong together become one person. The movement of the mouth is measured against the upper face, so a turning head does not count as speaking.
2. Every line gets its evidence: whose mouth moves, who is visible but silent, and whose voice it resembles (the saved ECAPA vectors). **A visible person is never simply taken for the speaker.** With nobody visible, or a silent face in a reaction shot, the voice and the conversation decide.
3. If you allow it, Gemini weighs the conversation with these results. It gets names and numbers, never a picture or a sound.
   Since V7 its answer is one more piece of evidence with a small weight (0.10). A larger weight made the result worse: a reader of the text alone is right less often than the voice.
4. The voice of every line is cut again from the separated dialogue with the present line times. The first analysis used subtitle times, so a one-word line was often mostly its neighbour.
5. The result is a proposal. A line is called certain only when the measurement and the conversation name the same person and the measurement has a clear lead.

Name the faces first (**Who is who** shows up to three pictures of each) and recognise again; this helps most. "Nobody" is for hands, animals and strangers. Names, and lines you confirm in the review center, are kept for every later analysis and episode and always win. Lines already settled in one part teach the voices for the next part. Every two minutes of film are saved, so a stopped analysis goes on where it was.

**Models.** Both come from the OpenCV Zoo and are not installed by the studio: `data/models/faces/yunet.onnx` (0.2 MB, MIT) and `data/models/faces/sface.onnx` (39 MB, Apache-2.0). Without them the button says so. Face vectors and pictures are biometric data: they stay in `data/` and in the project database, and are used for this film only.

**Accuracy**: see "Characters by face, voice and conversation" in DUBBING_ACCEPTANCE.md. 95 % is not reached on film parts the method has not seen, so uncertain lines need a person.

## Exact speech times

A translated subtitle often starts early and stays too long. Some films also carry the original-language subtitle in the picture, and it stands there just while somebody speaks. Under **Who is who > Exact speech times** give the band of that one line in percent of the picture height, press **Look first**, then **Move the lines** (`speech_times.py`, job `dub_times`). A line is cut at a pause only when its Khmer has one sentence for each spoken part. Edges are then moved to the voice itself (up to 0.35 s at the start, 0.45 s at the end). Places with speech but no line are listed; **Also add empty lines** makes a line of those that have a readable translation, marked for checking, without Khmer text and with a guessed speaker. Moved lines must be spoken again.

This is **timing with the picture unchanged** (mode A): Khmer begins and ends with the speech, and pauses stay pauses. It cannot make mouth shapes match Khmer sounds.

**Changing the mouths (mode B)** is not part of film dubbing here. It would alter the faces of real actors, which needs their permission, and the only model that fits 4 GB (MuseTalk) handles one front-facing person for ten seconds. The existing preview for your own clips is described in VIDEO_MODEL_COMPATIBILITY.md.

## Character voices
**AI Video Translator > Character voices** gives each character of a film project one lasting voice. It belongs to the project, so every episode of every day uses the same one.

1. Choose the film and confirm its [project permissions](PROJECT_PERMISSIONS.md) once. **Design voices** makes three versions for everyone who has a stock voice or none. **Design three new voices** does it for one character.
2. Listen to the original line, the voice and the Khmer line. **Use this voice** takes a version over. You can also describe a voice yourself, take a saved voice, or take a voice cloned with a recorded permission. A stock voice (Edge, online) speaks only when somebody chose it here or in the editor.
3. **Lock voice** protects it: casting, saving an old page or another choice is refused until it is unlocked.
4. **Speak only this character again** repeats only the missing or changed lines of that character.

How a voice is designed (`app/assistant/voice_cast.py`): the pitch, pace, loudness and liveliness measured in the original lines, plus age, person and temper **from your notes**, become an English description. VoxCPM2 speaks one Khmer sentence with it. That recording is the voice for all lines. No actor's recording goes into it. Without a note, the description names only the register ("feminine voice"), never a sex or age.

The proposed version is clear to speech recognition, at most 5 semitones from the original pitch, not in the register of the other sex (a man above 175 Hz, a woman below 165 Hz, measured in the finished voice), and least like the voices already cast. If none passes, nobody is cast and you choose. "Hard to tell apart" lists pairs with a likeness of 0.75 or more (ECAPA cosine); two characters with the same stock voice are listed too.

**Who speaks each line** shows provider, model, voice, state, and whether the newest finished copy has the present voice.

Emotion: neutral, happy, sad, angry, fearful, surprised, disgusted, calm, excited, plus whispering, shouting, crying, laughing, breathy, hesitant, fighting, tender, sarcastic, exhausted. **VoxCPM2 hardly follows them.** In a test with five real lines each, angry, sad and whispered lines of a deep voice did not differ measurably; a high voice changed a little and became less like itself (likeness 0.67 without a feeling, 0.60 sad, 0.48 angry). The editor says so. Loudness follows the actor in the mix; for a strong feeling record the line. Edge follows only the speed.

Checks of the sound (`app/assistant/take_check.py`): distorted, flat (machine-like) and very fast. A distorted or flat local take is made a second time and the better one is used. The limits come from takes of one film; they are hints. A wrong emotion is not detected: the installed emotion model learned from acted English.

With daily production: a new character without a voice is cast once by itself. **Speak finished episodes again with the new voices** remakes finished episodes whose voices changed. Texts stay, the old file stays until the new one is finished, and it does not count as one of today's episodes.

Routes: `GET/POST /api/assistant/dubbing-projects/{id}/cast`, `PUT …/cast/{character}`, `GET …/cast/lines`, `…/cast/{character}/voice.wav`, `…/cast/original/{line}.mp3`, `POST …/schedule/revoice`. Tests: `tests/test_voice_cast.py`, `frontend/tests/e2e/voicecast.spec.mjs`.

## Acting, room and loudness

- **Suggest the acting** sends the dialogue with character names, short story notes and measured loudness and pace to Gemini, no sound and no picture. It proposes emotion, strength, style and pace for every line. A delivery you set yourself stays.
  The local voice program understands these only as a written description. Its strength cannot be guaranteed, so listen.
- Each Khmer line follows the loudness of the original line (at most 4 dB louder or 6 dB softer) and gets a small amount of the room measured in its scene. Without clear evidence it stays dry.
- Breath and the quiet of the room between the words come back from the film. The finished track is then searched for words of the original actors (`sound` in the report).
- When an actor waits inside a line, the Khmer sentence waits too: its own longest pause is made longer, by at most 0.6 s and never beyond 1.2 s (`scene_voice.pauses` in the report). A sentence without a pause stays as it is.
- A take that sits 5.5 semitones or more away from the character's own pitch (8 with a strong feeling) is flagged `unsteady` and spoken again, up to three takes. Very short lines cannot be measured and are not judged.
- **Character voices** shows a portrait, the permission of a copied voice and **Find clean original speech**: the cleanest original lines without music, ranked. They are for listening. Nothing is copied, and no voice preset is made from them.
- Tone of the scene: every line is compared with the usual sound of the same person. What most lines of a scene share (duller, thinner) is taken over by 60 %, at most 4 dB. A line that is quieter **and** duller in a room that answers is placed further away.
- Left and right follow the film only when the original voice really stands 1.5 dB or more to one side. Many dramas keep all speech in the centre; then nothing happens.
- The music gives way only under lines that it would cover, by at most 3 dB with soft edges. Usually it does not move at all.
- A telephone is assumed only when two lines of one person in one scene lack both ends of the voice. Single words look like that by chance.
- After mixing, holes in the background and words of the actors are repaired at their place, and the mix is kept only when it has fewer faults and no new ones.

## Doubtful lines are spoken again
After the usual takes, the check looks at every line from six sides (`take_score.py`): distorted or flat, likeness to its own voice, pitch, words understood, end of the line, speed. Up to 70 doubtful lines of a copy get two more takes: one without the asked feeling, one with another start value or another way of asking. A new take replaces the old one only when it is clearly better altogether **and worse on no side**, and no neighbour suffers. Otherwise the old take stays. The report names both numbers.

- **A take you accept stays.** The review center keeps exactly the take you heard. No measurement replaces it, and the same short words of the same character (up to six syllables) use it again. "Speak again" asks for a new one; "reject" removes it.
- **Own pronunciation of a character**: under **Characters** write one word per line, `written = spoken`. It comes before the list of the film and the dictionary of the studio.
- Very short lines of a deep voice are spoken behind a sentence that is cut off again. Alone they started at a random pitch.

## Lines that stop too early or too late
**Match the length to the lips** asks Gemini for fuller or shorter versions of the lines that end more than half a second before or after the actor, speaks them and proposes one that ends with the actor. A fuller version is refused when it is much longer (over 1.35 times the syllables) or adds words such as "very" or "really". When a line has no place at all because its neighbours take too long, the neighbours are asked for shorter versions.

**Read every proposal.** In Episodes 1 to 3, 5 of about 38 proposals that the second model had passed changed the meaning: "for illegal profit" lost the profit, "allergic to seafood" became "cannot eat seafood", "I have something to do" gained "at the office".

## Shorter texts for long lines
Gemini writes several shorter versions, the second model judges them and the studio speaks them to see which one fits. The second model must also name what a version no longer says. A complete version is always preferred. A version that loses something shows what it loses, and the daily production never applies it by itself. The second model overlooks losses, so a version that keeps less than 70 % of the syllables counts as one too. (Until 2026-12-24 that answer was ignored: "Head back to the office first" became "go back first".)

## Caption cover, Khmer captions and logo
**Movie to Episodes > Caption cover, Khmer captions and logo** makes an extra copy of a finished episode. Everything is off until it is turned on.

1. Choose the episode. Turn on **Remove original on-screen text** and drag the rectangle over the original caption. It covers that area during the whole episode; the picture behind it is not restored. Do not cover the logo or name of the film's owner.
2. Turn on **Show Khmer captions in the picture**. The text and times come from the episode's `khmer.srt`. On a covered area the captions stand in its middle. Words of two people who speak at once are shown together.
3. Choose a logo image, a corner and a size. A transparent PNG stays transparent.
4. **Try 20 seconds** first, from the first spoken line. Then **Make the full copy**: `<name>_KH.mp4`, also part of the ZIP.

The episode file and the film are only read. The copy keeps both sound tracks unchanged and the number of pictures is checked; the picture itself is encoded again. A copy disappears from the page when the episode is made again. Development Mode also stops these copies after the third episode, and copies cannot be published from Studio. These options do not remove copyright.

API: `POST /api/assistant/episodes/{id}/look` (`look`, `parts`, `sample`, `authorized`), job kind `episode_look`, code `app/assistant/episode_look.py`.

## Subtitles in the picture
**Subtitles for the analysis** (under the video) takes an SRT or VTT file, or reads English subtitles that are part of the picture. Enter where the text begins and ends (percent from the top), press **Read from the picture**, take over the lines and correct them: the reader makes mistakes ("Hels" for "He's"). The analysis then uses these lines instead of listening for words.
- The text reader is part of Windows, so nothing is downloaded and nothing leaves the PC. It runs through `scripts\host-helper.ps1`; restart the studio once so that the helper knows this task. Other languages need their own text reader in Windows and are not offered yet.
- Measured: 130 s of a drama in 9 to 17 s. Routes: `/api/assistant/picture-text/{asset}`.

## Texts beside a render
The worker has a second, light lane (`WORKER_TEXT_LANE=true`): story notes, Khmer lines, film review, speaker suggestions and episode texts only wait for Gemini, so they no longer wait for a running render. Everything that needs a local model stays in the main lane, one after the other.

## Recovery check
`powershell -ExecutionPolicy Bypass -File scripts\dubbing_restart_check.ps1` kills and restarts an isolated container while it dubs a small test film. It uses no network, no ports and nothing from `data/`, and removes only its own container. The voice is a tone, so it proves recovery, not speech quality.
