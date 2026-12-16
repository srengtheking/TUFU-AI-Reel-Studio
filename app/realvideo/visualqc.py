"""Visual review of one generated shot: does the picture show what the script asked for?

The motion check (motionqc) proves that something moves by itself, not that it is the right thing: live films passed it with a man standing
in the river instead of rowing, and with a truck on the water. Here a vision model looks at a few frames in order and answers the shot's own
requirements. Its answer is an opinion: it can miss faults and report false ones, so
* only clear faults of a listed kind with high confidence send a shot back, within the same small number of tries as the other checks;
* everything else is a note for the owner, and the result says which model looked and how many frames it saw.

Only frames of clips this studio generated are sent to the cloud model (VISUAL_REVIEW=off stops that)."""

from __future__ import annotations

import logging
from dataclasses import replace
from pathlib import Path

from ..config import Settings
from ..providers import ProviderError

log = logging.getLogger(__name__)
FRAMES = 5
WIDTH = 512
KINDS = ("wrong_action", "missing_subject", "wrong_location", "unexpected_object", "identity_change", "wrong_clothing", "broken_hands",
         "distorted_face", "broken_body", "impossible_physics", "object_change", "text_or_logo", "wrong_light", "static", "sliding_layers")
# Seen by any viewer, and not repairable in the cut. "impossible_physics" is only a note: it was reported for a correct rowing shot.
BLOCKING = ("unexpected_object", "identity_change", "broken_body", "distorted_face", "object_change")
NEEDS_UNMET = ("wrong_action", "missing_subject", "wrong_location")  # count only together with a requirement that is not met
_SCHEMA = {"type": "object", "properties": {
    "seen": {"type": "string"},
    "requirements": {"type": "array", "items": {"type": "object", "properties": {
        "requirement": {"type": "string"}, "met": {"type": "string", "enum": ["yes", "no", "unclear"]}, "seen": {"type": "string"}},
        "required": ["requirement", "met", "seen"]}},
    "faults": {"type": "array", "items": {"type": "object", "properties": {
        "kind": {"type": "string", "enum": list(KINDS)}, "what": {"type": "string"}, "frames": {"type": "array", "items": {"type": "integer"}},
        "confidence": {"type": "string", "enum": ["high", "low"]}}, "required": ["kind", "what", "frames", "confidence"]}},
    "same_people": {"type": "string", "enum": ["yes", "no", "unclear", "not_asked"]}, "people_note": {"type": "string"}},
    "required": ["seen", "requirements", "faults", "same_people", "people_note"]}


def frames(clip: Path, n: int = FRAMES) -> list[bytes]:
    """``n`` small JPEG frames spread over the clip."""
    import cv2

    cap = cv2.VideoCapture(str(clip))
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    out = []
    for k in range(n):
        cap.set(cv2.CAP_PROP_POS_FRAMES, max(0, int(total * (k + 0.5) / n)))
        ok, img = cap.read()
        if ok:
            h, w = img.shape[:2]
            if w > WIDTH:
                img = cv2.resize(img, (WIDTH, round(h * WIDTH / w)), interpolation=cv2.INTER_AREA)
            out.append(cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 85])[1].tobytes())
    cap.release()
    return out


def requirements(shot: dict) -> str:
    """The shot plan in words. A shot made from one prompt has only the prompt."""
    rows = []
    for s in shot.get("subjects") or []:
        rows.append(f"- {s.get('character') or 'person'}: {s.get('look') or ''}; action: {s.get('motion') or s.get('action') or ''}")
    for k, label in (("location", "place"), ("time_of_day", "time")):
        if shot.get(k):
            rows.append(f"- {label}: {shot[k]}")
    return "Description: " + str(shot.get("prompt") or "")[:1500] + ("\n" + "\n".join(rows) if rows else "")


def available(settings: Settings) -> bool:
    from ..providers import llm

    return settings.visual_review != "off" and llm.order(settings)[0] == "gemini"


def review(settings: Settings, shot: dict, clip: Path, before: Path | None = None) -> dict:
    """{"status": "pass" | "fail" | "unchecked", "seen", "requirements", "faults", "blocking", "model", "frames"}.
    ``before``: the accepted shot with the same people; its middle frame is shown for comparison."""
    if not available(settings):
        return {"status": "unchecked", "note": "No vision model for the visual review (needs Gemini): check the shot yourself", "faults": [], "blocking": []}
    from ..providers import gemini

    pics = frames(clip)
    if not pics:
        return {"status": "unchecked", "note": "No readable frames", "faults": [], "blocking": []}
    ref = frames(before, 1) if before else []
    prompt = (
        f"You check one AI-generated film shot before it goes into a film. You get {len(pics)} frames of the shot in time order"
        + (", and after them one frame of an EARLIER shot that shows the same people" if ref else "") + ".\n"
        "The shot must show:\n" + requirements(shot) + "\n\n"
        "First write in 'seen' what is really visible, as if you did not know the description. Then list each important requirement (who, exact "
        "action, place, main objects) and whether it is met. Then list real faults: an action that differs from the description (for "
        "example standing instead of sitting), objects that do not belong there, extra or missing people, broken hands or bodies, distorted faces, "
        "impossible physics (for example a person standing in deep water beside the boat), things that change shape or identity between frames, "
        "readable text." + (" same_people: do the person, hair, age and clothes look the same as in the earlier shot (other light or distance does not matter)? "
                           "people_note = what differs. This is not a fault of the shot." if ref else " same_people = not_asked.")
        + " Ignore style, colour taste, soft focus, subtitles and small details. confidence high = any viewer would see it. An empty list is a good answer.")
    try:
        d = gemini.generate_json(replace(settings, text_judge=True), prompt, _SCHEMA, temperature=0.0, images=pics + ref)
    except ProviderError as e:
        return {"status": "unchecked", "note": f"The visual review could not run: {str(e)[:200]}", "faults": [], "blocking": []}
    faults = [{"kind": f["kind"], "what": str(f.get("what") or "")[:240], "frames": [int(x) for x in f.get("frames") or [] if isinstance(x, int)][:9],
               "confidence": f.get("confidence") or "low"} for f in (d.get("faults") or [])[:12] if f.get("kind") in KINDS]
    unmet = any(r.get("met") == "no" for r in d.get("requirements") or [])
    blocking = [f for f in faults if f["confidence"] == "high" and (f["kind"] in BLOCKING or f["kind"] in NEEDS_UNMET and unmet)]
    return {"status": "fail" if blocking else "pass", "seen": str(d.get("seen") or "")[:600],
            "requirements": [{k: str(r.get(k) or "")[:200] for k in ("requirement", "met", "seen")} for r in (d.get("requirements") or [])[:12]],
            "faults": faults, "blocking": blocking, "model": f"gemini:{d.get('_model', '')}", "frames": len(pics),
            "same_people": d.get("same_people") if ref else "not_asked", "people_note": str(d.get("people_note") or "")[:240] if ref else "",
            "note": "An AI model looked at sample frames. It can be wrong: watch the shot."}


def repair_words(result: dict) -> str:
    """Positive wording for the next try (a video model follows "seated in the boat" better than "not standing")."""
    unmet = [r["requirement"] for r in result.get("requirements") or [] if r["met"] == "no"]
    return ("Clearly visible: " + "; ".join(unmet[:3])[:260]) if unmet else ""
