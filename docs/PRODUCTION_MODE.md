# Production Mode

Production Mode allows a whole film to be dubbed. It is off for every project. Only its owner turns it on, after listening to the test episodes.

## Turn it on

Open the project (Dubbing → project, or Episodes) and press **Turn on Production Mode**. The page asks whether you listened to the test episodes and accept their quality.
The API needs the same yes: `PUT /api/assistant/dubbing-projects/{id}/mode` with `{"production": true, "approved": true}`. Without `approved` it answers 403.

**Back to Development Mode** is always possible. Finished episodes stay.

A copy of a project starts in Development Mode again.

## What it does not change

- The daily schedule still needs its own start. A paused schedule stays paused.
- Gemini's free quota, your own daily limit and the waiting times stay as they are. Nothing is paid for.
- Every episode is a review copy. It cannot be published before rights and approval are recorded.
- Voices need the consent stored with them. No voice of an actor is copied without it.

## Before you turn it on

- A person who speaks Khmer listened to episodes 1 to 3. No automatic check can judge how natural the speech is.
- The lines marked for review were decided, above all uncertain speakers.
- The voices you like are locked, so nothing replaces them.
- Free disk space: reckon with about 400 MB for an episode of ten minutes (separated sound, takes, mixed scenes, the video). Every new version adds more; the test film with several versions of four episodes needed 4 GB.

## Troubleshooting

| What you see | Why | What to do |
|---|---|---|
| "Development Mode is on: only episodes 1 to 3 …" | The work lies behind the limit | Turn on Production Mode, or choose lines of the first episodes |
| The next episode does not start | Schedule paused, Development Mode, no quota, or the voice program is off | The reason stands on the card "Daily production" |
| `leaks` in the report | Separated voices and picture do not run together | Do not use the copy; delete nothing, render again and report it |
| A line has another pitch than its character | The voice program strayed | "Speak again" for that line in the Review center |
