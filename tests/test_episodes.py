"""One film, many episodes: plan, files, progressive Khmer episodes with one shared cast, texts and download."""
import io
import json
import subprocess
import time
import zipfile
from uuid import uuid4

import pytest

from app.db import session
from app.media.ffmpeg import media_info, probe
from conftest import upload

URL = "/api/assistant/episodes"
KM = "សួស្តី កម្ពុជា។"


@pytest.fixture()
def film(client, tmp_path):
    path = tmp_path / "My film.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=160x90:r=10:d=120", "-f", "lavfi", "-i", "sine=d=120", "-c:v", "libx264", "-g", "20",
                    "-sc_threshold", "0", "-c:a", "aac", "-shortest", str(path)], check=True)
    return upload(client, path)["id"]


def project(client, asset, times):
    hero, friend = ({"id": uuid4().hex, "name": n, "voice": v} for n, v in (("Dara", "Piseth"), ("Sokha", "Sreymom")))
    lines = [{"id": uuid4().hex, "character": (hero, friend)[i % 2]["id"], "start": a, "end": b, "text": KM, "source": f"Hello {i}"} for i, (a, b) in enumerate(times)]
    doc = {"title": "Family story", "asset_id": asset, "characters": [hero, friend], "lines": lines, "scenes": [{"id": uuid4().hex, "start": 0, "summary": ""}]}
    return client.post("/api/assistant/dubbing-projects", json=doc).json()["id"], doc


def plan(client, run_jobs, **body):
    made = client.post(URL, json=body)
    assert made.status_code == 201, made.text
    assert made.json()["work"]["status"] == "queued" and made.json()["parts"] == []
    run_jobs()
    out = client.get(f"{URL}/{made.json()['id']}").json()
    assert out["work"]["status"] == "done", out["work"]
    return out


def packets(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_packets", "-show_entries", "stream=nb_read_packets", "-of", "csv=p=0", str(path)],
                         check=True, capture_output=True, text=True).stdout
    return int(out.strip().strip(","))


def test_original_film_is_split_without_translation(client, run_jobs, film, settings):
    out = plan(client, run_jobs, title="ភាពយន្ត My film", asset_id=film, mode="fixed", minutes=0.5)
    assert [(x["start"], x["end"]) for x in out["parts"]] == [(0, 30), (30, 60), (60, 90), (90, out["duration"])]
    assert [x["file"] for x in out["parts"]] == ["My_film_EP01", "My_film_EP02", "My_film_EP03", "My_film_EP04"]
    eid = out["id"]
    assert client.post(f"{URL}/{eid}/make", json={"source": "original", "authorized": False}).status_code == 403
    assert client.patch(f"{URL}/{eid}/parts/{out['parts'][0]['id']}", json={"review": "approved"}).status_code == 409  # nothing to approve yet
    assert client.get(f"{URL}/{eid}/zip").status_code == 409
    assert client.post(f"{URL}/{eid}/make", json={"source": "original", "authorized": True}).status_code == 201
    assert client.post(f"{URL}/{eid}/make", json={"source": "original", "authorized": True}).status_code == 409  # not twice
    run_jobs()
    done = client.get(f"{URL}/{eid}").json()["parts"]
    assert [x["state"] for x in done] == ["done"] * 4, [x.get("error") for x in done]
    files = [settings.jobs_dir / x["job"] / "out" / f"{x['file']}.mp4" for x in done]
    assert [packets(f) for f in files] == [300] * 4 and "cover.jpg" in done[0]["downloads"]
    assert client.get(done[1]["downloads"]["My_film_EP02.mp4"]).status_code == 200
    # Review, then a new boundary: only the two episodes beside it lose their file.
    first = client.patch(f"{URL}/{eid}/parts/{done[0]['id']}", json={"review": "approved", "title": "Start"}).json()
    assert first["parts"][0]["review"] == "approved"
    moved = client.post(f"{URL}/{eid}/divide", json={"revision": first["revision"], "mode": "manual", "cuts": [30, 60, 100.4]}).json()["parts"]
    assert [x["state"] for x in moved] == ["done", "done", "planned", "planned"] and moved[0]["title"] == "Start" and moved[2]["end"] == 100
    assert client.post(f"{URL}/{eid}/divide", json={"revision": 0, "mode": "full"}).status_code == 409
    # The archive holds every finished episode and streams.
    names = zipfile.ZipFile(io.BytesIO(client.get(f"{URL}/{eid}/zip").content))
    assert names.testzip() is None and "My_film_EP02.mp4" in names.namelist() and "My_film_EP01/cover.jpg" in names.namelist()
    from app.publish.service import PublishError, video_path

    with pytest.raises(PublishError):
        video_path(settings, done[0]["job"], "My_film_EP01.mp4")
    assert client.delete(f"{URL}/{eid}").status_code == 200 and client.get(URL).json() == [] and files[0].is_file()


@pytest.fixture()
def silent_bed(monkeypatch):
    from app.assistant import anime

    windows = []

    def separate(ctx, src, duration, index, voice=None, share=(51, 80), window=None):
        windows.append(window)
        length = window[1] - window[0] if window else duration
        ctx.ffmpeg(["-f", "lavfi", "-i", f"anullsrc=r=44100:cl=stereo:d={length}", "-c:a", "flac", ctx.work / "bed.flac"])
        if voice:
            ctx.ffmpeg(["-f", "lavfi", "-i", f"anullsrc=r=16000:cl=mono:d={length}", "-c:a", "pcm_s16le", voice])
        return ctx.work / "bed.flac"

    monkeypatch.setattr(anime, "separate", separate)
    return windows


def test_khmer_episodes_are_made_one_by_one_from_one_project(client, run_jobs, film, settings, fake_tts, silent_bed):
    pid, doc = project(client, film, [(5, 7), (28, 33), (50, 52), (70, 72), (100, 103)])
    out = plan(client, run_jobs, title="Family", asset_id=film, project_id=pid, mode="smart", minutes=1)
    eid, parts = out["id"], out["parts"]
    assert len(parts) == 2 and not parts[0]["crosses"]
    body = {"source": "project", "authorized": True, "online_voice": True}
    refused = client.post(f"{URL}/{eid}/make", json=body)
    assert refused.status_code == 409 and "EP01 (3)" in refused.json()["detail"]
    path = f"/api/assistant/dubbing-projects/{pid}"
    client.post(path + "/voices", json={"authorized": True, "online_voice": True})
    run_jobs()
    assert client.post(f"{URL}/{eid}/make", json=body | {"parts": [parts[1]["id"]]}).status_code == 201
    run_jobs()
    after = client.get(f"{URL}/{eid}").json()["parts"]
    assert [x["state"] for x in after] == ["planned", "done"], after[1].get("error")
    episode, start = after[1], after[1]["start"]
    assert {"Family_EP02.mp4", "khmer.m4a", "original.m4a", "khmer.srt", "dual.srt", "quality.json", "cover.jpg"} <= set(episode["downloads"])
    folder = settings.jobs_dir / episode["job"] / "out"
    assert packets(folder / "Family_EP02.mp4") == episode["pictures"] and media_info(folder / "khmer.m4a").duration == pytest.approx(out["duration"] - start, abs=0.1)
    assert [x["codec_type"] for x in probe(folder / "Family_EP02.mp4")["streams"]] == ["video", "audio", "audio"]
    assert silent_bed[0][0] == start
    # Subtitles count from the start of the episode, and the voice is heard there.
    srt = (folder / "khmer.srt").read_text(encoding="utf-8")
    inside = [x for x in doc["lines"] if x["start"] >= start]
    assert srt.count("-->") == len(inside)
    from app.media import captions

    cue = captions.parse_subtitles(srt)[0]
    assert cue.start == pytest.approx(inside[0]["start"] - start, abs=0.45)
    level = subprocess.run(["ffmpeg", "-hide_banner", "-ss", str(cue.start + 0.2), "-t", "0.5", "-i", str(folder / "khmer.m4a"), "-af", "volumedetect", "-f", "null", "-"],
                           capture_output=True, text=True).stderr
    assert float(level.split("max_volume:")[1].split()[0]) > -30
    # A person listens line by line. The decision belongs to this voice and these words.
    review = client.get(path + "/review").json()
    heard = [x for x in review["lines"] if x["playable"]]
    assert [x["start"] for x in heard] == [x["start"] for x in inside] and review["classes"]["open"] == len(doc["lines"]) - len(inside)
    assert {x["class"] for x in heard} == {"unverified"}  # no speech recognition in this test: never called passed
    one = path + f"/review/{heard[0]['id']}"
    for sound in ("khmer", "original"):
        clip = client.get(f"{one}/{sound}.mp3")
        assert clip.status_code == 200 and len(clip.content) > 2000
    wave = client.get(one + "/wave").json()
    assert len(wave["original"]) == len(wave["khmer"]) == 160 and 0 < wave["speech"][0] < wave["speech"][1] < wave["seconds"] and max(wave["khmer"]) == 100
    assert wave["late"] == heard[0]["late"]
    assert client.put(one, json={"verdict": "perfect"}).status_code == 422
    assert client.put(one, json={"verdict": "accepted"}).status_code == 200
    review = client.get(path + "/review").json()
    assert client.get(path + "/status").json()["accepted"] == 1
    with session(settings) as db:  # exactly the take that was heard is kept for this voice and these words
        samples = [json.loads(x["payload"]) for x in db.execute("SELECT payload FROM dub_checkpoints WHERE project=? AND stage='sample'", (pid,))]
    assert [x["cue"] for x in samples] == [heard[0]["id"]] and (settings.data_dir / "dubbing" / pid / "takes" / samples[0]["file"]).is_file()
    assert review["decisions"] == {"accepted": 1, "rejected": 0} and review["scenes"][0]["accepted"] == 1
    # The same words spoken again: the copy still holds the old take, so its marks and an acceptance no longer count for this line.
    two = path + f"/review/{heard[1]['id']}"
    client.post(two + "/again", json={"authorized": True, "online_voice": True})
    run_jobs()
    again = next(x for x in client.get(path + "/review").json()["lines"] if x["id"] == heard[1]["id"])
    assert again["class"] == "open" and not again["playable"] and not again["flags"] and again["late"] is None
    assert client.put(two, json={"verdict": "accepted"}).status_code == 200
    with session(settings) as db:  # the old take is not kept in the name of the new one
        assert db.execute("SELECT COUNT(*) FROM dub_checkpoints WHERE project=? AND stage='sample'", (pid,)).fetchone()[0] == 1
    client.put(two, json={"verdict": ""})
    movie = client.get(path).json()["movie"]
    next(x for x in movie["lines"] if x["id"] == heard[0]["id"])["text"] = "អរគុណច្រើន។"
    assert client.put(path, json=movie).status_code == 200
    client.post(path + "/voices", json={"authorized": True, "online_voice": True})
    run_jobs()
    review = client.get(path + "/review").json()
    assert review["decisions"]["accepted"] == 0 and next(x for x in review["lines"] if x["id"] == heard[0]["id"])["class"] == "open"
    assert client.get(f"{path}/review/{uuid4().hex}/khmer.mp3").status_code == 404
    # One line is spoken again; the others keep their takes.
    assert client.post(one + "/again", json={"authorized": False}).status_code == 403
    job = client.post(one + "/again", json={"authorized": True, "online_voice": True}).json()["id"]
    run_jobs()
    assert client.get("/api/jobs/" + job).json()["result"]["ready"] == 1


def test_a_second_plan_of_the_same_video_does_not_read_the_pictures_again(client, run_jobs, film, monkeypatch):
    from app.assistant import episodes

    first = plan(client, run_jobs, title="One", asset_id=film, mode="fixed", minutes=0.5)
    monkeypatch.setattr(episodes, "keyframes", lambda *a: pytest.fail("read again"))
    monkeypatch.setattr(episodes, "pictures", lambda *a: pytest.fail("read again"))
    second = plan(client, run_jobs, title="Two", asset_id=film, mode="fixed", minutes=0.5)
    assert [(x["start"], x["end"]) for x in second["parts"]] == [(x["start"], x["end"]) for x in first["parts"]] and second["id"] != first["id"]


def test_status_counts_and_measures_only(client, film, settings):
    from app.assistant.dub_review import pace

    pid, _ = project(client, film, [(5, 7), (50, 52)])
    now = client.get(f"/api/assistant/dubbing-projects/{pid}/status").json()
    assert (now["lines"], now["written"], now["spoken"], now["accepted"], now["voices_left_s"]) == (2, 2, 0, 0, None)
    from app.repository import JobRepo

    repo = JobRepo(settings)
    for result in ({"gemini_usage": {"a": {"requests": 2}, "b": {"requests": 3}}}, {}):
        job = repo.create("episode_text", {})
        with session(settings) as db:
            db.execute("UPDATE jobs SET status='done',studio_user_id=(SELECT owner FROM dub_projects),finished_at=?,result=? WHERE id=?", (time.time(), json.dumps(result), job["id"]))
    assert client.get(f"/api/assistant/dubbing-projects/{pid}/status").json()["gemini_requests_24h"] == 5
    assert pace([0, 1, 2, 3]) is None  # too few to say anything
    assert pace([0, 10, 20, 30, 40, 5000, 5010]) == 10


def test_classes_never_call_an_unchecked_line_passed():
    from app.assistant.dub_review import grade, totals

    rows = [{"flags": [], "heard": "ក", "selected": 1}, {"flags": [], "heard": "ក", "selected": 2}, {"flags": ["rewritten"], "heard": "ក"},
            {"flags": ["pronunciation"], "heard": "ក"}, {"flags": []}, {"flags": ["long", "similarity"], "heard": "ក"}]
    assert [grade(x) for x in rows] == ["passed", "repaired", "repaired", "review", "unverified", "failed"]
    assert totals(rows) == {"failed": 1, "review": 1, "unverified": 1, "repaired": 2, "passed": 1}


def test_finished_khmer_film_is_cut_into_episodes(client, run_jobs, film, settings, fake_tts, silent_bed):
    pid, doc = project(client, film, [(5, 7), (50, 52), (100, 103)])
    cast = {c["id"]: c for c in doc["characters"]}
    lines = [{"cue_id": x["id"], "character_id": x["character"], "speaker": cast[x["character"]]["name"], "start": x["start"], "end": x["end"], "text": KM,
              "source": x["source"], "voice": cast[x["character"]]["voice"]} for x in doc["lines"]]
    job = client.post("/api/assistant/anime", json={"project_id": pid, "title": "Film", "authorized": True, "asset_id": film, "demucs": True, "online_voice": True,
                                                    "quality": True, "lines": lines}).json()["id"]
    run_jobs()
    assert client.get(f"/api/jobs/{job}").json()["status"] == "done", client.get(f"/api/jobs/{job}").json()["error"]
    out = plan(client, run_jobs, title="Family", asset_id=film, project_id=pid, mode="manual", cuts=[40, 80])
    assert client.post(f"{URL}/{out['id']}/make", json={"source": "film", "authorized": True, "film_job": uuid4().hex}).status_code == 409
    client.post(f"{URL}/{out['id']}/make", json={"source": "film", "authorized": True, "film_job": job})
    run_jobs()
    parts = client.get(f"{URL}/{out['id']}").json()["parts"]
    assert [x["state"] for x in parts] == ["done"] * 3, [x.get("error") for x in parts]
    folders = [settings.jobs_dir / x["job"] / "out" for x in parts]
    assert sum(packets(f / f"{x['file']}.mp4") for f, x in zip(folders, parts)) == packets(settings.jobs_dir / job / "out" / "review.mp4")
    report = json.loads((folders[1] / "quality.json").read_text(encoding="utf-8"))
    assert [x["number"] for x in report["lines"]] == [2] and "00:00:" in (folders[1] / "khmer.srt").read_text(encoding="utf-8")


def test_texts_are_proposed_per_episode_from_its_own_dialogue(client, run_jobs, film, monkeypatch):
    from app import khmer_quality
    from app.providers import llm

    pid, _ = project(client, film, [(5, 7), (100, 103)])
    out = plan(client, run_jobs, title="Family", asset_id=film, project_id=pid, mode="manual", cuts=[60])
    monkeypatch.setattr(khmer_quality, "can_judge", lambda s: True)
    monkeypatch.setattr(khmer_quality, "improve", lambda s, text, **k: {"text": text, "status": "pass" if "ក" in text else "fail"})
    seen = []

    checks = []

    def write(s, prompt, schema, **k):
        if "not_in_dialogue" in schema["properties"]:
            assert s.text_judge  # another model than the writer
            checks.append(prompt)
            return {"not_in_dialogue": ["A wedding"] if len(checks) == 1 else []}
        seen.append(prompt)
        return {"title": f"ក{len(seen)}", "description": "ខ", "summary": f"ក{len(seen)}", "hashtags": ["រឿង ខ្មែរ", "#drama", " "]}

    monkeypatch.setattr(llm, "generate_json", write)
    assert client.post(f"{URL}/{out['id']}/texts", json={"consent": False}).status_code == 403
    client.post(f"{URL}/{out['id']}/texts", json={"consent": True})
    run_jobs()
    parts = client.get(f"{URL}/{out['id']}").json()["parts"]
    assert [x["title"] for x in parts] == ["ក2", "ក3"] and parts[0]["hashtags"] == ["#រឿងខ្មែរ", "#drama"] and parts[0]["text_note"] == "description: fail"
    assert "Hello 0" in seen[0] and "Hello 1" not in seen[0] and "ក2" in seen[2]
    # The invented wedding was reported to the writer once. The plot of the whole film is never sent: it would give away later episodes.
    assert "A wedding" in seen[1] and "A wedding" not in seen[2] and len(checks) == 3
