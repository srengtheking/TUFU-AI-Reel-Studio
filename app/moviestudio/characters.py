"""Character library per story universe: fixed look, reference sheet and an individual voice.

* Characters come from the screenplay outline (story memory) and can be edited; edits are never overwritten by a new
  screenplay version. A series shares its universe, so episodes reuse the same characters and voices.
* Voices: Edge TTS has two Khmer voices (one female, one male), so characters that share a base voice get a different
  pitch/speed (children higher and a little faster, elders lower and slower). The narrator is a separate entry.
* Reference sheet: one fixed prompt + a seed derived from universe and name, rendered by the local image service when it
  is available. Without it, a plain text card is drawn and labelled "placeholder card (no AI image)".
"""

from __future__ import annotations

import hashlib
import json
import re
import time
import uuid
from pathlib import Path

from ..config import Settings
from ..db import session
from ..providers import ProviderError
from . import memory

VOICE_TYPES = ("female", "male", "child", "elder_female", "elder_male", "narrator")
# base voice per language and type; pitch Hz / rate % give characters with the same base voice their own sound
BASE = {
    "km": {"female": "km-KH-SreymomNeural", "male": "km-KH-PisethNeural"},
    "en": {"female": "en-US-AriaNeural", "male": "en-US-GuyNeural"},
}
TYPE_SHAPE = {
    "female": ("female", 0, 0),
    "male": ("male", 0, 0),
    "child": ("female", 25, 6),
    "elder_female": ("female", -10, -10),
    "elder_male": ("male", -12, -12),
    "narrator": ("male", -4, -6),
}
SPREAD = (
    0,
    -8,
    8,
    -15,
    15,
    -20,
    20,
)  # extra pitch steps when two characters share base voice + type
EDITABLE = (
    "role",
    "age",
    "look",
    "personality",
    "motivation",
    "speaking_style",
    "voice_type",
)


def voice_type(text: str) -> str:
    t = (text or "").lower()
    if any(w in t for w in ("child", "kid", "boy", "girl", "young girl", "young boy")):
        return "child"
    if any(w in t for w in ("elder", "old", "grand")):
        return (
            "elder_female"
            if any(w in t for w in ("woman", "female", "grandmother", "she"))
            else "elder_male"
        )
    if any(w in t for w in ("female", "woman", "she", "girl")):
        return "female"
    return "male"


def _row(r) -> dict:  # type: ignore[no-untyped-def]
    d = dict(r)
    for k in ("data", "voice", "reference"):
        d[k] = json.loads(d[k] or "{}")
    d["edited"] = bool(d["edited"])
    return d


def list_characters(settings: Settings, universe: str) -> list[dict]:
    with session(settings) as c:
        rows = c.execute(
            "SELECT * FROM movie_characters WHERE universe=? ORDER BY kind='narrator', created_at",
            (universe,),
        ).fetchall()
    return [_row(r) for r in rows]


def get(settings: Settings, cid: str) -> dict | None:
    with session(settings) as c:
        r = c.execute("SELECT * FROM movie_characters WHERE id=?", (cid,)).fetchone()
    return _row(r) if r else None


def seed_for(universe: str, name: str) -> int:
    return (
        int(hashlib.sha256(f"{universe}|{name}".encode()).hexdigest()[:8], 16)
        % (2**31 - 1)
        or 1
    )


# Live finding (2026-12-07): "a young Khmer girl" rendered with an adult body, cleavage and a sheer dress. The age and
# modest clothing must be stated in the prompt itself: the CPU model (LCM) ignores negative prompts.
NEGATIVE = (
    "nsfw, nude, cleavage, revealing clothing, sheer clothing, sexy, suggestive pose, lingerie, text, watermark, "
    "signature, logo"
)
CHILD_NEGATIVE = NEGATIVE + ", adult body, mature figure, curvy, makeup, high heels"


ANIMAL_WORDS = ("animal", "lion", "tiger", "dog", "cat", "bird", "elephant", "monkey", "snake", "dragon", "naga",
                "horse", "buffalo", "creature", "beast", "fish", "deer", "rabbit", "spirit")


def is_animal(data: dict) -> bool:
    text = f"{data.get('role', '')} {data.get('look', '')}".lower()
    return any(w in text.split() or f"{w}," in text or f"{w}." in text for w in ANIMAL_WORDS)


# The image models' text encoder (CLIP) reads only the first 77 tokens (~55 words); anything later is silently
# dropped. Live finding (2026-12-07): storyboard prompts of 120-160 words lost the child/modest wording at the end
# and drew a child character with an adult body. Safety words therefore always come first and prompts stay short.
CLIP_WORDS = 55
CHILD_SHORT = "a 10-year-old child with a child's body and round face, modest loose clothes covering shoulders and knees"
ADULT_SHORT = "fully clothed in modest clothes"


def words(text: str, n: int) -> str:
    return " ".join(str(text or "").split()[:n]).rstrip(",;.")


def safety_words(data: dict) -> str:
    """The clothing/age words for one character ('' for animals)."""
    if data.get("voice_type") == "child":
        return CHILD_SHORT
    return "" if is_animal(data) else ADULT_SHORT


PHOTO_STYLES = ("realistic", "documentary", "historical")
REFERENCE_TRIES = 5  # about 4 s each on the GPU


def reference_prompt(style: str, data: dict, name: str) -> str:
    look = words(data.get("look") or "an original character", 22)
    child = data.get("voice_type") == "child"
    safe = safety_words(data)
    who = f"{safe}, {look}" if safe else look  # safety first: never cut off by the 77-token limit
    if child:
        who += ", wholesome children's cartoon"
    if style in PHOTO_STYLES and not child:
        # "character reference sheet" makes the model paint several versions of a person (seen 2026-12-17): ask for one photo instead
        age = re.sub(r"\D", "", str(data.get("age") or ""))[:3]
        return (f"photograph of one person standing alone, {f'{age} years old, ' if age else ''}{who}, full body, facing the camera, "
                "plain light grey studio background, soft light, realistic skin, sharp focus, no text")
    return (
        f"{style.replace('_', ' ')} style character reference sheet of {name}, {who}, full body, front view, plain light "
        "background, consistent costume and colours, modest family-friendly design, no text"
    )


def negative_prompt(data: dict) -> str:
    return CHILD_NEGATIVE if data.get("voice_type") == "child" else NEGATIVE


def assign_voices(chars: list[dict], lang: str) -> list[dict]:
    """Give every character a voice; characters sharing a base voice + type get spread-out pitches."""
    base = BASE.get(lang, BASE["en"])
    used: dict[tuple[str, str], int] = {}
    out = []
    for ch in chars:
        v = dict(ch.get("voice") or {})
        if v.get("preset_id"):  # a saved VoxCPM2 voice speaks any language: never replaced
            out.append(v)
            continue
        if (
            v.get("voice_id") and v.get("lang") == lang
        ):  # keep an existing (possibly edited) voice
            out.append(v)
            used[(v["voice_id"], ch["data"].get("voice_type", ""))] = (
                used.get((v["voice_id"], ch["data"].get("voice_type", "")), 0) + 1
            )
            continue
        vt = ch["data"].get("voice_type") or "male"
        gender, pitch, rate = TYPE_SHAPE.get(vt, TYPE_SHAPE["male"])
        vid = base[gender]
        n = used.get((vid, vt), 0)
        used[(vid, vt)] = n + 1
        out.append(
            {
                "lang": lang,
                "voice_id": vid,
                "pitch": pitch + SPREAD[n % len(SPREAD)],
                "rate": rate,
                "provider": "edge",
            }
        )
    return out


def sync(
    settings: Settings,
    universe: str,
    lang: str,
    style: str = "2d_animation",
    narrator: bool = True,
) -> list[dict]:
    """Add characters from story memory that are not in the library yet (existing and edited ones are kept), plus a
    narrator; then make sure each has a voice for ``lang`` and a reference prompt + seed.
    """
    now = time.time()
    have = {c["name"].lower(): c for c in list_characters(settings, universe)}
    new: list[tuple[str, str, dict]] = []
    for v in memory.items(settings, universe, "character"):
        name = str(v.get("name") or v["key"]).strip()[:60]
        if not name or name.lower() in have:
            continue
        data = {
            k: str(v.get(k) or "")[:400]
            for k in (
                "role",
                "age",
                "look",
                "personality",
                "motivation",
                "speaking_style",
            )
        }
        data["voice_type"] = voice_type(
            " ".join(
                [str(v.get("voice") or ""), data["look"], data["role"], data["age"]]
            )
        )
        new.append((name, "character", data))
    if narrator and "narrator" not in have:
        new.append(
            ("Narrator", "narrator", {"role": "narrator", "voice_type": "narrator"})
        )
    with session(settings) as c:
        for name, kind, data in new:
            c.execute(
                "INSERT OR IGNORE INTO movie_characters (id, universe, name, kind, data, voice, reference, source, edited, created_at, updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,0,?,?)",
                (
                    uuid.uuid4().hex,
                    universe,
                    name,
                    kind,
                    json.dumps(data, ensure_ascii=False),
                    "{}",
                    "{}",
                    "screenplay" if kind == "character" else "default",
                    now,
                    now,
                ),
            )
    chars = list_characters(settings, universe)
    voices = assign_voices(chars, lang)
    with session(settings) as c:
        for ch, v in zip(chars, voices, strict=True):
            ref = dict(ch["reference"])
            if ch["kind"] == "character" and not ref.get("prompt"):
                ref |= {
                    "prompt": reference_prompt(style, ch["data"], ch["name"]),
                    "style": style,
                    "seed": seed_for(universe, ch["name"]),
                }
            if v != ch["voice"] or ref != ch["reference"]:
                c.execute(
                    "UPDATE movie_characters SET voice=?, reference=?, updated_at=? WHERE id=?",
                    (json.dumps(v), json.dumps(ref, ensure_ascii=False), now, ch["id"]),
                )
    return list_characters(settings, universe)


def update(
    settings: Settings, cid: str, data: dict | None = None, voice: dict | None = None
) -> dict:
    ch = get(settings, cid)
    if not ch:
        raise KeyError(cid)
    d = ch["data"] | {k: str(v)[:400] for k, v in (data or {}).items() if k in EDITABLE}
    if d.get("voice_type") and d["voice_type"] not in VOICE_TYPES:
        raise ValueError(f"voice_type must be one of {', '.join(VOICE_TYPES)}")
    v = ch["voice"] | (voice or {})
    if voice:
        from ..providers import tts

        lang = v.get("lang") or "km"
        if v.get("preset_id"):  # a saved VoxCPM2 voice (Voice Library): the same voice in every scene, any language
            from ..repository import VoicePresetRepo

            pr = VoicePresetRepo(settings).get(str(v["preset_id"]))
            if not pr or pr["engine"] != "voxcpm":
                raise ValueError("choose a saved VoxCPM2 voice from the Voice Library")
            if pr.get("ref_asset_id") and not pr.get("consent"):
                raise ValueError("this cloned voice has no recorded consent")
        elif v.get("voice_id") not in {x["id"] for x in tts.VOICES.get(lang, [])}:
            raise ValueError(f"unknown voice {v.get('voice_id')!r} for language {lang}")
        v["pitch"] = max(-40, min(40, int(v.get("pitch") or 0)))
        v["rate"] = max(-50, min(50, int(v.get("rate") or 0)))
    ref = ch["reference"]
    if (
        data and "look" in data and ch["kind"] == "character"
    ):  # a new look needs a new reference sheet
        ref = {
            "prompt": reference_prompt(
                ref.get("style") or "2d_animation", d, ch["name"]
            ),
            "style": ref.get("style") or "2d_animation",
            "seed": ref.get("seed") or 1,
        }
    with session(settings) as c:
        c.execute(
            "UPDATE movie_characters SET data=?, voice=?, reference=?, edited=1, updated_at=? WHERE id=?",
            (
                json.dumps(d, ensure_ascii=False),
                json.dumps(v),
                json.dumps(ref, ensure_ascii=False),
                time.time(),
                cid,
            ),
        )
    return get(settings, cid) or {}


def ref_dir(settings: Settings, universe: str) -> Path:
    d = settings.data_dir / "characters" / universe
    d.mkdir(parents=True, exist_ok=True)
    return d


def placeholder_card(settings: Settings, path: Path, name: str, look: str) -> None:
    """A plain reference card (name + look) drawn with FFmpeg/libass, so Khmer names are shaped correctly.
    Not AI imagery, and labelled as such on the card."""
    import tempfile
    import textwrap

    from ..media.ffmpeg import run
    from ..media.render import ass_filter

    def esc(t: str) -> str:
        return " ".join(
            t.replace("\\", "/").replace("{", "(").replace("}", ")").split()
        )

    body = "\\N".join(esc(x) for x in textwrap.wrap(look or "", 30)[:16])
    font = settings.caption_font
    ass = "\n".join(
        [
            "[Script Info]",
            "ScriptType: v4.00+",
            "PlayResX: 512",
            "PlayResY: 896",
            "",
            "[V4+ Styles]",
            "Format: Name, Fontname, Fontsize, PrimaryColour, OutlineColour, BackColour, Bold, Italic, Alignment, MarginL, MarginR, "
            "MarginV, BorderStyle, Outline, Shadow",
            f"Style: Big,{font},46,&H00F0F0F0,&H00000000,&H00000000,1,0,7,32,32,40,1,0,0",
            f"Style: Small,{font},24,&H00D7CDC8,&H00000000,&H00000000,0,0,7,32,32,130,1,0,0",
            f"Style: Note,{font},20,&H00A09696,&H00000000,&H00000000,0,0,1,32,32,30,1,0,0",
            "",
            "[Events]",
            "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
            f"Dialogue: 0,0:00:00.00,0:00:05.00,Big,,0,0,0,,{esc(name)}",
            f"Dialogue: 0,0:00:00.00,0:00:05.00,Small,,0,0,0,,{body}",
            "Dialogue: 0,0:00:00.00,0:00:05.00,Note,,0,0,0,,placeholder card (no AI image)",
            "",
        ]
    )
    with tempfile.TemporaryDirectory(dir=settings.tmp_dir) as td:
        (Path(td) / "captions.ass").write_text(ass, encoding="utf-8")
        run(
            [
                "-f",
                "lavfi",
                "-i",
                "color=c=0x30241f:s=512x896:d=1",
                "-vf",
                ass_filter(settings),
                "-frames:v",
                "1",
                "-y",
                "card.png",
            ],
            cwd=Path(td),
            timeout=60,
        )
        path.write_bytes((Path(td) / "card.png").read_bytes())


def make_reference(settings: Settings, cid: str, check=None) -> dict:  # type: ignore[no-untyped-def]
    """Reference image for one character: local AI image when available, else a labelled placeholder card."""
    ch = get(settings, cid)
    if not ch or ch["kind"] != "character":
        raise KeyError(cid)
    ref = dict(ch["reference"])
    out = ref_dir(settings, ch["universe"]) / f"{cid}.png"
    from ..providers import imagegen

    # always built from the current look and type, so a fixed prompt rule also applies to older characters
    ref["prompt"] = reference_prompt(ref.get("style") or "2d_animation", ch["data"], ch["name"])
    try:
        from ..realvideo import visualqc

        first = int(ref.get("seed") or 1)
        best: tuple[Path, dict, dict] | None = None
        for n in range(REFERENCE_TRIES):  # a sheet with two people or the wrong age is worse than none
            path, info = imagegen.generate(
                settings,
                ref["prompt"],
                settings.cache_dir / "imagegen",
                aspect="9:16",
                seed=first + n,
                negative=negative_prompt(ch["data"]),
                check=check,
            )
            seen = visualqc.sheet(settings, Path(path), ch["data"])
            if best is None or len(seen["faults"]) < len(best[2]["faults"]):
                best = (Path(path), info, seen)
            if seen["status"] != "fail":
                break
        path, info, ref["check"] = best  # type: ignore[misc]  # none was right: the one with the fewest faults, marked for the owner
        out.write_bytes(Path(path).read_bytes())
        ref |= {
            "image": out.name,
            "source": f"ai_image ({info.get('checkpoint', 'local model')})",
            "seed": info.get("seed"),
            "made_at": time.time(),
            "note": "",
        }
    except ProviderError as e:
        placeholder_card(settings, out, ch["name"], ch["data"].get("look", ""))
        ref |= {
            "image": out.name,
            "source": "placeholder card (no AI image)",
            "made_at": time.time(),
            "note": str(e)[:200],
        }
    with session(settings) as c:
        c.execute(
            "UPDATE movie_characters SET reference=?, updated_at=? WHERE id=?",
            (json.dumps(ref, ensure_ascii=False), time.time(), cid),
        )
    return get(settings, cid) or {}


def sample_line(settings: Settings, ch: dict, lang: str) -> str:
    """A line for the voice preview: the character's own dialogue from the latest screenplay when possible."""
    with session(settings) as c:
        rows = c.execute(
            "SELECT s.data FROM movie_scenes s JOIN movie_projects p ON p.id=s.project_id "
            "WHERE p.universe=? AND s.version=p.screenplay_version ORDER BY s.seq",
            (ch["universe"],),
        ).fetchall()
    for r in rows:
        sc = json.loads(r["data"] or "{}")
        if ch["kind"] == "narrator" and sc.get("narration"):
            return str(sc["narration"])[:200]
        for d in sc.get("dialogue") or []:
            if d.get("character", "").lower() == ch["name"].lower() and d.get("line"):
                return str(d["line"])[:200]
    return (
        "សួស្តី ខ្ញុំឈ្មោះ " + ch["name"] + "។"
        if lang == "km"
        else f"Hello, my name is {ch['name']}."
    )


def _bump_seed(settings: Settings, cid: str) -> None:
    ch = get(settings, cid) or {}
    ref = dict(ch.get("reference") or {})
    ref["seed"] = (int(ref.get("seed") or 1) * 7919 + 1) % 2_147_483_647 or 1
    with session(settings) as c:
        c.execute("UPDATE movie_characters SET reference=?, updated_at=? WHERE id=?", (json.dumps(ref, ensure_ascii=False), time.time(), cid))


def run_references(ctx) -> tuple[list[str], dict]:  # type: ignore[no-untyped-def]
    """Worker job 'character_refs': params {universe, ids?}. Reference sheets one at a time (heavy-AI lock inside)."""
    s = ctx.settings
    chars = [
        c
        for c in list_characters(s, ctx.params["universe"])
        if c["kind"] == "character"
        and (not ctx.params.get("ids") or c["id"] in ctx.params["ids"])
    ]
    done = []
    for i, ch in enumerate(chars):
        ctx.check()
        ctx.progress(
            5 + 90 * i / max(1, len(chars)),
            f"Reference sheet {i + 1}/{len(chars)}: {ch['name']}",
        )
        if ctx.params.get("new_seed"):  # the owner rejected the sheet: same look, a different picture
            _bump_seed(s, ch["id"])
        r = make_reference(s, ch["id"], check=ctx.check)
        done.append(
            {"id": ch["id"], "name": ch["name"], "source": r["reference"].get("source")}
        )
    return [], {"characters": done}
