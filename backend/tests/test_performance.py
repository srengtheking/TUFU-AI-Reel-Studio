"""Render performance changes: fast colour grades, per-clip grading, parallel scene clips, timings."""

from __future__ import annotations

import subprocess
import threading
import time

import pytest

from app.media import render

W, H = 160, 284


SRC = ["-f", "lavfi", "-i", f"testsrc2=s={W}x{H},format=rgb24", "-f", "lavfi", "-i",
       f"color=s={W}x{H},format=rgb24,geq=r='255*X/W':g='255*Y/H':b='128+90*sin(X/11+Y/17)'"]


def _rgb(vf: str) -> bytes:
    """A deterministic colourful frame (test pattern blended with smooth gradients) through ``vf``, as RGB."""
    cmd = ["ffmpeg", "-loglevel", "error", *SRC, "-filter_complex",
           f"[0][1]blend=all_mode=average:all_opacity=0.7,format=yuv420p,{vf},format=rgb24",
           "-frames:v", "1", "-f", "rawvideo", "-"]
    return subprocess.run(cmd, capture_output=True, check=True).stdout


@pytest.mark.parametrize("grade", ["cinematic", "warm", "cool"])
def test_fast_grades_match_the_original_colorbalance_look(grade):
    old, new, base = _rgb(render.LEGACY_GRADES[grade]), _rgb(render.GRADES[grade]), _rgb("null")
    assert len(old) == len(new) == W * H * 3
    diff = sum(abs(a - b) for a, b in zip(old, new)) / len(old)
    effect = sum(abs(a - b) for a, b in zip(old, base)) / len(old)
    assert effect > 3.0  # the grade does something visible
    assert diff < 3.5, f"{grade}: fast grade differs by {diff:.2f}/255 (grade effect {effect:.2f})"
    assert "colorbalance" not in render.GRADES[grade]


def test_grade_runs_in_clips_not_in_the_final_pass(client, settings, run_jobs, media_dir, monkeypatch):
    from conftest import upload
    from test_api_render import wait_done

    from app.media import ffmpeg as ffm

    cmds: list[list[str]] = []
    orig = ffm.run

    def rec(args, **kw):
        cmds.append([str(a) for a in args])
        return orig(args, **kw)

    monkeypatch.setattr(ffm, "run", rec)
    img = upload(client, media_dir / "landscape.jpg")
    vid = upload(client, media_dir / "rotated.mp4")
    sb = {"lang": "en", "scenes": [{"asset_id": img["id"], "duration": 1.5}, {"asset_id": vid["id"], "duration": 1.5},
                                   {"duration": 1.5, "template": "aurora"}]}
    body = {"mode": "text", "storyboard": sb, "options": {"quality": "preview", "voice": {"provider": "none"},
                                                         "effects": {"grade": "warm", "vignette": True}}}
    jid = client.post("/api/render/story", json=body).json()["id"]
    run_jobs()
    job = wait_done(client, jid)
    assert job["status"] == "done", job
    grade = render.GRADES["warm"]
    clips = [c for c in cmds if c[-1].endswith(("clip0.mp4", "clip1.mp4", "clip2.mp4"))]
    final = next(c for c in cmds if c[-1].endswith("reel.mp4"))
    assert len(clips) == 3 and all(grade in " ".join(c) for c in clips)
    still = next(c for c in clips if c[-1].endswith("clip0.mp4"))
    vf = still[still.index("-vf") + 1]
    assert vf.index(grade) < vf.index("zoompan")  # once on the still, before the motion
    fc = final[final.index("-filter_complex") + 1]
    assert grade not in fc and "vignette" in fc  # other effects stay in the final pass
    steps = [t["step"] for t in job["result"]["timings"]]
    assert {"clip0.mp4", "clip1.mp4", "clip2.mp4", "reel.mp4"} <= set(steps)


def test_run_parallel_overlaps_and_reports_errors():
    class Ctx:
        pass

    active, peak, done = [0], [0], []
    lock = threading.Lock()

    def task():
        with lock:
            active[0] += 1
            peak[0] = max(peak[0], active[0])
        time.sleep(0.15)
        with lock:
            active[0] -= 1

    render.run_parallel(Ctx(), [task] * 4, 2, done.append)  # type: ignore[arg-type]
    assert peak[0] == 2 and done == [1, 2, 3, 4]

    def boom():
        raise ValueError("scene 2 failed")

    with pytest.raises(ValueError, match="scene 2 failed"):
        render.run_parallel(Ctx(), [task, boom, task], 2)  # type: ignore[arg-type]
    peak[0] = 0
    render.run_parallel(Ctx(), [task] * 3, 1)  # type: ignore[arg-type]
    assert peak[0] == 1
