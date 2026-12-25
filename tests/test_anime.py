import subprocess
from dataclasses import replace

import pytest

from app import voices
from app.media.ffmpeg import probe
from app.providers import tts, voxcpm
from app.publish.service import PublishError, video_path
from app.repository import VoicePresetRepo
from conftest import upload


def frames(path):
    return subprocess.check_output(["ffmpeg", "-v", "error", "-i", str(path), "-map", "0:v:0", "-f", "hash", "-"])


@pytest.fixture()
def spoken_alone(monkeypatch):
    """Short lines without the lead-in, for tests that count what is asked of the voice."""
    from app.assistant import anime

    monkeypatch.setattr(anime, "LEAD_SYLLABLES", 0)


def test_translator_separated_duration(settings, tmp_path, monkeypatch):
    from contextlib import nullcontext
    from shutil import copyfile
    from types import SimpleNamespace

    from app.assistant import anime, translate
    from app.media.ffmpeg import media_info

    def run(args):
        subprocess.run(["ffmpeg", "-v", "error", "-y", *map(str, args)], cwd=tmp_path, check=True)

    src = tmp_path / "tone.wav"
    run(["-f", "lavfi", "-i", "sine=d=32", src])
    monkeypatch.setattr(anime, "heavy", lambda *a, **kw: nullcontext())
    monkeypatch.setattr(anime.client, "status", lambda s: {"demucs": {"present": True}})
    monkeypatch.setattr(anime.client, "rel", lambda s, path: path)
    monkeypatch.setattr(anime.client, "call", lambda s, route, paths: [copyfile(paths["path"], paths[k]) for k in ("rest", "vocals")])
    ctx = SimpleNamespace(settings=settings, work=tmp_path, check=lambda: None, progress=lambda *a: None, ffmpeg=run)
    bed = translate._background(ctx, src, 32)
    assert media_info(bed).duration == pytest.approx(32, abs=0.01)


@pytest.mark.usefixtures("spoken_alone")
@pytest.mark.parametrize("rewrite", [False, True])
def test_quality_retry_and_captions(client, settings, media_dir, run_jobs, monkeypatch, rewrite):
    from app.assistant import anime
    from app.assistant import dub_quality as qc

    video = upload(client, media_dir / "long.mp4")["id"]
    preset = VoicePresetRepo(settings).add({"name": "test", "engine": "voxcpm", "lang": "km", "design": "warm"})
    line = {"speaker": "A", "start": 1, "end": 2, "text": "សួស្តី កម្ពុជា។", "preset": preset["id"]}
    body = {"asset_id": video, "authorized": True, "title": "test", "quality": True, "allow_shortening": rewrite,
            "lines": [line, line | {"start": 4, "end": 8, "emotion": "angry"}]}
    monkeypatch.setattr(voxcpm, "status", lambda s: {"model_present": True})
    monkeypatch.setattr(qc.take_check, "flags", lambda *a: [])  # the fake voice is a tone, which the sound check rightly calls flat
    monkeypatch.setattr(qc.client, "status", lambda s: {"emotion_model": {"present": True}})
    monkeypatch.setattr(qc, "_source", lambda *a: {"X-Delivery": "happy"})
    monkeypatch.setattr(qc.khmer_quality, "can_judge", lambda s: True)
    calls = []
    requests = []

    def polish(s, lines, translate, **kw):
        assert translate and not s.khmer_local_fallback
        requests.append(lines)
        return ["សួស្តី។"], []

    people = set()

    def synth(s, text, lang, path, **kw):
        if text == anime.ANCHOR:
            return tts.TTSResult(media_dir / "music.wav", 3)
        calls.append((text, kw["seed"], kw["emotion"]))
        people.add(kw["ref"])
        if len(calls) == 3:
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=d=0.8", str(path)], check=True)
            return tts.TTSResult(path, .8)
        return tts.TTSResult(media_dir / "music.wav", 3)

    def listen(s, path, lang, **kw):
        assert not kw["use_dictionary"] and not s.whisper_allow_download and path.exists()
        return {"segments": [{"text": "different"}], "model": "mock"}

    monkeypatch.setattr(qc.transcribe, "status", lambda s: {"ready": True})
    monkeypatch.setattr(qc.transcribe, "transcribe", listen)
    monkeypatch.setattr(qc.khmer_quality, "polish_lines", polish)
    monkeypatch.setattr(voxcpm, "synthesize", synth)
    jid = client.post("/api/assistant/anime", json=body).json()["id"]
    run_jobs()
    job = client.get("/api/jobs/" + jid).json()
    assert job["status"] == "done", job["error"]
    report = client.get(job["downloads"]["quality.json"]).json()
    assert job["result"]["rendered"] and report["requires_review"] and report["retried"] == 2
    # Three takes until everything fits. Then both lines are not understood and spoken twice more, which is no better here.
    assert len(calls) == 7 and len(requests) == int(rewrite) and report["repair"]["improved"] == 0
    assert len(people) == 1  # the second attempt has another seed and the same person
    assert calls[0][1] != calls[2][1] and [x[2] for x in calls[:3]] == ["happy", "angry", "happy"]
    first = report["lines"][0]
    assert first["selected"] == 2 and "pronunciation" in first["flags"]
    assert first["attempts"][0]["problem"] == "long"
    expected = "សួស្តី។" if rewrite else line["text"]
    assert first["text"] == calls[2][0] == expected
    assert client.get(job["downloads"]["khmer.srt"]).text.splitlines()[2] == expected
    assert frames(media_dir / "long.mp4") == frames(settings.jobs_dir / jid / "out" / "review.mp4")


@pytest.mark.usefixtures("spoken_alone")
@pytest.mark.parametrize("clearer", [True, False])
def test_unclear_lines_are_spoken_again_and_exchanged_only_when_clearer(client, settings, media_dir, run_jobs, monkeypatch, clearer):
    from app.assistant import anime
    from app.assistant import dub_quality as qc

    text = "យើងនឹងជួបគ្នានៅថ្ងៃស្អែក។"
    preset = VoicePresetRepo(settings).add({"name": "test", "engine": "voxcpm", "lang": "km", "design": "warm"})
    row = {"speaker": "A", "preset": preset["id"], "emotion": "happy"}
    body = {"asset_id": upload(client, media_dir / "long.mp4")["id"], "authorized": True, "title": "test", "quality": True,
            "lines": [row | {"start": 1, "end": 4.5, "text": text}, row | {"start": 5, "end": 8, "text": "ល្អ។"}]}
    monkeypatch.setattr(voxcpm, "status", lambda s: {"model_present": True})
    monkeypatch.setattr(qc.take_check, "flags", lambda *a: [])  # the fake voice is a tone, which the sound check rightly calls flat
    monkeypatch.setattr(qc.client, "status", lambda s: {})
    spoken, heard = [], []

    def synth(s, words, lang, path, **kw):
        if words != anime.ANCHOR:
            spoken.append((words, kw["seed"], kw["ref"], kw["emotion"]))
        return tts.TTSResult(media_dir / "music.wav", 3)

    def listen(s, path, lang, **kw):
        heard.append(1)
        return {"segments": [{"text": text if clearer and len(heard) == 3 else "ខ្យល់"}], "model": "mock"}  # the first new take of the long line

    monkeypatch.setattr(voxcpm, "synthesize", synth)
    monkeypatch.setattr(qc.transcribe, "status", lambda s: {"ready": True})
    monkeypatch.setattr(qc.transcribe, "transcribe", listen)
    jid = client.post("/api/assistant/anime", json=body).json()["id"]
    run_jobs()
    report = client.get("/api/jobs/" + jid).json()["result"]["quality"]
    # Two more takes of each, by the same person with other seeds.
    assert sorted(x[0] for x in spoken) == sorted([text, "ល្អ។"] * 3) and len({x[2] for x in spoken}) == 1
    # The first one without the feeling, the second one with another seed.
    assert len({x[1] for x in spoken}) == 2 and sum(not x[3] for x in spoken) == 2
    long, short = report["lines"]
    assert len(long["attempts"]) == len(short["attempts"]) == 3 and report["blocked"] == 0
    assert report["repair"]["doubtful"] == 2 and report["repair"]["improved"] == int(clearer) and report["repair"]["kept"] == 2 - int(clearer)
    assert (long["selected"], long["class"]) == ((2, "repaired") if clearer else (1, "review")) and short["class"] == "review"


@pytest.mark.usefixtures("spoken_alone")
@pytest.mark.parametrize(("good", "takes"), [(3, 3), (4, 4), (9, 5)])
def test_a_line_off_its_own_pitch_gets_more_takes_until_one_is_near(client, settings, media_dir, run_jobs, monkeypatch, good, takes):
    from app.assistant import anime
    from app.assistant import dub_quality as qc

    text = "យើងនឹងជួបគ្នានៅថ្ងៃស្អែក។"
    preset = VoicePresetRepo(settings).add({"name": "test", "engine": "voxcpm", "lang": "km", "design": "warm"})
    body = {"asset_id": upload(client, media_dir / "long.mp4")["id"], "authorized": True, "title": "test", "quality": True,
            "lines": [{"speaker": "A", "preset": preset["id"], "emotion": "happy", "start": 1, "end": 4, "text": text}]}
    spoken = []

    def synth(s, words, lang, path, **kw):
        if words != anime.ANCHOR:
            spoken.append(kw["seed"])
        return tts.TTSResult(media_dir / "music.wav", 3)

    monkeypatch.setattr(voxcpm, "status", lambda s: {"model_present": True})
    monkeypatch.setattr(qc.client, "status", lambda s: {})
    monkeypatch.setattr(qc.take_check, "flags", lambda *a: [])
    monkeypatch.setattr(qc.take_check, "sound", lambda x: {"clipped": 0, "moves": 5, "hz": 110 if len(spoken) in (0, good) else 141})
    monkeypatch.setattr(qc, "_measure", lambda ctx, take, line, voice_hz=None: (setattr(take, "seconds", 3.0), setattr(take, "syllables", 9),
                        setattr(take, "facts", {"hz": 110 if len(spoken) == good else 141, "voice_hz": 110})))
    monkeypatch.setattr(voxcpm, "synthesize", synth)
    monkeypatch.setattr(qc.transcribe, "status", lambda s: {"ready": True})
    monkeypatch.setattr(qc.transcribe, "transcribe", lambda s, path, lang, **kw: {"segments": [{"text": text}], "model": "mock"})
    jid = client.post("/api/assistant/anime", json=body).json()["id"]
    run_jobs()
    report = client.get("/api/jobs/" + jid).json()["result"]["quality"]
    assert len(report["lines"][0]["attempts"]) == len(spoken) == takes and report["lines"][0]["selected"] == (good if good <= 5 else 1)


def test_the_repeat_sign_and_the_repeated_word_are_the_same():
    from app.assistant.dub_quality import said_twice, understood

    assert understood("ស៊ុយស៊ុយ", "ស៊ុយ\u200bៗ") == understood("ទៅៗ", "ទៅ ទៅ") == 1  # a name and a word of the dictionary
    assert said_twice("អត់ទេៗ អញ្ជើញ").count("ទេ") == 2 and understood("ទៅៗ", "មក") < 0.5 and said_twice("ៗ") == ""


def test_a_very_short_take_is_played_on_before_the_voice_is_compared(tmp_path):
    from types import SimpleNamespace

    from app.assistant import dub_quality as qc

    ctx = SimpleNamespace(ffmpeg=lambda a: subprocess.run(["ffmpeg", "-v", "error", "-y", *map(str, a)], check=True))
    for name, seconds, after in (("short", 0.5, 1.6), ("long", 1.2, 1.2)):
        file = tmp_path / f"{name}.wav"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"sine=d={seconds}", str(file)], check=True)
        qc._long_enough(ctx, file)
        assert qc.media_info(file).duration == pytest.approx(after, abs=0.03)


def test_quality_report_only(client, media_dir, run_jobs, monkeypatch):
    from app.assistant import dub_quality as qc

    monkeypatch.setattr(qc.transcribe, "status", lambda s: {"ready": False})
    line = {"speaker": "A", "start": 4, "end": 4.2, "text": "សួស្តី", "recording": upload(client, media_dir / "music.wav")["id"]}
    body = {"asset_id": upload(client, media_dir / "long.mp4")["id"], "authorized": True, "title": "test", "quality": True,
            "lines": [line, line | {"start": 1, "end": 1.1}]}
    jid = client.post("/api/assistant/anime", json=body).json()["id"]
    run_jobs()
    job = client.get("/api/jobs/" + jid).json()
    assert job["status"] == "done" and not job["result"]["rendered"] and job["files"] == ["quality.json"]
    report = job["result"]["quality"]
    assert report["blocked"] == 2 and report["retried"] == 0
    assert [x["number"] for x in report["lines"]] == [1, 2]
    assert all(x["flags"] == ["long"] for x in report["lines"])


@pytest.mark.usefixtures("spoken_alone")
def test_a_long_line_gets_a_third_take(client, media_dir, settings, run_jobs, monkeypatch, tmp_path):
    from app.assistant import anime
    from app.assistant import dub_quality as qc

    preset = VoicePresetRepo(settings).add({"name": "test", "engine": "voxcpm", "lang": "km", "design": "warm"})
    lengths = iter([3.0, 2.6, 1.1])

    def synth(s, words, lang, path, **kw):
        seconds = 3.0 if words == anime.ANCHOR else next(lengths)
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"sine=220:d={seconds}", str(path)], check=True)
        return tts.TTSResult(path, seconds)

    monkeypatch.setattr(voxcpm, "status", lambda s: {"model_present": True})
    monkeypatch.setattr(voxcpm, "synthesize", synth)
    monkeypatch.setattr(anime, "runaway", lambda *a: False)
    monkeypatch.setattr(qc.take_check, "flags", lambda *a: [])
    monkeypatch.setattr(qc.client, "status", lambda s: {})
    monkeypatch.setattr(qc.transcribe, "status", lambda s: {"ready": False})
    body = {"asset_id": upload(client, media_dir / "long.mp4")["id"], "authorized": True, "title": "test", "quality": True,
            "lines": [{"speaker": "A", "preset": preset["id"], "emotion": "happy", "start": 1, "end": 1.4, "text": "អង្គុយៗ។"}]}
    jid = client.post("/api/assistant/anime", json=body).json()["id"]
    run_jobs()
    line = client.get("/api/jobs/" + jid).json()["result"]["quality"]["lines"][0]
    assert line["selected"] == 3 and len(line["attempts"]) == 3 and "long" not in line["flags"] and line["attempts"][2]["speed"] <= 1.15


def test_a_long_line_is_tried_without_its_acting(client, media_dir, settings, run_jobs, monkeypatch, tmp_path):
    from app.assistant import anime
    from app.assistant import dub_quality as qc

    preset = VoicePresetRepo(settings).add({"name": "test", "engine": "voxcpm", "lang": "km", "design": "warm"})
    acted = []

    def synth(s, words, lang, path, **kw):
        feeling = str(kw).count("happy")
        acted.append(bool(feeling))
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"sine=220:d={3.0 if feeling or words == anime.ANCHOR else 1.1}", str(path)], check=True)
        return tts.TTSResult(path, 1.1)

    monkeypatch.setattr(voxcpm, "status", lambda s: {"model_present": True})
    monkeypatch.setattr(voxcpm, "synthesize", synth)
    monkeypatch.setattr(anime, "runaway", lambda *a: False)
    monkeypatch.setattr(qc.take_check, "flags", lambda *a: [])
    monkeypatch.setattr(qc.client, "status", lambda s: {})
    monkeypatch.setattr(qc.transcribe, "status", lambda s: {"ready": False})
    body = {"asset_id": upload(client, media_dir / "long.mp4")["id"], "authorized": True, "title": "test", "quality": True,
            "lines": [{"speaker": "A", "preset": preset["id"], "delivery": {"emotion": "happy", "intensity": 0.7}, "start": 1, "end": 1.4, "text": "អង្គុយៗ។"}]}
    reply = client.post("/api/assistant/anime", json=body)
    assert reply.status_code == 201, reply.text
    run_jobs()
    line = client.get("/api/jobs/" + reply.json()["id"]).json()["result"]["quality"]["lines"][0]
    assert acted.count(True) >= 3 and not acted[-1]
    assert "long" not in line["flags"] and line["attempts"][line["selected"] - 1]["speed"] <= 1.15


def test_quality_keeps_better_clone_and_rejects_silence(client, media_dir, settings, run_jobs, monkeypatch, tmp_path):
    from app.assistant import dub_quality as qc

    silent = tmp_path / "silent.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "anullsrc=d=2", str(silent)], check=True)
    ref = upload(client, media_dir / "music.wav")["id"]
    preset = VoicePresetRepo(settings).add({"name": "test", "engine": "voxcpm", "lang": "km", "ref_asset_id": ref, "consent": "fixture authorization"})
    line = {"speaker": "A", "start": 1, "end": 4, "text": "សួស្តី", "preset": preset["id"], "emotion": "happy"}
    body = {"asset_id": upload(client, media_dir / "long.mp4")["id"], "authorized": True, "title": "test", "quality": True,
            "lines": [line, line | {"start": 5, "end": 8, "preset": None, "recording": upload(client, silent)["id"]}]}
    monkeypatch.setattr(qc.transcribe, "status", lambda s: {"ready": False})
    monkeypatch.setattr(voxcpm, "status", lambda s: {"model_present": True})
    monkeypatch.setattr(voxcpm, "synthesize", lambda *a, **k: tts.TTSResult(media_dir / "music.wav", 3))
    monkeypatch.setattr(qc.client, "status", lambda s: {"speaker_model": {"present": True}})
    scores, compared = iter([0.18, 0.12, 0.15]), []

    def call(s, route, body):
        assert route == "/similarity"
        compared.append((settings.data_dir / body["a"]).read_bytes())
        return {"cosine": next(scores)}

    monkeypatch.setattr(qc.client, "call", call)
    jid = client.post("/api/assistant/anime", json=body).json()["id"]
    run_jobs()
    result = client.get("/api/jobs/" + jid).json()["result"]
    assert not result["rendered"] and result["quality"]["retried"] == 1
    clone, recording = result["quality"]["lines"]
    assert clone["selected"] == 1 and "similarity" in clone["flags"]
    # Compared with the authorized reference of this voice, not with the actor in the film.
    reference = voices.resolve(settings, provider="edge", lang="km", preset_id=preset["id"], voice="km-KH-PisethNeural").ref_path
    assert compared == [reference.read_bytes()] * 3  # a voice that stays strange gets a third try
    assert len(recording["attempts"]) == 1 and "silent" in recording["flags"]


def test_original_and_delivery(client, settings, media_dir, monkeypatch):
    from contextlib import nullcontext

    from app import voices
    from app.assistant import line_review

    video = upload(client, media_dir / "long.mp4")["id"]
    cue = {"asset_id": video, "start": 1, "end": 3, "authorized": True, "analyze": True}
    url = "/api/assistant/anime/original"
    assert client.post(url, json=cue | {"authorized": False}).status_code == 403
    assert client.post(url, json=cue | {"end": 32}).status_code == 422
    assert client.post(url, json=cue | {"audio_index": 7}).status_code == 422
    monkeypatch.setattr(line_review, "heavy", lambda *a, **k: nullcontext())
    monkeypatch.setattr(line_review.client, "status", lambda s: {})
    plain = client.post(url, json=cue)
    assert plain.content.startswith(b"RIFF") and "X-Delivery" not in plain.headers
    monkeypatch.setattr(line_review.client, "status", lambda s: {"speaker_model": {"present": True}, "emotion_model": {"present": True}})
    calls = []

    def local(s, route, body):
        calls.append(route)
        if route == "/similarity":
            assert (s.data_dir / body["b"]).is_file()
            return {"cosine": .71}
        assert (s.data_dir / body["path"]).is_file()
        return {"segments": [{"start": 0, "end": 2, "scores": {"happy": .89, "sad": .11}}]}

    monkeypatch.setattr(line_review.client, "call", local)
    assert client.post(url, json=cue).headers["X-Delivery"] == "happy"
    ref = upload(client, media_dir / "music.wav")["id"]
    preset = VoicePresetRepo(settings).add({"name": "test", "engine": "voxcpm", "lang": "km", "ref_asset_id": ref, "consent": "fixture authorization"})
    monkeypatch.setattr(voices, "preview", lambda *args: media_dir / "music.wav")
    line = {"speaker": "A", "start": 1, "end": 3, "text": "សួស្តី", "preset": preset["id"]}
    res = client.post("/api/assistant/anime/preview", json={"line": line, "authorized": True, "compare_asset": video})
    assert res.headers["X-Speaker-Cosine"] == "0.710"
    assert calls == ["/emotion", "/similarity"]


def test_line_preview(client, settings, media_dir, monkeypatch):
    from app import voices

    calls = []

    def preview(s, spec, text, lang):
        calls.append((spec.engine, spec.emotion, text, lang))
        return media_dir / "music.wav"

    monkeypatch.setattr(voices, "preview", preview)
    monkeypatch.setattr("app.api_assistant.anchored", lambda s, spec: spec)
    url = "/api/assistant/anime/preview"
    line = {"speaker": "A", "start": 1, "end": 2, "text": "សួស្តី", "emotion": "happy"}
    body = {"line": line, "authorized": True}
    assert client.post(url, json=body | {"authorized": False}).status_code == 403
    assert client.post(url, json=body).status_code == 400
    assert client.post(url, json=body | {"line": line | {"end": 0}}).status_code == 422
    assert not calls
    preset = VoicePresetRepo(settings).add({"name": "design", "engine": "voxcpm", "lang": "km", "design": "warm"})
    res = client.post(url, json=body | {"line": line | {"preset": preset["id"]}})
    assert res.status_code == 200 and res.content.startswith(b"RIFF")
    assert float(res.headers["X-Audio-Seconds"]) > 1
    assert calls == [("voxcpm", "happy", line["text"], "km")]


def test_early_timing_check(client, media_dir, run_jobs, monkeypatch):
    from app.assistant import anime

    monkeypatch.setattr(anime, "separate", lambda *args: pytest.fail("Separation started before validation"))
    line = {"speaker": "A", "start": 3, "end": 3.1, "text": "សួស្តី", "recording": upload(client, media_dir / "music.wav")["id"]}
    body = {"asset_id": upload(client, media_dir / "long.mp4")["id"], "authorized": True, "title": "test", "demucs": True,
            "lines": [line, line | {"start": 0, "end": 3}]}
    jid = client.post("/api/assistant/anime", json=body).json()["id"]
    run_jobs()
    assert "Shorten line 1" in client.get(f"/api/jobs/{jid}").json()["error"]


def test_generated_timing_before_demucs(client, settings, media_dir, run_jobs, monkeypatch):
    from app.assistant import anime

    monkeypatch.setattr(anime, "separate", lambda *args: pytest.fail("Separation started before synthesis"))
    monkeypatch.setattr(voxcpm, "status", lambda s: {"model_present": True})
    monkeypatch.setattr(voxcpm, "synthesize", lambda *a, **k: tts.TTSResult(media_dir / "music.wav", 3))
    preset = VoicePresetRepo(settings).add({"name": "design", "engine": "voxcpm", "lang": "km", "design": "warm"})
    line = {"speaker": "A", "start": 1, "end": 1.1, "text": "សួស្តី", "preset": preset["id"]}
    body = {"asset_id": upload(client, media_dir / "long.mp4")["id"], "authorized": True, "title": "test", "demucs": True, "lines": [line]}
    jid = client.post("/api/assistant/anime", json=body).json()["id"]
    run_jobs()
    assert "Shorten line 1" in client.get(f"/api/jobs/{jid}").json()["error"]


@pytest.mark.parametrize("container", ["mp4", "mkv"])
def test_episode(client, settings, media_dir, run_jobs, container):
    src = media_dir / "long.mp4"
    video = upload(client, src)["id"]
    voice = upload(client, media_dir / "music.wav")["id"]
    line = {"speaker": "A", "start": 0, "end": 3, "source": "こんにちは", "text": "សួស្តី", "recording": voice}
    body = {"asset_id": video, "authorized": False, "title": "Test", "container": container,
            "lines": [line, line | {"speaker": "B", "start": 2, "end": 5}]}
    url = "/api/assistant/anime"
    assert client.post(url, json=body).status_code == 422
    body["authorized"] = True
    assert client.post(url, json=body | {"lines": [line | {"recording": None}]}).status_code == 422
    if container == "mp4":
        bed = media_dir / "bed.wav"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=d=12", str(bed)], check=True)
        body["bed"] = upload(client, bed)["id"]
    res = client.post(url, json=body)
    assert res.status_code == 201, res.text
    jid = res.json()["id"]
    run_jobs()
    job = client.get(f"/api/jobs/{jid}").json()
    assert job["status"] == "done", job["error"]
    assert job["result"]["overlapping_lines"] == [2]
    out = settings.jobs_dir / jid / "out" / f"review.{container}"
    assert frames(src) == frames(out)
    assert "こんにちは" in (out.parent / "dual.srt").read_text(encoding="utf-8")
    assert "Noto Sans Khmer" in (out.parent / "khmer.ass").read_text(encoding="utf-8")
    assert client.get(f"/media/{jid}/khmer.m4a").headers["content-type"] == "audio/mp4"
    with pytest.raises(PublishError, match="review"):
        video_path(settings, jid, out.name)
    assert probe(out)["streams"][1]["tags"]["language"] == "khm"


def test_the_room_behind_the_last_word_does_not_make_the_film_longer(client, settings, media_dir, run_jobs, monkeypatch):
    from app.assistant import anime

    real = anime.render_scene

    def with_a_tail(ctx, inputs, filters, scene, track, origin):
        real(ctx, inputs, filters, scene, track, origin)
        duration = anime.media_info(media_dir / "long.mp4").duration
        with open(track, "r+b") as f:  # reverb and fade: .3 s past the end of the picture
            f.truncate(round((duration + 0.3) * 48000) * 8)

    monkeypatch.setattr(anime, "render_scene", with_a_tail)
    line = {"speaker": "A", "start": 0, "end": 3, "text": "សួស្តី", "recording": upload(client, media_dir / "music.wav")["id"]}
    res = client.post("/api/assistant/anime", json={"asset_id": upload(client, media_dir / "long.mp4")["id"], "authorized": True, "title": "Tail", "container": "mp4", "lines": [line]})
    run_jobs()
    job = client.get(f"/api/jobs/{res.json()['id']}").json()
    assert job["status"] == "done", job["error"]


def test_embedded(client, tmp_path, media_dir, run_jobs):
    sub = tmp_path / "ja.srt"
    sub.write_text("1\n00:00:01,000 --> 00:00:03,000\nこんにちは\n", encoding="utf-8")
    src = tmp_path / "embedded.mkv"
    subprocess.run(["ffmpeg", "-v", "error", "-i", str(media_dir / "long.mp4"), "-i", str(sub),
                    "-map", "0", "-map", "1", "-c", "copy", "-metadata:s:s:0", "language=jpn", str(src)], check=True)
    body = {"asset_id": upload(client, src)["id"], "authorized": True}
    url = "/api/assistant/anime/tracks"
    assert client.post(url, json=body | {"authorized": False}).status_code == 400
    jid = client.post(url, json=body).json()["id"]
    run_jobs()
    job = client.get(f"/api/jobs/{jid}").json()
    assert job["status"] == "done", job["error"]
    track = job["result"]["tracks"][-1]
    assert track["language"] == "jpn" and track["count"] == 1
    assert "こんにちは" in client.get(job["downloads"][track["file"]]).content.decode()


def test_local_preset_authorization(client, settings, media_dir, run_jobs, monkeypatch):
    video = upload(client, media_dir / "long.mp4")["id"]
    ref = upload(client, media_dir / "music.wav")["id"]
    monkeypatch.setattr(voxcpm, "status", lambda settings: {"model_present": True})
    calls = []

    def synth(settings, text, lang, path, **kwargs):
        calls.append((lang, kwargs["emotion"], kwargs["ref"].is_file()))
        return tts.TTSResult(media_dir / "music.wav", 3)

    monkeypatch.setattr(voxcpm, "synthesize", synth)
    for consent in ("", "fixture authorization"):
        preset = VoicePresetRepo(settings).add({"name": "test", "engine": "voxcpm", "lang": "km", "ref_asset_id": ref, "consent": consent})
        line = {"speaker": "A", "start": 1, "end": 4, "text": "សួស្តី", "preset": preset["id"], "emotion": "excited"}
        body = {"asset_id": video, "authorized": True, "title": "Test", "lines": [line]}
        jid = client.post("/api/assistant/anime", json=body).json()["id"]
        run_jobs()
        job = client.get(f"/api/jobs/{jid}").json()
        if consent:
            assert job["status"] == "done", job["error"]
            assert calls == [("km", "excited", True)]
        else:
            assert "consent" in job["error"] and not calls


@pytest.mark.parametrize("seconds", [30, 300])
def test_movie_tone_timeline(client, settings, tmp_path, run_jobs, seconds):
    """Synthetic timing and channel routing only. No claim about performance quality."""
    import numpy as np

    src = tmp_path / "movie.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"color=s=320x240:r=5:d={seconds}",
                    "-f", "lavfi", "-i", f"sine=f=220:d={seconds}", "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", str(src)], check=True)
    cast = []
    for hz in (440, 660, 880):
        take = tmp_path / f"tone-{hz}.wav"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"sine=f={hz}:d=1", str(take)], check=True)
        cast.append(upload(client, take)["id"])
    lines = [{"speaker": str(i % 3), "start": t, "end": t + 1.2, "recording": cast[i % 3],
              "text": "\u1780", "emotion": ["whisper", "laugh", "shout"][i % 3]}
             for i, t in enumerate([1, 3, 5, seconds - 7, seconds - 5, seconds - 3])]
    response = client.post("/api/assistant/anime", json={"asset_id": upload(client, src)["id"], "authorized": True,
                                                        "title": "Synthetic timeline", "container": "mp4", "lines": lines})
    assert response.status_code == 201, response.text
    run_jobs()
    jid = response.json()["id"]
    job = client.get(f"/api/jobs/{jid}").json()
    assert job["status"] == "done", job["error"]
    assert job["result"]["scene_count"] == 2
    out = settings.jobs_dir / jid / "out" / "review.mp4"
    assert frames(src) == frames(out)
    for track in (0, 1):
        raw = subprocess.check_output(["ffmpeg", "-v", "error", "-i", str(out), "-map", f"0:a:{track}", "-ar", "8000", "-ac", "1", "-f", "s16le", "-"])
        samples = np.frombuffer(raw, dtype="<i2")
        assert abs(len(samples) / 8000 - seconds) < .1
        for line in lines:
            start = line["start"] * 8000
            peak = np.argmax(abs(np.fft.rfft(samples[start + 1600:start + 5600]))) * 2
            expected = 220 if track else (440, 660, 880)[int(line["speaker"])]
            assert abs(peak - expected) <= 2


def test_separated_background_is_sample_exact_and_reused(client, media_dir, settings, tmp_path, monkeypatch):
    """A click every 10 s in a compressed soundtrack must stay where it is, also behind a chunk border."""
    from contextlib import nullcontext
    from shutil import copyfile
    from types import SimpleNamespace

    import numpy as np

    from app.assistant import anime
    from tests.test_movie_director import movie, save

    def run(args):
        subprocess.run(["ffmpeg", "-v", "error", "-y", *map(str, args)], cwd=tmp_path, check=True)

    def samples(path):
        raw = subprocess.check_output(["ffmpeg", "-v", "error", "-i", str(path), "-ac", "1", "-ar", "44100", "-f", "s16le", "-"])
        return np.frombuffer(raw, dtype="<i2").astype(np.float64)

    src = tmp_path / "film.mp4"
    run(["-f", "lavfi", "-i", "color=s=64x64:r=5:d=65", "-f", "lavfi", "-i", "aevalsrc='0.5*sin(6283*t)*lt(mod(t+5,10),0.05)':s=48000:d=65", "-c:a", "aac", "-shortest", src])
    calls = []

    def call(s, route, paths):
        calls.append(route)
        return [copyfile(paths["path"], paths[k]) for k in ("rest", "vocals")]

    monkeypatch.setattr(anime, "heavy", lambda *a, **kw: nullcontext())
    monkeypatch.setattr(anime.client, "status", lambda s: {"demucs": {"present": True}})
    monkeypatch.setattr(anime.client, "rel", lambda s, path: path)
    monkeypatch.setattr(anime.client, "call", call)
    records = {}
    monkeypatch.setattr(anime, "checkpoint", lambda ctx, stage, key, data=None: records.setdefault(key, data) if data else records.get(key))
    pid = save(client, movie(client, media_dir, 1))
    ctx = SimpleNamespace(settings=settings, work=tmp_path, params={"project_id": pid}, check=lambda: None, progress=lambda *a: None, ffmpeg=run)
    voice = tmp_path / "voice.wav"
    bed, truth = samples(anime.separate(ctx, src, 65, 0, voice)), samples(src)
    for second in (5, 35, 55):  # one click per chunk
        part = slice(second * 44100 - 4000, second * 44100 + 6000)
        shift = int(np.argmax(np.correlate(bed[part], truth[part], "full"))) - 9999
        assert abs(shift) <= 2, (second, shift)
    assert len(calls) == 3 and voice.is_file()
    anime.separate(ctx, src, 65, 0)
    assert len(calls) == 3  # the final mix uses the work of the analysis
    # An episode from the middle of the film: music and voices both start with it. The voices once started with the chunk before.
    part_voice = tmp_path / "part.wav"
    part = samples(anime.separate(ctx, src, 65, 0, part_voice, window=(33.5, 61.5)))
    for track in (part, samples(part_voice)):
        assert abs(len(track) - 28 * 44100) < 200
        assert abs(int(np.argmax(np.abs(track[:4 * 44100]) > 5000)) - round(1.5 * 44100)) < 100  # the click of second 35
    # Parts written by another FFmpeg have larger blocks: joined as they are, their sound would silently be missing.
    for name in [x.name for x in tmp_path.glob("bed-*.flac")]:
        run(["-i", name, "-c:a", "flac", "-frame_size", 1024 if name == "bed-0.flac" else 8192, "mixed-" + name])
    anime._join(SimpleNamespace(work=tmp_path, ffmpeg=run), [f"mixed-bed-{x}.flac" for x in (0, 30, 60)], ["-c:a", "flac"], tmp_path / "again.flac", 65)
    assert np.array_equal(samples(tmp_path / "again.flac"), bed)


def test_takes_lose_their_silence_and_share_one_level(tmp_path):

    from app.assistant.anime import SPEECH_DB, tidy
    from app.media.ffmpeg import media_info
    from app.voiceclean import measure

    def run(args):
        subprocess.run(["ffmpeg", "-v", "error", "-y", *map(str, args)], check=True)

    for name, volume in (("loud.mp3", 0.35), ("quiet.wav", 0.04)):
        run(["-f", "lavfi", "-i", f"aevalsrc='{volume}*sin(1500*t)*between(t,0.3,1.3)':s=24000:d=2.1", tmp_path / name])
        out = tidy(tmp_path / name, tmp_path / ("tidy-" + name))
        assert media_info(out).duration == pytest.approx(1.12, abs=0.06)
        sound = measure.load(out)
        assert measure.db(sound[3200:12800]) == pytest.approx(SPEECH_DB, abs=1.5)
    run(["-f", "lavfi", "-i", "anullsrc=d=1", tmp_path / "silent.wav"])
    assert tidy(tmp_path / "silent.wav", tmp_path / "x.wav") == tmp_path / "silent.wav"


def test_designed_voice_is_one_person_for_all_lines(settings, media_dir, monkeypatch):
    from app.assistant import anime
    from app.providers import tts

    made = []

    def narrate(s, spec, text, lang, path, check=None):
        made.append(spec)
        path.write_bytes((media_dir / "music.wav").read_bytes())
        return tts.TTSResult(path, 3)

    monkeypatch.setattr(anime.voices, "narrate", narrate)
    woman = voices.VoiceSpec("voxcpm", design="A young woman", emotion="angry", seed=4)
    first, second = anime.anchored(settings, woman), anime.anchored(settings, replace(woman, emotion="sad"))
    assert first.ref_path == second.ref_path and first.ref_path.is_file() and len(made) == 1
    assert made[0].emotion == "" and (first.design, second.emotion) == ("", "sad")
    assert anime.anchored(settings, replace(woman, design="An old man")).ref_path != first.ref_path
    clone = voices.VoiceSpec("voxcpm", ref_path=media_dir / "music.wav", consent="yes")
    assert anime.anchored(settings, clone) is clone and len(made) == 2


def test_a_line_may_use_the_pause_behind_it_but_not_the_next_line():
    from app.assistant.anime import Line, give_room

    lines = [Line(speaker="A", start=a, end=b, text="ក") for a, b in ((4, 5), (0, 1), (1.3, 2), (1.8, 3), (9, 9.2))]
    give_room(lines, 20)
    assert [round(x.seconds, 2) for x in lines] == [1.5, 1.2, 0.7, 1.7, 1.5]
    give_room(lines, 9.3)
    assert round(lines[4].seconds, 2) == 0.3
    assert "room" not in lines[0].model_dump()


@pytest.mark.usefixtures("spoken_alone")
def test_a_babbling_take_is_repeated_then_reported(settings, media_dir, tmp_path, monkeypatch):
    from types import SimpleNamespace

    from app.assistant import anime
    from app.providers import ProviderError, tts

    seeds, good = [], [3]

    def narrate(s, spec, text, lang, path, check=None):
        seeds.append(spec.seed)
        seconds = 1 if len(seeds) == good[0] else 9
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"sine=d={seconds}", str(path)], check=True)
        return tts.TTSResult(path, seconds)

    monkeypatch.setattr(anime.voices, "narrate", narrate)
    ctx = SimpleNamespace(settings=settings, dir=tmp_path, work=tmp_path, check=lambda: None)
    spec = voices.VoiceSpec("voxcpm", ref_path=media_dir / "music.wav", consent="yes", seed=2)
    saved = anime.checkpoint_take(ctx, spec, "ហត់ឬ?", tmp_path / "line-0.wav")
    assert probe(saved)["format"]["duration"].startswith("1.") and len(set(seeds)) == 3
    good[0] = 0
    with pytest.raises(ProviderError, match="did not stop"):
        anime.checkpoint_take(ctx, spec, "ទេ!", tmp_path / "line-1.wav")
    assert len(seeds) == 6


def test_the_khmer_track_follows_the_loudness_of_the_film_within_bounds():
    from app.assistant.anime import level_change

    assert level_change({"lufs": -16.0}, {"lufs": -21.0}) == 5
    assert level_change({"lufs": -8.0}, {"lufs": -23.5}) == 6 and level_change({"lufs": -30.0}, {"lufs": -20.0}) == -4
    assert level_change({"lufs": -70.0}, {"lufs": -21.0}) == 0 and level_change({"lufs": None}, {"lufs": -21.0}) == 0


def test_an_online_voice_says_a_slightly_long_line_faster_by_itself(settings, tmp_path, monkeypatch):
    from types import SimpleNamespace

    from app.assistant import anime
    from app.providers import tts

    rates = []

    def narrate(s, spec, text, lang, path, check=None):
        rates.append(spec.rate)
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"sine=d={2.6 / (1 + spec.rate / 100)}", str(path)], check=True)
        return tts.TTSResult(path, 1)

    monkeypatch.setattr(anime.voices, "narrate", narrate)
    ctx = SimpleNamespace(settings=settings, dir=tmp_path, work=tmp_path, check=lambda: None)

    def take(end):
        rates.clear()
        line = anime.Line(speaker="A", start=0, end=end, text="ក", cue_id="c" * 32)
        path = anime.checkpoint_take(ctx, voices.VoiceSpec("edge", "km-KH-PisethNeural"), "ក", tmp_path / f"line-{end}.mp3", line)
        return anime.media_info(path).duration / line.seconds, rates[:]

    need, asked = take(2.0)
    assert need < 1.15 and len(asked) == 2 and 0 < asked[1] <= 20
    assert take(2.5)[1] == []  # the saved take fits already
    assert take(1.0)[1] == []  # faster speech would not be enough: the line has to be shortened


def test_songs_and_laughter_stay_where_nobody_speaks(tmp_path):
    """The separated background lost a sound (here 440 Hz). It comes back between the lines, never under or near them."""
    from types import SimpleNamespace

    import numpy as np

    from app.assistant import anime

    assert anime.wordless([(5, 6), (5.5, 7), (9, 10), (20, 21)], 30) == [(0.0, 4.7), (7.3, 8.7), (10.3, 19.7), (21.3, 30)]
    assert anime.wordless([(1, 29)], 30) == []

    def run(args):
        subprocess.run(["ffmpeg", "-v", "error", "-y", *map(str, args)], cwd=tmp_path, check=True)

    film, bed = tmp_path / "film.wav", tmp_path / "bed.flac"
    run(["-f", "lavfi", "-i", "sine=f=440:d=20:r=44100", "-f", "lavfi", "-i", "sine=f=2000:d=20:r=44100", "-filter_complex", "amix=normalize=0", "-ac", "2", film])
    run(["-f", "lavfi", "-i", "sine=f=2000:d=20:r=44100", "-ac", "2", bed])
    out = anime.keep_film_sound(SimpleNamespace(work=tmp_path, ffmpeg=run), bed, film, 0, [(5.0, 12.0)])
    raw = subprocess.check_output(["ffmpeg", "-v", "error", "-i", str(out), "-ac", "1", "-ar", "48000", "-f", "f32le", "-"])
    sound = np.frombuffer(raw, dtype="<f4")
    assert len(sound) == pytest.approx(20 * 48000, abs=400)

    def level(second, hz):
        part = sound[int(second * 48000) : int((second + 1) * 48000)]
        return abs(np.dot(part, np.exp(-2j * np.pi * hz * np.arange(len(part)) / 48000))) / len(part)

    for second in (1, 3.9, 12.1, 18):
        assert level(second, 440) < 0.02 * level(8, 440)
    assert all(level(second, 2000) == pytest.approx(level(1, 2000), rel=0.05) for second in (4.6, 5, 8, 11.7, 18))  # the music goes on evenly


def test_the_background_keeps_its_level_under_a_voice(client, media_dir, run_jobs, tmp_path, settings):
    """The music went down 4 to 5 dB under every line, which sounded as if it had been removed."""
    import numpy as np

    bed, voice = tmp_path / "bed.wav", tmp_path / "voice.wav"
    for path, hz, seconds in ((bed, 2000, 12), (voice, 300, 3)):
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"sine=f={hz}:d={seconds}:r=48000", "-ac", "2", str(path)], check=True)
    line = {"speaker": "A", "start": 4, "end": 7, "text": "សួស្តី", "recording": upload(client, voice)["id"]}
    jid = client.post("/api/assistant/anime", json={"asset_id": upload(client, media_dir / "long.mp4")["id"], "authorized": True, "title": "t",
                                                    "lines": [line], "bed": upload(client, bed)["id"]}).json()["id"]
    run_jobs()
    raw = subprocess.check_output(["ffmpeg", "-v", "error", "-i", str(settings.jobs_dir / jid / "out" / "khmer.m4a"), "-ac", "1", "-ar", "48000", "-f", "f32le", "-"])
    sound = np.frombuffer(raw, dtype="<f4")

    def level(second, hz=2000):
        part = sound[int(second * 48000) : int((second + 1) * 48000)]
        return 2 * abs(np.dot(part, np.exp(-2j * np.pi * hz * np.arange(len(part)) / 48000))) / len(part)

    assert level(5, 300) > 0.02  # somebody speaks
    assert level(5) == pytest.approx(level(1), rel=0.1) and level(1) == pytest.approx(0.125, rel=0.15)


@pytest.mark.usefixtures("spoken_alone")
def test_a_line_in_the_wrong_register_is_spoken_again_and_the_nearest_is_kept(settings, tmp_path, monkeypatch):
    from types import SimpleNamespace

    from app.assistant import anime, take_check
    from app.providers import tts

    def hum(path, hz):  # harmonics, as a voice has them
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"aevalsrc='0.2*sin(2*PI*{hz}*t)+0.1*sin(4*PI*{hz}*t)':d=1.5", "-ar", "16000", str(path)], check=True)
        return path

    said = []

    def narrate(s, spec, text, lang, path, check=None):
        said.append(spec.seed)
        return tts.TTSResult(hum(path, heights[len(said) - 1]), 1.5)

    monkeypatch.setattr(anime.voices, "narrate", narrate)
    ctx = SimpleNamespace(settings=settings, dir=tmp_path, work=tmp_path, check=lambda: None)
    spec = voices.VoiceSpec("voxcpm", ref_path=hum(tmp_path / "man.wav", 130), consent="yes", seed=2)
    heights = [240, 135]
    good = anime.checkpoint_take(ctx, spec, "សួស្តីបងប្រុស", tmp_path / "line-0.wav")
    assert take_check.sound(anime_load(good))["hz"] == pytest.approx(135, abs=4) and len(said) == 2
    said.clear()
    heights = [280, 230, 260]
    kept = anime.checkpoint_take(ctx, spec, "តោះទៅផ្ទះវិញ", tmp_path / "line-1.wav")
    assert take_check.sound(anime_load(kept))["hz"] == pytest.approx(230, abs=8) and len(said) == 3
    assert anime.checkpoint_take(ctx, spec, "តោះទៅផ្ទះវិញ", tmp_path / "line-1.wav") == kept and len(said) == 3  # not tried for ever


def anime_load(path):
    from app.voiceclean import measure

    return measure.load(path)


def test_a_short_line_is_spoken_behind_a_lead_in_that_is_cut_off(settings, tmp_path, monkeypatch):
    from types import SimpleNamespace

    from app.assistant import anime
    from app.media.ffmpeg import media_info, run

    ref = tmp_path / "ref.wav"
    run(["-f", "lavfi", "-i", "sine=120:d=3", ref])
    asked = []

    def narrate(s, spec, text, lang, path, check=None, whole=False):
        asked.append((text, whole))
        out = path.with_suffix(".wav")
        if text.startswith(anime.LEAD_IN) and clear:  # the lead-in, a pause, the word
            run(["-f", "lavfi", "-i", "sine=120:d=1.5", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono:d=0.3", "-f", "lavfi", "-i", "sine=130:d=0.5", "-filter_complex", "concat=n=3:v=0:a=1", out])
        else:
            run(["-f", "lavfi", "-i", "sine=130:d=0.6", out])
        return SimpleNamespace(path=out)

    monkeypatch.setattr(anime.voices, "narrate", narrate)
    work = tmp_path / "work"
    work.mkdir()
    ctx = SimpleNamespace(settings=settings, work=work, dir=tmp_path, params={}, check=lambda: None, ffmpeg=lambda args: run(args))
    spec = replace(voices.resolve(settings, provider="edge", lang="km", voice="km-KH-PisethNeural"), engine="voxcpm", ref_path=ref, seed=1)
    clear = True
    take = anime.checkpoint_take(ctx, spec, "ល្អ។", work / "a.wav")
    assert asked == [(anime.LEAD_IN + " ល្អ។", True)] and 0.45 < media_info(take).duration < 0.75
    assert anime.checkpoint_take(ctx, spec, "ល្អ។", work / "a.wav") == take and len(asked) == 1
    # A longer line, and a short one that cannot be told from the lead-in, are spoken alone. Nothing else is ever kept.
    asked.clear()
    anime.checkpoint_take(ctx, spec, "យើងនឹងជួបគ្នានៅថ្ងៃស្អែក។", work / "b.wav")
    assert [x[1] for x in asked] == [False]
    asked.clear()
    clear = False
    anime.checkpoint_take(ctx, spec, "មែន។", work / "c.wav")
    assert [x[1] for x in asked] == [True, True, False] and asked[-1][0] == "មែន។"
