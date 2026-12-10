"""Live regression against a running stack (Docker or native): every mode, providers, failure cases.

    python scripts/testing/regress_live.py OUT_DIR [--base http://localhost:8090] [--only name,name] [--offline]
                                           [--restart-cmd ...] [--kill-cmd ... --kill-cmd ...]

Talks to the API over HTTP like the UI does, downloads every output and checks it with the local
ffprobe: size, 30 fps, H.264 yuv420p, AAC audio, duration, faststart. Writes OUT_DIR/report.json and
caption frames (OUT_DIR/frames/*.png) for visual inspection. Generated fixtures only; no user media.
``--offline`` skips cases that need Ollama, Edge TTS, VoxCPM, imagegen, Whisper or the internet.
"""

from __future__ import annotations

import argparse
import json
import shlex
import subprocess
import sys
import time
import traceback
from pathlib import Path

import httpx

ONLINE: set[str] = set()  # cases that need a model or the internet
CASES: list = []


def case(*, online: bool = False):
    def deco(fn):
        CASES.append(fn)
        if online:
            ONLINE.add(fn.__name__)
        return fn

    return deco


class Fail(AssertionError):
    pass


def check(cond, msg: str) -> None:
    if not cond:
        raise Fail(msg)


def ff(*args: str) -> None:
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", *args], check=True)


def probe(path: Path) -> dict:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
                         capture_output=True, text=True, check=True).stdout
    return json.loads(out)


class Ctx:
    def __init__(self, base: str, out: Path, restart_cmd: str, kill_cmds: list[str] | None = None):
        self.c = httpx.Client(base_url=base, timeout=120)
        self.out = out
        self.fx = out / "fixtures"
        self.frames = out / "frames"
        self.restart_cmd = restart_cmd
        self.kill_cmds = kill_cmds or []
        self.assets: dict[str, str] = {}

    # ---------------------------------------------------------------- helpers
    def upload(self, path: Path, **form) -> dict:
        with path.open("rb") as f:
            r = self.c.post("/api/assets", files={"file": (path.name, f)}, data=form)
        check(r.status_code == 201, f"upload {path.name}: HTTP {r.status_code} {r.text[:200]}")
        return r.json()

    def asset(self, name: str) -> str:
        if name not in self.assets:
            self.assets[name] = self.upload(self.fx / name)["id"]
        return self.assets[name]

    def submit(self, url: str, body: dict) -> str:
        r = self.c.post(url, json=body)
        check(r.status_code == 202, f"POST {url}: HTTP {r.status_code} {r.text[:300]}")
        return r.json()["id"]

    def wait(self, jid: str, timeout: float = 900, want: str = "done") -> dict:
        t0 = time.time()
        while True:
            j = self.c.get(f"/api/jobs/{jid}").json()
            if j["status"] in ("done", "failed", "cancelled"):
                break
            check(time.time() - t0 < timeout, f"job {jid} still {j['status']} after {timeout:.0f}s ({j['message']})")
            time.sleep(1.5)
        if want:
            check(j["status"] == want, f"job {jid} {j['status']}: {j['error'][:400] or j['message']}")
        j["_wall_s"] = round(time.time() - t0, 1)
        return j

    def fetch(self, url: str, name: str) -> Path:
        dst = self.out / "outputs" / name
        dst.parent.mkdir(parents=True, exist_ok=True)
        r = self.c.get(url)
        check(r.status_code == 200, f"GET {url}: HTTP {r.status_code}")
        dst.write_bytes(r.content)
        return dst

    def verify_mp4(self, path: Path, size: tuple[int, int] | None, duration: float | None = None,
                   tol: float = 0.35, audio: bool | None = True) -> dict:
        info = probe(path)
        v = next((s for s in info["streams"] if s["codec_type"] == "video"), None)
        a = next((s for s in info["streams"] if s["codec_type"] == "audio"), None)
        check(v is not None, f"{path.name}: no video stream")
        got = (int(v["width"]), int(v["height"]))
        if size:
            check(got == size, f"{path.name}: size {got} != {size}")
        check(v["codec_name"] == "h264" and v["pix_fmt"] == "yuv420p", f"{path.name}: {v['codec_name']} {v['pix_fmt']}")
        fps = v["avg_frame_rate"].split("/")
        check(abs(int(fps[0]) / max(1, int(fps[1])) - 30) < 0.01, f"{path.name}: fps {v['avg_frame_rate']}")
        if audio:
            check(a is not None and a["codec_name"] == "aac", f"{path.name}: audio {a and a['codec_name']}")
        elif audio is False:
            check(a is None, f"{path.name}: unexpected audio stream (silent reel)")
        dur = float(info["format"]["duration"])
        if duration is not None:
            check(abs(dur - duration) <= tol, f"{path.name}: duration {dur:.2f} != {duration:.2f} ± {tol}")
        if a is not None:
            check(abs(float(a.get("duration") or dur) - float(v.get("duration") or dur)) < 0.2,
                  f"{path.name}: audio/video length mismatch {a.get('duration')} vs {v.get('duration')}")
        with path.open("rb") as f:
            head = f.read(65536)
        moov, mdat = head.find(b"moov"), head.find(b"mdat")
        check(moov != -1 and (mdat == -1 or moov < mdat), f"{path.name}: not faststart (moov after mdat)")
        return {"file": path.name, "size": list(got), "duration": round(dur, 2), "audio": a is not None}

    def frame(self, path: Path, t: float, name: str) -> str:
        self.frames.mkdir(exist_ok=True)
        dst = self.frames / name
        ff("-ss", f"{t:.2f}", "-i", str(path), "-frames:v", "1", str(dst))
        return str(dst.relative_to(self.out))

    def reel(self, j: dict, prefix: str) -> Path:
        mp4 = [u for u in j["outputs"] if u.endswith(".mp4")]
        check(mp4, f"no mp4 in outputs {j['outputs']}")
        return self.fetch(mp4[0], f"{prefix}-{Path(mp4[0]).name}")

    def restart(self) -> None:
        subprocess.run(shlex.split(self.restart_cmd), check=True, capture_output=True)


# ------------------------------------------------------------------ fixtures
def make_fixtures(fx: Path) -> None:
    fx.mkdir(parents=True, exist_ok=True)
    if (fx / "done").exists():
        return
    ff("-f", "lavfi", "-i", "testsrc2=s=1920x1080", "-frames:v", "1", str(fx / "landscape.jpg"))
    ff("-f", "lavfi", "-i", "mandelbrot=s=1080x1920", "-frames:v", "1", str(fx / "portrait.png"))
    ff("-f", "lavfi", "-i", "testsrc2=s=1280x720:r=25:d=45", "-f", "lavfi", "-i", "sine=f=330:d=45",
       "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(fx / "long.mp4"))
    ff("-f", "lavfi", "-i", "smptebars=s=640x480:r=24:d=12", "-c:v", "libx264", "-pix_fmt", "yuv420p",
       str(fx / "silent.mp4"))
    ff("-f", "lavfi", "-i", "sine=f=220:d=30", "-c:a", "libmp3lame", str(fx / "music.mp3"))
    (fx / "fake.jpg").write_text("this is not an image")
    (fx / "truncated.mp4").write_bytes((fx / "long.mp4").read_bytes()[:3000])
    (fx / "evil.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>')
    (fx / "done").write_text("ok")


EN = ["Water keeps your body working every single day.", "Start each morning with one full glass.",
      "Carry a bottle so you never forget to drink."]
KM = ["ទឹកជួយឲ្យរាងកាយរបស់អ្នកធ្វើការបានល្អរៀងរាល់ថ្ងៃ។", "ចាប់ផ្តើមពេលព្រឹកនីមួយៗដោយទឹកមួយកែវពេញ។",
      "ស្ត្រីខ្មែរ និងការអប់រំគឺជាគន្លឹះនៃអនាគត។"]


# ------------------------------------------------------------------ offline cases
@case()
def legacy_text(x: Ctx) -> dict:
    r = x.c.post("/api/jobs", data={"mode": "text", "topic": " ".join(EN), "lang": "en", "seconds": "10",
                                    "generate": "false", "narrate": "false"})
    check(r.status_code == 202, f"HTTP {r.status_code} {r.text[:200]}")
    j = x.wait(r.json()["id"])
    p = x.reel(j, "legacy_text")
    return {"video": x.verify_mp4(p, (1080, 1920), audio=False), "wall_s": j["_wall_s"]}


@case()
def legacy_image(x: Ctx) -> dict:
    files = [("images", ("landscape.jpg", (x.fx / "landscape.jpg").read_bytes())),
             ("images", ("portrait.png", (x.fx / "portrait.png").read_bytes())),
             ("music", ("music.mp3", (x.fx / "music.mp3").read_bytes()))]
    r = x.c.post("/api/jobs", data={"mode": "image", "topic": "Two pictures", "lang": "en", "seconds": "8",
                                    "narrate": "false"}, files=files)
    check(r.status_code == 202, f"HTTP {r.status_code} {r.text[:200]}")
    j = x.wait(r.json()["id"])
    return {"video": x.verify_mp4(x.reel(j, "legacy_image"), (1080, 1920)), "wall_s": j["_wall_s"]}


@case()
def legacy_long_split(x: Ctx) -> dict:
    r = x.c.post("/api/jobs", data={"mode": "long", "topic": "Split", "lang": "en", "seconds": "20",
                                    "narrate": "false"},
                 files={"video": ("long.mp4", (x.fx / "long.mp4").read_bytes())})
    check(r.status_code == 202, f"HTTP {r.status_code} {r.text[:200]}")
    j = x.wait(r.json()["id"])
    mp4s = [u for u in j["outputs"] if u.endswith(".mp4")]
    check(len(mp4s) == 3, f"45 s split by 20 s should give 3 reels, got {len(mp4s)}")
    vids = [x.verify_mp4(x.fetch(u, f"legacy_long-{Path(u).name}"), (1080, 1920)) for u in mp4s]
    check(abs(sum(v["duration"] for v in vids) - 45) < 1.0, f"parts {[v['duration'] for v in vids]} != 45 s")
    return {"videos": vids, "wall_s": j["_wall_s"]}


def story(scenes: list[dict], lang: str = "en", **opts) -> dict:
    return {"mode": "text", "title": "regression", "storyboard": {"lang": lang, "scenes": scenes},
            "options": {"voice": {"provider": "none"}, **opts}}


@case()
def story_en_final_effects(x: Ctx) -> dict:
    scenes = [
        {"asset_id": x.asset("landscape.jpg"), "duration": 4, "narration": EN[0], "motion": "ken_burns"},
        {"asset_id": x.asset("long.mp4"), "duration": 4, "narration": EN[1], "transition": "slideleft",
         "trim_start": 5},
        {"asset_id": x.asset("silent.mp4"), "duration": 4, "narration": EN[2], "transition": "dissolve"},
        {"template": "sunset", "duration": 4, "narration": "Drink water, feel better.", "transition": "zoomin",
         "overlay_text": "Stay hydrated"},
    ]
    body = story(scenes, quality="final", pacing="fixed",
                 effects={"grade": "cinematic", "vignette": True, "grain": True, "progress_bar": True},
                 captions={"animation": "word_highlight", "style": "boxed"},
                 music={"asset_id": x.asset("music.mp3"), "volume": 0.2},
                 brand={"watermark_text": "TUFU", "accent": "#22C55E"})
    j = x.wait(x.submit("/api/render/story", body))
    p = x.reel(j, "story_en")
    expect = 16.0  # scenes are extended by the transition, so the total is the sum of scene durations
    v = x.verify_mp4(p, (1080, 1920), expect, tol=0.5)
    fr = [x.frame(p, t, f"story_en_{t:.0f}s.png") for t in (1.5, 6.0, 13.0)]
    return {"video": v, "frames": fr, "timings": len(j["result"].get("timings", [])), "wall_s": j["_wall_s"]}


@case()
def story_km_captions(x: Ctx) -> dict:
    out = {}
    for anim in ("karaoke", "word_pop", "typewriter"):
        scenes = [{"template": t, "duration": 4, "narration": n} for t, n in zip(("midnight", "ocean", "forest"), KM)]
        body = story(scenes, "km", quality="preview", pacing="fixed", captions={"animation": anim, "style": "bold"})
        j = x.wait(x.submit("/api/render/story", body))
        p = x.reel(j, f"story_km_{anim}")
        v = x.verify_mp4(p, (720, 1280), 12, tol=0.5, audio=False)
        out[anim] = {"video": v, "frames": [x.frame(p, t, f"km_{anim}_{t:.1f}s.png") for t in (1.0, 2.6, 9.5)]}
        srt = x.c.get(j["downloads"]["captions.srt"]).text
        check("ស្ត្រីខ្មែរ" in srt, "Khmer text missing from SRT")
    return out


@case()
def aspects(x: Ctx) -> dict:
    out = {}
    for aspect, size in (("1:1", (720, 720)), ("16:9", (1280, 720))):
        scenes = [{"asset_id": x.asset("portrait.png"), "duration": 3, "narration": EN[0]},
                  {"asset_id": x.asset("landscape.jpg"), "duration": 3, "narration": EN[1]}]
        j = x.wait(x.submit("/api/render/story", story(scenes, aspect=aspect, quality="preview", pacing="fixed")))
        p = x.reel(j, f"aspect_{aspect.replace(':', 'x')}")
        out[aspect] = x.verify_mp4(p, size, 6, tol=0.5, audio=False)
        x.frame(p, 1.5, f"aspect_{aspect.replace(':', 'x')}.png")
    return out


@case()
def render_long_clips(x: Ctx) -> dict:
    vid = x.asset("long.mp4")
    body = {"title": "clips", "video_asset_id": vid, "crop": "fit", "lang": "en",
            "clips": [{"start": 2, "end": 17, "title": "A"}, {"start": 25, "end": 40.5, "title": "B"}],
            "transcript": [{"start": 3, "end": 8, "text": "This part has a caption."},
                           {"start": 26, "end": 30, "text": "Second clip caption."}],
            "options": {"quality": "preview", "voice": {"provider": "none"}}}
    j = x.wait(x.submit("/api/render/long", body))
    mp4s = [u for u in j["outputs"] if u.endswith(".mp4")]
    check(len(mp4s) == 2, f"2 clips requested, got {mp4s}")
    vids = [x.verify_mp4(x.fetch(u, f"long_clip-{Path(u).name}"), (720, 1280), d, tol=0.4)
            for u, d in zip(mp4s, (15, 15.5))]
    x.frame(x.out / "outputs" / f"long_clip-{Path(mp4s[0]).name}", 2.0, "long_clip_fit_caption.png")
    return {"videos": vids, "wall_s": j["_wall_s"]}


@case()
def one_click_offline(x: Ctx) -> dict:
    body = {"topic": "Why drinking water matters", "lang": "en", "seconds": 15, "script_provider": "template",
            "visuals": {"source": "template"}, "music": "auto",
            "options": {"quality": "preview", "voice": {"provider": "none"}}}
    j = x.wait(x.submit("/api/generate", body))
    p = x.reel(j, "one_click_offline")
    return {"video": x.verify_mp4(p, (720, 1280)), "script_source": j["result"]["auto"]["script_source"],
            "wall_s": j["_wall_s"]}


@case()
def batch_and_history(x: Ctx) -> dict:
    items = [story([{"template": "aurora", "duration": 2, "narration": f"Batch item {i}."}], quality="preview")
             for i in range(2)]
    r = x.c.post("/api/batch", json={"items": items})
    check(r.status_code == 202, f"batch HTTP {r.status_code} {r.text[:200]}")
    body = r.json()
    lst = body if isinstance(body, list) else (body.get("ids") or body.get("jobs") or body.get("items") or [])
    ids = [j["id"] if isinstance(j, dict) else j for j in lst]
    check(len(ids) == 2, f"batch returned {r.json()}")
    for jid in ids:
        x.wait(jid)
    listed = {j["id"] for j in x.c.get("/api/jobs", params={"limit": 50}).json()["items"]}
    check(set(ids) <= listed, "batch jobs missing from history")
    z = x.c.get(f"/api/jobs/{ids[0]}/download.zip")
    check(z.status_code == 200 and z.content[:2] == b"PK", f"zip HTTP {z.status_code}")
    return {"ids": ids}


# ------------------------------------------------------------------ robustness
@case()
def invalid_uploads(x: Ctx) -> dict:
    before = x.c.get("/api/assets").json()
    n0 = len(before.get("items", before) if isinstance(before, dict) else before)
    res = {}
    for name in ("fake.jpg", "truncated.mp4", "evil.svg"):
        with (x.fx / name).open("rb") as f:
            r = x.c.post("/api/assets", files={"file": (name, f)})
        res[name] = r.status_code
        check(400 <= r.status_code < 500, f"{name} accepted: HTTP {r.status_code}")
    r = x.c.post("/api/jobs", data={"mode": "image", "topic": "x", "seconds": "8"},
                 files=[("images", ("landscape.jpg", (x.fx / "landscape.jpg").read_bytes())),
                        ("images", ("fake.jpg", b"nope"))])
    res["legacy_partial"] = r.status_code
    check(400 <= r.status_code < 500, f"legacy job with a bad image: HTTP {r.status_code}")
    r = x.c.post("/api/jobs", data={"mode": "image", "topic": "x", "seconds": "8"},
                 files=[("images", ("clip.jpg", (x.fx / "silent.mp4").read_bytes()))])
    res["video_as_image"] = r.status_code
    check(400 <= r.status_code < 500, f"video sent as image: HTTP {r.status_code}")
    after = x.c.get("/api/assets").json()
    n1 = len(after.get("items", after) if isinstance(after, dict) else after)
    check(n1 == n0, f"failed uploads left {n1 - n0} assets behind")
    r = x.c.post("/api/render/story", json=story([{"duration": 0.2}]))
    res["bad_duration"] = r.status_code
    check(r.status_code == 422, f"duration 0.2 accepted: {r.status_code}")
    return res


@case()
def path_traversal_and_exposure(x: Ctx) -> dict:
    res = {}
    for url in ("/media/../studio.db", "/media/%2e%2e/studio.db", "/media/..%2fstudio.db",
                "/media/x/..%2f..%2fstudio.db", "/media/assets/" + x.asset("landscape.jpg"),
                "/data/studio.db", "/.env", "/api/assets/..%2f..%2fstudio.db/content", "/media/uploads/x"):
        r = x.c.get(url)
        res[url] = r.status_code
        ok = r.status_code in (400, 404, 405, 422) or (r.status_code == 200 and r.headers.get("content-type", "")
                                                    .startswith("text/html") and b"SQLite" not in r.content[:100])
        check(ok, f"{url}: HTTP {r.status_code} {r.headers.get('content-type')}")
    return res


@case()
def cancel_running(x: Ctx) -> dict:
    scenes = [{"asset_id": x.asset("long.mp4"), "duration": 20, "narration": EN[0]},
              {"template": "aurora", "duration": 20, "narration": EN[1]}]
    jid = x.submit("/api/render/story", story(scenes, quality="final", pacing="fixed",
                                              effects={"grade": "cinematic", "grain": True}))
    t0 = time.time()
    while x.c.get(f"/api/jobs/{jid}").json()["status"] != "running":
        check(time.time() - t0 < 120, "job never started")
        time.sleep(0.3)
    time.sleep(2)
    r = x.c.post(f"/api/jobs/{jid}/cancel")
    check(r.status_code == 200, f"cancel HTTP {r.status_code}")
    j = x.wait(jid, 120, want="cancelled")
    check(not any(u.endswith(".mp4") for u in j.get("outputs", [])), "cancelled job has an mp4")
    rr = x.c.post(f"/api/jobs/{jid}/retry")
    check(rr.status_code in (200, 202), f"retry HTTP {rr.status_code} {rr.text[:200]}")
    rid = rr.json().get("id", jid)
    x.c.post(f"/api/jobs/{rid}/cancel")
    x.wait(rid, 120, want="")
    return {"cancel_after_s": round(time.time() - t0, 1), "retry_id_same": rid == jid}


def _start_long_job(x: Ctx) -> str:
    scenes = [{"asset_id": x.asset("long.mp4"), "duration": 15, "narration": EN[0]},
              {"template": "ocean", "duration": 15, "narration": EN[1]}]
    jid = x.submit("/api/render/story", story(scenes, quality="final", pacing="fixed", effects={"grain": True}))
    t0 = time.time()
    while x.c.get(f"/api/jobs/{jid}").json()["status"] != "running":
        check(time.time() - t0 < 120, "job never started")
        time.sleep(0.3)
    time.sleep(3)
    return jid


@case()
def restart_recovery(x: Ctx) -> dict:
    # graceful stop (docker compose restart = SIGTERM): the job is handed back without spending an attempt
    jid = _start_long_job(x)
    x.restart()
    j = x.wait(jid, 600)
    v = x.verify_mp4(x.reel(j, "restart"), (1080, 1920), 30, tol=0.5, audio=False)
    check(j["attempts"] == 1, f"graceful restart: attempts {j['attempts']} (requeue should not count)")
    # hard crash (SIGKILL, no clean-up): recovered once the heartbeat is stale, as a second attempt
    jid2 = _start_long_job(x)
    t = time.time()
    for cmd in x.kill_cmds:
        subprocess.run(shlex.split(cmd), check=True, capture_output=True)
    j2 = x.wait(jid2, 900)
    v2 = x.verify_mp4(x.reel(j2, "crash"), (1080, 1920), 30, tol=0.5, audio=False)
    check(j2["attempts"] == 2, f"crash: attempts {j2['attempts']} (expected a second attempt)")
    return {"graceful": {"attempts": j["attempts"], "video": v},
            "crash": {"attempts": j2["attempts"], "video": v2, "recovered_after_s": round(time.time() - t, 1)}}


# ------------------------------------------------------------------ providers (online / models)
@case(online=True)
def ollama_storyboard(x: Ctx) -> dict:
    out = {}
    for lang, topic in (("en", "Three tips for better sleep"), ("km", "គន្លឹះបីយ៉ាងសម្រាប់ការគេងលក់ស្រួល")):
        t = time.time()
        r = x.c.post("/api/storyboard", json={"topic": topic, "lang": lang, "seconds": 20, "provider": "ollama"},
                     timeout=600)
        check(r.status_code == 200, f"{lang}: HTTP {r.status_code} {r.text[:300]}")
        sb = r.json()
        check(sb["source"] == "ollama" and len(sb["scenes"]) >= 2, f"{lang}: source {sb['source']}")
        text = " ".join(s["narration"] for s in sb["scenes"])
        if lang == "km":
            check(sum("ក" <= ch <= "៿" for ch in text) > 0.5 * len(text.replace(" ", "")), "not Khmer")
        out[lang] = {"scenes": len(sb["scenes"]), "seconds": round(time.time() - t, 1), "warnings": sb["warnings"]}
    return out


@case(online=True)
def tts_previews(x: Ctx) -> dict:
    out = {}
    for prov, lang, text in (("edge", "en", EN[0]), ("edge", "km", KM[0]), ("voxcpm", "en", "Hello from a local voice.")):
        t = time.time()
        r = x.c.post("/api/tts/preview", json={"text": text, "lang": lang, "provider": prov}, timeout=900)
        check(r.status_code == 200, f"{prov}/{lang}: HTTP {r.status_code} {r.text[:300]}")
        p = x.out / "outputs" / f"tts_{prov}_{lang}.audio"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(r.content)
        d = float(probe(p)["format"]["duration"])
        check(d > 0.8, f"{prov}/{lang}: {d:.2f}s audio")
        out[f"{prov}/{lang}"] = {"audio_s": round(d, 2), "seconds": round(time.time() - t, 1)}
    return out


@case(online=True)
def story_km_edge_voice(x: Ctx) -> dict:
    scenes = [{"template": t, "duration": 3, "narration": n} for t, n in zip(("midnight", "ocean", "forest"), KM)]
    body = story(scenes, "km", quality="final", pacing="fit_voice",
                 voice={"provider": "edge", "voice": "km-KH-SreymomNeural"},
                 captions={"animation": "word_highlight"})
    j = x.wait(x.submit("/api/render/story", body), 600)
    p = x.reel(j, "story_km_edge")
    v = x.verify_mp4(p, (1080, 1920))
    cues = j["result"].get("cues") or []
    fr = [x.frame(p, c["start"] + 0.4 * (c["end"] - c["start"]), f"km_edge_{i}.png") for i, c in enumerate(cues[:3])]
    return {"video": v, "cues": len(cues), "frames": fr, "wall_s": j["_wall_s"]}


@case(online=True)
def stock_search(x: Ctx) -> dict:
    out = {}
    for prov, kind in (("openverse", "image"), ("wikimedia", "video")):
        r = x.c.post("/api/stock/search", json={"provider": prov, "query": "ocean waves", "kind": kind}, timeout=60)
        check(r.status_code == 200, f"{prov}: HTTP {r.status_code} {r.text[:200]}")
        items = r.json().get("items", [])
        check(items, f"{prov}: no results")
        out[prov] = len(items)
    r = x.c.post("/api/stock/search", json={"provider": "openverse", "query": "nude beach"})
    check(r.status_code == 400, f"explicit query: HTTP {r.status_code} (want 400)")
    out["explicit_query_status"] = r.status_code
    return out


@case(online=True)
def one_click_en_auto(x: Ctx) -> dict:
    body = {"topic": "How to start a morning running habit", "lang": "en", "seconds": 20,
            "visuals": {"source": "auto", "media": "mixed"},
            "options": {"quality": "final", "voice": {"provider": "edge"},
                        "captions": {"animation": "word_highlight"}, "effects": {"grade": "warm", "progress_bar": True}}}
    j = x.wait(x.submit("/api/generate", body), 1200)
    p = x.reel(j, "one_click_en")
    a = j["result"]["auto"]
    srcs = [r.get("source") or r.get("origin") or r.get("label") for r in a["visuals"]]
    v = x.verify_mp4(p, (1080, 1920))
    fr = [x.frame(p, t, f"one_click_en_{t:.0f}s.png") for t in (2, v["duration"] / 2)]
    return {"video": v, "script": a["script_source"], "visuals": srcs, "notes": a["notes"][:6],
            "timings": [(t["step"], t["seconds"]) for t in j["result"].get("timings", []) if " " in t["step"] or
                        t["step"] in ("script", "visuals")], "frames": fr, "wall_s": j["_wall_s"]}


@case(online=True)
def one_click_km_auto(x: Ctx) -> dict:
    body = {"topic": "អត្ថប្រយោជន៍នៃការផឹកទឹកឲ្យបានគ្រប់គ្រាន់", "lang": "km", "seconds": 20,
            "visuals": {"source": "auto", "media": "image"},
            "options": {"quality": "preview", "voice": {"provider": "edge"}, "captions": {"animation": "karaoke"}}}
    j = x.wait(x.submit("/api/generate", body), 1200)
    p = x.reel(j, "one_click_km")
    v = x.verify_mp4(p, (720, 1280))
    fr = [x.frame(p, t, f"one_click_km_{t:.0f}s.png") for t in (2, v["duration"] / 2)]
    return {"video": v, "script": j["result"]["auto"]["script_source"], "notes": j["result"]["auto"]["notes"][:6],
            "frames": fr, "wall_s": j["_wall_s"]}


@case(online=True)
def ai_image(x: Ctx) -> dict:
    jid = x.submit("/api/ai/image", {"prompt": "a glass of water on a wooden table, morning light", "seed": 7})
    j = x.wait(jid, 900)
    return {"files": j["files"], "result": {k: j["result"].get(k) for k in ("model", "seed", "seconds", "backend")},
            "wall_s": j["_wall_s"]}


@case(online=True)
def analyze_long(x: Ctx) -> dict:
    # spoken long video: Edge TTS narration muxed under test bars
    speech = x.c.post("/api/tts/preview", json={"text": " ".join(EN * 3), "lang": "en"}, timeout=120)
    check(speech.status_code == 200, f"tts HTTP {speech.status_code}")
    sp = x.fx / "speech.mp3"
    sp.write_bytes(speech.content)
    vid = x.fx / "spoken.mp4"
    ff("-f", "lavfi", "-i", "testsrc2=s=1280x720:r=30", "-i", str(sp), "-c:v", "libx264", "-pix_fmt", "yuv420p",
       "-c:a", "aac", "-shortest", str(vid))
    aid = x.upload(vid)["id"]
    j = x.wait(x.submit("/api/analyze", {"video_asset_id": aid, "lang": "en", "target_seconds": 15}), 900)
    r = j["result"]
    segs = r.get("transcript") or []
    text = " ".join(s["text"] for s in segs).lower()
    check("water" in text, f"transcript misses the spoken words: {text[:200]}")
    return {"segments": len(segs), "candidates": len(r.get("candidates") or []), "wall_s": j["_wall_s"]}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("out", type=Path)
    ap.add_argument("--base", default="http://localhost:8090")
    ap.add_argument("--only", default="")
    ap.add_argument("--offline", action="store_true")
    ap.add_argument("--restart-cmd", default="docker compose restart worker")
    ap.add_argument("--kill-cmd", action="append",
                    help="commands that crash and restart the worker (default: docker compose kill -s SIGKILL "
                         "worker, then docker compose start worker)")
    a = ap.parse_args()
    out = a.out.resolve()
    kills = a.kill_cmd or ["docker compose kill -s SIGKILL worker", "docker compose start worker"]
    x = Ctx(a.base, out, a.restart_cmd, kills)
    make_fixtures(x.fx)
    only = {s for s in a.only.split(",") if s}
    report_path = out / "report.json"
    report = json.loads(report_path.read_text("utf-8")) if report_path.exists() and only else {}
    health = x.c.get("/api/health").json()
    report["_health"] = {k: health.get(k) for k in ("status", "version", "worker", "disk")}
    for fn in CASES:
        name = fn.__name__
        if (only and name not in only) or (a.offline and name in ONLINE):
            continue
        t = time.time()
        try:
            res = {"ok": True, **fn(x)}
        except Exception as e:  # noqa: BLE001
            res = {"ok": False, "error": f"{type(e).__name__}: {e}",
                   "trace": traceback.format_exc()[-1500:] if not isinstance(e, Fail) else ""}
        res["seconds"] = round(time.time() - t, 1)
        report[name] = res
        print(f"{'PASS' if res['ok'] else 'FAIL'} {name:26} {res['seconds']:7.1f}s  "
              f"{'' if res['ok'] else res['error'][:300]}", flush=True)
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    failed = [k for k, v in report.items() if not k.startswith("_") and not v.get("ok")]
    print(f"\n{len(report) - 1 - len(failed)} passed, {len(failed)} failed: {failed}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
