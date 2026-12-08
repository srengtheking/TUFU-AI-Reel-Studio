"""Movie Studio A13: movie QC on a real assembled movie (real FFmpeg, fake text AI / TTS / image service), each
problem made on purpose and checked for detection and for the right repair (or owner action)."""

import subprocess

from tests.test_assembly import _two_scenes
from tests.test_storyboard import fakes, writer  # noqa: F401 - pytest fixtures


def _movie(client, run_jobs, monkeypatch, settings) -> tuple[str, dict]:  # noqa: ANN001
    p = _two_scenes(client, run_jobs, monkeypatch, settings)
    assert client.post(f"/api/movie-projects/{p['id']}/storyboards/1/assemble", json={"music": "calm"}).status_code == 202
    run_jobs()
    return p["id"], client.get(f"/api/movie-projects/{p['id']}/storyboards/1").json()["movie"]["preview"]


def _qc(client, run_jobs, pid, repair=True) -> dict:  # noqa: ANN001
    r = client.post(f"/api/movie-projects/{pid}/storyboards/1/qc", json={"repair": repair})
    assert r.status_code == 202, r.text
    run_jobs()
    sb = client.get(f"/api/movie-projects/{pid}/storyboards/1").json()
    job = client.get(f"/api/jobs/{sb['job_id']}").json()
    assert job["status"] == "done", job["error"]
    return sb["movie"]["preview"]["qc"]


def _by_id(qc: dict) -> dict:
    return {c["id"]: c for c in qc["checks"]}


def _ff(*args) -> None:  # noqa: ANN002
    subprocess.run(["ffmpeg", "-v", "error", "-y", *map(str, args)], check=True)


def test_clean_movie_passes_and_reports_the_planned_length(client, run_jobs, writer, monkeypatch, fakes, settings):  # noqa: F811
    pid, movie = _movie(client, run_jobs, monkeypatch, settings)
    assert movie["timeline"][0]["start"] == movie["title_seconds"] and movie["params"]["music"] == "calm"
    qc = _qc(client, run_jobs, pid, repair=False)
    c = _by_id(qc)
    for k in ("streams", "duration", "loudness", "black", "freeze", "subs_km", "khmer", "fresh"):
        assert c[k]["status"] == "pass", c[k]
    # the fake voices are short tones, so English cues read too fast here: a warning, not a timing failure
    assert c["subs_en"]["status"] in ("pass", "warn") and "characters/s" in c["subs_en"]["detail"] + " characters/s"
    # two scenes of a 3-minute plan: reported with the longest scenes, never trimmed
    assert c["plan_length"]["status"] == "warn" and "Not trimmed" in c["plan_length"]["owner"]
    assert qc["status"] == "warn" and not qc["repairable"]
    assert client.post("/api/movie-projects/" + pid + "/storyboards/1/qc", json={"quality": "final"}).status_code == 409


def test_quiet_movie_is_brought_back_to_the_loudness_target(client, run_jobs, writer, monkeypatch, fakes, settings):  # noqa: F811
    pid, movie = _movie(client, run_jobs, monkeypatch, settings)
    path = settings.data_dir / "movies" / pid / movie["file"]
    quiet = path.with_suffix(".quiet.mp4")
    _ff("-i", path, "-map", "0", "-c", "copy", "-c:a", "aac", "-af", "volume=-12dB", quiet)
    quiet.replace(path)
    qc = _qc(client, run_jobs, pid)
    assert qc["before"]["status"] == "fail" and qc["repairs"][0]["action"] == "loudness"
    c = _by_id(qc)
    assert c["loudness"]["status"] == "pass" and c["true_peak"]["status"] == "pass", (c["loudness"], c["true_peak"])
    assert c["subs_km"]["status"] == "pass"  # subtitle tracks survived the audio-only repair
    assert path.with_name(path.stem + ".before-repair.mp4").is_file()  # previous file kept


def test_broken_subtitle_timing_is_fixed_and_remuxed(client, run_jobs, writer, monkeypatch, fakes, settings):  # noqa: F811
    pid, movie = _movie(client, run_jobs, monkeypatch, settings)
    srt = settings.data_dir / "movies" / pid / movie["subtitles"]["en"]
    srt.write_text(srt.read_text(encoding="utf-8") + "\n\n99\n00:09:00,000 --> 00:09:00,200\nLate and short\n",
                   encoding="utf-8")
    qc = _qc(client, run_jobs, pid)
    assert qc["before"]["status"] == "fail" and any(r["action"] == "subtitles" for r in qc["repairs"])
    assert _by_id(qc)["subs_en"]["status"] != "fail"
    assert "09:00" not in srt.read_text(encoding="utf-8") and srt.with_suffix(".vtt").read_text(encoding="utf-8").startswith("WEBVTT")


def test_black_picture_inside_a_scene_is_an_owner_action_not_a_silent_fix(client, run_jobs, writer, monkeypatch, fakes, settings):  # noqa: F811
    pid, movie = _movie(client, run_jobs, monkeypatch, settings)
    path = settings.data_dir / "movies" / pid / movie["file"]
    s1 = movie["timeline"][0]
    a = s1["start"] + 3
    tmp = path.with_suffix(".black.mp4")
    _ff("-i", path, "-map", "0", "-c:a", "copy", "-c:s", "copy", "-vf",
        f"drawbox=enable='between(t,{a},{a + 2.5})':x=0:y=0:w=iw:h=ih:color=black:t=fill", "-c:v", "libx264", "-pix_fmt", "yuv420p", tmp)
    tmp.replace(path)
    qc = _qc(client, run_jobs, pid)
    c = _by_id(qc)
    black = c[f"black_{s1['seq']}"]
    assert black["status"] == "fail" and black["scene"] == s1["seq"] and "approved again" in black["owner"]
    assert qc["status"] == "fail" and not qc["repairs"] and s1["seq"] in qc["scenes"]


def test_stale_scene_is_rendered_again_and_the_movie_reassembled(client, run_jobs, writer, monkeypatch, fakes, settings):  # noqa: F811
    from app.moviestudio import storyboard

    pid, movie = _movie(client, run_jobs, monkeypatch, settings)
    sb = storyboard.get(settings, pid, 1)
    sb["frames"][1]["move"] = "zoom_out" if sb["frames"][1]["move"] != "zoom_out" else "pan_left"  # edited after the movie
    storyboard.save(settings, pid, 1, frames=sb["frames"])
    qc = _qc(client, run_jobs, pid)
    assert qc["before"]["status"] == "fail" and qc["repairs"][0]["action"] == "reassemble"
    assert "scene(s) 2" in qc["repairs"][0]["detail"] and _by_id(qc)["fresh"]["status"] == "pass"
    after = client.get(f"/api/movie-projects/{pid}/storyboards/1").json()["movie"]["preview"]
    assert after["at"] > movie["at"] and after["params"]["music"] == "calm"  # same settings as before


def test_bad_khmer_line_is_reported_for_the_owner(client, run_jobs, writer, monkeypatch, fakes, settings):  # noqa: F811
    from app.providers import script

    pid, _ = _movie(client, run_jobs, monkeypatch, settings)
    monkeypatch.setattr(script, "khmer_translation_ok", lambda en, km: False)  # as if every line slipped into another script
    qc = _qc(client, run_jobs, pid)
    k = _by_id(qc)["khmer"]
    assert k["status"] == "fail" and "Edit these lines" in k["owner"] and not qc["repairs"]
