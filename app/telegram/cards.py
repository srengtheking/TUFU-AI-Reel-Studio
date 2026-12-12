"""Telegram texts (English / Khmer), approval cards, inline keyboards and one-shot callback tokens.

Callback data never carries an authorization or a parameter the server trusts: it is ``t:<random token>`` and the
token maps to a stored (approval id, action, argument, metadata revision, chat) row that the server checks.
"""

from __future__ import annotations

import secrets
import subprocess
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from ..config import Settings
from ..db import immediate, session
from . import config as tgconfig

CALLBACK_TTL = 7 * 86400

T: dict[str, dict[str, str]] = {
    "en": {
        "new": "🎬 Video waiting for your approval", "manual": "🎬 Video ready — no account to publish to",
        "title": "Title", "desc": "Description", "tags": "Hashtags", "video": "Video", "lang": "Language", "quality": "Quality",
        "rights": "Copyright", "accounts": "Accounts", "schedule": "Schedule", "expires": "Decide before", "status": "Status",
        "asap": "as soon as approved", "none": "—", "unavailable": "not available", "rights_ok": "no problems found",
        "km_text": "Khmer narration and captions (read before approving)",
        "km_confirm": "Approving confirms you checked this Khmer text.",
        "manual_hint": "No connected account is allowed for this video. Save it from the message above and post it yourself, "
                       "or press Accounts.",
        "approve_all": "✅ Approve all", "approve": "✅", "reject": "❌ Reject", "regen": "🔄 Regenerate", "improve": "✨ Improve with AI",
        "e_title": "✏️ Title", "e_desc": "✏️ Description", "e_tags": "#️⃣ Hashtags", "cover": "🖼 Cover", "language": "🌐 Language",
        "b_schedule": "🕒 Schedule", "b_accounts": "👥 Accounts", "details": "ℹ️ Details", "cancel": "🚫 Cancel publishing",
        "qc_report": "Quality report", "qc": "Quality control", "audio": "Audio", "repairs": "Automatic repairs",
        "qc_failed": "❌ This video failed quality control and was NOT sent for approval. It will not be published.",
        "qc_measured": "measured", "qc_records": "records", "qc_estimate": "estimate",
        "not_auth": "This bot is private. Ask the owner for a pairing code (Settings → Telegram Bot).",
        "paired": "✅ Paired. You will get videos to approve and reports here. /help shows the commands.",
        "bad_code": "That pairing code is wrong or expired. Create a new one in Settings → Telegram Bot.",
        "pair_hint": "Not paired yet. Send the 8-character code from Settings → Telegram Bot, e.g. /start ABCD2345 (or just ABCD2345).",
        "send_text": "Send the new {field} as your next message (or /cancel).", "saved": "Saved. A new approval message follows.",
        "approved": "Approved", "stale": "This button is outdated. Use the newest message.", "done": "Done",
        "pick_reason": "Why? (optional)", "reason_saved": "Reason saved. Press Regenerate on the message to make an improved version.",
        "confirm_cancel": "Cancel publishing for this video? Posts not yet uploaded are stopped.", "yes": "Yes", "no": "No",
        "pick_regen": "Make a new version (the old one and its history are kept):", "same": "Same settings", "hook": "Stronger first 3 s",
        "female": "Female voice", "male": "Male voice", "new_topic": "New topic", "ai_meta": "AI title + description + hashtags",
        "pick_schedule": "When should it be published?", "now": "As soon as approved", "plus1h": "In 1 hour", "tomorrow": "Tomorrow",
        "type_time": "Type a time", "pick_accounts": "Publish to (tap to switch on/off):", "save": "💾 Save",
        "pick_lang": "Translate this video into:", "busy": "Working on it…", "no_pending": "Nothing is waiting for approval.",
        "cancelled_input": "Cancelled.",
    },
    "km": {
        "new": "🎬 វីដេអូកំពុងរង់ចាំការអនុម័តរបស់អ្នក", "manual": "🎬 វីដេអូរួចរាល់ — គ្មានគណនីសម្រាប់ផ្សាយ",
        "title": "ចំណងជើង", "desc": "ការពិពណ៌នា", "tags": "ហាស់ថេក", "video": "វីដេអូ", "lang": "ភាសា", "quality": "គុណភាព",
        "rights": "សិទ្ធិអ្នកនិពន្ធ", "accounts": "គណនី", "schedule": "កាលវិភាគ", "expires": "សម្រេចមុន", "status": "ស្ថានភាព",
        "asap": "ភ្លាមៗបន្ទាប់ពីអនុម័ត", "none": "—", "unavailable": "មិនមាន", "rights_ok": "រកមិនឃើញបញ្ហា",
        "km_text": "សំឡេងនិទាន និងអក្សររត់ភាសាខ្មែរ (សូមអានមុនអនុម័ត)",
        "km_confirm": "ការអនុម័តមានន័យថា អ្នកបានពិនិត្យអត្ថបទខ្មែរនេះហើយ។",
        "manual_hint": "គ្មានគណនីដែលបានអនុញ្ញាតសម្រាប់វីដេអូនេះទេ។ រក្សាទុកវីដេអូខាងលើ ហើយផ្សាយដោយខ្លួនឯង ឬចុច គណនី។",
        "approve_all": "✅ អនុម័តទាំងអស់", "approve": "✅", "reject": "❌ បដិសេធ", "regen": "🔄 បង្កើតឡើងវិញ", "improve": "✨ កែលម្អដោយ AI",
        "e_title": "✏️ ចំណងជើង", "e_desc": "✏️ ការពិពណ៌នា", "e_tags": "#️⃣ ហាស់ថេក", "cover": "🖼 រូបគម្រប", "language": "🌐 ភាសា",
        "b_schedule": "🕒 កាលវិភាគ", "b_accounts": "👥 គណនី", "details": "ℹ️ ព័ត៌មានលម្អិត", "cancel": "🚫 បោះបង់ការផ្សាយ",
        "qc_report": "របាយការណ៍គុណភាព", "qc": "ការត្រួតពិនិត្យគុណភាព", "audio": "សំឡេង", "repairs": "ការជួសជុលស្វ័យប្រវត្តិ",
        "qc_failed": "❌ វីដេអូនេះមិនឆ្លងការត្រួតពិនិត្យគុណភាព ហើយមិនត្រូវបានផ្ញើសម្រាប់អនុម័តទេ។ វានឹងមិនត្រូវបានផ្សាយទេ។",
        "qc_measured": "វាស់វែង", "qc_records": "កំណត់ត្រា", "qc_estimate": "ការប៉ាន់ស្មាន",
        "not_auth": "បូតនេះជាឯកជន។ សុំលេខកូដភ្ជាប់ពីម្ចាស់ (Settings → Telegram Bot)។",
        "paired": "✅ បានភ្ជាប់។ អ្នកនឹងទទួលវីដេអូសម្រាប់អនុម័ត និងរបាយការណ៍នៅទីនេះ។ /help បង្ហាញពាក្យបញ្ជា។",
        "bad_code": "លេខកូដភ្ជាប់មិនត្រឹមត្រូវ ឬផុតកំណត់។ បង្កើតលេខកូដថ្មីនៅ Settings → Telegram Bot។",
        "pair_hint": "មិនទាន់ភ្ជាប់។ ផ្ញើលេខកូដ ៨ តួពី Settings → Telegram Bot ឧ. /start ABCD2345 (ឬ ABCD2345 តែម្តង)។",
        "send_text": "ផ្ញើ {field} ថ្មីជាសារបន្ទាប់ (ឬ /cancel)។", "saved": "បានរក្សាទុក។ សារអនុម័តថ្មីនឹងមកដល់។",
        "approved": "បានអនុម័ត", "stale": "ប៊ូតុងនេះហួសសម័យហើយ។ សូមប្រើសារថ្មីបំផុត។", "done": "រួចរាល់",
        "pick_reason": "ហេតុអ្វី? (ស្រេចចិត្ត)", "reason_saved": "បានរក្សាទុកហេតុផល។ ចុច បង្កើតឡើងវិញ ដើម្បីធ្វើកំណែប្រសើរជាងមុន។",
        "confirm_cancel": "បោះបង់ការផ្សាយវីដេអូនេះ? ការផ្សាយដែលមិនទាន់បញ្ចូននឹងត្រូវបញ្ឈប់។", "yes": "បាទ/ចាស", "no": "ទេ",
        "pick_regen": "បង្កើតកំណែថ្មី (កំណែចាស់ និងប្រវត្តិនៅដដែល)៖", "same": "ការកំណត់ដដែល", "hook": "ចាប់ផ្តើម ៣ វិនាទីឱ្យខ្លាំងជាងមុន",
        "female": "សំឡេងស្រី", "male": "សំឡេងប្រុស", "new_topic": "ប្រធានបទថ្មី", "ai_meta": "AI ចំណងជើង + ការពិពណ៌នា + ហាស់ថេក",
        "pick_schedule": "តើគួរផ្សាយនៅពេលណា?", "now": "ភ្លាមៗបន្ទាប់ពីអនុម័ត", "plus1h": "ក្នុងរយៈពេល ១ ម៉ោង", "tomorrow": "ថ្ងៃស្អែក",
        "type_time": "វាយពេលវេលា", "pick_accounts": "ផ្សាយទៅ (ចុចដើម្បីបើក/បិទ)៖", "save": "💾 រក្សាទុក",
        "pick_lang": "បកប្រែវីដេអូនេះទៅជា៖", "busy": "កំពុងដំណើរការ…", "no_pending": "គ្មានអ្វីរង់ចាំការអនុម័តទេ។",
        "cancelled_input": "បានបោះបង់។",
    },
}
REASONS = {
    "en": {"quality": "Poor video quality", "facts": "Incorrect information", "voice": "Bad voice", "subtitles": "Incorrect subtitles",
           "hook": "Weak opening hook", "title": "Poor title", "copyright": "Copyright concerns", "topic": "Wrong topic", "other": "Other reason"},
    "km": {"quality": "គុណភាពវីដេអូខ្សោយ", "facts": "ព័ត៌មានមិនត្រឹមត្រូវ", "voice": "សំឡេងមិនល្អ", "subtitles": "អក្សររត់មិនត្រឹមត្រូវ",
           "hook": "ការចាប់ផ្តើមខ្សោយ", "title": "ចំណងជើងមិនល្អ", "copyright": "បញ្ហាសិទ្ធិអ្នកនិពន្ធ", "topic": "ប្រធានបទខុស", "other": "ហេតុផលផ្សេងទៀត"},
}
PLATFORM = {"youtube": "YouTube", "facebook": "Facebook", "tiktok": "TikTok"}
LANG_NAME = {"km": "ខ្មែរ Khmer", "en": "English"}


def t(settings: Settings, key: str, **kw: str) -> str:
    lang = tgconfig.load(settings).language
    s = T.get(lang, T["en"]).get(key) or T["en"].get(key, key)
    return s.format(**kw) if kw else s


def tzinfo(settings: Settings) -> ZoneInfo:
    try:
        return ZoneInfo(tgconfig.load(settings).timezone)
    except Exception:  # noqa: BLE001
        return ZoneInfo("UTC")


def fmt_time(settings: Settings, ts: float | None) -> str:
    return datetime.fromtimestamp(ts, tzinfo(settings)).strftime("%Y-%m-%d %H:%M") if ts else ""


# ------------------------------------------------------------------ callback tokens
def cb(settings: Settings, chat_id: str, action: str, *, aid: str = "", arg: str = "", meta_rev: int = 0, one_shot: bool = True) -> str:
    tok = secrets.token_urlsafe(12)
    now = time.time()
    with session(settings) as c:
        c.execute("INSERT INTO tg_callbacks (token, approval_id, action, arg, chat_id, meta_rev, one_shot, expires_at, created_at) "
                  "VALUES (?,?,?,?,?,?,?,?,?)", (tok, aid, action, arg[:4000], str(chat_id), meta_rev, 1 if one_shot else 0, now + CALLBACK_TTL, now))
    return "t:" + tok


def take(settings: Settings, data: str, chat_id: str) -> dict | None:
    """Resolve a pressed button. One-shot tokens are consumed atomically (a replayed callback finds nothing)."""
    if not data.startswith("t:"):
        return None
    tok = data[2:66]
    now = time.time()
    with session(settings) as c, immediate(c):
        r = c.execute("SELECT * FROM tg_callbacks WHERE token=?", (tok,)).fetchone()
        if not r or r["chat_id"] != str(chat_id) or r["expires_at"] < now or (r["one_shot"] and r["used_at"]):
            return None
        if r["one_shot"]:
            if not c.execute("UPDATE tg_callbacks SET used_at=? WHERE token=? AND used_at IS NULL", (now, tok)).rowcount:
                return None
        return dict(r)


def btn(text: str, data: str) -> dict:
    return {"text": text[:60], "callback_data": data}


# ------------------------------------------------------------------ media for the preview
def tg_dir(settings: Settings, job_id: str) -> Path:
    d = settings.jobs_dir / job_id / "telegram"  # next to the job, never under out/ (not served by /media)
    d.mkdir(parents=True, exist_ok=True)
    return d


def preview_file(settings: Settings, job_id: str, src: Path, info: dict, out_dir: Path | None = None) -> tuple[Path, bool]:
    """The video to send: the original when it fits Telegram's 50 MB upload limit, otherwise a compressed copy
    (the original final video is never changed). ``out_dir`` replaces the job's telegram folder (movie pieces)."""
    from .client import MAX_UPLOAD

    if src.stat().st_size <= MAX_UPLOAD:
        return src, False
    out = (out_dir or tg_dir(settings, job_id)) / f"{src.stem}-preview.mp4"
    if out.is_file() and out.stat().st_mtime >= src.stat().st_mtime and out.stat().st_size <= MAX_UPLOAD:
        return out, True
    dur = max(1.0, float(info.get("duration") or 60))
    vk = int(max(150, min(1500, (MAX_UPLOAD * 0.92 * 8 / 1000) / dur - 96)))
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(src), "-vf", "scale='min(720,iw)':-2",
                    "-c:v", "libx264", "-preset", "veryfast", "-b:v", f"{vk}k", "-maxrate", f"{vk}k", "-bufsize", f"{vk * 2}k",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", str(out)],
                   check=True, timeout=1800, capture_output=True)
    if out.stat().st_size > MAX_UPLOAD:
        raise RuntimeError("The compressed preview is still larger than Telegram allows")
    return out, True


def thumb_file(settings: Settings, job_id: str, src: Path, out_dir: Path | None = None) -> Path | None:
    out = (out_dir or tg_dir(settings, job_id)) / f"{src.stem}-thumb.jpg"
    if out.is_file() and out.stat().st_mtime >= src.stat().st_mtime:
        return out
    try:
        subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-ss", "1", "-i", str(src), "-frames:v", "1",
                        "-vf", "scale=320:320:force_original_aspect_ratio=decrease", "-q:v", "6", str(out)],
                       check=True, timeout=60, capture_output=True)
        return out if out.stat().st_size < 200_000 else None
    except (subprocess.SubprocessError, OSError):
        return None


# ------------------------------------------------------------------ the approval card
def _quality(settings: Settings, job_id: str, file: str) -> str:
    from ..assistant import review

    try:
        r = review.review(settings, job_id, file, use_ai=False)
        total = (r.get("score") or {}).get("total")
        fails = [c["label"] for c in r.get("checks", []) if c["status"] == "fail"]
        return (f"{total}/100 (measured)" if total is not None else t(settings, "unavailable")) + (f" — ⚠️ {', '.join(fails)[:200]}" if fails else "")
    except Exception:  # noqa: BLE001
        return t(settings, "unavailable")


def _rights(settings: Settings, job_id: str, file: str) -> str:
    from ..assistant import langreview, rights

    try:
        b = rights.blockers(settings, job_id, file, include_review=not langreview.in_approval(settings, job_id, file))
    except Exception:  # noqa: BLE001
        return t(settings, "unavailable")
    return "✅ " + t(settings, "rights_ok") if not b else "⛔ " + " ".join(b)[:400]


def _langs(settings: Settings, job: dict) -> str:
    p = job.get("params") or {}
    if job.get("kind") == "translate":
        from ..repository import JobRepo

        src = JobRepo(settings).get(p.get("job_id", "")) or {}
        s = (src.get("params") or {}).get("lang") or "?"
        return f"{LANG_NAME.get(s, s)} → {LANG_NAME.get(p.get('target_lang'), p.get('target_lang', '?'))}"
    lang = p.get("lang") or "?"
    return f"{LANG_NAME.get(lang, lang)} → {LANG_NAME.get(lang, lang)}"


def card_text(settings: Settings, st: dict, *, full: bool = False) -> str:
    from ..repository import JobRepo

    job = JobRepo(settings).get(st["video_job_id"]) or {}
    rev = st.get("revision") or {}
    info = rev.get("info") or {}
    tg = [x for x in st["targets"] if x["approval"] in ("pending", "approved")]
    first = tg[0] if tg else {}
    title = first.get("title") or job.get("title") or ""
    desc = first.get("description") or ""
    tags = first.get("hashtags") or ""
    dur = int(info.get("duration") or 0)
    head = t(settings, "new") if tg else t(settings, "manual")
    lines = [f"{head}  [{st['id'][:6]}]", "",
             f"{t(settings, 'title')}: {title}",
             f"{t(settings, 'video')}: {st['video_job_id'][:8]} · rev {str(st.get('revision_id', ''))[:6]} · {dur // 60}:{dur % 60:02d} · "
             f"{info.get('width', '?')}×{info.get('height', '?')}",
             f"{t(settings, 'lang')}: {_langs(settings, job)}",
             f"{t(settings, 'quality')}: {_quality(settings, st['video_job_id'], st['video_file'])}",
             f"{t(settings, 'rights')}: {_rights(settings, st['video_job_id'], st['video_file'])}"]
    lines += _qc_lines(settings, st) + [""]
    from ..assistant import langreview

    km = langreview.in_approval(settings, st["video_job_id"], st["video_file"])
    if km:  # near the top: the message is cut at 4096 characters, never the text being checked
        lines += [f"📝 {t(settings, 'km_text')}:", langreview.review_text(settings, st["video_job_id"], st["video_file"]),
                  t(settings, "km_confirm"), ""]
    lim = (1200 if km else 3000) if full else (300 if km else 600)
    lines += [f"{t(settings, 'desc')}: {desc[:lim]}{'…' if len(desc) > lim else ''}", f"{t(settings, 'tags')}: {tags[:400]}", ""]
    if tg:
        lines.append(f"{t(settings, 'accounts')}:")
        for x in tg:
            mark = "✅" if x["approval"] == "approved" else "⏳"
            priv = f" ({x['privacy']})" if x.get("privacy") else ""
            lines.append(f"  {mark} {PLATFORM.get(x['platform'], x['platform'])} — {x['account'] or x['account_id'][:6]}{priv}")
        lines.append(f"{t(settings, 'schedule')}: {fmt_time(settings, first.get('scheduled_at')) or t(settings, 'asap')} ({tgconfig.load(settings).timezone})")
    else:
        lines.append(t(settings, "manual_hint"))
    if st.get("expires_at"):
        lines.append(f"{t(settings, 'expires')}: {fmt_time(settings, st['expires_at'])}")
    lines.append(f"{t(settings, 'status')}: {st['status']}")
    if full:
        for x in st["targets"]:
            lines.append(f"• {x['platform']} {x['account'] or x['account_id'][:6]}: approval {x['approval']}"
                         f"{' by ' + x['approved_by'] if x['approved_by'] else ''}, post {x['post_status']} {x['post_message'][:80]} {x['url']}")
    return "\n".join(lines)


def _qc(settings: Settings, st: dict) -> dict:
    from .. import approvals

    req = approvals.get(settings, st["id"]) or {}
    return (req.get("data") or {}).get("qc") or {}


def _qc_lines(settings: Settings, st: dict) -> list[str]:
    q = _qc(settings, st)
    if not q:
        return []
    out = [f"{t(settings, 'qc')}: {q.get('summary', '')}"]
    a = q.get("audio") or {}
    parts = [a[k]["detail"] for k in ("audio_stream", "loudness", "clipping") if k in a]
    if parts:
        out.append(f"{t(settings, 'audio')}: " + " · ".join(parts)[:300])
    if q.get("repairs"):
        out.append(f"{t(settings, 'repairs')}: {q['repairs']}")
    out += [f"⚠️ {w[:160]}" for w in (q.get("warnings") or [])[:3]]
    return out


def qc_failed_text(settings: Settings, st: dict, q: dict) -> str:
    lines = [t(settings, "qc_failed"), f"[{st['id'][:6]}] {st['video_job_id'][:8]}", ""]
    lines += [f"• {f[:200]}" for f in q.get("failed") or []]
    if q.get("repairs"):
        lines.append(f"{t(settings, 'repairs')}: {q['repairs']}")
    return "\n".join(lines)


def qc_report_text(settings: Settings, job_id: str, file: str) -> str:
    from .. import qc

    r = qc.inspect(settings, job_id, file, require_title=False)
    icon = {"pass": "✅", "warn": "⚠️", "fail": "❌", "info": "ℹ️"}
    lines = [f"📋 {t(settings, 'qc_report')} — {qc.summary_line(r)}", ""]
    for c in r["checks"]:
        lines.append(f"{icon.get(c['status'], '·')} {c['label']}: {c['detail'][:180]} ({t(settings, 'qc_' + c['basis']) if 'qc_' + c['basis'] in T['en'] else c['basis']})")
    h = qc.history(settings, job_id)
    if h:
        lines += ["", f"{t(settings, 'repairs')}:"] + [f"· {fmt_time(settings, e.get('at'))} {e.get('action')}: {e.get('result') or e.get('error', '')}"[:200]
                                                      for e in h[-5:]]
    return "\n".join(lines)


def card_keyboard(settings: Settings, chat_id: str, st: dict) -> list:
    aid, rev = st["id"], st["meta_rev"]

    def b(label: str, action: str, arg: str = "", one: bool = False) -> dict:
        return btn(t(settings, label) if label in T["en"] else label, cb(settings, chat_id, action, aid=aid, arg=arg, meta_rev=rev, one_shot=one))

    pend = sorted({x["platform"] for x in st["targets"] if x["approval"] == "pending"})
    rows = []
    if pend:
        rows.append([b("approve_all", "approve", st.get("revision_id", ""), True)])
        rows.append([btn(f"✅ {PLATFORM.get(p, p)}", cb(settings, chat_id, "approve_platform", aid=aid, arg=p, meta_rev=rev)) for p in pend])
    rows += [[b("reject", "reject_menu"), b("regen", "regen_menu"), b("improve", "improve_menu")],
             [b("e_title", "edit", "title"), b("e_desc", "edit", "description"), b("e_tags", "edit", "hashtags")],
             [b("cover", "cover_menu"), b("language", "lang_menu"), b("b_schedule", "schedule_menu")],
             [b("b_accounts", "accounts_menu"), b("details", "details"), b("cancel", "cancel_menu")],
             [btn("📋 " + t(settings, "qc_report"), cb(settings, chat_id, "qc_report", aid=aid, meta_rev=rev, one_shot=False))]]
    return rows
