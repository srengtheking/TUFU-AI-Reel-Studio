"""Speech times from a second subtitle in the picture. A drawn film shows when the letters stand there; it says nothing about lips."""

import cv2
import numpy as np
import pytest

from app.assistant import speech_times as st
from app.assistant.movie_dubbing import Movie
from conftest import upload
from tests.test_movie_director import URL, save, start
from tests.test_movie_dubbing import movie

SHOWN = [(1.0, 2.0, "HELLO"), (3.4, 4.0, "WAIT"), (4.6, 5.8, "COME HOME"), (7.0, 7.6, "SURE")]


@pytest.fixture(scope="module")
def drawn(tmp_path_factory):
    path = tmp_path_factory.mktemp("st") / "drawn.avi"
    out = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), 25, (360, 640))
    for i in range(9 * 25):
        f = np.full((640, 360, 3), (120, 90 + i % 60, 70), np.uint8)
        for a, b, text in SHOWN:
            if a <= i / 25 < b:
                for thick, colour in ((9, (0, 0, 0)), (3, (255, 255, 255))):
                    cv2.putText(f, text, (70, 462), cv2.FONT_HERSHEY_SIMPLEX, 1, colour, thick, cv2.LINE_AA)
        out.write(f)
    out.release()
    return path


def build(client, media_dir, times):
    doc = movie(client, media_dir, len(times))
    for line, (a, b, source, text) in zip(doc["lines"], times, strict=True):
        line.update(start=a, end=b, source=source, text=text)
    return doc


def test_letters_in_the_band_give_the_times(drawn, monkeypatch):
    found = st.phrases(drawn, 9, 68, 74)
    assert len(found) == 4 and all(abs(p.start - a) < 0.09 and abs(p.end - b) < 0.09 for p, (a, b, _) in zip(found, SHOWN, strict=True)), found
    assert st.phrases(drawn, 9, 20, 26) == []  # nothing is written there
    monkeypatch.setattr(st, "PART_S", 1.5)  # a phrase that is cut by a part is one phrase again
    assert np.array(st.phrases(drawn, 9, 68, 74)) == pytest.approx(np.array(found), abs=0.09)


def test_a_line_moves_to_its_voice_and_is_cut_at_a_real_pause(client, media_dir):
    doc = build(client, media_dir, [(0.6, 2.4, "Hello", "សួស្តី"), (2.6, 5.9, "Wait. Come home.", "ចាំសិន។ មកផ្ទះវិញ។"), (20, 21, "Nothing here", "គ្មាន")])
    m = Movie.model_validate({k: v for k, v in doc.items() if k != "revision"})
    ids = [c.id for c in m.lines]
    out = st.retime(m, [st.Phrase(a, b) for a, b, _ in SHOWN])
    assert [(c.start, c.end, c.text) for c in m.lines] == [(1.1, 2.0, "សួស្តី"), (3.5, 4.0, "ចាំសិន។"), (4.7, 5.8, "មកផ្ទះវិញ។"), (20, 21, "គ្មាន")]
    assert [c.source for c in m.lines[1:3]] == ["Wait.", "Come home."] and m.lines[1].id == ids[1] and m.lines[2].id not in ids and m.lines[2].character == m.lines[1].character
    assert out["cut"] == [ids[1]] and out["without"] == [ids[2]] and out["missing"] == [[7.0, 7.6]]
    # One Khmer sentence over two phrases is not cut, and a second run changes nothing.
    again = st.retime(m, [st.Phrase(a, b) for a, b, _ in SHOWN])
    assert not again["cut"] and all(x["from"] == x["to"] for x in again["moved"])


def test_edges_follow_the_voice_when_it_is_clear(client, media_dir):
    doc = build(client, media_dir, [(1.2, 2.0, "One", "មួយ"), (4.0, 5.0, "Two", "ពីរ"), (5.0, 6.0, "Three", "បី")])
    m = Movie.model_validate({k: v for k, v in doc.items() if k != "revision"})
    level = np.full(900, -80.0)
    level[100:235] = level[410:600] = -20.0  # the last two speak without a pause between them
    assert st.snap(m, level) >= 2
    (a, b), (c, d), (e, f) = [(x.start, x.end) for x in m.lines]
    assert abs(a - 1.0) < 0.1 and abs(b - 2.35) < 0.1 and abs(c - 4.1) < 0.1 and d == e == 5.0 and abs(f - 6.0) < 0.1
    assert not st.snap(m, np.full(900, -20.0))  # one loud carpet of sound has no edges


def test_speech_without_a_line_becomes_an_open_line(client, media_dir):
    doc = build(client, media_dir, [(1.0, 2.0, "Go now.", "ទៅឥឡូវ")])
    m = Movie.model_validate({k: v for k, v in doc.items() if k != "revision"})
    said = [{"start": 2.1, "end": 2.6, "text": "Go now."}, {"start": 4.0, "end": 4.8, "text": "Driver."}, {"start": 7.0, "end": 8.0, "text": ""}]
    new = st.add_missing(m, said)
    assert len(new) == 1 and m.lines[1].source == "Driver." and m.lines[1].review and not m.lines[1].text and m.lines[1].character == m.lines[0].character
    assert not st.add_missing(m, said)  # never twice


def test_job_proposes_and_applies(client, media_dir, run_jobs, monkeypatch):
    doc = build(client, media_dir, [(0.6, 2.4, "Hello", "សួស្តី")])
    pid = save(client, doc)
    assert upload  # the film itself has no letters; the reader is replaced
    monkeypatch.setattr(st, "phrases", lambda *a, **k: [st.Phrase(1.0, 2.0), st.Phrase(3.0, 3.5)])
    band = {"authorized": True, "top": 68, "bottom": 74}
    assert client.post(f"{URL}/{pid}/speech-times", json=band | {"authorized": False}).status_code == 403
    assert client.post(f"{URL}/{pid}/speech-times", json=band | {"bottom": 95}).status_code == 422
    job = start(client, run_jobs, pid, "speech-times", **band)
    assert job["status"] == "done", job["error"]
    assert client.get(f"{URL}/{pid}").json()["movie"]["lines"][0]["start"] == 0.6 and client.get(f"{URL}/{pid}/speech-times").json()["missing"][0]["start"] == 3.0
    job = start(client, run_jobs, pid, "speech-times", **band, apply=True)
    assert job["result"]["applied"] and client.get(f"{URL}/{pid}").json()["movie"]["lines"][0]["start"] == 1.1
    monkeypatch.setattr(st, "phrases", lambda *a, **k: [])
    assert "no second subtitle" in start(client, run_jobs, pid, "speech-times", **band)["error"]
