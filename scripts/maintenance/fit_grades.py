"""Refit the fast colour grades (app/media/render.py GRADE_FIT) to FFmpeg colorbalance output.

    python scripts/maintenance/fit_grades.py     # uses data/bench/imagegen/*.png and finished reels in data/jobs as samples

Model: per-channel cubic curves (lutrgb) followed by a 3x3 colour matrix (colorchannelmixer), fitted with
alternating least squares on half the frames plus the whole colour cube (haldclutsrc); the other half is held
out and the mean / 95th-percentile RGB error is printed. Writes data/bench/grades/curves_matrix.json.
"""
import glob
import json
import subprocess

import numpy as np

W, H = 270, 480
CB = {
    "cinematic": "colorbalance=rs=-0.04:bs=0.05:rh=0.05:bh=-0.04",
    "warm": "colorbalance=rs=0.06:gs=0.02:bs=-0.05:rm=0.04:bm=-0.04",
    "cool": "colorbalance=rs=-0.05:bs=0.07:rm=-0.03:bm=0.05",
}
def grab(inp, vf):
    cmd = ["ffmpeg", "-loglevel", "error", *inp, "-frames:v", "1", "-vf",
           f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},format=rgb24" + (f",{vf}" if vf else "") + ",format=rgb24", "-f", "rawvideo", "-"]
    b = subprocess.run(cmd, capture_output=True, check=True).stdout
    return None if len(b) != 3 * H * W else np.frombuffer(b, np.uint8).reshape(H * W, 3).T.astype(np.float64) / 255
paths = sorted(glob.glob("data/bench/imagegen/[0-3]-*.png")) + sorted(glob.glob("data/jobs/*/out/reel.mp4"))[:10]
inputs = []
for p in paths:
    inputs += [["-ss", str(t), "-i", p] for t in (1, 4)] if p.endswith(".mp4") else [["-i", p]]
inputs.append(["-f", "lavfi", "-i", "haldclutsrc=6"])  # also cover the whole colour cube
def collect(inps, vf):
    xs, ys = [], []
    for i in inps:
        a = grab(i, "")
        if a is not None:
            xs.append(a)
            ys.append(grab(i, vf))
    return np.concatenate(xs, 1), np.concatenate(ys, 1)
out = {}
for name, vf in CB.items():
    X, Y = collect(inputs[::2] + [inputs[-1]], vf)
    Xt, Yt = collect(inputs[1::2], vf)
    M = np.eye(3)
    for _ in range(8):
        # f: per channel cubic so that M f(X) ~ Y  ->  target for f is M^-1 Y
        T = np.linalg.solve(M, Y)
        co = [np.polyfit(X[c], T[c], 3) for c in range(3)]
        F = np.stack([np.polyval(co[c], X[c]) for c in range(3)])
        M = np.linalg.lstsq(F.T, Y.T, rcond=None)[0].T
    P = (M @ np.stack([np.polyval(co[c], Xt[c]) for c in range(3)])).clip(0, 1)
    err, base = np.abs(P - Yt).mean() * 255, np.abs(Xt - Yt).mean() * 255
    print(f"{name:10s} curves+matrix error {err:4.2f}/255 (p95 {np.percentile(np.abs(P-Yt),95)*255:4.1f}); grade changes {base:4.2f}", flush=True)
    out[name] = {"curves": [[round(float(x), 5) for x in c] for c in co], "matrix": [[round(float(x), 5) for x in r] for r in M]}
json.dump(out, open("data/bench/grades/curves_matrix.json", "w"), indent=1)
