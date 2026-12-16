"""AI Sound Director: synthesis, planning, mixing/ducking, QC + repair, the scene pipeline (mocked voices) and the API."""
from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path

import numpy as np
import pytest

from app.sound import mixer, qc, synth
from app.sound import plan as planner

SR = synth.SR


def speechlike(seconds: float, seed: int = 1) -> np.ndarray:
    """Syllable-modulated band noise: has the crest and envelope of speech (a sine does not)."""
    rng = np.random.default_rng(seed)
    n = int(seconds * SR)
    x = synth.band(rng.standard_normal(n), 200, 3500)
    t = np.arange(n) / SR
    x = x * (0.55 + 0.45 * np.sin(2 * np.pi * 4.0 * t)) ** 2
    return (x / (np.max(np.abs(x)) + 1e-9) * 0.5).astype(np.float32)


def wav(path: Path, x: np.ndarray) -> Path:
    mixer.write(x, path)
    return path


# ------------------------------------------------------------------ synthesis
def test_synth_is_deterministic_and_bounded():
    a, b = synth.ambience("rain", 2.0, seed=5), synth.ambience("rain", 2.0, seed=5)
    assert a.shape == (2 * SR, 2) and np.array_equal(a, b)
    assert not np.array_equal(a[:, 0], a[:, 1])  # real stereo bed
    for kind in synth.AMBIENCE_KINDS:
        x = synth.ambience(kind, 1.0, seed=1)
        assert np.isfinite(x).all() and np.max(np.abs(x)) <= 1.0
    for kind in synth.ONE_SHOTS:
        x = synth.one_shot(kind, 3)
        assert x.ndim == 1 and len(x) > 0 and np.isfinite(x).all() and np.max(np.abs(x)) <= 1.0
    m = synth.music("suspense", 4.0, seed=2)
    assert m.shape == (4 * SR, 2) and 0.3 < np.max(np.abs(m)) <= 0.71
    assert not np.array_equal(synth.music("suspense", 4.0, seed=3), m)  # a new seed is a new variation
    steps = synth.footsteps(3.0, np.random.default_rng(1))
    assert len(steps) == 3 * SR


# ------------------------------------------------------------------ planning
def scene(**kw) -> dict:
    return {"seq": 1, "location": "", "visual": "", "action": "", "mood": ""} | kw


def test_plan_detects_ambience_and_events_in_khmer_and_english():
    sc = scene(location="ផ្លូវភូមិ ពេលយប់", visual="ភ្លៀងធ្លាក់ខ្លាំង ខ្យល់បក់ ផ្គររន្ទះ", action="Dara walks to the door", mood="fear")
    parts = [{"who": "Dara", "text": "តើអ្នកឮសំឡេងនោះទេ?", "preset": "p1", "emotion": "fear", "pause": 0.5},
             {"who": "Sophea", "text": "កុំខ្លាច ខ្ញុំនៅទីនេះ។", "emotion": "calm"}]
    windows = [(1.6, 3.0), (3.6, 5.2)]
    p = planner.build(sc, parts, windows, 8.0, genre="drama", seed_base="x")
    kinds = {a["kind"] for a in p["ambience"]}
    assert {"rain", "wind", "night"} <= kinds
    ev = {e["kind"] for e in p["events"]}
    assert {"thunder", "footsteps", "gasp"} <= ev
    assert p["dialogue"][0]["voice"] == "saved VoxCPM2 voice" and p["dialogue"][1]["voice"] == "Edge TTS"
    assert p["dialogue"][0]["pan"] == -p["dialogue"][1]["pan"] != 0  # two speakers placed apart
    assert p["dialogue"][0]["pause_after"] == 0.5
    for e in p["events"]:
        if e["kind"] == "thunder":  # thunder only in pauses
            assert not any(a <= e["start"] < b for a, b in windows)
    assert all(e["id"].startswith("e") and isinstance(e["seed"], int) for e in p["events"])
    assert planner.build(sc, parts, windows, 8.0, genre="drama", seed_base="x") == p  # deterministic


def test_plan_genre_moods():
    assert planner.music_mood(scene(mood="ghost in the dark"), "horror", []) == "horror"
    p = planner.build(scene(visual="empty room"), [], [], 5.0, genre="horror")
    assert p["music"]["mood"] == "horror" and any(a["kind"] == "horror" for a in p["ambience"])
    assert any(e["kind"] == "sting" for e in p["events"])


def test_spans_use_per_line_pauses():
    from app.moviestudio import scenerender

    w1, t1 = scenerender.spans([1.0, 1.0])
    w2, t2 = scenerender.spans([1.0, 1.0], [1.0, 0.0])
    assert w2[1][0] - w2[0][1] > w1[1][0] - w1[0][1]
    assert t2 >= t1


# ------------------------------------------------------------------ mixing
def basic_plan(windows=((1.0, 3.0),), total=5.0, mood="suspense", events=()) -> dict:
    parts = [{"who": "A", "text": "hello"} for _ in windows]
    p = planner.build(scene(visual="rain"), parts, list(windows), total)
    p["music"]["mood"] = mood
    p["events"] = list(events)
    return p


def test_ducking_lowers_music_under_speech_and_limiter_holds_ceiling(tmp_path):
    p = basic_plan()
    voice = wav(tmp_path / "v.wav", speechlike(2.0))
    stems = mixer.render_stems(p, [voice], 5.0, {})
    assert stems["dialogue"].shape == (5 * SR, 2)
    p_flat = json.loads(json.dumps(p))
    p_flat["duck_db"] = {k: 0.0 for k in p_flat["duck_db"]}
    p["tracks"]["music"]["solo"] = True  # listen to the music track alone, ducked by the dialogue
    p_flat["tracks"]["music"]["solo"] = True
    ducked, applied = mixer.mix(stems, p)
    flat, _ = mixer.mix(stems, p_flat)
    assert applied["ducked"]["music"] == planner.DUCK_DB["music"]
    drop_under = mixer.rms_db(flat, 1.5, 2.5) - mixer.rms_db(ducked, 1.5, 2.5)
    drop_outside = mixer.rms_db(flat, 4.2, 4.6) - mixer.rms_db(ducked, 4.2, 4.6)
    assert drop_under > 6 and drop_outside < 1  # music drops only while the voice speaks
    p_flat["tracks"]["music"]["solo"] = False
    loud = {k: v * 8 for k, v in stems.items()}
    out, _ = mixer.mix(loud, p_flat)
    assert np.max(np.abs(out)) <= mixer.gain(mixer.CEILING_DB) + 1e-3


def test_mute_and_solo(tmp_path):
    p = basic_plan()
    stems = mixer.render_stems(p, [wav(tmp_path / "v.wav", speechlike(2.0))], 5.0, {})
    p["tracks"]["dialogue"]["solo"] = True
    out, _ = mixer.mix(stems, p)
    assert mixer.rms_db(out, 4.0, 4.8) < -70  # only dialogue, which is silent at the end
    p["tracks"]["dialogue"] = {"gain_db": 0, "mute": True, "solo": False}
    out, _ = mixer.mix(stems, p)
    assert mixer.rms_db(stems["dialogue"], 1.5, 2.5) > -40 and mixer.rms_db(out, 1.5, 2.5) < mixer.rms_db(stems["music"], 1.5, 2.5) + 6


# ------------------------------------------------------------------ QC + repair
def qc_loop(p: dict, voice: Path, seconds: float = 5.0) -> tuple[list[list[dict]], dict]:
    rounds = []
    for _ in range(qc.MAX_ATTEMPTS + 1):
        stems = mixer.render_stems(p, [voice], seconds, {})
        out, _ = mixer.mix(stems, p)
        issues = qc.check(p, stems, out, None, {})
        rounds.append(issues)
        if not issues:
            break
        p, actions, _ = qc.repair(p, issues)
        assert actions
    return rounds, p


def test_qc_detects_and_repairs_loud_background(tmp_path):
    p = basic_plan()
    p["tracks"]["music"]["gain_db"] = 0.0
    p["tracks"]["ambience"]["gain_db"] = 0.0
    p["duck_db"] = {k: 0.0 for k in p["duck_db"]}
    rounds, fixed = qc_loop(p, wav(tmp_path / "v.wav", speechlike(2.0) * 0.3))
    assert any(i["type"] == "background_too_loud" for i in rounds[0])
    assert rounds[-1] == [] and len(rounds) <= qc.MAX_ATTEMPTS + 1
    assert fixed["tracks"]["music"]["gain_db"] < 0


def test_qc_moves_effect_off_the_voice_and_flags_timing(tmp_path):
    ev = [{"id": "e1", "kind": "explosion", "track": "sfx", "start": 1.5, "duration": None, "gain_db": 0.0, "pan": 0.0,
           "why": "test", "mute": False, "seed": 3}]
    p = basic_plan(events=ev)
    rounds, fixed = qc_loop(p, wav(tmp_path / "v.wav", speechlike(2.0)))
    assert any(i["type"] == "sfx_on_voice" for i in rounds[0])
    e = fixed["events"][0]
    assert e["mute"] or not 1.0 <= e["start"] < 3.0
    stems = mixer.render_stems(fixed, [tmp_path / "v.wav"], 5.0, {})
    out, _ = mixer.mix(stems, fixed)
    assert any(i["type"] == "av_sync" for i in qc.check(fixed, stems, out, 7.0, {}))  # dialogue runs past the picture
    assert not any(i["type"] == "av_sync" for i in qc.check(fixed, stems, out, 3.0, {}))  # the picture goes on after the last line


def test_qc_missing_dialogue_and_identity(tmp_path):
    p = basic_plan()
    stems = mixer.render_stems(p, [wav(tmp_path / "s.wav", np.zeros(2 * SR, np.float32))], 5.0, {})
    out, _ = mixer.mix(stems, p)
    assert {i["type"] for i in qc.check(p, stems, out, None, {})} == {"missing_dialogue"}
    stems = mixer.render_stems(p, [wav(tmp_path / "v.wav", speechlike(2.0))], 5.0, {})
    out, _ = mixer.mix(stems, p)
    assert {i["type"] for i in qc.check(p, stems, out, None, {0: 0.1})} == {"voice_identity"}
    p2, actions, regen = qc.repair(p, [{"type": "voice_identity", "line": 0, "detail": ""}])
    assert regen == {0} and p2["dialogue"][0]["seed"] == 1


# ------------------------------------------------------------------ scene pipeline (voices mocked)
@pytest.fixture()
def fake_speech(monkeypatch, tmp_path):
    from app.moviestudio import scenerender

    def speech(settings, parts, lang):  # noqa: ARG001
        out = []
        for i, _ in enumerate(parts):
            f = wav(tmp_path / f"line{i}.wav", speechlike(1.4, seed=i + 1))
            out.append((f, 1.4))
        return out

    monkeypatch.setattr(scenerender, "_speech", speech)
    monkeypatch.setattr(scenerender, "spoken_parts", lambda sc, cast, lang, genre: (
        [{"who": "Dara", "text": "ភ្លៀងធ្លាក់ហើយ ចូលមកក្នុងផ្ទះ", "emotion": "fear", "pause": 0.5},
         {"who": "Sophea", "text": "ខ្ញុំកំពុងដើរមក", "emotion": "calm", "pause": 0.4}], []))


def test_design_scene_writes_stems_mix_and_passes_qc(settings, tmp_path, fake_speech):
    from app.sound import director

    sc = scene(location="ផ្ទះឈើ", visual="rain and wind at night, thunder", action="Sophea walks in")
    plan, res = director.design_scene(settings, sc, {}, "km", "drama", tmp_path / "out", check_identity=False)
    assert res["status"] in ("ok", "warnings"), res["issues"]
    for t in ("dialogue", "music", "ambience", "sfx", "foley", "mix"):
        assert (tmp_path / "out" / f"{t}.wav").is_file() and (tmp_path / "out" / f"{t}.png").is_file()
    info = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=sample_rate,channels:format=duration", "-of", "json",
                           str(tmp_path / "out" / "mix.wav")], capture_output=True, text=True, check=True).stdout
    j = json.loads(info)
    assert j["streams"][0]["channels"] == 2 and int(j["streams"][0]["sample_rate"]) == SR
    assert abs(float(j["format"]["duration"]) - res["seconds"]) < 0.05
    assert res["levels"]["mix"]["peak_db"] <= mixer.CEILING_DB + 0.1
    assert {a["kind"] for a in plan["ambience"]} >= {"rain", "wind"}


# ------------------------------------------------------------------ models / lip sync
def test_models_status_is_honest(settings, monkeypatch):
    from app import hardware
    from app.providers import ProviderError
    from app.sound import models

    monkeypatch.setattr(hardware, "nvidia", lambda ttl=5: {"present": False, "gpus": [], "reason": "none"})
    monkeypatch.setenv("SOUND_MUSIC_MODEL", "ace-step")
    monkeypatch.setenv("LIPSYNC_MODEL", "musetalk")
    st = models.status(settings)
    assert st["active_music"] == "procedural" and st["active_lipsync"] == "none" and len(st["notes"]) == 2
    rows = {r["key"]: r for r in st["music"] + st["lipsync"]}
    assert rows["procedural"]["ready"] and not rows["stable-audio-open"]["ready"] and not rows["wav2lip"]["commercial"]
    x, used = models.generate_music(settings, "calm", 1.0, 1)
    assert used == "procedural" and len(x) == SR
    with pytest.raises(ProviderError, match="NVIDIA GPU"):
        models.lipsync(settings, Path("a.mp4"), Path("a.wav"), Path("b.mp4"))


# ------------------------------------------------------------------ API
def put_scene(settings, pid="b" * 32, version=1, seq=1) -> dict:
    from app.sound import director

    p = basic_plan(events=[{"id": "e1", "kind": "thunder", "track": "sfx", "start": 3.5, "duration": None, "gain_db": -2.0,
                            "pan": 0.0, "why": "t", "mute": False, "seed": 9}])
    p["dialogue"][0]["voice"] = "saved VoxCPM2 voice"
    director.save(settings, pid, version, seq, p, {"status": "ok", "files": {"mix": "mix.wav"}}, edited=False)
    return p


def test_api_edit_and_regenerate(client, settings, monkeypatch):
    from app import api_sound

    monkeypatch.setattr(api_sound, "_project", lambda pid: {"title": "T", "idea": "i"})
    monkeypatch.setattr(api_sound, "_storyboard", lambda pid, v: {"version": v})
    started = []
    monkeypatch.setattr(api_sound, "_start", lambda pid, v, params, title: started.append(params) or {"id": "j", "version": v})
    pid = "a" * 32
    put_scene(settings, pid)
    base = f"/api/movie-projects/{pid}/storyboards/1/sound"
    r = client.get(base)
    assert r.status_code == 200 and r.json()["scenes"][0]["urls"]["mix"].endswith("/sound/1/files/mix.wav")
    r = client.put(f"{base}/1", json={"tracks": {"music": {"gain_db": -20, "mute": True}},
                                      "events": [{"id": "e1", "kind": "explosion", "start": 3.6, "gain_db": -4}], "music_mood": "sad",
                                      "ambience": ["rain", "wind"]})
    assert r.status_code == 200, r.text
    pl = r.json()["plan"]
    assert pl["tracks"]["music"]["mute"] and pl["events"][0]["kind"] == "explosion" and "replaced" in pl["events"][0]["why"]
    assert pl["music"]["mood"] == "sad" and [a["kind"] for a in pl["ambience"]] == ["rain", "wind"] and pl["edited"]
    assert client.put(f"{base}/1", json={"events": [{"id": "e1", "kind": "song_from_radio", "start": 1}]}).status_code == 422
    assert client.put(f"{base}/1", json={"tracks": {"karaoke": {"gain_db": 0}}}).status_code == 422
    assert client.put(f"{base}/1", json={"ambience": ["traffic jam"]}).status_code == 422
    r = client.post(f"{base}/1/regenerate", json={"what": "dialogue", "line": 0})
    assert r.status_code == 202 and started[-1]["seqs"] == [1]
    from app.sound import director

    assert director.get(settings, pid, 1, 1)["plan"]["dialogue"][0]["seed"] == 1
    assert client.post(f"{base}/1/regenerate", json={"what": "sfx", "event": "e9"}).status_code == 422
    assert client.post(f"{base}/1/regenerate", json={"what": "automix"}).status_code == 202
    assert director.get(settings, pid, 1, 1)["plan"]["tracks"]["music"]["gain_db"] == planner.DEFAULT_GAIN["music"]
    assert client.get(f"{base}/1/files/..%2F..%2Fsecret.wav").status_code == 404
    assert client.get(f"{base}/1/files/mix.wav").status_code == 404  # no file on disk
    assert client.get(f"{base}/9").status_code in (404, 405)
    assert client.get("/api/sound/models").json()["music"][0]["key"] == "procedural"


def test_assemble_accepts_director_sound_option(client):
    r = client.post("/api/movie-projects/" + "c" * 32 + "/storyboards/1/assemble", json={"sound": "loud"})
    assert r.status_code == 422
    r = client.post("/api/movie-projects/" + "c" * 32 + "/storyboards/1/assemble", json={"sound": "director"})
    assert r.status_code in (400, 404)


def test_worker_dispatches_sound_design():
    import inspect

    from app import storage, worker

    assert "sound_design" in storage.HEAVY_KINDS
    assert '"sound_design"' in inspect.getsource(worker)
    assert time.time() > 0


def test_dialogue_levelling_matches_voices():
    quiet, loud = speechlike(2.0, 1) * 0.25, speechlike(2.0, 2) * 0.9  # about 11 dB apart, like the live clone vs design
    a, b = mixer.speech_rms_db(mixer.level(quiet)), mixer.speech_rms_db(mixer.level(loud))
    assert abs(a - b) < 1.0 and abs(a - mixer.SPEECH_TARGET_DB) < 1.0
    assert not mixer.level(np.zeros(SR, np.float32)).any()


def test_line_emotion_prefers_the_line_and_reactions_stay_in_pauses():
    from app.realvideo.moviedirector import line_emotion

    assert line_emotion("បងគិតថាបាត់អូនហើយ។ សោកស្តាយណាស់។", "suspense") == "sadness"
    assert line_emotion("កុំបារម្ភអី យើងមានសុវត្ថិភាពហើយ", "suspense") == "calm"
    assert line_emotion("ចូលមកលឿនៗ", "suspense") == "fear"  # neutral line: the scene mood decides
    parts = [{"who": "A", "text": "I am so sad", "emotion": "sadness"}, {"who": "B", "text": "I'm scared", "emotion": "fear"}]
    p = planner.build(scene(), parts, [(0.5, 2.0), (2.25, 3.5)], 5.0)  # 0.25 s gap: no room for a sigh or a gasp
    assert not [e for e in p["events"] if e["kind"] in ("sigh", "gasp")]
    p = planner.build(scene(), parts, [(0.5, 2.0), (3.5, 4.5)], 6.0)
    kinds = {e["kind"]: e["start"] for e in p["events"]}
    assert 2.0 <= kinds["sigh"] < 3.5 and 2.0 <= kinds["gasp"] < 3.5


def test_open_places_do_not_hum_like_a_room():
    from app.sound import plan

    assert [x["kind"] for x in plan.ambience_layers({"location": "wooden veranda", "lighting": "morning"}, "drama")] == ["wind"]
    assert [x["kind"] for x in plan.ambience_layers({"location": "kitchen"}, "drama")] == ["room"]
