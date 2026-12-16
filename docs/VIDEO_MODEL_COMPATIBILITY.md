# Video and lip-sync models on this computer

RTX 2050 with 4 GB VRAM, 15.7 GB RAM. Sizes come from the model listings on 2026-12-16. Only Wan 2.1 1.3B text-to-video is installed and measured;
**nothing else below was downloaded or run**. "Expected" is an estimate, not a result.

## Image-to-video (the same face in every shot)

Text-to-video cannot hold a person's identity. The same description gives a similar person, not the same one. A real reference needs another model:

| Model | Extra download | Licence | Expected on 4 GB | Verdict |
|---|---|---|---|---|
| **Wan 2.1 VACE 1.3B** (fp16) | **4.3 GB** (text encoder and VAE are already here) | Apache-2.0 | Same size as the installed model. A 5 s shot probably takes longer than today's 15 to 17 min, because the reference adds work | **Best candidate** |
| Wan 2.1 Fun InP 1.3B | 3.1 + 1.3 GB | Apache-2.0 | Same class; start and end picture only | Second choice |
| Wan 2.2 TI2V 5B (GGUF) | 2.3 to 3.4 GB + 1.4 GB | Apache-2.0 | The makers name 8 GB VRAM | Not recommended |
| LTX 2B | 4.5 to 6.3 GB | Own licence | Might fit | Licence must be read first |
| Wan 2.1/2.2 14B | over 8 GB | Apache-2.0 | Does not fit | No |

Needed for VACE: 4.3 GB on D:, about 10 GB free while working, and one isolated 2 s test before it is used for a film.
Until then the studio keeps text-to-video and says so.

## Lip sync

| Model | Code / weights | Needs | Verdict |
|---|---|---|---|
| **MuseTalk 1.5** | MIT code; weights "any purpose", but trained on a dataset with a commercial-use note; its face tools have their own licences | about 3.4 GB + 0.5 GB of helpers; 4 GB VRAM is the reported minimum, 6 to 8 GB recommended | Only candidate. Khmer not proven. Needs an isolated test |
| LatentSync 1.6 | OpenRAIL++ | about 18 GB VRAM | Does not fit |
| Wav2Lip | Non-commercial weights | small | Not allowed for this use |
| SadTalker | Apache-2.0 code; check every weight | moves one photo, not a film shot | Not suitable |

Lip sync is **not available**. Speaking shots say "not available" in the shot plan; the mouth moves but does not follow the words.

## How the same character is kept today

1. One fixed description per character, used in every shot, poster, trailer, reel and episode of the same story world.
2. A reference picture. It shows one person, and a vision model compares it with the description (age, hair, clothes, one person only). After five tries the
   best one is kept and its faults are shown.
3. A vision model compares each shot with the earlier shot of the same person. A difference is a note for the owner, because it cannot be repaired by text alone.
4. The plan is checked before generation: no two times of day, postures or camera moves in one shot, and at most two people.

Measured on the old prompt: a "character reference sheet" of a 70-year-old man came out as four figures, none of them old. The new prompt gives one old man in every try.
