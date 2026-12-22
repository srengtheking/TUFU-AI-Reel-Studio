"""Khmer quality director: finds bad Khmer, corrects it at most once, checks again, then passes it or asks the owner.

Three kinds of evidence, kept apart in every result:
* ``rules``  certain facts: letters no Khmer word can have, other scripts, loops (textcheck), an unfinished last sentence, missing names.
* ``words``  pieces that are in no dictionary (media/khmer_dict): invented words, but also real names. Only a large share counts as a fault.
* ``ai``     a second look by the text AI at meaning, grammar and naturalness. It quotes the exact words; a quote that is not in the text is
             dropped. It can be wrong, and it is never asked of the small local model, which writes such mistakes itself.
A pass means "no fault found", not "good Khmer": only a person can say that (language review, approved library).
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Iterable
from dataclasses import replace

from . import amounts, textcheck
from .config import Settings
from .media import khmer_dict
from .providers import ProviderError

log = logging.getLogger(__name__)
UNKNOWN_MAX = (
    0.10  # share of unknown syllables; 9 of 10 human sentences stay below 0.06
)
KINDS = (
    "invented_word",
    "spelling",
    "grammar",
    "unnatural",
    "mixed_language",
    "wrong_meaning",
    "incomplete",
    "wrong_name",
    "repetition",
)
_SCHEMA = {
    "type": "object",
    "properties": {
        "issues": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "quote": {"type": "string"},
                    "kind": {"type": "string", "enum": list(KINDS)},
                    "severity": {"type": "string", "enum": ["error", "minor"]},
                    "why": {"type": "string"},
                    "better": {"type": "string"},
                },
                "required": ["quote", "kind", "severity", "why", "better"],
            },
        }
    },
    "required": ["issues"],
}


def rules(text: str, names: tuple[str, ...] = ()) -> dict:
    """Checks without AI: {"issues": [...], "unknown_share", "unknown_words"}."""
    issues = [
        {
            "quote": i["text"],
            "kind": i["kind"],
            "severity": "error",
            "why": i["message"],
            "better": i["fix"] or "",
            "by": "rules",
        }
        for i in textcheck.proofread(text, "km")["issues"]
        if i["severity"] == "error"
    ]
    if text.strip() and not textcheck.is_khmer(text):
        issues.append(
            {
                "quote": text[:60],
                "kind": "mixed_language",
                "severity": "error",
                "why": "Most of the text is not Khmer",
                "better": "",
                "by": "rules",
            }
        )
    last = text.strip().splitlines()[-1].strip() if text.strip() else ""
    if not last:
        issues.append(
            {
                "quote": "",
                "kind": "incomplete",
                "severity": "error",
                "why": "There is no text",
                "better": "",
                "by": "rules",
            }
        )
    elif re.search(r"[,;:៖–-]$|(?:និង|ដែល|ដោយ|ពី|ទៅ​កាន់)$", last):
        issues.append(
            {
                "quote": last[-40:],
                "kind": "incomplete",
                "severity": "error",
                "why": "The last sentence is not finished",
                "better": "",
                "by": "rules",
            }
        )
    lines = [x.strip() for x in text.splitlines() if x.strip()]
    for x in dict.fromkeys(x for x in lines if lines.count(x) > 1):
        issues.append(
            {
                "quote": x[:80],
                "kind": "repetition",
                "severity": "error",
                "why": "The same line appears more than once",
                "better": "",
                "by": "rules",
            }
        )
    share, words = khmer_dict.unknown(text, names)
    if share > UNKNOWN_MAX:
        issues.append(
            {
                "quote": ", ".join(words[:8]),
                "kind": "invented_word",
                "severity": "error",
                "why": f"{share:.0%} of the text is in no Khmer dictionary",
                "better": "",
                "by": "words",
            }
        )
    return {"issues": issues, "unknown_share": share, "unknown_words": words}


def reported(data: object) -> list[str]:
    """Name spellings anywhere in an answer: {"names": [{"khmer": ...}]}."""
    if isinstance(data, list):
        return [n for x in data for n in reported(x)]
    if not isinstance(data, dict):
        return []
    rows = data.get("names")
    own = (
        [str(x["khmer"]) for x in rows if isinstance(x, dict) and x.get("khmer")]
        if isinstance(rows, list)
        else []
    )
    return own + [n for k, v in data.items() if k != "names" for n in reported(v)]


def garbled(data: object) -> str:
    """A quick look at a fresh answer of the text AI: what is certainly wrong with its Khmer ("" = nothing certain). Live finding (2026-12-16):
    a small cloud model answered in Thai, mixed Thai letters into Khmer words and once wrote a paragraph of syllables without sense.
    """

    def texts(x: object) -> list[str]:
        if isinstance(x, str):
            return (
                [x] if textcheck.is_khmer(x) or re.search(r"[\u0E00-\u0EFF]", x) else []
            )
        return [
            t
            for v in (
                x.values() if isinstance(x, dict) else x if isinstance(x, list) else ()
            )
            for t in texts(v)
        ]

    found = texts(data)
    for t in found:
        bad = [
            i["text"]
            for i in textcheck.proofread(t, "km")["issues"]
            if i["kind"] == "script" and i["severity"] == "error"
        ]
        if bad or not textcheck.is_khmer(t):
            return f"letters of another language ({', '.join(bad[:3]) or t[:20]})"
    share, words = (
        khmer_dict.unknown(" ".join(found), film_names({}, reported(data)))
        if found
        else (0.0, [])
    )
    return f"{share:.0%} unknown words ({', '.join(words[:3])})" if share > 0.15 else ""


def can_judge(settings: Settings) -> bool:
    """Only the cloud model may judge; the local one does not know good Khmer from bad."""
    from .providers import llm, ollama

    return llm.order(ollama.km_settings(settings))[0] == "gemini"


def judge(
    settings: Settings,
    text: str,
    topic: str = "",
    kind: str = "narration",
    source: str = "",
    people: str = "",
) -> list[dict]:
    """The text AI reads for meaning and grammar. ``source``: the English text when this is a translation."""
    from .assistant import common
    from .providers import llm, ollama

    prompt = (
        f"You are a strict native Khmer editor. Check this Khmer {kind}"
        + (f" about: {topic[:300]}" if topic else "")
        + ".\n"
        "Report only real problems a Khmer reader would notice: words that do not exist, wrong spelling, wrong grammar, unnatural phrases, "
        "other languages inside the Khmer, unfinished sentences, sentences without sense, and wrong meaning"
        + (" compared with the source" if source else "")
        + ". Do not report style preferences, correct names, or numbers. "
        "'quote' is copied character for character from the text. 'better' is the corrected fragment in Khmer that can replace the quote. "
        "'why' is one short English sentence. severity 'error' = wrong or makes no sense; 'minor' = understandable but awkward. "
        "An empty list is a good answer.\n\n"
        + (common.untrusted("SOURCE", source, 4000) + "\n" if source else "")
        + (
            common.untrusted(
                "WHO SPEAKS (check pronouns and politeness against this)", people, 2000
            )
            + "\n"
            if people
            else ""
        )
        + common.untrusted("KHMER TEXT", text, 6000)
    )
    d = llm.generate_json(
        replace(ollama.km_settings(settings), text_judge=True),
        prompt,
        _SCHEMA,
        system=common.GUARD,
        temperature=0.1,
    )
    out = []
    for i in (d.get("issues") or [])[:40]:
        q, better = (
            str(i.get("quote") or "").strip(),
            str(i.get("better") or "").strip(),
        )
        if not q or q not in text or q == better:
            continue
        out.append(
            {
                "quote": q[:300],
                "kind": i.get("kind") if i.get("kind") in KINDS else "unnatural",
                "severity": "error" if i.get("severity") == "error" else "minor",
                "why": str(i.get("why") or "")[:240],
                "better": better[:400],
                "by": "ai",
                "model": str(d.get("_llm", "")),
            }
        )
    return out


def check(
    settings: Settings,
    text: str,
    topic: str = "",
    names: tuple[str, ...] = (),
    kind: str = "narration",
    source: str = "",
) -> dict:
    """{"status": "pass" | "fail" | "unchecked", "issues", "unknown_share", "unknown_words", "ai_checked", "note"}"""
    r = rules(text, names)
    ai_checked, note = False, ""
    if can_judge(settings) and text.strip():
        try:
            r["issues"] += judge(settings, text, topic, kind, source)
            ai_checked = True
        except ProviderError as e:
            note = f"Meaning and grammar were not checked: {str(e)[:160]}"
    else:
        note = "Meaning and grammar were not checked: that needs Gemini."
    failed = any(i["severity"] == "error" for i in r["issues"])
    return r | {
        "status": "fail" if failed else "pass" if ai_checked else "unchecked",
        "ai_checked": ai_checked,
        "note": note,
    }


def apply_fixes(text: str, issues: list[dict]) -> tuple[str, int]:
    """Replace each quoted fragment by its correction. Certain spelling fixes come from the proofreader."""
    n = 0
    for i in sorted(
        (x for x in issues if x["by"] == "ai" and x["better"]),
        key=lambda x: -len(x["quote"]),
    ):
        if (
            i["quote"] in text
            and 0.2 <= len(i["better"]) / len(i["quote"]) <= 5
            and textcheck.is_khmer(i["better"])
        ):
            text = text.replace(i["quote"], i["better"], 1)
            n += 1
    r = textcheck.proofread(text, "km")
    return (
        (r["corrected"], n + 1) if r["counts"]["error"] and r["changed"] else (text, n)
    )


def improve(
    settings: Settings,
    text: str,
    topic: str = "",
    names: tuple[str, ...] = (),
    kind: str = "narration",
    source: str = "",
) -> dict:
    """Check, correct once, check again. ``text`` is the best version; ``status`` says whether the owner must look."""
    first = check(settings, text, topic, names, kind, source)
    out = first | {"text": text, "original": text, "corrected": 0}
    if first["status"] != "fail":
        return out
    fixed, n = apply_fixes(text, first["issues"])
    if not n or fixed == text:
        return out
    second = check(settings, fixed, topic, names, kind, source)
    if sum(i["severity"] == "error" for i in second["issues"]) > sum(
        i["severity"] == "error" for i in first["issues"]
    ):
        return out  # the correction made it worse: keep the original for the owner
    return second | {
        "text": fixed,
        "original": text,
        "corrected": n,
        "before": first["issues"],
    }


def dialogue_guide(settings: Settings, source: str) -> str:
    """Only disclose matched spellings. Notes and TTS pronunciations stay local."""
    from . import lexicon
    from .assistant import common

    entries = lexicon.entries(settings, "km")
    names = {e["term"] for e in entries if e["kind"] == "name"}
    hits = lexicon.find_variants(source, entries)
    pairs = {(h["found"], h["term"]) for h in hits if re.search("[ក-អ]", h["term"])}
    ranked = sorted(pairs, key=lambda p: (p[1] not in names, -len(p[0]), p))
    guide = (
        "Use natural spoken Cambodian dialogue. Match emotion, age, relationship and politeness when known. "
        "Keep character names, pronouns, titles, powers and technique names consistent across scenes. "
        "Avoid literal idioms. Do not invent relationships or add stage directions. "
        "Use suggested spellings only when the meaning fits.\n"
    )
    if ranked:
        guide += (
            common.untrusted(
                "SOURCE AND KHMER SPELLINGS",
                json.dumps(ranked[:24], ensure_ascii=False),
                2400,
            )
            + "\n"
        )
    return guide


def film_names(glossary: dict[str, str], people: Iterable[str] = ()) -> tuple[str, ...]:
    """Khmer spellings of names and invented film words. A name is in no dictionary, but it is not a mistake."""
    texts = [*glossary, *glossary.values(), *people]
    return tuple(
        dict.fromkeys(
            w for t in texts for w in (t, *t.split()) if re.search("[ក-អ]", w)
        )
    )


NOT_NAMES = set("i who what where when why how he she it we you they this that yes no the a an and but so my your his her our".split())


def latin_words(km: str) -> list[str]:
    """Names left in Latin letters: a Khmer voice cannot say them. Abbreviations such as CEO are read letter by letter and may stay."""
    return [w for w in re.findall(r"[A-Za-z]{2,}", km) if not w.isupper()]


def _new_names(answer: dict, source: str) -> dict[str, str]:
    """Spellings the translator reports for this line. Only capitalised words that really stand in the source count as names."""
    out = {}
    for x in answer.get("names") or []:
        if not isinstance(x, dict):
            continue
        name, km = str(x.get("source") or "").strip(), str(x.get("khmer") or "").strip()
        if (
            1 < len(name) <= 60
            and name in source
            and name.casefold() not in NOT_NAMES
            and (name[0].isupper() or not name[0].isascii())
            and 0 < len(km) <= 60
            and re.search("[ក-អ]", km)
            and textcheck.is_khmer(km)
        ):
            out[name] = km
    return out


def polish_lines(
    settings: Settings,
    lines: list[dict],
    story: str = "",
    *,
    translate: bool = False,
    names: tuple[str, ...] = (),
    spellings: dict[str, str] | None = None,
) -> tuple[list[str], list[dict]]:
    """Film lines were translated word for word; say them as a Cambodian would, then let the second model judge them.
    ``lines``: {"en", "km", "who", "where"}. Returns the best Khmer per line and the problems that remain ({"line": index, ...}).
    A rewritten line is used only when the rules find no error in it. ``names``: known Khmer spellings; ``spellings`` receives new ones.
    """
    from .assistant import common
    from .providers import llm, ollama

    best, left = ["" if translate else x["km"] for x in lines], []
    if not lines or not can_judge(settings):
        return best, left
    found: dict[str, str] = spellings if spellings is not None else {}
    s = ollama.km_settings(settings)
    schema = {
        "type": "object",
        "required": ["lines"],
        "properties": {
            "lines": {
                "type": "array",
                "items": {
                    "type": "object",
                    "required": ["id", "khmer"],
                    "properties": {
                        "id": {"type": "integer"},
                        "khmer": {"type": "string"},
                        **(
                            {
                                "names": {
                                    "type": "array",
                                    "items": {
                                        "type": "object",
                                        "required": ["source", "khmer"],
                                        "properties": {
                                            "source": {"type": "string"},
                                            "khmer": {"type": "string"},
                                        },
                                    },
                                }
                            }
                            if translate
                            else {}
                        ),
                    },
                },
            }
        },
    }
    for a in range(0, len(lines), 12):
        part = range(a, min(a + 12, len(lines)))
        if translate:
            table = json.dumps([dict(lines[i], id=i) for i in part], ensure_ascii=False)
            prompt = (
                "Translate each source subtitle into Khmer. Detect its language. Return exactly one Khmer line per id. "
                "Fit each duration in seconds. Use previous dialogue only as context. Use character_notes for relationship, "
                "pronouns and register. Respect the emotion without adding dialogue. When a draft is supplied, rewrite it "
                "more briefly in conversational Khmer. Aim for the length ratio seconds / measured_seconds when available. "
                "Preserve intent, names, numbers, negations and plot facts. Never cut a word to save time. "
                "Khmer ម៉ឺន is 10,000: 30K is ៣ ម៉ឺន and 380 thousand is ៣៨ ម៉ឺន. Never add a currency the source does not name. An earlier_translation is how the "
                "same character said the same words before: keep it when it fits this moment. When a problem is given, the draft was refused: "
                "correct exactly that problem and keep the rest. A character orders, begs or suggests: use the Khmer particle that carries it "
                "(such as តោះ, ចុះ, ណា, សិន), not a word for word verb. "
                "names: every proper name in the source line with the Khmer spelling you used; spell a known name as listed.\n"
                + dialogue_guide(
                    settings,
                    "\n".join(
                        lines[i]["source"] + "\n" + lines[i]["who"] for i in part
                    ),
                )
                + common.untrusted("PREVIOUS DIALOGUE", story, 1800)
                + "\n"
                + common.untrusted("LINES", table, len(table))
            )
        else:
            table = "\n".join(
                f"{i}. [{lines[i]['who']}; {lines[i].get('where', '')}] EN: {lines[i]['en']} | DRAFT: {lines[i]['km']}"
                for i in part
            )
            prompt = (
                "You are a Cambodian screenwriter. The drafts below were translated word for word from English and sound foreign. "
                "Write each line again in natural Khmer, as a Cambodian audience expects it in a film. Keep the meaning, the speaker's age and relation "
                "(correct pronouns such as តា, ចៅ, លោកតា, ខ្ញុំ) and the length or shorter. Replace English images that make no sense in Khmer by plain words. "
                "Dialogue is everyday spoken Khmer, narration is simple literary Khmer. No English words, no notes.\n\n"
                + common.untrusted("STORY", story, 1500)
                + "\n"
                + common.untrusted("LINES", table, 9000)
            )
        d = llm.generate_json(s, prompt, schema, system=common.GUARD, temperature=0.4)
        results = d.get("lines") or []
        if translate and (
            not isinstance(results, list)
            or len(results) != len(part)
            or any(
                not isinstance(x, dict) or type(x.get("id")) is not int for x in results
            )
            or {x["id"] for x in results} != set(part)
        ):
            continue
        for x in results:
            i, km = x.get("id"), str(x.get("khmer") or "").strip()
            if translate and i in part:
                fresh = {
                    k: v
                    for k, v in _new_names(x, lines[i]["source"]).items()
                    if k not in found
                }
                found |= fresh
                faults = [
                    q
                    for q in rules(km, film_names(found) + names)["issues"]
                    if q["severity"] == "error"
                ]
                if foreign := latin_words(km):
                    faults = [
                        *faults,
                        {"quote": " ".join(foreign)[:120], "kind": "spelling", "why": "Write this name in Khmer letters, as listed in the glossary"},
                    ]
                if wrong := amounts.fault(lines[i]["source"], km):
                    faults = [*faults, wrong]
                if faults or len(km) > 500:
                    left.append(
                        {
                            "quote": km[:300],
                            "kind": "incomplete",
                            "severity": "error",
                            "why": "The line is too long",
                            "better": "",
                            "by": "rules",
                            **(faults[0] if faults else {}),
                            "line": i,
                            "draft": km[:500],
                        }
                    )
                else:
                    best[i] = km
                continue
            if (
                i in part
                and km
                and len(km) <= max(40, 1.6 * len(best[i]))
                and not any(q["severity"] == "error" for q in rules(km)["issues"])
            ):
                best[i] = km
        if translate:
            part = [
                i for i in part if best[i]
            ]  # one refused line must not spare the others the second opinion
            if not part:
                continue
        people = (
            "\n".join(
                dict.fromkeys(
                    f"{lines[i]['who']}: {lines[i]['character_notes']}"
                    for i in part
                    if lines[i].get("character_notes")
                )
            )
            if translate
            else ""
        )
        for issue in judge(
            settings,
            "\n".join(best[i] for i in part),
            "" if translate else story[:300],
            "film dialogue and narration",
            "\n".join(lines[i]["source" if translate else "en"] for i in part),
            **({"people": people} if people else {}),
        ):
            i = next((i for i in part if issue["quote"] in best[i]), None)
            if i is None:
                continue
            fixed, n = apply_fixes(best[i], [issue])
            if n and not (translate and amounts.fault(lines[i]["source"], fixed)) and not any(
                q["severity"] == "error"
                for q in rules(fixed, film_names(found) + names)["issues"]
            ):
                best[i] = fixed
            elif issue["severity"] == "error":
                left.append(issue | {"line": i, "draft": best[i]})
    return best, left


def film_title(settings: Settings, title: str, story: str = "") -> str:
    """A Khmer title for a Khmer film whose title is in English; "" when there is none that passes the rules."""
    from .assistant import common
    from .providers import llm, ollama

    if (
        not title.strip()
        or re.search(r"[\u1780-\u17ff]", title)
        or not can_judge(settings)
    ):
        return ""
    schema = {
        "type": "object",
        "required": ["khmer"],
        "properties": {"khmer": {"type": "string"}},
    }
    prompt = (
        "Give the Khmer title of this film as a Cambodian cinema would print it: 1-6 words, natural Khmer, the same meaning, no English, no quotes.\n\n"
        + common.untrusted("TITLE", title, 200)
        + "\n"
        + common.untrusted("STORY", story, 800)
    )
    try:
        km = str(
            llm.generate_json(
                ollama.km_settings(settings),
                prompt,
                schema,
                system=common.GUARD,
                temperature=0.3,
            ).get("khmer")
            or ""
        ).strip(' "“”«»។\n')
    except ProviderError:
        return ""
    bad = (
        len(km) > 60
        or not re.search(r"[\u1780-\u17ff]", km)
        or re.search(r"[A-Za-z]", km)
    )
    return (
        "" if bad or any(q["severity"] == "error" for q in rules(km)["issues"]) else km
    )


def summary(r: dict, n: int = 3) -> str:
    bad = [i for i in r["issues"] if i["severity"] == "error"]
    return "; ".join(f"“{i['quote'][:50]}”: {i['why']}" for i in bad[:n]) or r.get(
        "note", ""
    )
