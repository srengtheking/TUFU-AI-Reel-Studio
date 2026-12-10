"""Objective motion analysis: is a clip real generated motion, camera motion over a still, or static?

Method (OpenCV, CPU, about a second per clip): compare frames ~0.25 s apart, track up to 400 corner points with
pyramidal Lucas-Kanade (forward-backward checked, so large pans do not produce garbage), then fit one global
similarity transform (zoom + pan + rotation) with RANSAC.

* ``camera_only`` — one transform explains (almost) every point: a still image with zoom/pan (Ken Burns, dolly).
* ``layered_motion`` — points that one transform misses are explained by a second rigid layer: typical of a 2.5D
  parallax still (cut-out foreground over a blurred background). It can also be a single object moving rigidly, so
  it is reported for visual review, never accepted as generated motion on its own.
* ``generative_motion`` — a real share of the frame moves in ways no one or two rigid layers explain (water,
  leaves, rain, bodies, faces).
* ``static`` — frames do not change; ``corrupt`` — the file cannot be decoded.

Calibration on clips of this project (docs/testing/VIDEO_GENERATION_BENCHMARK.md): stills, fast pan, fast zoom and Ken Burns
0.000 points outside one transform; parallax 0.24 outside one but 0.02 outside two layers; LTX-Video and Wan 2.2
clips 0.14–0.23 outside one and 0.07–0.14 outside two.

Limits (shown to the user): this proves that something other than the camera moves. It does not judge whether the
motion is natural, whether faces or hands are broken, or whether the right character moved — that stays visual review.
"""

from __future__ import annotations

from pathlib import Path

VERDICTS = ("generative_motion", "layered_motion", "camera_only", "static", "corrupt")
ACCEPTED = ("generative_motion",)

WIDTH = 256
RESIDUAL_PX = 1.0  # a point is "not explained" when it is more than 1 px (at 256 px width) from the fitted motion
ONE_LAYER = 0.05  # share of points outside one camera transform needed to count as more than camera motion
TWO_LAYERS = 0.045  # share still outside after a second rigid layer, needed for generative motion
FROZEN_DIFF = 0.35  # mean |difference| (0-255) between frames 0.25 s apart below this = unchanged
STILL_SHIFT_PX = 0.3  # median camera displacement below this = no camera motion either


def _frames(path: Path, max_pairs: int, ignore_bottom: float) -> tuple[dict, list, float, int, int, int, int]:
    """Stream the file once and keep only small grey copies of the frames the analysis needs (a long movie never
    sits in memory). Returns (frames by index, pair starts, fps, decoded count, width, height, gap)."""
    import cv2

    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        return {}, [], 0.0, 0, 0, 0, 1
    n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    fps = float(cap.get(cv2.CAP_PROP_FPS) or 0) or 24.0
    w0, h0 = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
    h = max(16, round(h0 * WIDTH / max(1, w0)))
    keep = int(h * (1 - min(0.5, max(0.0, ignore_bottom))))
    gap = max(1, round(fps / 4))
    total = max(2, n)
    starts = list(range(0, max(1, total - gap), max(1, (total - gap) // max_pairs)))[:max_pairs]
    want = set(starts) | {i + gap for i in starts} | set(range(0, total, max(1, total // 60)))
    small: dict[int, object] = {}
    i = 0
    ok, frame = cap.read()
    while ok:
        if i in want or n <= 0:
            small[i] = cv2.cvtColor(cv2.resize(frame, (WIDTH, h), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY)[:keep]
        i += 1
        ok, frame = cap.read()
    cap.release()
    if n <= 0:  # unknown length: choose the pairs now
        starts = list(range(0, max(1, i - gap), max(1, (i - gap) // max_pairs)))[:max_pairs]
    return small, [s for s in starts if s + gap in small and s in small], fps, i, w0, h0, gap


def analyze(path: Path, *, max_pairs: int = 30, ignore_bottom: float = 0.0) -> dict:
    """Measure motion in a video file. ``ignore_bottom`` (0-0.5) skips a caption band at the bottom."""
    import cv2
    import numpy as np

    small, starts, fps, decoded, w0, h0, gap = _frames(Path(path), max_pairs, ignore_bottom)
    if decoded < 2 or not starts:
        return {"verdict": "corrupt", "reason": f"only {decoded} readable frame(s)", "frames": decoded, "fps": fps}
    lk = {"winSize": (21, 21), "maxLevel": 4}
    diffs, out1, out2, shift, tracked = [], [], [], [], []
    for i in starts:
        a, b = small[i], small[i + gap]
        diffs.append(float(np.abs(b.astype(np.int16) - a.astype(np.int16)).mean()))
        pts = cv2.goodFeaturesToTrack(a, 400, 0.01, 5)
        if pts is None or len(pts) < 12:
            continue
        p1, st, _ = cv2.calcOpticalFlowPyrLK(a, b, pts, None, **lk)
        p0, st2, _ = cv2.calcOpticalFlowPyrLK(b, a, p1, None, **lk)
        good = (st.ravel() == 1) & (st2.ravel() == 1) & (np.linalg.norm(pts - p0, axis=2).ravel() < 0.7)
        src, dst = pts[good].reshape(-1, 2), p1[good].reshape(-1, 2)
        if len(src) < 12:
            continue
        tracked.append(len(src))
        m, _ = cv2.estimateAffinePartial2D(src, dst, method=cv2.RANSAC, ransacReprojThreshold=RESIDUAL_PX)
        if m is None:
            continue
        pred = src @ m[:, :2].T + m[:, 2]
        miss = np.linalg.norm(dst - pred, axis=1) > RESIDUAL_PX
        shift.append(float(np.linalg.norm(pred - src, axis=1).mean()))
        out1.append(float(miss.mean()))
        if miss.sum() >= 8:
            m2, _ = cv2.estimateAffinePartial2D(src[miss], dst[miss], method=cv2.RANSAC, ransacReprojThreshold=RESIDUAL_PX)
            if m2 is None:
                out2.append(float(miss.mean()))
            else:
                r2 = np.linalg.norm(dst[miss] - (src[miss] @ m2[:, :2].T + m2[:, 2]), axis=1)
                out2.append(float((r2 > RESIDUAL_PX).sum() / len(src)))
        else:
            out2.append(float(miss.mean()))
    lum = np.array([float(small[k].mean()) for k in sorted(small)][:: max(1, len(small) // 60)])
    med = (lambda xs: float(np.median(xs)) if xs else 0.0)  # noqa: E731
    o1, o2, mv = med(out1), med(out2), med(shift)
    frozen = float((np.array(diffs) < FROZEN_DIFF).mean()) if diffs else 1.0
    out = {
        "frames": decoded, "fps": round(fps, 2), "duration": round(decoded / fps, 2) if fps else None,
        "width": w0, "height": h0, "pairs": len(diffs), "span_s": round(gap / fps, 3) if fps else None,
        "tracked_points": int(med(tracked)), "outside_one_layer": round(o1, 4), "outside_two_layers": round(o2, 4),
        "camera_shift_px": round(mv, 3), "mean_diff": round(med(diffs), 3), "frozen_ratio": round(frozen, 3),
        "flicker": round(float(np.abs(np.diff(lum)).mean()) if len(lum) > 2 else 0.0, 3),
    }
    if frozen >= 0.8 and mv < STILL_SHIFT_PX and o1 < ONE_LAYER:
        out |= {"verdict": "static", "reason": "the frames do not change (frozen video or a still image)"}
    elif o1 < ONE_LAYER:
        out |= {"verdict": "camera_only",
                "reason": "the whole picture moves as one (zoom/pan/rotation): a still image with camera motion, not generated motion"}
    elif o2 < TWO_LAYERS:
        out |= {"verdict": "layered_motion",
                "reason": "two rigid layers explain the motion (like a 2.5D parallax still, or one object moving rigidly): needs visual review"}
    else:
        out |= {"verdict": "generative_motion",
                "reason": f"{o2:.0%} of tracked points move independently of the camera and of any second rigid layer "
                          "(technical check; motion quality, faces and anatomy need visual review)"}
    return out
