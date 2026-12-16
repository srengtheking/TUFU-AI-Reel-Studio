"""Texts the owner corrected or approved. Every correction is a new row (nothing is overwritten): the AI's words, the corrected words, why,
and where it belongs. Approved texts of the same category are shown to the text AI as examples in later prompts; no model is trained."""

from __future__ import annotations

import time
import uuid

from pydantic import BaseModel, Field

from .config import Settings
from .db import session

KINDS = ("script", "dialogue", "title", "description", "caption", "translation")


class EntryIn(BaseModel):
    lang: str = Field(default="km", pattern=r"^(km|en)$")
    kind: str = Field(default="script", pattern="^(" + "|".join(KINDS) + ")$")
    category: str = Field(default="", max_length=60)
    topic: str = Field(default="", max_length=300)
    original: str = Field(default="", max_length=10000)
    final: str = Field(min_length=2, max_length=10000)
    reason: str = Field(default="", max_length=500)
    ref: str = Field(default="", max_length=120)
    approved: bool = False


def _row(r) -> dict:  # type: ignore[no-untyped-def]
    return dict(r) | {"approved": bool(r["approved"])}


def add(settings: Settings, e: EntryIn) -> dict:
    """A correction (original and final differ) or an approved text. The same final text for the same place is kept once."""
    with session(settings) as c:
        old = c.execute("SELECT * FROM text_library WHERE ref=? AND kind=? AND lang=? AND final=?", (e.ref, e.kind, e.lang, e.final)).fetchone()
        if old:
            if e.approved and not old["approved"] or e.reason and not old["reason"]:
                c.execute("UPDATE text_library SET approved=MAX(approved,?), reason=CASE reason WHEN '' THEN ? ELSE reason END WHERE id=?",
                          (int(e.approved), e.reason.strip(), old["id"]))
            rid = old["id"]
        else:
            rid = uuid.uuid4().hex
            c.execute("INSERT INTO text_library (id, lang, kind, category, topic, original, final, reason, ref, approved, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                      (rid, e.lang, e.kind, e.category, e.topic, e.original, e.final, e.reason.strip(), e.ref, int(e.approved), time.time()))
        return _row(c.execute("SELECT * FROM text_library WHERE id=?", (rid,)).fetchone())


def approve(settings: Settings, eid: str, on: bool) -> dict | None:
    with session(settings) as c:
        c.execute("UPDATE text_library SET approved=? WHERE id=?", (int(on), eid))
        r = c.execute("SELECT * FROM text_library WHERE id=?", (eid,)).fetchone()
    return _row(r) if r else None


def entries(settings: Settings, lang: str = "", approved: bool | None = None, limit: int = 200) -> list[dict]:
    with session(settings) as c:
        rows = c.execute("SELECT * FROM text_library WHERE (?='' OR lang=?) AND (? IS NULL OR approved=?) ORDER BY created_at DESC LIMIT ?",
                         (lang, lang, approved, approved, limit)).fetchall()
    return [_row(r) for r in rows]


def delete(settings: Settings, eid: str) -> bool:
    with session(settings) as c:
        return c.execute("DELETE FROM text_library WHERE id=?", (eid,)).rowcount > 0


def examples(settings: Settings, lang: str, category: str = "", kind: str = "script", n: int = 2, chars: int = 900) -> str:
    """Prompt text with approved examples (same category first) and recent corrections, or ""."""
    ok = [x for x in entries(settings, lang, True) if x["kind"] == kind]
    ok.sort(key=lambda x: x["category"] != category)  # stable: newest first inside each group
    fixes = [x for x in entries(settings, lang) if x["original"] and x["original"] != x["final"] and x["reason"]][:3]
    out = ""
    if ok:
        out += "Texts the owner approved. Follow their language and tone, do not copy their content:\n" + "\n---\n".join(x["final"][:chars] for x in ok[:n]) + "\n"
    if fixes:
        out += "Mistakes the owner corrected before. Do not repeat them:\n" + "\n".join(f"- {x['reason'][:200]}" for x in fixes) + "\n"
    return out
