"""Subtitles in the picture: many imperfect readings become lines, Windows does the reading, the owner's text drives the analysis."""
import json
import subprocess
import time

import pytest

from app.assistant.picture_text import cues, rows, srt
from app.media import captions
from conftest import upload
from test_hosthelper import helper

URL = "/api/assistant/picture-text"


def reading(*parts):
    """(first picture, readings...) at 2.5 pictures per second."""
    return "".join(f"{first + i * 0.4:.2f}\t{text}\n" for first, *texts in parts for i, text in enumerate(texts))


def test_halves_of_a_sentence_become_one_line():
    found = cues(rows(reading((0.0, "He's River City's", "He's River City's"), (0.8, "top lawyer.", "top lawyer."), (1.6, "Who is he?", "Who is he?"))))
    assert [c.text for c in found] == ["He's River City's top lawyer.", "Who is he?"]


def test_the_reading_most_pictures_agree_on_wins():
    text = reading((1.0, "I miss you too.", "Ilmiss youftoo", "I miss you too."), (2.2, "Qin Xu, we broke up!", "Qin Xu, we broke up!"), (4.0, "", "i", "~"), (8.0, "No"), (12.0, "I miss you too.", "I miss you too."))
    found = cues(rows(text))
    assert [c.text for c in found] == ["I miss you too.", "Qin Xu, we broke up!", "I miss you too."]
    assert (found[0].start, found[0].end) == (0.8, 2.0) and found[1].start >= found[0].end
    assert [(c.start, c.text) for c in captions.parse_subtitles(srt(found))] == [(c.start, c.text) for c in found]


@pytest.fixture()
def film(client, tmp_path):
    path = tmp_path / "film.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=160x90:r=10:d=12", "-f", "lavfi", "-i", "sine=d=12", "-c:v", "libx264", "-c:a", "aac", str(path)], check=True)
    return upload(client, path)["id"]


def test_windows_reads_and_the_studio_shows_progress_and_lines(client, settings, film):
    assert client.get(f"{URL}/{film}").json()["state"] == "none"
    assert client.post(f"{URL}/{film}", json={"authorized": False}).status_code == 403
    assert client.post(f"{URL}/{film}", json={"authorized": True}).status_code == 409  # no Windows helper
    helper(settings)
    assert client.post(f"{URL}/{film}", json={"authorized": True, "top": 90, "bottom": 60}).status_code == 422
    assert client.post(f"{URL}/{'0' * 32}", json={"authorized": True}).status_code == 404
    assert client.post(f"{URL}/{film}", json={"authorized": True, "top": 70, "bottom": 85}).json()["state"] == "waiting"
    host = settings.data_dir / "host"
    sent = json.loads((host / "request.json").read_text(encoding="utf-8"))
    assert (sent["action"], sent["asset"], sent["top"], sent["bottom"]) == ("read-text", film, 70, 85)
    (host / "request.json").unlink()
    act = {"id": sent["id"], "action": "read-text", "services": [], "asset": film, "message": ""}
    helper(settings, action=act | {"state": "running"})
    (host / f"text-{film}.tsv.part").write_text(reading((5.6, "Hello there", "Hello there")), encoding="utf-8")
    now = client.get(f"{URL}/{film}").json()
    assert now["state"] == "running" and now["progress"] == 50 and now["srt"] == ""
    assert client.get("/api/local-ai").json()["action"]["services"] == []
    (host / f"text-{film}.tsv.part").replace(host / f"text-{film}.tsv")
    helper(settings, action=act | {"state": "done"}, at=time.time())
    now = client.get(f"{URL}/{film}").json()
    assert now["lines"] == 1 and "Hello there" in now["srt"]


def test_own_subtitles_replace_listening(client, film, run_jobs, monkeypatch):
    from app.providers import transcribe

    monkeypatch.setattr(transcribe, "transcribe", lambda *a, **k: pytest.fail("must not listen"))
    body = {"asset_id": film, "authorized": True}
    job = client.post("/api/assistant/anime/auto", json=body | {"subtitles": "1\n00:00:01,000 --> 00:00:03,000\nHello there\n"}).json()["id"]
    bad = client.post("/api/assistant/anime/auto", json=body | {"subtitles": "just words"}).json()["id"]
    run_jobs()
    done = client.get(f"/api/jobs/{job}").json()
    assert done["status"] == "done", done["error"]
    assert [(x["start"], x["end"], x["source"]) for x in done["result"]["lines"]] == [(1, 3, "Hello there")]
    assert "SRT" in client.get(f"/api/jobs/{bad}").json()["error"]


def test_pieces_of_one_sentence_are_joined_for_the_voice(client, film, run_jobs, monkeypatch):
    from app.assistant import movie_speakers

    monkeypatch.setattr(movie_speakers, "scan", lambda *a, **k: {"method": "ecapa", "labels": {"0": 1, "1": 1, "2": 2}, "emotions": {0: "happy", 1: "happy", 2: "angry"}})
    actor = {"id": "a" * 32, "name": "Dara", "voice": "Piseth"}
    doc = {"title": "Film", "asset_id": film, "characters": [actor], "lines": [], "scenes": []}
    pid = client.post("/api/assistant/dubbing-projects", json=doc).json()["id"]
    text = "".join(f"{i}\n00:00:0{a},000 --> 00:00:0{a},{ms}\n{t}\n\n" for i, (a, ms, t) in enumerate([(1, "999", "Then join us."), (2, "400", "Sit down."), (4, "400", "No.")], 1))
    job = client.post("/api/assistant/anime/auto", json={"asset_id": film, "project_id": pid, "authorized": True, "continuous": True, "subtitles": text}).json()["id"]
    run_jobs()
    done = client.get(f"/api/jobs/{job}").json()
    assert done["status"] == "done", done["error"]
    assert [x["source"] for x in done["result"]["lines"]] == ["Then join us. Sit down.", "No."]
    assert [x["emotion"] for x in done["result"]["lines"]] == ["neutral", "neutral"]  # a guess never becomes the mood of a line
