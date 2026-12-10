"""Persistent story memory for a movie or a series ("universe"): characters, relationships, locations, objects,
events, conflicts, synopsis and ending. Scenes are written with a short retrieved context (cast sheet, places,
recent events, open conflicts) instead of one oversized prompt, and finished screenplays are checked for
contradictions against this memory.
"""

from __future__ import annotations

import json
import re
import time
import uuid

from ..config import Settings
from ..db import session

KINDS = (
    "synopsis",
    "character",
    "relationship",
    "location",
    "object",
    "event",
    "conflict",
    "ending",
    "fact",
)
MAX_CONTEXT = 3500  # characters of memory given to one scene-writing call


def _key(s: str) -> str:
    return re.sub(r"\s+", " ", str(s or "").strip().lower())[:120]


def put(
    settings: Settings,
    universe: str,
    kind: str,
    key: str,
    value: dict,
    source: str = "",
) -> None:
    if kind not in KINDS or not _key(key):
        return
    with session(settings) as c:
        c.execute(
            "INSERT INTO story_memory (id, universe, kind, key, value, source, updated_at) VALUES (?,?,?,?,?,?,?) "
            "ON CONFLICT(universe, kind, key) DO UPDATE SET value=excluded.value, source=excluded.source, updated_at=excluded.updated_at",
            (
                uuid.uuid4().hex,
                universe,
                kind,
                _key(key),
                json.dumps(value, ensure_ascii=False),
                source,
                time.time(),
            ),
        )


def items(settings: Settings, universe: str, kind: str | None = None) -> list[dict]:
    with session(settings) as c:
        q = (
            "SELECT kind, key, value, source, updated_at FROM story_memory WHERE universe=?"
            + (" AND kind=?" if kind else "")
            + " ORDER BY updated_at"
        )
        rows = c.execute(q, (universe, kind) if kind else (universe,)).fetchall()
    return [
        {
            "kind": r["kind"],
            "key": r["key"],
            "source": r["source"],
            "updated_at": r["updated_at"],
        }
        | json.loads(r["value"])
        for r in rows
    ]


def summary(settings: Settings, universe: str) -> dict:
    out: dict[str, list[dict]] = {k: [] for k in KINDS}
    for it in items(settings, universe):
        out[it["kind"]].append(it)
    return out


def from_outline(settings: Settings, universe: str, outline: dict, source: str) -> None:
    put(
        settings,
        universe,
        "synopsis",
        "main",
        {
            "title": outline.get("title", ""),
            "logline": outline.get("logline", ""),
            "synopsis": outline.get("synopsis", ""),
        },
        source,
    )
    for ch in outline.get("characters") or []:
        put(
            settings,
            universe,
            "character",
            ch.get("name", ""),
            {
                k: ch.get(k, "")
                for k in (
                    "name",
                    "role",
                    "age",
                    "look",
                    "personality",
                    "voice",
                    "motivation",
                    "speaking_style",
                )
            },
            source,
        )
    for rel in outline.get("relationships") or []:
        put(
            settings,
            universe,
            "relationship",
            f"{rel.get('a', '')}|{rel.get('b', '')}",
            rel,
            source,
        )
    for loc in outline.get("locations") or []:
        put(
            settings,
            universe,
            "location",
            loc.get("name", ""),
            {"name": loc.get("name", ""), "description": loc.get("description", "")},
            source,
        )
    for i, conf in enumerate(outline.get("conflicts") or [outline.get("conflict", "")]):
        if conf:
            put(
                settings,
                universe,
                "conflict",
                f"c{i}",
                {"text": conf, "resolved": False},
                source,
            )
    if outline.get("ending"):
        put(settings, universe, "ending", "main", {"text": outline["ending"]}, source)


def reset(settings: Settings, universe: str) -> None:
    with session(settings) as c:
        c.execute("DELETE FROM story_memory WHERE universe=?", (universe,))


def clear_events(settings: Settings, universe: str, project_id: str) -> None:
    with session(settings) as c:
        c.execute(
            "DELETE FROM story_memory WHERE universe=? AND kind='event' AND key LIKE ?",
            (universe, f"{project_id}:%"),
        )


def record_scene(
    settings: Settings, universe: str, scene: dict, source: str, project_id: str = ""
) -> None:
    put(
        settings,
        universe,
        "event",
        f"{project_id}:{scene['seq']:04d}",
        {
            "seq": scene["seq"],
            "project": project_id,
            "summary": scene.get("summary", ""),
            "characters": scene.get("characters", []),
            "location": scene.get("location", ""),
        },
        source,
    )
    loc = str(scene.get("location") or "").strip()
    if loc and not [
        x for x in items(settings, universe, "location") if x["key"] == _key(loc)
    ]:
        put(
            settings,
            universe,
            "location",
            loc,
            {"name": loc, "description": "", "first_seen": scene["seq"]},
            source,
        )


def context(settings: Settings, universe: str, *, recent: int = 6) -> str:
    """Bounded memory text for the next scene batch: cast sheet, places, open conflicts, recent events."""
    m = summary(settings, universe)
    parts = []
    syn = (m["synopsis"] or [{}])[0]
    if syn.get("synopsis"):
        parts.append(f"Story: {syn['synopsis'][:500]}")
    cast = [
        f"- {c.get('name')}: {c.get('role', '')}; {c.get('personality', '')}; speaks {c.get('speaking_style', '')}; wants {c.get('motivation', '')}"
        for c in m["character"]
    ]
    if cast:
        parts.append(
            "Characters (keep names, personalities and motivations consistent):\n"
            + "\n".join(cast)
        )
    rel = [
        f"- {r.get('a')} & {r.get('b')}: {r.get('relation', '')}"
        for r in m["relationship"]
    ]
    if rel:
        parts.append("Relationships:\n" + "\n".join(rel))
    if m["location"]:
        parts.append(
            "Places: "
            + "; ".join(
                f"{x.get('name')}"
                + (f" ({x['description'][:80]})" if x.get("description") else "")
                for x in m["location"]
            )
        )
    open_c = [x["text"] for x in m["conflict"] if not x.get("resolved")]
    if open_c:
        parts.append("Open conflicts: " + " | ".join(open_c))
    ev = sorted(m["event"], key=lambda x: x.get("seq", 0))
    if ev:
        older = len(ev) - recent
        if older > 0:
            parts.append(
                f"Earlier ({older} scenes): "
                + " ".join(x.get("summary", "") for x in ev[:older])[-900:]
            )
        parts.append(
            "Most recent scenes:\n"
            + "\n".join(f"{x.get('seq')}. {x.get('summary', '')}" for x in ev[-recent:])
        )
    text = "\n".join(parts)
    return text[-MAX_CONTEXT:] if len(text) > MAX_CONTEXT else text


def continuity(
    settings: Settings,
    universe: str,
    scenes: list[dict],
    *,
    target_seconds: float,
    lang: str,
) -> list[dict]:
    """Rule-based contradiction and quality checks (measured from the records; no AI judgement)."""
    issues: list[dict] = []
    cast = {
        _key(c.get("name", "")): c.get("name", "")
        for c in items(settings, universe, "character")
    }

    def add(sev: str, code: str, detail: str, seq: int | None = None) -> None:
        issues.append({"severity": sev, "code": code, "scene": seq, "detail": detail})

    seen_lines: dict[str, int] = {}
    for sc in scenes:
        seq = sc["seq"]
        for name in sc.get("characters") or []:
            if _key(name) not in cast and not _close(_key(name), cast):
                add("warn", "unknown_character", f"'{name}' is not in the cast", seq)
        for d in sc.get("dialogue") or []:
            who = _key(d.get("character", ""))
            if (
                who
                and who not in cast
                and who not in ("narrator",)
                and not _close(who, cast)
            ):
                add(
                    "warn",
                    "unknown_speaker",
                    f"'{d.get('character')}' speaks but is not in the cast",
                    seq,
                )
            line = _key(d.get("line", ""))
            if len(line) > 12:
                if line in seen_lines:
                    add(
                        "warn",
                        "repeated_line",
                        f"same line as scene {seen_lines[line]}: “{d.get('line', '')[:60]}”",
                        seq,
                    )
                seen_lines.setdefault(line, seq)
        if not str(sc.get("narration") or "").strip() and not sc.get("dialogue"):
            add("fail", "empty_scene", "no narration and no dialogue", seq)
        for d in sc.get("dialogue") or []:
            if _key(d.get("character", "")) in cast and _key(
                d.get("character", "")
            ) not in {_key(n) for n in sc.get("characters") or []}:
                add(
                    "info",
                    "speaker_not_listed",
                    f"{d.get('character')} speaks but is not listed in the scene's characters",
                    seq,
                )
                break
    if not scenes:
        add("fail", "no_scenes", "the screenplay has no scenes")
    total = sum(float(s.get("duration_s") or 0) for s in scenes)
    if scenes and abs(total - target_seconds) > max(20.0, 0.25 * target_seconds):
        add(
            "warn",
            "duration",
            f"scene durations add up to {total:.0f}s for a {target_seconds:.0f}s target",
        )
    words = sum(_spoken_len(s, lang) for s in scenes)
    rate = words / target_seconds if target_seconds else 0
    lo, hi = (
        (1.2, 3.2) if lang == "en" else (4.0, 14.0)
    )  # en: words/s; km: Khmer characters/s (no spaces between words)
    if scenes and not lo <= rate <= hi:
        add(
            "warn",
            "spoken_length",
            f"spoken text {'too short' if rate < lo else 'too long'} for the duration "
            f"({rate:.1f} {'words' if lang == 'en' else 'characters'}/s; expected {lo}-{hi})",
        )
    if not items(settings, universe, "ending"):
        add("info", "no_ending", "no ending recorded in story memory")
    return issues


def _close(name: str, cast: dict[str, str]) -> bool:
    """'Sokha' vs 'Sokha the guardian': same character written longer or shorter."""
    return any(name and k and (name in k or k in name) for k in cast)


def _spoken_len(sc: dict, lang: str) -> int:
    text = " ".join(
        [str(sc.get("narration") or "")]
        + [str(d.get("line") or "") for d in sc.get("dialogue") or []]
    )
    if lang == "en":
        return len(text.split())
    return len(re.sub(r"\s+", "", text))
