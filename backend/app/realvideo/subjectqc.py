"""Subject check: is a person visible at all in a shot that asks for a person in full-body action?

Why: the motion check accepts any independent motion, and live Test 3 ("a man runs along a riverbank") produced
water and splashes with no runner at all — generated motion, but not the requested character action.

Method: OpenCV's built-in HOG pedestrian detector (no download, CPU, about 1 s per 5-second clip) on ~20 sampled
frames. It is weak — on the Test 1 walk (a figure seen from behind) it found the person in 8 of 21 frames — so a shot
is rejected only when a person is found in **no** sampled frame, and only for full-body action shots of a person in
a realistic or 3D style. Close-ups, talking heads, cartoons and anime are exempt (the detector is not made for them).
It never proves the right person is acting naturally: that stays visual review.
"""

from __future__ import annotations

import re
from pathlib import Path

DETECTOR = "opencv-hog-people"
WIDTH = 360
MIN_SCORE = 0.5
FULL_BODY_ACTIONS = ("walking", "running", "fighting", "dancing")
EXEMPT_SHOTS = ("close-up", "over-the-shoulder", "point-of-view")
CHECKED_STYLES = ("", "realistic", "3d_animation", "cinematic")
HUMAN_RE = re.compile(r"(?<![a-z])(man|woman|men|women|boy|girl|child|person|people|character|hero|heroine|warrior|"
                      r"runner|soldier|monk|farmer|fisherman|villager|traveller|traveler|hunter|dancer|he|she)(?![a-z])")


def expects_person(shot: dict) -> bool:
    """Full-body action by a person: planned subjects with such an action, or a prompt naming a person doing one."""
    from . import director

    if shot.get("type") in EXEMPT_SHOTS or (shot.get("style") or "") not in CHECKED_STYLES:
        return False
    if shot.get("subjects"):
        return any(s.get("action") in FULL_BODY_ACTIONS for s in shot["subjects"])
    text = str(shot.get("prompt") or "").lower()
    return bool(HUMAN_RE.search(text)) and director.action_of(text) in FULL_BODY_ACTIONS


def presence(path: Path, samples: int = 20) -> dict:
    """Share of sampled frames in which the detector finds at least one person."""
    import cv2
    import numpy as np

    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        return {"detector": DETECTOR, "frames": 0, "with_person": 0, "ratio": 0.0}
    n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    hog = cv2.HOGDescriptor()
    hog.setSVMDetector(cv2.HOGDescriptor_getDefaultPeopleDetector())
    want = set(range(0, max(1, n), max(1, n // samples))) if n > 0 else set()
    seen = hits = i = 0
    ok, frame = cap.read()
    while ok:
        if i in want or n <= 0 and i % 8 == 0:
            h = max(16, round(frame.shape[0] * WIDTH / frame.shape[1]))
            small = cv2.resize(frame, (WIDTH, h), interpolation=cv2.INTER_AREA)
            _, weights = hog.detectMultiScale(small, winStride=(8, 8), padding=(8, 8), scale=1.05)
            seen += 1
            hits += bool((np.asarray(weights).ravel() > MIN_SCORE).any())
        i += 1
        ok, frame = cap.read()
    cap.release()
    return {"detector": DETECTOR, "frames": seen, "with_person": hits, "ratio": round(hits / seen, 3) if seen else 0.0}


def check(shot: dict, path: Path) -> dict:
    """{"checked", "ok", ...presence}. Not checked → ok (nothing claimed)."""
    if not expects_person(shot):
        return {"checked": False, "ok": True, "reason": "not a full-body action shot of a person (or exempt style/shot)"}
    p = presence(path)
    ok = p["with_person"] > 0
    return p | {"checked": True, "ok": ok,
                "reason": (f"a person was found in {p['with_person']} of {p['frames']} sampled frames" if ok else
                           f"no person was found in any of {p['frames']} sampled frames: the requested character action is missing")}
