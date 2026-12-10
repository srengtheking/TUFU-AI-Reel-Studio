"""Emotion and speaking-style results for voice profiles, and the VoxCPM2 delivery text built from them.

Honesty rules:
* Emotion comes from a speech-emotion model (modular, see ``services/voiceclean`` EMOTION_REGISTRY). It describes how the
  voice *sounds* to that model, not what the speaker feels. Scores are the model's softmax values, not calibrated on
  this audio; below the threshold, or for labels the model does not have, the answer is "unknown".
* Style descriptors (fast/slow, whisper, soft/loud effort, expressive/flat, energetic) come from measured acoustics with
  the thresholds below (rules, not a trained classifier). Genre styles (storytelling, cinematic dialogue, documentary,
  dramatic, professional narration, conversation) have no validated detector here: they are reported as unknown and can
  be set by hand.
* VoxCPM2 2.0.3 (installed) takes a natural-language control prefix "(…)text" together with a reference voice; with a
  reference transcript it continues the reference (prompt mode), which keeps the reference delivery but cannot take a
  control text (the official CLI refuses both together). So: preserve = prompt mode; auto/custom = reference + control.
"""

from __future__ import annotations

EMOTION_MIN_SCORE = 0.60  # top score needed ...
EMOTION_MIN_MARGIN = 0.15  # ... and lead over the second label, else "unknown"
REQUESTED = ("neutral", "happy", "sad", "angry", "fearful", "surprised", "disgusted", "calm", "excited")
GENRE_STYLES = ("natural conversation", "storytelling", "cinematic dialogue", "documentary narration", "dramatic speech",
                "professional narration")

# measured-acoustics rules. Thresholds are estimates placed outside the values measured on 8 normal-pace narrations
# (2026-12-08: onset rate 4.7-5.0/s, pitch variation 3.2-4.3 st, voiced fraction 0.71-0.85, effort -12.9…-20.2 dB);
# not validated on whispered/shouted/fast/slow speech yet (docs/testing/VOICE_EMOTION_STYLE_TEST_REPORT.md).
RULES = {
    "fast speech": ("onset_rate_per_s", ">", 6.0),
    "slow speech": ("onset_rate_per_s", "<", 3.0),
    "whispering": ("voiced_fraction", "<", 0.20),
    "expressive pitch": ("pitch_variation_semitones", ">", 5.0),
    "flat pitch": ("pitch_variation_semitones", "<", 1.5),
    "loud / high effort": ("high_low_energy_db", ">", -6.0),
    "soft / low effort": ("high_low_energy_db", "<", -26.0),
}

# VoxCPM2 control phrases (English: the model follows English descriptions best)
EMOTION_CONTROL = {"neutral": "", "happy": "happy, bright", "sad": "sad, soft", "angry": "angry, forceful", "fearful": "fearful, tense",
                   "surprised": "surprised", "disgusted": "disgusted", "calm": "calm, gentle", "excited": "excited, energetic"}
STYLE_CONTROL = {"fast speech": "speaking quickly", "slow speech": "speaking slowly", "whispering": "whispering",
                 "expressive pitch": "expressive intonation", "flat pitch": "", "loud / high effort": "loud, projected voice",
                 "soft / low effort": "soft voice", "energetic": "energetic", "storytelling": "expressive storytelling",
                 "cinematic dialogue": "cinematic, emotional dialogue", "documentary narration": "clear documentary narration",
                 "dramatic speech": "dramatic", "professional narration": "clear, professional narration",
                 "natural conversation": "natural, conversational"}

# AI Movie Director emotion (moviedirector.EMOTIONS) -> delivery for a cloned voice; genre adds a style
DIRECTOR_DELIVERY = {"fear": "fearful, tense, hushed", "anger": "angry, forceful, urgent", "sadness": "sad, soft, emotional",
                     "joy": "happy, bright, lively", "determination": "firm, determined", "wonder": "hushed, full of wonder",
                     "calm": "calm, gentle, warm", "neutral": ""}
GENRE_DELIVERY = (("horror", "whispering, fearful"), ("action", "energetic, urgent"), ("romance", "gentle, warm"),
                  ("documentary", "clear, professional narration"), ("fantasy", "cinematic storytelling"),
                  ("drama", "emotional"), ("comedy", "light, playful"))


def label_of(scores: dict[str, float]) -> tuple[str, float | None]:
    if not scores:
        return "unknown", None
    ranked = sorted(scores.items(), key=lambda kv: -kv[1])
    top, s1 = ranked[0]
    s2 = ranked[1][1] if len(ranked) > 1 else 0.0
    if s1 < EMOTION_MIN_SCORE or s1 - s2 < EMOTION_MIN_MARGIN:
        return "unknown", round(s1, 3)
    return top, round(s1, 3)


def summarize_emotion(result: dict, lang: str) -> dict:
    """Per-segment labels, the overall label (duration-weighted scores) and changes across the recording."""
    segs = result.get("segments") or []
    out_segs, total, acc = [], 0.0, {}
    for s in segs:
        lab, sc = label_of(s["scores"])
        d = s["end"] - s["start"]
        total += d
        for k, v in s["scores"].items():
            acc[k] = acc.get(k, 0.0) + v * d
        out_segs.append({"start": s["start"], "end": s["end"], "emotion": lab, "score": sc, "scores": s["scores"]})
    overall = {k: round(v / total, 4) for k, v in acc.items()} if total else {}
    lab, sc = label_of(overall)
    labels = (result.get("info") or {}).get("labels") or list(overall)
    changes = [{"at": b["start"], "from": a["emotion"], "to": b["emotion"]} for a, b in zip(out_segs, out_segs[1:])
               if a["emotion"] != b["emotion"] and "unknown" not in (a["emotion"], b["emotion"])]
    notes = ["Scores are the model's output, not calibrated on your recording; they describe how the voice sounds to the "
             "model, not what the speaker feels."]
    if lang == "km":
        notes.append("The emotion model was trained on acted English speech; its results on Khmer have not been tested yet.")
    return {"emotion": lab, "score": sc, "scores": overall, "segments": out_segs, "changes": changes, "model": result.get("model"),
            "model_info": result.get("info"), "supported": labels,
            "not_supported": [e for e in REQUESTED if e not in labels], "threshold": {"score": EMOTION_MIN_SCORE, "margin": EMOTION_MIN_MARGIN},
            "notes": notes}


def styles_of(a: dict) -> dict:
    """Style descriptors from the measured acoustics (rule, value and threshold for each)."""
    found, checks = [], []
    for name, (key, op, thr) in RULES.items():
        v = a.get(key)
        if v is None:
            checks.append({"style": name, "measure": key, "value": None, "rule": f"{op} {thr}", "result": "not measured"})
            continue
        hit = v > thr if op == ">" else v < thr
        checks.append({"style": name, "measure": key, "value": v, "rule": f"{op} {thr}", "result": hit})
        if hit:
            found.append(name)
    if "whispering" in found:  # whisper has no pitch: pitch rules meaningless
        found = [f for f in found if f not in ("expressive pitch", "flat pitch")]
    if "fast speech" in found and "expressive pitch" in found and "soft / low effort" not in found:
        found.append("energetic")
    return {"styles": found, "checks": checks,
            "genre_style": "unknown", "genre_note": "storytelling, cinematic dialogue, documentary/professional narration, dramatic "
                                                    "speech and conversation have no validated detector here: set them by hand",
            "method": "rules on measured acoustics (thresholds are estimates, not a trained classifier)"}


def control_for(mode: str, emotion: str = "", styles: list[str] | None = None, custom: str = "") -> str:
    """The VoxCPM2 control text for a delivery mode. '' means no control (prompt/continuation mode when a transcript exists)."""
    if mode == "preserve":
        return ""
    if mode == "custom":
        return custom.strip()
    parts = [EMOTION_CONTROL.get(emotion, "")] + [STYLE_CONTROL.get(s, "") for s in (styles or [])]
    return ", ".join(p for p in parts if p)


def director_delivery(emotion: str, genre: str = "") -> str:
    """Delivery text for a movie line from the Director's emotion and the project genre (same cloned voice throughout)."""
    parts = [DIRECTOR_DELIVERY.get(emotion, "")]
    g = (genre or "").lower()
    for word, style in GENRE_DELIVERY:
        if word in g and (emotion in ("neutral", "calm", "wonder", "fear") or not parts[0]):
            parts.append(style)
            break
    return ", ".join(dict.fromkeys(p for p in parts if p))
