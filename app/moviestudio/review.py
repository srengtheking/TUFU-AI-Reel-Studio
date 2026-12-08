"""Movie Studio A14 part 2: the owner's review of each finished piece (movie, trailer, reels, posters).

Each review is bound to the SHA-256 of the exact file that was shown. Any change to the content — a new cut of the
movie, a QC repair, the trailer and reels made again — withdraws the review (``withdrawn``): the piece must be sent and
approved again. Only a movie whose quality check did not fail can be sent or approved. Approvals follow the same
channel rule as publishing (``APPROVAL_CHANNEL``: Telegram only / web only / either) and only paired Telegram users
can press the buttons. Approval is a decision about the piece, not publishing: nothing is uploaded anywhere.
"""

from __future__ import annotations

import json
import logging
import secrets
import time

from ..approvals import ApprovalError, channel_refusal, content_hash
from ..config import Settings
from ..db import immediate, session
from . import projects, scenerender, storyboard

log = logging.getLogger("tufu.moviereview")

WAITING, APPROVED, REJECTED, WITHDRAWN = "waiting", "approved", "rejected", "withdrawn"
LIVE = (WAITING, APPROVED)
NAMES = {"en": {"movie": "Movie", "trailer": "Trailer", "reel": "Reel", "poster": "Poster", "ask": "Approve this piece?",
                "approve": "✅ Approve", "reject": "❌ Reject", "qc": "Movie quality check", "approved": "Approved", "rejected": "Rejected",
                "withdrawn": "Approval withdrawn — the content changed", "note": "Approving does not publish anything."},
         "km": {"movie": "ខ្សែភាពយន្ត", "trailer": "ឈុតផ្សព្វផ្សាយ", "reel": "វីដេអូខ្លី", "poster": "ផូស្ទ័រ", "ask": "អនុម័តផ្នែកនេះទេ?",
                "approve": "✅ អនុម័ត", "reject": "❌ បដិសេធ", "qc": "ការពិនិត្យគុណភាពខ្សែភាពយន្ត", "approved": "បានអនុម័ត",
                "rejected": "បានបដិសេធ", "withdrawn": "ការអនុម័តត្រូវបានដកវិញ — មាតិកាបានផ្លាស់ប្ដូរ",
                "note": "ការអនុម័តមិនផ្សព្វផ្សាយអ្វីទាំងអស់។"}}


def pieces(movie: dict) -> list[dict]:
    """The reviewable pieces of a finished movie record, in a fixed order."""
    out = [{"piece": "movie", "file": movie["file"], "kind": "video", "duration": movie.get("duration")}]
    pr = movie.get("promo") or {}
    if pr.get("trailer"):
        out.append({"piece": "trailer", "file": pr["trailer"]["file"], "kind": "video", "duration": pr["trailer"].get("duration")})
    for i, r in enumerate(pr.get("reels") or []):
        out.append({"piece": f"reel{i + 1}", "file": r["file"], "kind": "video", "duration": r.get("duration"), "scene": r.get("scene")})
    for p in pr.get("posters") or []:
        out.append({"piece": "poster-" + ("9x16" if p["size"][1] > p["size"][0] else "1x1"), "file": p["file"], "kind": "photo"})
    return out


def label(piece: str, lang: str = "en") -> str:
    n = NAMES.get(lang, NAMES["en"])
    if piece.startswith("reel"):
        return f"{n['reel']} {piece[4:]}"
    if piece.startswith("poster-"):
        return f"{n['poster']} {piece[7:].replace('x', ':')}"
    return n.get(piece, piece)


def _row(r) -> dict:  # type: ignore[no-untyped-def]
    return dict(r) | {"info": json.loads(r["info"] or "{}")}


def get(settings: Settings, rid: str) -> dict | None:
    with session(settings) as c:
        r = c.execute("SELECT * FROM movie_reviews WHERE id=?", (rid,)).fetchone()
    return _row(r) if r else None


def _context(settings: Settings, pid: str, version: int, rkey: str) -> tuple[dict, dict, dict]:
    p = projects.get(settings, pid)
    sb = storyboard.get(settings, pid, version)
    if not p or not sb:
        raise ApprovalError("Storyboard not found")
    movie = (sb.get("movie") or {}).get(rkey)
    if not movie:
        raise ApprovalError("There is no finished movie in this quality")
    return p, sb, movie


def _qc_gate(movie: dict) -> None:
    qc = movie.get("qc")
    if not qc:
        raise ApprovalError("Check the movie's quality first")
    if qc["status"] == "fail":
        raise ApprovalError("The movie failed its quality check; a failed movie cannot be approved")


def _withdraw(c, rid: str, why: str) -> None:  # type: ignore[no-untyped-def]
    c.execute("UPDATE movie_reviews SET status=?, reason=?, decided_at=? WHERE id=? AND status IN (?,?)",
              (WITHDRAWN, why[:300], time.time(), rid, *LIVE))


def state(settings: Settings, pid: str, version: int, rkey: str) -> dict[str, dict]:
    """The newest review of each current piece, checked against the file now on disk (changed content → withdrawn)."""
    sb = storyboard.get(settings, pid, version) or {}
    movie = (sb.get("movie") or {}).get(rkey) or {}
    mdir = scenerender.movie_dir(settings, pid)
    cur = {x["piece"]: x for x in pieces(movie)} if movie else {}
    with session(settings) as c:
        rows = [_row(r) for r in c.execute("SELECT * FROM movie_reviews WHERE project_id=? AND version=? AND rkey=? ORDER BY created_at",
                                           (pid, version, rkey)).fetchall()]
    newest: dict[str, dict] = {}
    for r in rows:
        newest[r["piece"]] = r
    out = {}
    for name, r in newest.items():
        if r["status"] in LIVE:
            now = cur.get(name)
            path = mdir / r["file"]
            if not now or now["file"] != r["file"] or not path.is_file() or content_hash(path) != r["content_hash"]:
                with session(settings) as c:
                    _withdraw(c, r["id"], "the content changed after it was sent")
                r = r | {"status": WITHDRAWN, "reason": "the content changed after it was sent"}
        out[name] = r
    return out


def is_approved(settings: Settings, pid: str, version: int, rkey: str, piece: str) -> bool:
    """For later publishing: true only while the exact current file of this piece is approved and the movie's latest
    quality check did not fail."""
    movie = ((storyboard.get(settings, pid, version) or {}).get("movie") or {}).get(rkey) or {}
    if (movie.get("qc") or {}).get("status") in (None, "fail"):
        return False
    return state(settings, pid, version, rkey).get(piece, {}).get("status") == APPROVED


def request(settings: Settings, pid: str, version: int, rkey: str, names: list[str] | None = None, actor: str = "web") -> dict:
    """Ask the owner to review these pieces (default: all current pieces not already approved). Telegram gets each piece
    with Approve / Reject buttons when the bot is on; the web panel can decide too (per the approval channel)."""
    from ..telegram import outbox

    p, _, movie = _context(settings, pid, version, rkey)
    _qc_gate(movie)
    mdir = scenerender.movie_dir(settings, pid)
    have = state(settings, pid, version, rkey)
    todo = [x for x in pieces(movie) if (names is None and have.get(x["piece"], {}).get("status") != APPROVED)
            or (names is not None and x["piece"] in names)]
    if not todo:
        raise ApprovalError("Nothing to send: every piece is already approved" if names is None else "Unknown piece")
    now = time.time()
    made, telegram = [], 0
    for x in todo:
        path = mdir / x["file"]
        if not path.is_file():
            raise ApprovalError(f"{x['file']} is missing; make it again")
        rid = secrets.token_hex(8)
        info = {"title": p.get("title") or "", "kind": x["kind"], "duration": x.get("duration"), "movie_label": movie.get("label", ""),
                "qc": movie["qc"]["status"], "size": movie.get("size")}
        with session(settings) as c, immediate(c):
            for old in c.execute("SELECT id FROM movie_reviews WHERE project_id=? AND version=? AND rkey=? AND piece=? AND status IN (?,?)",
                                 (pid, version, rkey, x["piece"], *LIVE)).fetchall():
                _withdraw(c, old["id"], "sent again")
            c.execute("INSERT INTO movie_reviews (id, project_id, version, rkey, piece, file, content_hash, status, requested_by, info, "
                      "created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                      (rid, pid, version, rkey, x["piece"], x["file"], content_hash(path), WAITING, actor[:80], json.dumps(info, ensure_ascii=False), now))
        try:
            telegram += outbox._enqueue(settings, f"mrev:{rid}", "movie_review", {"review_id": rid})
        except Exception:  # noqa: BLE001 - a Telegram problem never blocks the review itself
            log.exception("could not queue the Telegram review of %s", rid)
        made.append(rid)
    return {"sent": made, "telegram": telegram > 0, "state": state(settings, pid, version, rkey)}


def decide(settings: Settings, rid: str, actor: str, approve: bool, reason: str = "") -> dict:
    """A person approves or rejects exactly the file that was sent (refused if it changed since, or the movie failed QC)."""
    r = get(settings, rid)
    if not r:
        raise ApprovalError("Unknown review")
    if r["status"] != WAITING:
        raise ApprovalError(f"This piece is already {r['status']}" + (" (send it again)" if r["status"] == WITHDRAWN else ""))
    if approve and (why := channel_refusal(settings, actor)):
        raise ApprovalError(why)
    _, _, movie = _context(settings, r["project_id"], r["version"], r["rkey"])
    cur = state(settings, r["project_id"], r["version"], r["rkey"]).get(r["piece"]) or {}
    if cur.get("id") != rid or cur.get("status") != WAITING:
        raise ApprovalError("This piece changed after it was sent; the review was withdrawn. Send it again.")
    if approve:
        _qc_gate(movie)
    with session(settings) as c, immediate(c):
        n = c.execute("UPDATE movie_reviews SET status=?, decided_by=?, reason=?, decided_at=? WHERE id=? AND status=?",
                      (APPROVED if approve else REJECTED, actor[:80], reason[:300], time.time(), rid, WAITING)).rowcount
    if not n:
        raise ApprovalError("Already decided")
    return get(settings, rid)  # type: ignore[return-value]


def invalidate(settings: Settings, pid: str, version: int, rkey: str, reason: str, names: list[str] | None = None) -> int:
    """Withdraw live reviews (a new cut, a repair, promo made again). Approved ones are announced on Telegram."""
    from ..telegram import outbox

    with session(settings) as c, immediate(c):
        rows = [_row(r) for r in c.execute("SELECT * FROM movie_reviews WHERE project_id=? AND version=? AND rkey=? AND status IN (?,?)",
                                           (pid, version, rkey, *LIVE)).fetchall()]
        rows = [r for r in rows if names is None or r["piece"] in names]
        for r in rows:
            _withdraw(c, r["id"], reason)
    for r in rows:
        if r["status"] == APPROVED:
            try:
                outbox.notify(settings, f"mrev-withdrawn:{r['id']}", "approvals",
                              f"↩️ {NAMES['en']['withdrawn']}: {label(r['piece'])} — {r['info'].get('title', '')} ({reason})")
            except Exception:  # noqa: BLE001
                log.exception("telegram notification for %s not queued", r["id"])
    return len(rows)


# ------------------------------------------------------------------ Telegram
def send_telegram(settings: Settings, client, chat_id: str, rid: str) -> str:  # type: ignore[no-untyped-def]
    """The piece (video or picture) + a card with Approve / Reject. Returns the card's message id ("" = nothing to ask)."""
    from ..telegram import cards
    from ..telegram import config as tgconfig

    r = get(settings, rid)
    if not r or r["status"] != WAITING:
        return ""
    cur = state(settings, r["project_id"], r["version"], r["rkey"]).get(r["piece"]) or {}
    if cur.get("id") != rid or cur.get("status") != WAITING:
        return ""  # changed before it could be sent
    lang = tgconfig.load(settings).language
    n = NAMES.get(lang, NAMES["en"])
    info = r["info"]
    path = scenerender.movie_dir(settings, r["project_id"]) / r["file"]
    head = f"🎬 {label(r['piece'], lang)} — {info.get('title', '')} [{rid[:6]}]"
    text = "\n".join(x for x in [
        head,
        f"{round(info['duration'])} s · {'×'.join(map(str, info.get('size') or []))}" if info.get("duration") else "",
        str(info.get("movie_label") or ""),
        f"{n['qc']}: {info.get('qc', '')}",
        n["note"],
        n["ask"]] if x)
    kb = [[cards.btn(n["approve"], cards.cb(settings, chat_id, "movie_approve", arg=rid)),
           cards.btn(n["reject"], cards.cb(settings, chat_id, "movie_reject", arg=rid))]]
    if info.get("kind") == "photo":
        return str(client.send_photo(chat_id, path, text, kb)["message_id"])
    tdir = scenerender.movie_dir(settings, r["project_id"]) / "telegram"
    tdir.mkdir(exist_ok=True)
    vinfo = {"duration": info.get("duration") or 60}
    vid, compressed = cards.preview_file(settings, "", path, vinfo, out_dir=tdir)
    client.send_video(chat_id, vid, head + (" (compressed preview; the file itself is unchanged)" if compressed else ""),
                      cards.thumb_file(settings, "", path, out_dir=tdir), vinfo)
    return str(client.send_message(chat_id, text, kb)["message_id"])

