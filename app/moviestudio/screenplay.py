"""Screenplay generator: outline (title, logline, synopsis, characters, places, conflict, ending, acts/chapters) and then
scenes chapter by chapter with dialogue and narration. Each chapter call gets a short context retrieved from story
memory, not the whole film, so long screenplays stay consistent on a small local model.

Text AI: the configured order (optional Gemini key, else local Ollama). With Ollama, Khmer screenplays are written in
English and translated line by line; a second pass turns the lines into natural Khmer and another model checks them
(khmer_quality.polish_lines). They are flagged for review. Without any text AI an offline three-act template is used (labelled "template").
"""

from __future__ import annotations

import copy
import json
import math
import time

from .. import khmer_quality
from ..context import JobContext, WorkerShutdown
from ..providers import ProviderError, llm, script
from . import memory, projects

OPTS = {"num_ctx": 6144}

OUTLINE_SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "logline": {"type": "string"},
        "synopsis": {"type": "string"},
        "conflict": {"type": "string"},
        "ending": {"type": "string"},
        "characters": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "role": {"type": "string"},
                    "age": {"type": "string"},
                    "look": {"type": "string"},
                    "personality": {"type": "string"},
                    "voice": {"type": "string"},
                    "motivation": {"type": "string"},
                    "speaking_style": {"type": "string"},
                },
                "required": ["name", "role", "look", "personality"],
            },
        },
        "relationships": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "a": {"type": "string"},
                    "b": {"type": "string"},
                    "relation": {"type": "string"},
                },
            },
        },
        "locations": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "description": {"type": "string"},
                },
                "required": ["name"],
            },
        },
        "chapters": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "act": {"type": "integer"},
                    "title": {"type": "string"},
                    "summary": {"type": "string"},
                },
                "required": ["title", "summary"],
            },
        },
    },
    "required": ["title", "synopsis", "characters", "chapters", "ending"],
}

SCENES_SCHEMA = {
    "type": "object",
    "properties": {
        "scenes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "location": {"type": "string"},
                    "characters": {"type": "array", "items": {"type": "string"}},
                    "summary": {"type": "string"},
                    "narration": {"type": "string"},
                    "dialogue": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "character": {"type": "string"},
                                "line": {"type": "string"},
                                "emotion": {"type": "string"},
                            },
                            "required": ["character", "line"],
                        },
                    },
                    "visual": {"type": "string"},
                    "shot": {"type": "string"},
                    "camera": {"type": "string"},
                    "lighting": {"type": "string"},
                    "mood": {"type": "string"},
                    "transition": {"type": "string"},
                },
                "required": [
                    "title",
                    "location",
                    "characters",
                    "summary",
                    "narration",
                    "dialogue",
                    "visual",
                    "shot",
                    "camera",
                ],
            },
        }
    },
    "required": ["scenes"],
}


def scenes_schema(cfg: dict) -> dict:
    """SCENES_SCHEMA for a project: small local models skip optional fields, so narration and dialogue are required
    (and dropped when the project turns them off)."""
    sch = copy.deepcopy(SCENES_SCHEMA)
    item = sch["properties"]["scenes"]["items"]
    for key, on in (
        ("narration", cfg.get("narration", True)),
        ("dialogue", cfg.get("dialogue", True)),
    ):
        if not on:
            item["properties"].pop(key)
            item["required"].remove(key)
    return sch


ALT_KEYS = {
    "narration": ("voiceover", "voice_over", "narrator", "description", "action"),
    "dialogue": ("dialogues", "lines"),
    "location": ("place", "setting"),
    "characters": ("cast", "characters_present"),
}


def _pick(s: dict, key: str):  # type: ignore[no-untyped-def]
    if s.get(key):
        return s[key]
    return next((s[k] for k in ALT_KEYS.get(key, ()) if s.get(k)), None)


def _spoken(s: dict) -> bool:
    return bool(_pick(s, "narration") or _pick(s, "dialogue"))


def plan_counts(minutes: float) -> tuple[float, int, int]:
    """(seconds per scene, scenes, chapters) for a target duration."""
    sec = 20.0 if minutes <= 5 else 30.0 if minutes <= 20 else 45.0
    scenes = max(3, min(150, round(minutes * 60 / sec)))
    chapters = 3 if minutes <= 5 else min(24, max(3, math.ceil(minutes / 5)))
    return minutes * 60 / scenes, scenes, min(chapters, scenes)


def allocate(scenes: int, chapters: int) -> list[int]:
    """Scenes per chapter: act 1 = 25 %, act 2 = 50 %, act 3 = 25 % of the film, spread over its chapters."""
    base = [scenes // chapters] * chapters
    for i in range(scenes - sum(base)):
        base[
            (chapters // 2 + i) % chapters
        ] += 1  # extra scenes go to the middle (act 2)
    return base


def _acts(chapters: int) -> list[int]:
    a1 = max(1, round(chapters * 0.25))
    a3 = max(1, round(chapters * 0.25))
    return [1 if i < a1 else 3 if i >= chapters - a3 else 2 for i in range(chapters)]


def _ai(settings, prompt: str, schema: dict, system: str) -> dict:  # type: ignore[no-untyped-def]
    return llm.generate_json(
        settings, prompt, schema, system=system, temperature=0.75, extra_options=OPTS
    )


def outline(settings, p: dict, n_chapters: int, notes: list[str]) -> tuple[dict, str]:  # type: ignore[no-untyped-def]
    cfg = p.get("config") or {}
    given = "; ".join(
        f"{c['name']} ({c.get('role', '')}): {c.get('look', '')} {c.get('personality', '')}".strip()
        for c in cfg.get("characters") or []
    )
    prompt = (
        f"Create the outline of an ORIGINAL {p['genre'].replace('_', ' ')} film of about {p['minutes']:g} minutes for {p['audience'] or 'a general'} "
        f"audience, visual style {p['style'].replace('_', ' ')}.\nIdea: {p['idea']}\n"
        + (f"Working title: {p['title']}\n" if p.get("title") else "")
        + (f"Use these characters: {given}\n" if given else "")
        + f"Give exactly {n_chapters} chapters in story order (act 1 setup, act 2 confrontation, act 3 resolution); each with act number 1-3, "
        "a title and a 2-sentence summary. 2-5 original fictional characters with fixed looks (age, face, hair, clothing, colours), "
        "personality, motivation, speaking style and voice (male/female/child/elder). Places with a one-line description. "
        "The main conflict and how the story ends. Do not copy existing films, books or characters. Write everything in English."
        + (
            " If the story uses real history, keep real facts accurate and mark invented events as fiction."
            if p["genre"] in ("historical", "documentary", "educational")
            else ""
        )
    )
    d = _ai(
        settings,
        prompt,
        OUTLINE_SCHEMA,
        "You are an experienced screenwriter. Reply with JSON only.",
    )
    if d.get("_llm_note"):
        notes.append(d["_llm_note"])
    chs = [
        c for c in d.get("chapters") or [] if isinstance(c, dict) and c.get("summary")
    ]
    if len(chs) < max(1, n_chapters // 2) or not d.get("characters"):
        raise ProviderError("the AI outline had too few chapters or no characters")
    d["chapters"] = (chs + chs[-1:] * n_chapters)[:n_chapters]
    acts = _acts(n_chapters)
    for i, ch in enumerate(d["chapters"]):
        ch["act"] = acts[i]
    d["characters"] = [
        c
        for c in d["characters"]
        if isinstance(c, dict) and str(c.get("name") or "").strip()
    ][:6]
    return d, str(d.get("_llm", "ai"))


def chapter_scenes(settings, p: dict, ol: dict, ch_i: int, count: int, first_seq: int, sec: float, notes: list[str]) -> list[dict]:  # type: ignore[no-untyped-def]
    ch = ol["chapters"][ch_i]
    cfg = p.get("config") or {}
    words = int(sec * 2.3)
    voice = (
        "Each scene: a short narration (voice-over) and 1-4 lines of character dialogue"
        if cfg.get("dialogue", True) and cfg.get("narration", True)
        else (
            "Each scene: character dialogue only, no narration"
            if cfg.get("dialogue", True)
            else "Each scene: narration only, no dialogue"
        )
    )
    prompt = (
        f"Film: {ol.get('title')}. Genre {p['genre'].replace('_', ' ')}.\n"
        f"{memory.context(settings, p['universe'])}\n\n"
        f"Now write chapter {ch_i + 1} of {len(ol['chapters'])} (act {ch['act']}): '{ch.get('title')}' — {ch.get('summary')}\n"
        f"Write exactly {count} scenes, numbered from {first_seq}, about {sec:.0f} seconds each. {voice}; about {words} spoken words per scene "
        "in total. Keep every character's name, personality and way of speaking. No repeated lines. Continue from the most recent scenes. "
        + (
            "This is the final chapter: resolve the main conflict and end the story. "
            if ch_i == len(ol["chapters"]) - 1
            else ""
        )
        + "For each scene also give: location (one of the places, or a new one), characters present, a one-sentence summary, "
        "'visual' (one English sentence for an image model: setting, action, lighting; no text on screen), shot type "
        "(establishing, wide, medium, close-up, over-the-shoulder, point-of-view, detail), camera move, lighting, mood and transition. "
        "Write everything in English."
    )
    schema = scenes_schema(cfg)
    raw: list[dict] = []
    for attempt in range(2):  # one retry when the model leaves the spoken text empty
        d = _ai(
            settings,
            (
                prompt
                if not attempt
                else prompt
                + "\nIMPORTANT: every scene MUST have non-empty spoken text (narration and/or dialogue)."
            ),
            schema,
            "You are a screenwriter continuing a screenplay. Reply with JSON only.",
        )
        if d.get("_llm_note"):
            notes.append(d["_llm_note"])
        raw = [
            s
            for s in d.get("scenes") or []
            if isinstance(s, dict) and (_spoken(s) or s.get("summary"))
        ]
        if raw and sum(_spoken(s) for s in raw) * 2 >= len(raw):
            break
        notes.append(
            f"Chapter {ch_i + 1}: the AI left most scenes without narration or dialogue"
            + ("; asked again." if not attempt else ".")
        )
    if not raw:
        raise ProviderError(f"chapter {ch_i + 1}: the AI returned no scenes")
    return [
        _clean(s, first_seq + i, ch["act"], ch_i + 1, sec, cfg)
        for i, s in enumerate(raw[:count])
    ]


def _clean(s: dict, seq: int, act: int, chapter: int, sec: float, cfg: dict) -> dict:
    dia = (
        [
            {
                "character": str(x.get("character") or "").strip()[:60],
                "line": str(x.get("line") or "").strip()[:600],
                "emotion": str(x.get("emotion") or "").strip()[:40],
            }
            for x in _dialogue_list(_pick(s, "dialogue"))
            if str(x.get("line") or "").strip()
        ]
        if cfg.get("dialogue", True)
        else []
    )
    cast = _pick(s, "characters") or []
    chars = [
        str(c.get("name") if isinstance(c, dict) else c).strip()[:60]
        for c in (cast if isinstance(cast, list) else str(cast).split(","))
        if str(c.get("name") if isinstance(c, dict) else c).strip()
    ]
    for x in dia:  # a speaker is present in the scene
        if (
            x["character"]
            and x["character"].lower() != "narrator"
            and x["character"] not in chars
        ):
            chars.append(x["character"])
    return {
        "seq": seq,
        "act": act,
        "chapter": chapter,
        "title": str(s.get("title") or f"Scene {seq}")[:120],
        "location": str(_pick(s, "location") or "")[:120],
        "characters": chars[:8],
        "summary": str(s.get("summary") or "")[:400],
        "narration": (
            str(_pick(s, "narration") or "").strip()[:1500]
            if cfg.get("narration", True)
            else ""
        ),
        "dialogue": dia[:12],
        "visual": str(s.get("visual") or "")[:500],
        "shot": str(s.get("shot") or "")[:40],
        "camera": str(s.get("camera") or "")[:80],
        "lighting": str(s.get("lighting") or "")[:80],
        "mood": str(s.get("mood") or "")[:60],
        "transition": str(s.get("transition") or "dissolve")[:30],
        "duration_s": round(sec, 1),
    }


def _dialogue_list(v) -> list[dict]:  # type: ignore[no-untyped-def]
    """Dialogue as [{character, line}], also from "Name: line" strings or {"Name": "line"} objects."""
    out: list[dict] = []
    for x in v if isinstance(v, list) else [v] if v else []:
        if isinstance(x, dict) and ("line" in x or "text" in x):
            out.append(
                {
                    "character": x.get("character")
                    or x.get("speaker")
                    or x.get("name")
                    or "",
                    "line": x.get("line") or x.get("text") or "",
                    "emotion": x.get("emotion") or "",
                }
            )
        elif isinstance(x, dict) and len(x) == 1:
            ((k, val),) = x.items()
            out.append({"character": k, "line": val})
        elif isinstance(x, str) and x.strip():
            who, sep, line = x.partition(":")
            out.append(
                {"character": who.strip() if sep else "", "line": line if sep else x}
            )
    return out


def _tcache_path(settings, target: str):  # type: ignore[no-untyped-def]
    d = settings.data_dir / "cache" / "translations"
    d.mkdir(parents=True, exist_ok=True)
    return d / f"{target}.json"


def _tcache(settings, target: str) -> dict:  # type: ignore[no-untyped-def]
    try:
        return json.loads(_tcache_path(settings, target).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _translate_batch(settings, src: list[str], target: str, check=None) -> list[str | None]:  # type: ignore[no-untyped-def]
    """Translate; on a timeout or bad answer split the batch in halves (bounded), a single failing line gives None."""
    if check:
        check()
    try:
        return list(script.translate_lines(settings, src, target))
    except ProviderError:
        if len(src) == 1:
            return [None]
        mid = len(src) // 2
        return _translate_batch(settings, src[:mid], target, check) + _translate_batch(
            settings, src[mid:], target, check
        )


def _batches(texts: list[str], max_lines: int, max_chars: int) -> list[list[int]]:
    """Index batches limited by line count and by text length (long Khmer output is slow on a CPU)."""
    out: list[list[int]] = []
    cur: list[int] = []
    size = 0
    for i, t in enumerate(texts):
        if cur and (len(cur) >= max_lines or size + len(t) > max_chars):
            out.append(cur)
            cur, size = [], 0
        cur.append(i)
        size += len(t)
    if cur:
        out.append(cur)
    return out


def translate_scenes(
    settings,
    scenes: list[dict],
    target: str,
    check=None,
    batch: int = 6,  # type: ignore[no-untyped-def]
    max_chars: int = 300,
) -> int:
    """Narration and dialogue lines translated in small batches (cached per line); the English text is kept for
    review. Returns how many lines could not be translated (they stay in English)."""
    slots: list[tuple[dict, str, int]] = []
    for sc in scenes:
        if sc.get("narration") and not sc.get("narration_en"):
            slots.append((sc, "narration", -1))
        for i, d in enumerate(sc.get("dialogue") or []):
            if not d.get("line_en"):
                slots.append((sc, "dialogue", i))

    def good(
        en: str, tr: str | None
    ) -> bool:  # broken machine Khmer is rejected (kept in English, flagged)
        return bool(tr) and (
            target != "km" or script.khmer_translation_ok(en, tr or "")
        )

    cache = {k: v for k, v in _tcache(settings, target).items() if good(k, v)}
    missing = 0
    todo = [
        (sc, f, i, sc["narration"] if f == "narration" else sc["dialogue"][i]["line"])
        for sc, f, i in slots
    ]
    need = list(
        {t[3]: t for t in todo if t[3] not in cache}.values()
    )  # each distinct line once
    for idx in _batches([t[3] for t in need], batch, max_chars):
        part = [need[i] for i in idx]
        out = _translate_batch(settings, [t[3] for t in part], target, check)
        for t, tr in zip(part, out, strict=True):
            if not good(t[3], tr) and len(part) > 1:  # one more try on its own
                tr = _translate_batch(settings, [t[3]], target, check)[0]
            if good(t[3], tr):
                cache[t[3]] = tr
        _tcache_path(settings, target).write_text(
            json.dumps(cache, ensure_ascii=False), encoding="utf-8"
        )
    for sc, f, i, en in todo:
        tr = cache.get(en)
        if not tr:
            missing += 1
            continue
        if f == "narration":
            sc["narration_en"], sc["narration"] = en, tr
        else:
            sc["dialogue"][i]["line_en"], sc["dialogue"][i]["line"] = en, tr
    return missing


def polish_khmer(settings, p: dict, scenes: list[dict]) -> list[dict]:  # type: ignore[no-untyped-def]
    """Translated lines become natural Khmer and are checked by a second model. Returns continuity-style warnings."""
    slots = [
        (sc, None, sc["narration_en"], sc["narration"], "narrator")
        for sc in scenes
        if sc.get("narration_en") and not sc.get("edited")
    ] + [
        (sc, d, d["line_en"], d["line"], f"{d.get('character', '')}, {d.get('emotion', '')}")
        for sc in scenes
        if not sc.get("edited")
        for d in sc.get("dialogue") or []
        if d.get("line_en")
    ]
    lines = [
        {"en": en, "km": km, "who": who, "where": sc.get("title", "")}
        for sc, _, en, km, who in slots
    ]
    best, left = khmer_quality.polish_lines(
        settings, lines, f"{p.get('title') or ''}. {p.get('idea') or ''}"
    )
    for (sc, d, *_), km in zip(slots, best, strict=True):
        if d is None:
            sc["narration"] = km
        else:
            d["line"] = km
    return [
        {
            "severity": "warn",
            "code": "khmer",
            "scene": slots[x["line"]][0]["seq"],
            "detail": f"Khmer to correct: “{x['quote'][:80]}” ({x['why']})",
        }
        for x in left
    ]


# ------------------------------------------------------------------ offline template (no text AI)
TEMPLATE = {
    "en": {
        "chapters": [
            (
                "The call",
                "{lead} lives quietly until a strange sign about {t} appears.",
            ),
            ("The journey", "{lead} and {friend} set out, face danger and doubt."),
            ("The return", "{lead} solves the mystery of {t} and comes home changed."),
        ],
        "narr": [
            "It began with {t}.",
            "{lead} could not ignore it.",
            "The road was harder than expected.",
            "{friend} stayed close.",
            "At the darkest moment, a choice had to be made.",
            "And so the story of {t} found its end.",
        ],
        "lines": [
            ("{lead}", "Did you see that? Something is calling us."),
            ("{friend}", "We should be careful, but I will come with you."),
            ("{lead}", "We cannot turn back now."),
            ("{friend}", "Whatever happens, we face it together."),
            ("{lead}", "This is what we were looking for."),
            ("{friend}", "Let's go home. We have a story to tell."),
        ],
    },
    "km": {
        "chapters": [
            (
                "ការហៅ",
                "{lead} រស់នៅយ៉ាងស្ងប់ស្ងាត់ រហូតដល់មានសញ្ញាចម្លែកអំពី {t} លេចឡើង។",
            ),
            ("ដំណើរ", "{lead} និង {friend} ចេញដំណើរ ប្រឈមនឹងគ្រោះថ្នាក់ និងការសង្ស័យ។"),
            ("ការត្រឡប់មកវិញ", "{lead} ដោះស្រាយអាថ៌កំបាំងនៃ {t} ហើយត្រឡប់មកផ្ទះវិញ។"),
        ],
        "narr": [
            "រឿងនេះបានចាប់ផ្តើមជាមួយ {t}។",
            "{lead} មិនអាចមិនអើពើបានទេ។",
            "ផ្លូវពិបាកជាងការរំពឹងទុក។",
            "{friend} នៅក្បែរជានិច្ច។",
            "នៅពេលដ៏ងងឹតបំផុត ត្រូវតែធ្វើការសម្រេចចិត្ត។",
            "ហើយរឿងនៃ {t} ក៏បានបញ្ចប់។",
        ],
        "lines": [
            ("{lead}", "តើអ្នកឃើញទេ? មានអ្វីមួយកំពុងហៅយើង។"),
            ("{friend}", "យើងត្រូវប្រុងប្រយ័ត្ន ប៉ុន្តែខ្ញុំនឹងទៅជាមួយអ្នក។"),
            ("{lead}", "យើងមិនអាចត្រឡប់ក្រោយបានទេ។"),
            ("{friend}", "ទោះមានរឿងអ្វីកើតឡើង យើងប្រឈមមុខជាមួយគ្នា។"),
            ("{lead}", "នេះហើយជាអ្វីដែលយើងកំពុងស្វែងរក។"),
            ("{friend}", "តោះត្រឡប់ទៅផ្ទះវិញ។ យើងមានរឿងត្រូវនិទាន។"),
        ],
    },
}


def template(
    p: dict, n_scenes: int, n_chapters: int, sec: float
) -> tuple[dict, list[dict]]:
    lang = p["lang"] if p["lang"] in TEMPLATE else "en"
    tpl = TEMPLATE[lang]
    cfg = p.get("config") or {}
    given = cfg.get("characters") or []
    lead = given[0]["name"] if given else ("Dara" if lang == "en" else "ដារា")
    friend = (
        given[1]["name"] if len(given) > 1 else ("Sophea" if lang == "en" else "សុភា")
    )
    t = p["idea"].strip().rstrip(".។")[:80]
    f = {"lead": lead, "friend": friend, "t": t}
    acts = _acts(n_chapters)
    chapters = [
        {
            "act": acts[i],
            "title": tpl["chapters"][min(2, acts[i] - 1)][0],
            "summary": tpl["chapters"][min(2, acts[i] - 1)][1].format(**f),
        }
        for i in range(n_chapters)
    ]
    ol = {
        "title": p.get("title") or t[:60],
        "logline": t,
        "synopsis": " ".join(c["summary"] for c in chapters[:3]),
        "conflict": f"{lead} must uncover the truth about {t}",
        "ending": f"{lead} returns home changed",
        "characters": [
            {
                "name": lead,
                "role": "hero",
                "look": (given[0].get("look") if given else "")
                or "a young traveller in simple clothes",
                "personality": "brave, curious",
                "voice": "female",
                "speaking_style": "direct",
            },
            {
                "name": friend,
                "role": "friend",
                "look": (given[1].get("look") if len(given) > 1 else "")
                or "a loyal companion",
                "personality": "careful, loyal",
                "voice": "male",
                "speaking_style": "calm",
            },
        ],
        "relationships": [{"a": lead, "b": friend, "relation": "friends"}],
        "locations": [{"name": "village", "description": ""}],
        "chapters": chapters,
    }
    scenes = []
    per = allocate(n_scenes, n_chapters)
    seq = 1
    for ci, n in enumerate(per):
        for _ in range(n):
            k = min(
                len(tpl["narr"]) - 1,
                round((seq - 1) * (len(tpl["narr"]) - 1) / max(1, n_scenes - 1)),
            )
            who, line = tpl["lines"][k]
            scenes.append(
                {
                    "seq": seq,
                    "act": chapters[ci]["act"],
                    "chapter": ci + 1,
                    "title": chapters[ci]["title"],
                    "location": "village",
                    "characters": [lead, friend],
                    "summary": chapters[ci]["summary"],
                    "narration": tpl["narr"][k].format(**f),
                    "dialogue": (
                        [
                            {
                                "character": who.format(**f),
                                "line": line.format(**f),
                                "emotion": "",
                            }
                        ]
                        if cfg.get("dialogue", True)
                        else []
                    ),
                    "visual": f"{lead} and {friend} in a {p['style'].replace('_', ' ')} scene about {t}",
                    "shot": "wide",
                    "camera": "slow pan",
                    "lighting": "soft",
                    "mood": "",
                    "transition": "dissolve",
                    "duration_s": round(sec, 1),
                }
            )
            seq += 1
    return ol, scenes


# ------------------------------------------------------------------ job
def revert_bad_translations(scenes: list[dict], target: str) -> int:
    """Put lines whose machine translation fails the quality gate back to their English original, so that
    translate_scenes translates them again. Scenes edited by hand are left alone. Returns how many were reverted."""
    if target != "km":
        return 0
    n = 0
    for sc in scenes:
        if sc.get("edited"):
            continue
        if sc.get("narration_en") and not script.khmer_translation_ok(sc["narration_en"], sc.get("narration") or ""):
            sc["narration"] = sc.pop("narration_en")
            n += 1
        for d in sc.get("dialogue") or []:
            if d.get("line_en") and not script.khmer_translation_ok(d["line_en"], d.get("line") or ""):
                d["line"] = d.pop("line_en")
                n += 1
    return n


def _untranslated(scenes: list[dict]) -> int:
    """Lines still in English after translation (no English original stored next to them)."""
    n = 0
    for sc in scenes:
        n += bool(sc.get("narration")) and not sc.get("narration_en")
        n += sum(1 for d in sc.get("dialogue") or [] if d.get("line") and not d.get("line_en"))
    return n


def run_retranslate(ctx: JobContext) -> tuple[list[str], dict]:
    """Re-check a finished version's translation with the current quality gate and translate failing or untranslated
    lines again (the story itself is not rewritten)."""
    s = ctx.settings
    pid, version = ctx.params["project_id"], int(ctx.params["version"])
    p = projects.get(s, pid)
    sp = projects.screenplay(s, pid, version) if p else None
    if not p or not sp:
        raise ProviderError("Screenplay version not found")
    t0 = time.time()
    scenes = [dict(sc, dialogue=[dict(d) for d in sc.get("dialogue") or []]) for sc in sp.get("scenes") or []]
    notes = [n for n in sp.get("notes") or [] if "could not be translated" not in n and not n.startswith(("Re-translated", "Khmer dialogue and narration were translated"))]
    try:
        reverted = revert_bad_translations(scenes, p["lang"])
        ctx.progress(10, f"Translating again ({reverted} line(s) failed the quality check)")
        translate_scenes(s, scenes, p["lang"], check=ctx.check)
        missing = _untranslated(scenes)
        ctx.progress(70, "Checking the Khmer lines")
        khmer_issues = polish_khmer(s, p, scenes) if p["lang"] == "km" else []
        notes.append(f"Re-translated: {reverted} line(s) failed the stricter quality check and were translated again")
        if p["lang"] == "km":
            how = "and checked by a second AI model" if khmer_quality.can_judge(s) else "and not checked"
            notes.append(f"Khmer dialogue and narration were translated from English {how}: please read them before you make the film")
        if missing:
            notes.append(f"{missing} line(s) could not be translated and are still in English: edit them, or write a new version")
        data = dict(sp.get("data") or {})
        if p["lang"] == "km" and not data.get("title_km"):
            data["title_km"] = khmer_quality.film_title(s, p["title"], p["idea"])
        data["continuity"] = memory.continuity(s, p["universe"], scenes, target_seconds=float(p["minutes"]) * 60, lang=p["lang"]) + khmer_issues
        projects.save_scenes(s, pid, version, scenes)
        projects.save_screenplay(s, pid, version, status="ready", source=sp["source"], data=data, notes=notes)
    except WorkerShutdown:
        projects.save_screenplay(s, pid, version, status="ready", source=sp["source"], data=sp.get("data") or {}, notes=sp.get("notes") or [])
        raise
    except Exception:
        projects.save_screenplay(s, pid, version, status="ready", source=sp["source"], data=sp.get("data") or {}, notes=sp.get("notes") or [])
        raise
    return [], {"project_id": pid, "version": version, "reverted": reverted, "untranslated": missing, "seconds": round(time.time() - t0, 1)}


def run(ctx: JobContext) -> tuple[list[str], dict]:
    """Worker job 'screenplay': params {project_id, version}; with retranslate=true only the translation is redone."""
    if ctx.params.get("retranslate"):
        return run_retranslate(ctx)
    s = ctx.settings
    pid, version = ctx.params["project_id"], int(ctx.params["version"])
    p = projects.get(s, pid)
    if not p:
        raise ProviderError("Movie project not found")
    notes: list[str] = []
    khmer_issues: list[dict] = []
    sec, n_scenes, n_chapters = plan_counts(float(p["minutes"]))
    t0 = time.time()
    projects.update(s, pid, status="writing")
    prev = projects.screenplay(s, pid, version) or {}
    # restarted or resumed job: keep the saved outline and finished chapters
    resume = prev.get("status") in ("generating", "failed") and (
        prev.get("data") or {}
    ).get("chapters")
    if not resume:
        memory.clear_events(
            s, p["universe"], pid
        )  # a new version replaces this project's earlier scene events
    try:
        source = "template"
        scenes: list[dict] = []
        ol: dict = {}
        if llm.available(s):
            try:
                if resume:
                    ol, source = prev["data"], prev["data"].get("_llm", "ai")
                    scenes = [
                        {k: v for k, v in sc.items() if k != "edited"}
                        for sc in prev.get("scenes") or []
                    ]
                    notes.append(
                        f"Resumed: kept the outline and {len(scenes)} finished scene(s)"
                    )
                else:
                    ctx.progress(
                        3,
                        f"Writing the outline ({n_chapters} chapters, {n_scenes} scenes)",
                    )
                    ol, source = outline(s, p, n_chapters, notes)
                    ol["_llm"] = source
                    memory.from_outline(s, p["universe"], ol, f"{pid}:v{version}")
                    projects.save_screenplay(
                        s,
                        pid,
                        version,
                        status="generating",
                        source=source,
                        data=ol,
                        notes=notes,
                    )
                per = allocate(n_scenes, n_chapters)
                seq = 1
                for ci, n in enumerate(per):
                    if any(
                        sc["chapter"] == ci + 1 for sc in scenes
                    ):  # written before the restart
                        seq += sum(1 for sc in scenes if sc["chapter"] == ci + 1)
                        continue
                    ctx.check()
                    ctx.progress(
                        8 + 80 * ci / n_chapters,
                        f"Writing chapter {ci + 1}/{n_chapters}: {ol['chapters'][ci].get('title', '')}",
                    )
                    got = chapter_scenes(s, p, ol, ci, n, seq, sec, notes)
                    for sc in got:
                        memory.record_scene(
                            s, p["universe"], sc, f"{pid}:v{version}", pid
                        )
                    scenes += got
                    seq += len(got)
                    projects.save_scenes(
                        s, pid, version, scenes
                    )  # checkpoint: a restarted job continues after this chapter
                if len(scenes) < n_scenes:
                    notes.append(
                        f"The AI wrote {len(scenes)} of {n_scenes} planned scenes"
                    )
            except ProviderError as e:
                notes.append(
                    f"AI screenplay failed ({str(e)[:200]}); used the offline three-act template"
                )
                scenes, ol, source = [], {}, "template"
        else:
            notes.append(
                "No text AI available (local Ollama or a Gemini key); used the offline three-act template"
            )
        if source == "template":
            if (
                p["universe"] == pid
            ):  # a stand-alone movie: drop a half-written AI outline from its memory
                memory.reset(s, pid)
            ol, scenes = template(p, n_scenes, n_chapters, sec)
            memory.from_outline(s, p["universe"], ol, f"{pid}:v{version}")
            for sc in scenes:
                memory.record_scene(s, p["universe"], sc, f"{pid}:v{version}", pid)
        elif p["lang"] != "en":
            ctx.progress(90, "Translating dialogue and narration")
            projects.save_scenes(
                s, pid, version, scenes
            )  # checkpoint before the (slow) translation
            missing = translate_scenes(s, scenes, p["lang"], check=ctx.check)
            try:
                ctx.progress(95, "Checking the Khmer lines")
                khmer_issues = [] if p["lang"] != "km" else polish_khmer(s, p, scenes)
                if p["lang"] == "km":
                    ol["title_km"] = khmer_quality.film_title(s, p["title"] or str(ol.get("title") or ""), p["idea"])
                checked = "and checked by a second AI model" if khmer_quality.can_judge(s) else "and not checked"
            except ProviderError as e:
                khmer_issues, checked = [], f"but not checked ({str(e)[:120]})"
            notes.append(
                f"Khmer dialogue and narration were translated from English {checked}: please read them before you "
                "make the film (English kept next to each line)"
            )
            if missing:
                notes.append(
                    f"{missing} line(s) could not be translated and are still in English: edit them, or write a new version"
                )
        ol["scene_seconds"] = round(sec, 1)
        ol["target_seconds"] = round(float(p["minutes"]) * 60)
        issues = memory.continuity(
            s,
            p["universe"],
            scenes,
            target_seconds=float(p["minutes"]) * 60,
            lang=p["lang"],
        )
        ol["continuity"] = issues + khmer_issues
        ol["generation_seconds"] = round(time.time() - t0, 1)
        projects.save_scenes(s, pid, version, scenes)
        projects.save_screenplay(
            s, pid, version, status="ready", source=source, data=ol, notes=notes
        )
        projects.update(
            s,
            pid,
            status="screenplay",
            screenplay_version=version,
            title=p["title"] or str(ol.get("title") or "")[:200],
        )
        try:  # the cast goes into the character library (existing and edited characters are kept)
            from . import characters

            characters.sync(
                s,
                p["universe"],
                p["lang"],
                p["style"],
                narrator=(p.get("config") or {}).get("narration", True),
            )
        except Exception as e:  # noqa: BLE001 - the screenplay itself is done
            notes.append(f"Character library not updated: {str(e)[:120]}")
    except WorkerShutdown:
        raise  # requeued: the next run resumes from the saved outline and chapters
    except Exception:
        projects.save_screenplay(s, pid, version, status="failed", data=ol, notes=notes)
        projects.update(s, pid, status="failed")
        raise
    return [], {
        "project_id": pid,
        "version": version,
        "scenes": len(scenes),
        "source": source,
        "notes": notes,
        "issues": sum(1 for i in issues if i["severity"] in ("warn", "fail")),
        "seconds": ol["generation_seconds"],
    }
