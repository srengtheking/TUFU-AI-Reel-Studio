"""Cutting a film into episodes: nothing lost, nothing twice, and not in the middle of a sentence."""
import subprocess

import numpy as np
import pytest

from app.assistant import episode_split as sp
from app.media.ffmpeg import media_info, probe


def film(minutes=60, every=4.0):
    keys = [round(i * every, 3) for i in range(int(minutes * 60 / every))]
    return sp.Facts(duration=minutes * 60, keys=keys, packets=[i * 100 for i in range(len(keys))], total=len(keys) * 100)


def test_fixed_length_moves_to_a_pause_and_a_short_rest_joins_the_last_episode():
    facts = film(62)
    talk = [(590, 607)]  # speech across the ten minute mark
    cuts = sp.Splitter(facts, talk).fixed(600)
    assert [round(c.at / 60) for c in cuts] == [10, 20, 30, 40, 50] and cuts[0].at == 608 and not cuts[0].crosses
    parts = sp.parts(facts, cuts)
    assert len(parts) == 6 and parts[0][0] == 0 and parts[-1][1] == facts.duration and sum(n for *_, n in parts) == facts.total
    assert all(a[1] == b[0] for a, b in zip(parts, parts[1:]))
    assert len(sp.parts(film(65), sp.Splitter(film(65), []).fixed(600))) == 7  # five minutes are an episode of their own
    everywhere = sp.Splitter(facts, [(0, facts.duration)]).fixed(600)
    assert len(everywhere) == 5 and all(c.crosses for c in everywhere)  # said openly


def test_smart_split_prefers_the_end_of_a_scene():
    facts = film(30)
    # Somebody speaks all the time, with short pauses every 30 s and one long pause at 9:20.
    talk = [(i * 30 + 2, i * 30 + 29) for i in range(60) if not i * 30 + 2 <= 565 <= i * 30 + 29]
    cuts = sp.Splitter(facts, talk).smart(600)
    assert len(cuts) == 2 and 541 <= cuts[0].at <= 571 and not any(c.crosses for c in cuts)
    facts.change = [0.0] * len(facts.keys)
    facts.dark = [False] * len(facts.keys)
    facts.change[facts.keys.index(660)] = 1.0
    assert sp.Splitter(facts, talk[:0], [660]).smart(600)[0].at == 660
    assert sp.Splitter(facts, []).smart(3600) == []  # shorter than one episode


def test_manual_cuts_go_to_the_next_possible_picture():
    cuts = sp.Splitter(film(), [(99, 105)]).manual([700, 101, 101.5, 99999])
    assert [c.at for c in cuts][:2] == [100, 104] and cuts[0].crosses and cuts[0].asked == 101 and 700 in [c.at for c in cuts]
    assert [c.at for c in cuts] == sorted({c.at for c in cuts})


def test_silences_are_read():
    text = "[x] silence_start: -0.01\n[x] silence_end: 2.5 | silence_duration: 2.5\n[x] silence_start: 9"
    quiet = sp.silences(text, 10)
    assert quiet == [(0, 2.5), (9, 10)] and sp.speech_from(quiet, 10) == [(2.5, 9)]


@pytest.mark.parametrize("codec", [["-c:v", "libx264", "-bf", "3"], ["-c:v", "libx264", "-bf", "0"], ["-c:v", "libx264", "-r", "30000/1001"]])
def test_the_episodes_together_are_every_picture_of_the_film(tmp_path, codec):
    def run(*args):
        return subprocess.run(["ffmpeg", "-v", "error", "-y", *map(str, args)], check=True, capture_output=True, text=True)

    source = tmp_path / "film.mp4"
    run("-f", "lavfi", "-i", "testsrc2=s=160x90:r=25:d=20", "-f", "lavfi", "-i", "aevalsrc='0.8*sin(6283*t)*lt(mod(t+1,2),0.1)':s=48000:d=20", *codec, "-g", 30, "-sc_threshold", 0, "-c:a", "aac", source)
    keys, packets, total = sp.keyframes(source)
    assert total in (500, 599, 600)
    facts = sp.Facts(duration=media_info(source).duration, keys=keys, packets=packets, total=total)
    change, dark = sp.pictures(source, len(keys))
    assert len(change) == len(dark) == len(keys) and max(change) > 0
    cuts = sp.Splitter(facts, []).manual([6, 13.3])

    def hashes(path):
        out = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-map", "0:v", "-f", "framemd5", "-"], check=True, capture_output=True, text=True)
        return [x.split(",")[-1].strip() for x in out.stdout.splitlines() if x and x[0] != "#"]

    made = []
    for i, (a, b, n) in enumerate(sp.parts(facts, cuts)):
        target = tmp_path / f"ep{i}.mp4"
        run(*sp.copy_part(source, target, a, b, n, ["0:V:0", "0:a:0"]))
        assert media_info(target).duration == pytest.approx(b - a, abs=0.15)
        # A beep at every odd second stays with its picture.
        first = float(probe(target)["streams"][0]["start_time"])
        raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(target), "-map", "0:a", "-af", "aresample=async=1:first_pts=0", "-ac", "1", "-ar", "8000", "-f", "s16le", "-"],
                             check=True, capture_output=True).stdout
        beep = int(np.argmax(abs(np.frombuffer(raw, dtype="<i2").astype(int)) > 9000)) / 8000
        source_first = float(probe(source)["streams"][0]["start_time"])
        assert (beep - first + source_first + a) % 2 == pytest.approx(1, abs=0.05)
        made += hashes(target)
    assert made == hashes(source)
