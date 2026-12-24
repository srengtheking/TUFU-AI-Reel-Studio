# Development Mode

Development Mode is on for every movie project until its owner turns it off. It keeps the dubbing work small while the quality is still being judged.

## What it holds back

- Translation, the Khmer review, voices, shorter texts and renders stop after episode 3 of the newest episode plan, and never go further than 35 minutes into the film.
- The daily schedule stops in front of episode 4 and says so on the page. It does not skip or lose anything.
- The check stands inside the jobs (`app/assistant/devmode.py`), so a job queued earlier, a schedule or a restart is held back too.
- A render of a whole film without episodes is refused when the film is longer than 35 minutes.

Speaker analysis, faces and speech times are not limited: they read the film once and change no text and no voice.

## How to work in it

1. Speak and render single scenes first (Dubbing → scene board → **Speak** for one scene).
2. Then one episode of about ten minutes.
3. Then episodes 1 to 3 as the last check.

Finished takes and accepted translations are used again. A line is spoken again only when its text, voice, acting or time changed.

## Checks after a render

`quality.json`, shown under **Khmer dubbing quality**, contains for every line the voice program that really made it, its pitch beside the pitch of the character's voice, the words Whisper heard and a class.

| Class in the report | Meaning |
|---|---|
| passed | No automatic check found a problem. This is not an approval. |
| repaired | A second take or a shorter text was used. |
| unverified | A measurement was not possible, mostly because the line is very short. |
| review | A person must listen. |
| failed | Must be repaired: silent, broken or too long. |

`sound` in the same report describes the finished track, in seconds of the episode:

- `leaks`: words of the original actors are still audible. Must be empty.
- `quieter`: sound of the film is missing although nobody speaks.
- `unspoken`: the original speaks and no Khmer replaces it.

## Leave it

See [PRODUCTION_MODE.md](PRODUCTION_MODE.md).
