"""Custom vocabulary + name and pronunciation dictionary (English and Khmer).

One entry = the correct written form (``term``), optionally how the voice should say it (``spoken``, a respelling
the TTS reads instead of the term) and common wrong forms (``variants``: misspellings or what speech recognition
writes instead). Used by:

- TTS (``voices.narrate`` / preview): the term is replaced by its spoken form before synthesis and the timed
  words are mapped back, so captions still show the written form.
- Transcription: the terms are given to Whisper as a prompt (vocabulary hint) and variants in the result are
  corrected to the term.
- Proofreading and the caption editor: variants are reported as suggestions.

The dictionary is local data; nothing is sent anywhere.
"""

from __future__ import annotations

import csv
import io
import json
import re
import time
import uuid

from pydantic import BaseModel, Field, field_validator

from .config import Settings
from . import languages
from .db import immediate, session

KINDS = ("vocab", "name", "place", "brand", "term")
LANGS = tuple(languages.REGISTRY)
MAX_ENTRIES = 150_000
_CSV_INJECTION = ("=", "+", "-", "@", "\t", "\r")


class LexiconError(ValueError):
    pass


def _clean(s: str, limit: int = 120) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip()[:limit]


class EntryIn(BaseModel):
    lang: str
    term: str = Field(min_length=1, max_length=120)
    spoken: str = Field(default="", max_length=200)
    variants: list[str] = Field(default_factory=list, max_length=30)
    kind: str = Field(default="vocab", pattern=r"^(vocab|name|place|brand|term)$")
    note: str = Field(default="", max_length=300)

    @field_validator("lang")
    @classmethod
    def _lang(cls, value: str) -> str:
        return languages.check(value, "dictionary")

    @field_validator("term", "spoken", "note")
    @classmethod
    def _strip(cls, v: str) -> str:
        return _clean(v, 300)

    @field_validator("variants")
    @classmethod
    def _vars(cls, v: list[str]) -> list[str]:
        out: list[str] = []
        for x in v:
            x = _clean(x)
            if x and x not in out:
                out.append(x)
        return out


def _row(r) -> dict:  # type: ignore[no-untyped-def]
    d = dict(r)
    d["variants"] = json.loads(d.get("variants") or "[]")
    return d


def entries(settings: Settings, lang: str | None = None) -> list[dict]:
    q, args = "SELECT * FROM lexicon", ()
    if lang:
        q, args = q + " WHERE lang=?", (lang,)
    with session(settings) as c:
        return [_row(r) for r in c.execute(q + " ORDER BY lang, term COLLATE NOCASE", args).fetchall()]


def get(settings: Settings, eid: str) -> dict | None:
    with session(settings) as c:
        r = c.execute("SELECT * FROM lexicon WHERE id=?", (eid,)).fetchone()
    return _row(r) if r else None


def _validate(e: EntryIn) -> None:
    if not e.term.strip(" \u200b"):
        raise LexiconError("A term cannot be empty")
    if e.term in e.variants:
        raise LexiconError("A wrong form cannot be the same as the correct term")
    if e.spoken and e.spoken == e.term:
        e.spoken = ""


def add(settings: Settings, e: EntryIn) -> dict:
    _validate(e)
    now = time.time()
    with session(settings) as c:
        if c.execute("SELECT COUNT(*) FROM lexicon").fetchone()[0] >= MAX_ENTRIES:
            raise LexiconError(f"The dictionary is full ({MAX_ENTRIES} entries)")
        if c.execute("SELECT 1 FROM lexicon WHERE lang=? AND term=?", (e.lang, e.term)).fetchone():
            raise LexiconError(f"'{e.term}' is already in the dictionary")
        eid = uuid.uuid4().hex
        c.execute("INSERT INTO lexicon (id, lang, term, spoken, variants, kind, note, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
                  (eid, e.lang, e.term, e.spoken, json.dumps(e.variants, ensure_ascii=False), e.kind, e.note, now, now))
    return get(settings, eid)  # type: ignore[return-value]


def update(settings: Settings, eid: str, e: EntryIn) -> dict:
    _validate(e)
    with session(settings) as c:
        if not c.execute("SELECT 1 FROM lexicon WHERE id=?", (eid,)).fetchone():
            raise LexiconError("Entry not found")
        if c.execute("SELECT 1 FROM lexicon WHERE lang=? AND term=? AND id!=?", (e.lang, e.term, eid)).fetchone():
            raise LexiconError(f"'{e.term}' is already in the dictionary")
        c.execute("UPDATE lexicon SET lang=?, term=?, spoken=?, variants=?, kind=?, note=?, updated_at=? WHERE id=?",
                  (e.lang, e.term, e.spoken, json.dumps(e.variants, ensure_ascii=False), e.kind, e.note, time.time(), eid))
    return get(settings, eid)  # type: ignore[return-value]


def delete(settings: Settings, eid: str) -> bool:
    with session(settings) as c:
        return c.execute("DELETE FROM lexicon WHERE id=?", (eid,)).rowcount > 0


# ------------------------------------------------------------------ CSV
CSV_FIELDS = ["lang", "term", "spoken", "variants", "kind", "note"]


def _safe_cell(v: str) -> str:
    return "'" + v if v.startswith(_CSV_INJECTION) else v


def export_csv(settings: Settings) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(CSV_FIELDS)
    for e in entries(settings):
        w.writerow([_safe_cell(str(x)) for x in (e["lang"], e["term"], e["spoken"], " | ".join(e["variants"]), e["kind"], e["note"])])
    return buf.getvalue()


def import_csv(settings: Settings, text: str, dry_run: bool = True) -> dict:
    """Columns lang, term, spoken, variants (separated by |), kind, note. Existing terms are updated."""
    rows = csv.DictReader(io.StringIO(text.lstrip("\ufeff")))
    if not {"lang", "term"} <= set(rows.fieldnames or []):
        raise LexiconError("CSV needs at least the columns lang and term")
    total = 0
    errors: list[str] = []
    pending: dict[tuple[str, str], tuple[str, str, str, str]] = {}
    for total, r in enumerate(rows, 1):
        if total > MAX_ENTRIES:
            raise LexiconError(f"CSV exceeds {MAX_ENTRIES} rows")
        try:
            term = (r.get("term") or "").strip()
            term = term[1:] if term.startswith("'") and term[1:2] in _CSV_INJECTION else term
            kind = (r.get("kind") or "vocab").strip().lower() or "vocab"
            e = EntryIn(lang=(r.get("lang") or "").strip(), term=term, spoken=r.get("spoken") or "",
                        variants=(r.get("variants") or "").split("|"), kind="vocab" if kind == "word" else kind,
                        note=r.get("note") or "")
            e.variants = [v for v in e.variants if v != e.term and v.strip(" \u200b")]
            _validate(e)
        except ValueError as ex:
            if len(errors) < 50:
                errors.append(f"Row {total + 1}: {str(ex).splitlines()[0][:160]}")
            continue
        pending[e.lang, e.term] = (e.spoken, json.dumps(e.variants, ensure_ascii=False), e.kind, e.note)
    with session(settings) as c, immediate(c):
        existing = set(map(tuple, c.execute("SELECT lang, term FROM lexicon")))
        added = sum(key not in existing for key in pending)
        if len(existing) + added > MAX_ENTRIES:
            raise LexiconError(f"Import would exceed {MAX_ENTRIES} entries")
        if not dry_run:
            now = time.time()
            c.executemany(
                """INSERT INTO lexicon (id,lang,term,spoken,variants,kind,note,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(lang,term) DO UPDATE SET spoken=excluded.spoken,variants=excluded.variants,
                   kind=excluded.kind,note=excluded.note,updated_at=excluded.updated_at""",
                ((uuid.uuid4().hex, *key, *values, now, now) for key, values in pending.items()),
            )
    return {"rows": total, "added": added, "updated": len(pending) - added, "errors": errors, "dry_run": dry_run}


def page(settings: Settings, query: str, offset: int, limit: int, lang: str = "") -> dict:
    where, args = [], []
    if lang:
        where.append("lang=?")
        args.append(lang)
    if query:
        where.append("instr(casefold(term || ' ' || spoken || ' ' || variants), ?) > 0")
        args.append(query.casefold())
    clause = " WHERE " + " AND ".join(where) if where else ""
    with session(settings) as c:
        c.create_function("casefold", 1, str.casefold)
        total = c.execute("SELECT COUNT(*) FROM lexicon" + clause, args).fetchone()[0]
        offset = min(offset, max(0, (total - 1) // limit * limit))
        items = c.execute("SELECT * FROM lexicon" + clause + " ORDER BY lang,term LIMIT ? OFFSET ?", [*args, limit, offset])
        return {"total": total, "offset": offset, "items": [_row(r) for r in items]}


# ------------------------------------------------------------------ applying the dictionary
ZWSP_OR_SPACE = "​ "
_NO_SPACES = str.maketrans("", "", ZWSP_OR_SPACE)
_KM_DEPENDENT = re.compile("[ា-៓៝]")  # vowel signs, signs and COENG continue the previous syllable


def _is_latin(s: str) -> bool:
    return bool(re.search(r"[A-Za-z]", s))


def _pattern(s: str) -> re.Pattern[str]:
    """Latin words match whole words, case-insensitively; Khmer (no spaces between words) matches as written."""
    if _is_latin(s):
        # Whole Latin words; Khmer letters may touch them directly (e.g. "mount vinsonស្វី" in real transcripts)
        return re.compile(rf"(?<![A-Za-z0-9]){re.escape(s)}(?![A-Za-z0-9])", re.IGNORECASE)
    # Transcripts put zero-width spaces between Khmer words (khmer_unspace); match across them, and across a typed
    # space where the entry has none.
    chars = [c for c in s if c not in ZWSP_OR_SPACE]
    return re.compile("[​ ]?".join(re.escape(c) for c in chars))


def find_variants(text: str, items: list[dict]) -> list[dict]:
    """Wrong forms found in ``text``: [{start, end, found, term}] (longest match first, no overlaps)."""
    hits: list[dict] = []
    compact = text.casefold().translate(_NO_SPACES)
    pairs = [(v, e["term"]) for e in items for v in e["variants"] if v.casefold().translate(_NO_SPACES) in compact]
    owners: dict[str, set[str]] = {}
    for v, term in pairs:
        owners.setdefault(v.casefold(), set()).add(term)
    pairs.sort(key=lambda p: -len(p[0]))
    taken: list[tuple[int, int]] = []
    for v, term in pairs:
        if len(owners[v.casefold()]) > 1:
            continue
        for m in _pattern(v).finditer(text):
            if any(m.start() < b and a < m.end() for a, b in taken):
                continue
            if text.startswith(term, m.start()) or _KM_DEPENDENT.match(text, m.end()):
                continue  # Khmer has no spaces: the wrong form is part of the correct word or ends mid-syllable
            taken.append((m.start(), m.end()))
            hits.append({"start": m.start(), "end": m.end(), "found": m.group(0), "term": term})
    return sorted(hits, key=lambda h: h["start"])


def correct(text: str, items: list[dict]) -> tuple[str, list[dict]]:
    """Replace wrong forms with their correct term. Returns (text, replacements made)."""
    hits = find_variants(text, items)
    for h in reversed(hits):
        text = text[: h["start"]] + h["term"] + text[h["end"]:]
    return text, hits


def correct_for(settings: Settings, text: str, lang: str) -> tuple[str, list[dict]]:
    items = entries(settings, lang)
    return correct(text, items) if items else (text, [])


def to_spoken(text: str, items: list[dict]) -> tuple[str, list[tuple[str, str]]]:
    """Replace terms that have a pronunciation with their spoken form. Returns (text, [(written, spoken)])."""
    used: list[tuple[str, str]] = []
    compact = text.casefold().translate(_NO_SPACES)
    for e in sorted((e for e in items if e.get("spoken")), key=lambda e: -len(e["term"])):
        if e["term"].casefold().translate(_NO_SPACES) not in compact:
            continue
        pat = _pattern(e["term"])
        if pat.search(text):
            text = pat.sub(lambda _m, s=e["spoken"]: s, text)
            compact = text.casefold().translate(_NO_SPACES)
            used.append((e["term"], e["spoken"]))
    return text, used


def spoken_for(settings: Settings, text: str, lang: str) -> tuple[str, list[tuple[str, str]]]:
    items = entries(settings, lang)
    return to_spoken(text, items) if items else (text, [])


def _norm(s: str) -> str:
    return re.sub(r"[^\w]", "", s, flags=re.UNICODE).casefold()


def restore_text(text: str, used: list[tuple[str, str]]) -> str:
    for written, spoken in used:
        text = _pattern(spoken).sub(lambda _m, w=written: w, text)
    return text


def restore_timed(items: list[tuple[float, float, str]], used: list[tuple[str, str]]) -> list[tuple[float, float, str]]:
    """Map timed words of the spoken text back to the written terms (a multi-word spoken form becomes one item)."""
    if not used or not items:
        return items
    out = [(float(a), float(b), restore_text(str(t), used)) for a, b, t in items]
    for written, spoken in used:
        parts = [_norm(p) for p in spoken.split() if _norm(p)]
        if len(parts) < 2:
            continue
        i, merged = 0, []
        while i < len(out):
            run = [_norm(x[2]) for x in out[i:i + len(parts)]]
            if run == parts:
                last = out[i + len(parts) - 1]
                tail = re.sub(r"^.*?([^\w]*)$", r"\1", last[2], flags=re.UNICODE)  # keep trailing punctuation
                merged.append((out[i][0], last[1], written + tail))
                i += len(parts)
            else:
                merged.append(out[i])
                i += 1
        out = merged
    return out


def whisper_prompt(settings: Settings, lang: str | None, limit: int = 220) -> str:
    """Vocabulary hint for Whisper: the dictionary terms of the language, most specific (names) first."""
    if lang not in LANGS:
        return ""
    rank = {"name": 0, "place": 1, "brand": 2, "term": 3, "vocab": 4}
    terms = [e["term"] for e in sorted(entries(settings, lang), key=lambda e: rank.get(e["kind"], 9))]
    out = ""
    for t in terms:
        nxt = f"{out}, {t}" if out else t
        if len(nxt) > limit:
            break
        out = nxt
    return out
