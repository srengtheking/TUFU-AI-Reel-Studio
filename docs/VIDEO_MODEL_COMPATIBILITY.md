# Video and lip-sync models on this computer

RTX 2050 with 4 GB VRAM, 15.7 GB RAM. Sizes come from the model listings on 2026-12-16. Installed and measured: Wan 2.1 1.3B text-to-video and
(since 2026-12-17) Wan 2.1 VACE 1.3B. **Nothing else below was downloaded or run**. "Expected" is an estimate, not a result.

## Image-to-video (the same face in every shot)

Text-to-video cannot hold a person's identity. The same description gives a similar person, not the same one. A real reference needs another model:

| Model | Extra download | Licence | Expected on 4 GB | Verdict |
|---|---|---|---|---|
| **Wan 2.1 VACE 1.3B** (fp16) | 4.3 GB, installed | Apache-2.0 | **Measured**, see below | **Installed, optional** |
| Wan 2.1 Fun InP 1.3B | 3.1 + 1.3 GB | Apache-2.0 | Same class; start and end picture only | Second choice |
| Wan 2.2 TI2V 5B (GGUF) | 2.3 to 3.4 GB + 1.4 GB | Apache-2.0 | The makers name 8 GB VRAM | Not recommended |
| LTX 2B | 4.5 to 6.3 GB | Own licence | Might fit | Licence must be read first |
| Wan 2.1/2.2 14B | over 8 GB | Apache-2.0 | Does not fit | No |

### Wan 2.1 VACE 1.3B, measured on 2026-12-17

AI Movie Director, switch "Keep the character's look" (off by default). It is used for film shots with exactly one person who has a reference picture. Otherwise,
or when the model file is missing, the shot is made from text and the production says so. The picture is a hint, not the first frame.

| Clip (480x832, 30 steps, Balanced) | Time |
|---|---|
| 2 s | 501 and 541 s (text-to-video: 295 s); peak VRAM 3889 MB |
| 5 s, through the studio | 1341, 1565 and 2027 s, the last one with loading the model (text-to-video: 15 to 17 min) |

Result, judged by eye on two fictional characters: clothes, hair and age are closer to the picture than with text alone. **The face is not held**: in the two 5 s shots
the same character looks like two different women. One of three 5 s attempts did the wrong action and was made again. The studio's AI review said "same people"
for these shots, so its answer does not prove an identity. Not tested: 16:9 and 1:1, several people, children.

## Lip sync

| Model | Code / weights | Needs | Verdict |
|---|---|---|---|
| **MuseTalk 1.5** | MIT code; weights "any purpose", but trained on a dataset with a commercial-use note; its face tools have their own licences | about 3.4 GB + 0.5 GB of helpers; 4 GB VRAM is the reported minimum, 6 to 8 GB recommended | Only candidate. Khmer not proven. Needs an isolated test |
| LatentSync 1.6 | OpenRAIL++ | about 18 GB VRAM | Does not fit |
| Wav2Lip | Non-commercial weights | small | Not allowed for this use |
| SadTalker | Apache-2.0 code; check every weight | moves one photo, not a film shot | Not suitable |

### Local MuseTalk previews

Open **Director** or **Movie Studio** and expand **MuseTalk**. Use a clip you have permission to dub. Choose a front-facing speaker and a clean voice recording. The input video stays local. The result replaces the original sound and ends at the shorter input or ten seconds. Download the result before leaving the page. Preview results remain in `data/lipsync/<id>/result.mp4`.

The optional automatic checkbox applies across projects when cutting new AI video scenes. A scene needs one accepted shot, a single named speaker, no narration and up to ten seconds of audio and video. The Studio uses the timed voice track before captions. Unsupported scenes keep the original picture and get a note. A failed eligible cut stops with an error. Previously exported movies are unchanged. Always review timing, identity and mouth movement before use.

The helper uses the [MuseTalk 1.5 checkpoint](https://huggingface.co/TMElyralab/MuseTalk), Whisper Tiny and the Stable Diffusion MSE VAE. This adapter uses an OpenCV frontal-face detector and a feathered mouth mask. It can miss profiles, occluded faces and small faces. It processes one frame at a time in FP16 and switches between the VAE and U-Net on the GPU. A preview is limited to 720 pixels on the longer side and 25 fps. Automatic cuts scale that picture back to the project size. See the [upstream licence notes](https://github.com/TMElyralab/MuseTalk#license) before commercial use.

On a configured Windows host, run `data\musetalk\runtime\Scripts\python.exe -I scripts\musetalk_host.py` from the project root. The helper watches the local data folder and opens no port. The Studio startup script also launches it when the local `data/musetalk/TUFU_TESTED` marker exists. A stale or missing heartbeat disables generation. Only mark an installation tested after verifying a real GPU render.

## How the same character is kept today

1. One fixed description per character, used in every shot, poster, trailer, reel and episode of the same story world.
2. A reference picture. It shows one person, and a vision model compares it with the description (age, hair, clothes, one person only). After five tries the
   best one is kept and its faults are shown.
3. A vision model compares each shot with the earlier shot of the same person. A difference is a note for the owner, because it cannot be repaired by text alone.
4. The plan is checked before generation: no two times of day, postures or camera moves in one shot, and at most two people.

Measured on the old prompt: a "character reference sheet" of a 70-year-old man came out as four figures, none of them old. The new prompt gives one old man in every try.
