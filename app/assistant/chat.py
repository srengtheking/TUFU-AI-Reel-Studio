"""Conversational assistant: understands a command (English/Khmer), runs only allow-listed READ-ONLY functions,
and returns proposals for anything that changes state (translate, revise, save, queue for approval).

Safety: the user's message selects an intent from a fixed list; the model never chooses a function by name and never
sees tools. Video transcripts reach the model only as quoted data. Publishing, deleting, schedule changes and ad
spending are never executed from chat: they become proposals that need a click, and public publishing still needs
approval in Auto Publisher.
"""

from __future__ import annotations

import json
import re
import time
from datetime import datetime, timedelta

from .. import languages
from ..config import Settings
from ..db import session
from ..providers import ProviderError
from . import common

INTENTS = ("review", "ready", "titles", "description", "translate_description", "hashtags", "hook", "cover", "best_time",
           "prepare_platform", "schedule", "analytics", "promote", "translate_video", "strategy", "publish", "delete", "help")
# READ-ONLY intents executed directly; the rest return a proposal or an explanation.
READ_ONLY = {"review", "ready", "titles", "description", "translate_description", "hashtags", "hook", "cover", "best_time",
             "prepare_platform", "analytics", "promote", "strategy", "help"}
PROPOSALS = {"schedule", "translate_video"}
FORBIDDEN = {"publish", "delete"}

RULES: list[tuple[str, str]] = [
    ("ready", r"ready to (publish|post)|can i (publish|post)|រួចរាល់"),
    ("translate_video", r"translate (this |the )?(video|reel|clip)|dub|បកប្រែ\s*វីដេអូ|បញ្ចូលសំឡេង"),
    ("translate_description", r"translate .*(description|caption|title)|បកប្រែ.*(ការពិពណ៌នា|ចំណងជើង)"),
    ("schedule", r"\bschedule\b|កំណត់ពេល"),
    ("delete", r"\bdelete\b|\bremove\b|លុប"),
    ("publish", r"\b(publish|post it|post now|upload it|go live)\b|ផ្សាយ|បង្ហោះ"),
    ("hook", r"first (three|3|five|5) seconds|\bhook\b|opening|intro|វិនាទីដំបូង"),
    ("cover", r"thumbnail|cover|រូបក្រប|រូបតំណាង"),
    ("hashtags", r"hashtag|#|ហាសថែក"),
    ("titles", r"\btitles?\b|ចំណងជើង"),
    ("description", r"description|caption|ការពិពណ៌នា"),
    ("best_time", r"best (posting )?time|when should i post|posting time|ពេលល្អ|ម៉ោង"),
    ("promote", r"promot|boost|ផ្សព្វផ្សាយ"),
    ("analytics", r"best[- ]performing|analytics|performance|statistics|views|ស្ថិតិ"),
    ("strategy", r"\bplan\b|ideas?|what should i (post|make)|strategy|content calendar|ផែនការ|គំនិត"),
    ("prepare_platform", r"prepare .*for|optimi[sz]e .*for|រៀបចំ"),
    ("review", r"analy[sz]e|review|check|score|quality|វិភាគ|ពិនិត្យ"),
]
LANG_WORDS = {"km": r"khmer|cambodian|ខ្មែរ", "en": r"english|អង់គ្លេស", "th": r"\bthai\b|ថៃ", "vi": r"vietnam|វៀតណាម",
              "zh": r"chinese|mandarin|ចិន", "ja": r"japanese|ជប៉ុន", "ko": r"korean|កូរ៉េ", "fr": r"french|បារាំង",
              "es": r"spanish|អេស្ប៉ាញ", "id": r"indonesian|ឥណ្ឌូណេស៊ី"}
PLATFORM_WORDS = {"tiktok": r"tik ?tok", "youtube": r"youtube|shorts", "facebook": r"facebook|\bfb\b|reels"}


def classify(text: str) -> str:
    t = text.lower()
    for intent, rx in RULES:
        if re.search(rx, t):
            return intent
    return "help"


def detect_lang(text: str) -> str | None:
    # "into Khmer" / "to English" wins over a language merely mentioned
    t = text.lower()
    for m in re.finditer(r"(?:into|to|in|ជា)\s*(\S+)", t):
        for code, rx in LANG_WORDS.items():
            if re.search(rx, m.group(1)):
                return code
    for code, rx in LANG_WORDS.items():
        if re.search(rx, t):
            return code
    return None


def detect_platform(text: str) -> str | None:
    t = text.lower()
    return next((p for p, rx in PLATFORM_WORDS.items() if re.search(rx, t)), None)


def _count(text: str, default: int) -> int:
    words = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6}
    m = re.search(r"\b(\d{1,2}|one|two|three|four|five|six)\b", text.lower())
    if not m:
        return default
    v = m.group(1)
    return max(1, min(12, int(v) if v.isdigit() else words[v]))


def _pick_video(settings: Settings, job_id: str | None, file: str | None) -> dict | None:
    if job_id and file:
        job, _ = common.video_path(settings, job_id, file)
        return {"job_id": job_id, "file": file, "title": job["title"]}
    vids = common.list_videos(settings, limit=20)
    return vids[0] if vids else None


def _base(intent: str, video: dict | None) -> dict:
    return {"intent": intent, "video": video, "source_lang": None, "target_lang": None, "platform": None, "title": None,
            "description": None, "hashtags": None, "review": None, "recommendations": [], "proposed_action": None,
            "requires_approval": False, "reply": "", "data": None, "basis": ""}


def respond(settings: Settings, message: str, job_id: str | None = None, file: str | None = None) -> dict:
    from . import cover, growth, hook, metadata, review

    message = (message or "").strip()[:2000]
    intent = classify(message)
    lang = detect_lang(message)
    plat = detect_platform(message)
    video = None
    # policy first: a Thai request is refused whether or not there are finished videos (the reply used to depend on
    # the library — found when a new test changed which jobs existed)
    if lang and languages.is_disabled(lang):  # policy: never generate, translate or dub Thai
        out = _base(intent, None)
        out["platform"], out["target_lang"] = plat, None
        out["reply"] = ("Thai is not supported by TUFU AI Studio, so I cannot create, translate or dub content in Thai. "
                        "Choose Khmer, English or another supported language.")
        return _log(settings, message, out)
    needs_video = intent not in ("analytics", "best_time", "strategy", "help", "schedule", "promote", "publish", "delete")
    if needs_video:
        video = _pick_video(settings, job_id, file)
        if not video:
            out = _base(intent, None)
            out["reply"] = "There are no finished videos yet. Create reels first (Long Video to Reels), then ask again."
            return _log(settings, message, out)
    out = _base(intent, video)
    out["platform"], out["target_lang"] = plat, lang
    jid, f = (video or {}).get("job_id"), (video or {}).get("file")
    try:
        if intent in ("review", "ready"):
            r = review.review(settings, jid, f, use_ai=True)
            out["review"], out["basis"] = {"score": r["score"], "checks": r["checks"], "ai": r["ai"]}, r["basis"]
            out["recommendations"] = r["recommendations"]
            fails = [c["label"] for c in r["checks"] if c["status"] == "fail"]
            warns = [c["label"] for c in r["checks"] if c["status"] == "warn"]
            overall = r["score"]["overall"]
            if intent == "ready":
                out["reply"] = (("Not ready: fix " + ", ".join(fails) + ".") if fails else
                                ("Technically ready" + (f", with warnings: {', '.join(warns)}." if warns else ".")))
                out["reply"] += " Publishing still needs your approval in Auto Publisher."
            else:
                out["reply"] = f"Estimated quality score {overall}/100 ({r['basis']}). " + (
                    f"Warnings: {', '.join(warns)}." if warns else "No technical warnings.")
        elif intent == "titles":
            r = metadata.titles(settings, jid, f, lang)
            out["data"], out["title"] = r, (r["titles"][0]["title"] if r["titles"] else None)
            out["reply"] = "Title ideas (pick one, edit it, then save):\n" + "\n".join(f"• [{t['style']}] {t['title']}" for t in r["titles"])
        elif intent == "description":
            r = metadata.descriptions(settings, jid, f, lang, [plat] if plat else None)
            out["data"] = r
            p0 = plat or next(iter(r["platforms"]))
            out["description"], out["hashtags"] = r["platforms"][p0]["text"], r["platforms"][p0]["hashtags"]
            out["reply"] = f"{p0.capitalize()} description:\n{out['description']}\n{out['hashtags']}"
        elif intent == "translate_description":
            target = lang or "km"
            saved = metadata.load(settings, jid, f) or {}
            src = (saved.get("descriptions") or {}).get(plat or "facebook") or ""
            if not src:
                src = metadata.descriptions(settings, jid, f, None, [plat or "facebook"])["platforms"][plat or "facebook"]["text"]
            r = metadata.translate_text(settings, src, target)
            out["description"], out["target_lang"], out["data"] = r["text"], target, r
            out["reply"] = f"Description in {common.lang_name(target)}:\n{r['text']}"
        elif intent == "hashtags":
            r = metadata.hashtags(settings, jid, f, lang)
            out["hashtags"], out["data"] = r["hashtags"], r
            out["reply"] = f"Hashtags{' for ' + plat.capitalize() if plat else ''}: {r['hashtags']}\n{r['trending_note']}"
        elif intent == "hook":
            r = hook.analyze(settings, jid, f)
            out["data"], out["recommendations"] = r, [{"text": x, "basis": "verified"} for x in r["issues"]]
            alts = (r.get("ai") or {}).get("hooks", [])
            out["reply"] = ("Opening issues: " + "; ".join(r["issues"]) + "." if r["issues"] else "No measurable problems in the opening.") + (
                "\nAlternative hooks:\n" + "\n".join(f"• {h['opening_line']} — on screen: “{h['overlay_text']}”" for h in alts) if alts else "")
            out["proposed_action"] = {"type": "revision", "label": "Preview an improved opening (new video)", "params": {
                "job_id": jid, "file": f, "trim_start": r["verified"]["suggested_trim_start"],
                "overlay_text": alts[0]["overlay_text"] if alts else "", "preview": True}}
            out["requires_approval"] = True
        elif intent == "cover":
            r = cover.candidates(settings, jid, f)
            out["data"] = r
            out["reply"] = (f"Best frame: {r['best']} (scored by sharpness/exposure/faces). Open the Cover tab to add text. "
                            + " ".join(f"{k.capitalize()}: {v['how']}" for k, v in r["capabilities"].items()))
        elif intent == "best_time":
            r = growth.posting_times(settings, plat)
            out["data"] = r
            out["reply"] = f"Suggested times: {', '.join(r['times'])} ({r['timezone']}). {r['note']}"
        elif intent == "prepare_platform":
            p = plat or "tiktok"
            r = review.review(settings, jid, f, use_ai=False)
            chk = next((c for c in r["checks"] if c["id"] == f"platform_{p}"), None)
            d = metadata.descriptions(settings, jid, f, lang, [p])
            out["platform"], out["data"] = p, {"check": chk, "description": d}
            out["description"], out["hashtags"] = d["platforms"][p]["text"], d["platforms"][p]["hashtags"]
            out["reply"] = (f"{p.capitalize()}: {chk['detail'] if chk else ''}\nDraft caption:\n{out['description']}\n{out['hashtags']}\n"
                            "Open the Social Preview to check it, then queue it in Auto Publisher (approval required).")
            out["proposed_action"] = {"type": "open_preview", "label": f"Open {p} preview", "params": {"job_id": jid, "file": f, "platform": p}}
        elif intent == "schedule":
            n = _count(message, 3)
            vids = [v for v in common.list_videos(settings, limit=40) if not _already_queued(settings, v)][:n]
            times = growth.posting_times(settings)
            from ..scheduler import tz

            day = (datetime.now(tz(settings)) + timedelta(days=1 if re.search(r"tomorrow|ថ្ងៃស្អែក", message.lower()) else 0)).date()
            slots = [f"{day.isoformat()} {times['times'][i % len(times['times'])]}" for i in range(len(vids))]
            out["data"] = {"videos": vids, "slots": slots, "times": times}
            out["reply"] = (f"I can queue {len(vids)} video(s) for {day.isoformat()} at {', '.join(slots[i][-5:] for i in range(len(vids)))} "
                            f"({times['basis']} times). They will wait for your approval; nothing is published automatically."
                            if vids else "No unscheduled finished videos found.")
            if vids:
                out["proposed_action"] = {"type": "schedule", "label": f"Open Auto Publisher with {len(vids)} video(s)",
                                          "params": {"videos": vids, "slots": slots}}
                out["requires_approval"] = True
        elif intent == "analytics":
            r = growth.summary(settings)
            out["data"] = r
            if not r["with_metrics"]:
                out["reply"] = r["note"]
            else:
                top = r["top_by_views"][:3]
                out["reply"] = (f"{r['with_metrics']} post(s) with official metrics. Best by views: "
                                + "; ".join(f"{p['title'][:50]} ({p['platform']}, {int(p['metrics']['views'])} views)" for p in top)
                                + ". " + r["note"])
        elif intent == "promote":
            r = growth.summary(settings)
            out["data"] = r
            best = r["top_by_engagement"][:1] or r["top_by_views"][:1]
            if not best:
                out["reply"] = "No published posts with metrics yet, so I can't recommend one from data. Publish and fetch metrics first."
            else:
                p = best[0]
                er = p["metrics"]["engagement_rate"]
                out["reply"] = (f"Best candidate from real metrics: “{p['title'][:80]}” on {p['platform']} "
                                f"({int(p['metrics']['views'])} views" + (f", engagement {er * 100:.1f}%" if er is not None else "") + "). "
                                "Organic first: re-share it, post a follow-up, pin it. "
                                + ("Paid promotion prep is available on the Paid Promotion page (you approve every budget)."
                                   if settings.paid_boost_enabled else "Paid promotion is off (PAID_BOOST_ENABLED=false)."))
        elif intent == "translate_video":
            target = lang or "km"
            out["target_lang"] = target
            out["reply"] = (f"I can make a new {common.lang_name(target)} version (translated subtitles + dubbed voice). "
                            "The original stays unchanged. Machine translation can be wrong: review it before publishing.")
            out["proposed_action"] = {"type": "translate", "label": f"Translate to {common.lang_name(target)}",
                                      "params": {"job_id": jid, "file": f, "target_lang": target, "audio": "dub"}}
            out["requires_approval"] = True
        elif intent == "strategy":
            r = growth.strategy(settings, "cambodian_history" if (lang or "km") == "km" else "education", lang if lang in ("en", "km") else "km",
                                days=7 if re.search(r"week|សប្តាហ៍", message.lower()) else 1)
            out["data"] = r
            out["reply"] = "Plan:\n" + "\n".join(f"• Day {x['day']} {x['time']}: {x['topic']} ({x['why']})" for x in r["plan"]) + "\n" + r["note"]
        elif intent in FORBIDDEN:
            out["reply"] = ("I can't publish or delete from chat. Publishing happens in Auto Publisher after you approve each post; "
                            "deleting is done on the History/Media pages with confirmation.")
            out["requires_approval"] = True
        else:
            out["reply"] = ("Try: “Analyze this video”, “Generate a better title”, “Translate the description into Khmer”, "
                            "“Generate Facebook hashtags”, “Improve the first three seconds”, “Suggest a better thumbnail”, "
                            "“Is this video ready to publish?”, “Recommend the best posting time”, “Prepare this video for TikTok”, "
                            "“Schedule three videos tomorrow”, “Analyze my best-performing videos”, “Recommend which video I should promote”.")
    except ProviderError as e:
        out["reply"] = f"Couldn't finish that: {e}"
        out["error"] = True
    return _log(settings, message, out)


def _already_queued(settings: Settings, v: dict) -> bool:
    with session(settings) as c:
        return c.execute("SELECT 1 FROM publish_jobs WHERE video_job_id=? AND video_file=? AND status NOT IN ('cancelled','failed')",
                         (v["job_id"], v["file"])).fetchone() is not None


def _log(settings: Settings, message: str, out: dict) -> dict:
    now = time.time()
    with session(settings) as c:
        c.execute("INSERT INTO assistant_messages (role, content, data, created_at) VALUES ('user', ?, '{}', ?)", (message, now))
        c.execute("INSERT INTO assistant_messages (role, content, data, created_at) VALUES ('assistant', ?, ?, ?)",
                  (out["reply"], json.dumps({"intent": out["intent"], "video": out["video"], "proposed_action": out["proposed_action"]},
                                            ensure_ascii=False), now))
    return out


def history(settings: Settings, limit: int = 50) -> list[dict]:
    with session(settings) as c:
        rows = c.execute("SELECT * FROM assistant_messages ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) | {"data": json.loads(r["data"] or "{}")} for r in reversed(rows)]


def clear(settings: Settings) -> None:
    with session(settings) as c:
        c.execute("DELETE FROM assistant_messages")
