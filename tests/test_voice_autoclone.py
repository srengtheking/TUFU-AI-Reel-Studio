"""Automatic voice cloning, emotion and style results, voice profiles and the AI Movie Director delivery.

The voice cleaner service, Whisper and VoxCPM2 are mocked: these tests check the workflow, the honesty rules (unknown
when uncertain, no control text in preserve mode) and persistence — not model accuracy (live tests are pending the
owner's recordings, see VOICE_EMOTION_STYLE_TEST_REPORT.md)."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.conftest import ff, upload
from tests.test_voiceclean import speechlike

CONSENT = "My own voice, recorded 2026-12-08 for testing"


# ------------------------------------------------------------------ expressive rules (pure)
def test_emotion_label_needs_score_and_margin() -> None:
    from app.voiceclean.expressive import label_of

    assert label_of({"sad": 0.9, "neutral": 0.05, "happy": 0.03, "angry": 0.02}) == ("sad", 0.9)
    assert label_of({"sad": 0.5, "neutral": 0.3, "happy": 0.1, "angry": 0.1})[0] == "unknown"  # below 0.60
    assert label_of({"sad": 0.62, "neutral": 0.5})[0] == "unknown"  # margin below 0.15
    assert label_of({}) == ("unknown", None)


def test_summarize_emotion_reports_changes_unsupported_and_khmer_note() -> None:
    from app.voiceclean.expressive import summarize_emotion

    r = {"model": "speechbrain-iemocap", "info": {"labels": ["neutral", "angry", "happy", "sad"]},
         "segments": [{"start": 0.0, "end": 4.0, "scores": {"neutral": 0.9, "angry": 0.05, "happy": 0.03, "sad": 0.02}},
                      {"start": 5.0, "end": 9.0, "scores": {"neutral": 0.05, "angry": 0.02, "happy": 0.03, "sad": 0.9}}]}
    out = summarize_emotion(r, "km")
    assert [s["emotion"] for s in out["segments"]] == ["neutral", "sad"]
    assert out["changes"] == [{"at": 5.0, "from": "neutral", "to": "sad"}]
    assert out["emotion"] == "unknown"  # 50/50 overall: no single label claimed
    assert "fearful" in out["not_supported"] and "neutral" in out["supported"]
    assert any("Khmer" in n for n in out["notes"]) and not any("Khmer" in n for n in summarize_emotion(r, "en")["notes"])


def test_styles_from_acoustics_and_control_text() -> None:
    from app.voiceclean.expressive import control_for, director_delivery, styles_of

    normal = {"onset_rate_per_s": 4.8, "voiced_fraction": 0.8, "pitch_variation_semitones": 3.5, "high_low_energy_db": -15.0}
    assert styles_of(normal)["styles"] == [] and styles_of(normal)["genre_style"] == "unknown"
    fast = normal | {"onset_rate_per_s": 7.0, "pitch_variation_semitones": 6.0}
    assert styles_of(fast)["styles"] == ["fast speech", "expressive pitch", "energetic"]
    whisper = normal | {"voiced_fraction": 0.1, "pitch_variation_semitones": 0.5}
    assert styles_of(whisper)["styles"] == ["whispering"]  # pitch rules dropped for whispers
    assert "not measured" in {c["result"] for c in styles_of({})["checks"]}
    assert control_for("preserve", "sad", ["fast speech"]) == ""
    assert control_for("auto", "sad", ["fast speech"]) == "sad, soft, speaking quickly"
    assert control_for("auto", "unknown", []) == ""
    assert control_for("custom", custom=" calm storytelling ") == "calm storytelling"
    assert director_delivery("fear", "horror") == "fearful, tense, hushed, whispering, fearful"
    assert director_delivery("neutral", "documentary") == "clear, professional narration"
    assert director_delivery("anger", "action") == "angry, forceful, urgent"  # a strong emotion is not diluted by genre
    assert director_delivery("neutral", "") == ""


def test_autoclone_speaker_and_language_helpers() -> None:
    from app.voiceclean import autoclone

    segs = [{"start": 0, "end": 5, "speaker": 0}, {"start": 6, "end": 10, "speaker": 1}, {"start": 11, "end": 11.5, "speaker": 0}]
    assert autoclone.needs_speaker(segs, None)[0]["speaker"] == 0
    assert autoclone.needs_speaker(segs, 1) is None
    assert autoclone.needs_speaker([{"start": 0, "end": 9, "speaker": 0}, {"start": 10, "end": 11, "speaker": 1}], None) is None  # 90 %
    assert autoclone.speaker_segments(segs, 1) == [{"start": 6, "end": 10}]
    assert autoclone.speaker_segments(segs, None) == [{"start": 0, "end": 5}]  # main speaker, < 1 s left out
    assert autoclone.language_of("km", "auto") == ("km", [])
    lang, notes = autoclone.language_of("fr", "auto")
    assert lang == "en" and "fr" in notes[0]
    assert autoclone.language_of("en", "km")[0] == "km"
    v = autoclone.validate({"duration": 2.0, "speech_seconds": 1.5, "peak_db": -3.0}, 0.41)
    assert v["ok"] and v["speaker_similarity"]["above_reference"]
    assert not autoclone.validate({"duration": 0.2, "speech_seconds": 0.0, "peak_db": 0.0}, None)["ok"]


# ------------------------------------------------------------------ provider rule
def test_voxcpm_control_text_never_sent_with_prompt_continuation(tmp_path: Path, settings, monkeypatch: pytest.MonkeyPatch) -> None:
    import httpx

    from app.providers import voxcpm

    ref = tmp_path / "ref.wav"
    ff("-f", "lavfi", "-i", "sine=f=200:d=1", str(ref))
    bodies: list[dict] = []

    class R:
        status_code = 200
        content = ref.read_bytes()
        headers = {"x-stats": "{}"}

        def json(self) -> dict:
            return {}

    def fake_post(url, json, timeout):  # noqa: ANN001, A002
        bodies.append(json)
        return R()

    monkeypatch.setattr(httpx, "post", fake_post)
    import dataclasses

    s = dataclasses.replace(settings, voxcpm_url="http://voxcpm.test:8100")
    for control in ("", "(sad, soft)"):
        try:
            voxcpm.synth_sentence(s, "Hello.", control=control, ref=ref, ref_text="the reference words", seed=len(bodies))
        except Exception:  # noqa: BLE001 - only the request body matters here
            pass
    assert bodies[0]["prompt_text"] == "the reference words" and bodies[0]["prompt_wav_b64"]
    assert bodies[1]["text"].startswith("(sad, soft)") and bodies[1]["prompt_text"] is None and bodies[1]["prompt_wav_b64"] is None
    assert bodies[1]["reference_wav_b64"]  # still cloned from the reference


# ------------------------------------------------------------------ the job, API and profile
@pytest.fixture()
def mocked(settings, monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    """Service + Whisper + VoxCPM2 stand-ins. Speech in the first half is speaker 0, the second half speaker 1."""
    monkeypatch.setenv("VOICECLEAN_URL", "http://voiceclean.test:8120")
    monkeypatch.setenv("VOXCPM_URL", "http://voxcpm.test:8100")
    monkeypatch.setenv("VOICE_REF_MAX_SECONDS", "12")
    from app import config
    from app.providers import transcribe as tr
    from app.providers import voxcpm
    from app.providers.tts import TTSResult
    from app.voiceclean import client as vcc
    from app.voiceclean import measure

    config.get_settings.cache_clear()
    s = config.get_settings()
    calls: list[str] = []
    state = {"half": 12.0, "synth": []}

    def fake_call(_s, route, body):  # noqa: ANN001
        calls.append(route)
        if route == "/vad":
            return {"segments": measure.inspect(s.data_dir / body["path"])["segments"], "seconds": 0.1, "device": "cpu"}
        if route == "/speakers":
            segs = [x | {"speaker": 0 if x["start"] < state["half"] else 1} for x in body["segments"]]
            return {"segments": segs, "speakers": len({x["speaker"] for x in segs}), "method": "ecapa"}
        if route == "/emotion":
            assert body["segments"] and body["model"] == "speechbrain-iemocap"
            return {"model": "speechbrain-iemocap", "info": {"labels": ["neutral", "angry", "happy", "sad"], "name": "IEMOCAP"},
                    "segments": [{**x, "scores": {"neutral": 0.1, "angry": 0.05, "happy": 0.05, "sad": 0.8}} for x in body["segments"]],
                    "seconds": 2.0, "device": "cpu"}
        if route == "/analyze":
            return {"f0_median_hz": 140.0, "onset_rate_per_s": 2.5, "voiced_fraction": 0.8, "pitch_variation_semitones": 3.0,
                    "high_low_energy_db": -15.0, "method": "librosa"}
        if route == "/similarity":
            return {"cosine": 0.52, "model": "ecapa"}
        raise AssertionError(route)

    def fake_transcribe(_s, audio, lang, progress=None, check=None):  # noqa: ANN001
        assert Path(audio).name == "reference-16k.wav"
        return {"language": "km", "segments": [{"start": 0, "end": 3, "text": "សួស្តី"}], "notes": [], "model": "km-ct2"}

    def fake_synth(_s, text, lang, dest, **k):  # noqa: ANN001, ANN003
        state["synth"].append({"text": text, "lang": lang, **{x: k.get(x) for x in ("emotion", "ref_text")}})
        speechlike(Path(dest), seconds=4.0)  # speech-like bursts and pauses (a steady tone has no measurable speech)
        return TTSResult(dest, 4.0, [])

    monkeypatch.setattr(vcc, "status", lambda _s, timeout=2.0: {"reachable": True})
    monkeypatch.setattr(vcc, "call", fake_call)
    monkeypatch.setattr(vcc, "unload", lambda _s: True)
    monkeypatch.setattr(tr, "transcribe", fake_transcribe)
    monkeypatch.setattr(voxcpm, "synthesize", fake_synth)
    monkeypatch.setattr(voxcpm, "unload", lambda _s: True)
    monkeypatch.setattr(voxcpm, "status", lambda _s, timeout=2.0: {"voxcpm": "2.0.3", "torch": "2.x", "device": "cpu"})
    speechlike(tmp_path / "two.wav", seconds=24)
    return {"calls": calls, "state": state, "file": tmp_path / "two.wav"}


def test_auto_clone_needs_consent_and_asks_for_the_speaker(client, run_jobs, mocked) -> None:
    a = upload(client, mocked["file"], license="own recording")
    r = client.post("/api/voice-cleaner/auto-clone", json={"asset_id": a["id"]})
    assert r.status_code == 422 and "permission" in r.text
    r = client.post("/api/voice-cleaner/auto-clone", json={"asset_id": a["id"], "consent": True, "consent_statement": CONSENT,
                                                           "delivery": "custom"})
    assert r.status_code == 422 and "custom delivery" in r.text
    st = client.get("/api/voice-cleaner/auto-clone/settings").json()
    assert st["require_consent"] and st["emotion_model"] == "speechbrain-iemocap" and st["preserve"]["identity"]
    r = client.post("/api/voice-cleaner/auto-clone", json={"asset_id": a["id"], "consent": True, "consent_statement": CONSENT})
    assert r.status_code == 201, r.text
    run_jobs()
    job = client.get(f"/api/jobs/{r.json()['id']}").json()
    assert job["status"] == "done", job
    res = job["result"]
    assert res["status"] == "needs_speaker" and [x["speaker"] for x in res["speakers"]] == [0, 1]
    assert not client.get("/api/voices/presets").json()  # nothing saved before the owner chooses
    assert not mocked["state"]["synth"]


def test_auto_clone_builds_a_saved_voice_profile(client, run_jobs, mocked) -> None:
    a = upload(client, mocked["file"], license="own recording")
    r = client.post("/api/voice-cleaner/auto-clone", json={"asset_id": a["id"], "consent": True, "consent_statement": CONSENT,
                                                           "speaker": 0, "name": "My voice"})
    run_jobs()
    job = client.get(f"/api/jobs/{r.json()['id']}").json()
    res = job["result"]
    assert job["status"] == "done" and res["status"] == "done", job
    assert res["language"] == "km" and res["emotion"] == "sad" and res["styles"] == ["slow speech"]
    assert res["delivery"] == "preserve" and res["validation"]["ok"], res["validation"] and res["validation"]["speaker_similarity"]["cosine"] == 0.52
    order = [c for c in mocked["calls"] if c in ("/emotion", "/analyze", "/similarity")]
    assert order == ["/emotion", "/analyze", "/similarity"]
    synth = mocked["state"]["synth"][0]
    assert synth["lang"] == "km" and synth["emotion"] == "" and synth["ref_text"] == "សួស្តី"  # preserve: prompt continuation
    p = client.get("/api/voices/presets").json()[0]
    assert p["id"] == res["preset_id"] and p["name"] == "My voice" and p["consent"] == CONSENT and p["cloned"]
    prof = p["profile"]
    assert prof["kind"] == "auto-clone" and prof["transcript"] == "សួស្តី" and prof["language"] == "km"
    assert prof["emotion"]["emotion"] == "sad" and any("Khmer" in n for n in prof["emotion"]["notes"])
    assert prof["acoustics"]["f0_median_hz"] == 140.0 and prof["model"]["versions"]["voxcpm"] == "2.0.3"
    assert prof["authorization"]["statement"] == CONSENT and prof["quality"]["ok"] and prof["preview"]["asset_id"]
    assert prof["cleaning"]["speaker"] == 0 and prof["reference"]["asset_id"] == p["ref_asset_id"]
    # delivery: auto uses the detected emotion/style; preserve none; a director line overrides
    from app import voices
    from app.repository import VoicePresetRepo

    s = mocked_settings()
    assert voices.resolve(s, provider="voxcpm", lang="km", preset_id=p["id"]).emotion == ""
    assert voices.resolve(s, provider="voxcpm", lang="km", preset_id=p["id"], delivery="auto").emotion == "sad, soft, speaking slowly"
    assert voices.resolve(s, provider="voxcpm", lang="km", preset_id=p["id"], emotion="angry, forceful").emotion == "angry, forceful"
    r = client.patch(f"/api/voices/presets/{p['id']}", json={"delivery": "custom", "emotion": "calm, warm storytelling"})
    assert r.status_code == 200 and r.json()["delivery"] == "custom" and r.json()["profile"]["kind"] == "auto-clone"
    assert voices.resolve(s, provider="voxcpm", lang="km", preset_id=p["id"]).emotion == "calm, warm storytelling"
    assert VoicePresetRepo(s).using_asset(p["ref_asset_id"])[0]["profile"]["kind"] == "auto-clone"


def mocked_settings():  # noqa: ANN201
    from app import config

    return config.get_settings()


def test_old_presets_keep_their_emotion(client, settings) -> None:
    """Presets made before voice profiles (empty profile, migration default 'preserve') behave as before."""
    from app import voices

    p = client.post("/api/voices/presets", json={"name": "Designed", "engine": "voxcpm", "design": "young woman",
                                                 "emotion": "cheerful"}).json()
    assert p["profile"] == {} and p["delivery"] == "preserve"
    spec = voices.resolve(settings, provider="voxcpm", lang="en", preset_id=p["id"])
    assert spec.emotion == "cheerful" and spec.design == "young woman"


# ------------------------------------------------------------------ AI Movie Director
def test_director_lines_use_the_saved_voice_with_scene_delivery(settings, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from app.moviestudio import scenerender
    from app.repository import VoicePresetRepo

    pr = VoicePresetRepo(settings).add({"name": "Dara", "engine": "voxcpm", "lang": "km", "profile": {"kind": "auto-clone"}})
    cast = {"dara": {"kind": "character", "name": "Dara", "voice": {"preset_id": pr["id"], "lang": "km"}},
            "narrator": {"kind": "narrator", "name": "Narrator", "voice": {"voice_id": "km-KH-SreymomNeural", "lang": "km"}}}
    scene = {"seq": 1, "mood": "tense", "narration": "The night was calm.",
             "dialogue": [{"character": "Dara", "line": "I am so scared of the dark."}, {"character": "Dara", "line": "Let us go."}]}
    parts, notes = scenerender.spoken_parts(scene, cast, "km", "horror")
    assert not notes and parts[0]["voice"] == "km-KH-SreymomNeural" and "preset" not in parts[0]
    assert parts[1]["preset"] == pr["id"] and parts[1]["delivery"].startswith("fearful")
    assert parts[2]["preset"] == pr["id"]  # the same voice in every line
    k1 = scenerender.scene_key({}, parts, (720, 1280), settings)
    k2 = scenerender.scene_key({}, [p | {"delivery": "calm"} if p.get("preset") else p for p in parts], (720, 1280), settings)
    assert k1 != k2  # a new delivery re-renders the scene
    edge_only = [{"text": "a", "voice": "v", "rate": 0, "pitch": 0}]
    assert scenerender.scene_key({}, edge_only, (720, 1280), settings) == scenerender.scene_key({}, edge_only, (720, 1280), settings)
    seen: list[dict] = []

    def fake_preview(s, spec, text, lang):  # noqa: ANN001
        seen.append({"engine": spec.engine, "emotion": spec.emotion, "text": text})
        out = tmp_path / f"l{len(seen)}.wav"
        ff("-f", "lavfi", "-i", "sine=f=200:d=1", str(out))
        return out

    monkeypatch.setattr("app.voices.preview", fake_preview)
    monkeypatch.setattr("app.providers.tts.preview", lambda s, text, lang, v, r, p: fake_preview(s, type("X", (), {"engine": "edge", "emotion": ""})(), text, lang))
    speech = scenerender._speech(settings, parts, "km")
    assert len(speech) == 3 and [x["engine"] for x in seen] == ["edge", "voxcpm", "voxcpm"]
    assert seen[1]["emotion"].startswith("fearful")


def test_character_voice_can_be_a_saved_voxcpm_voice(settings) -> None:
    from app.moviestudio import characters
    from app.repository import VoicePresetRepo

    edge = VoicePresetRepo(settings).add({"name": "Edge", "engine": "edge", "edge_voice": "en-US-AriaNeural"})
    vox = VoicePresetRepo(settings).add({"name": "Clone", "engine": "voxcpm", "ref_asset_id": None})
    ch = next(c for c in characters.sync(settings, "u1", "km") if c["kind"] == "narrator")
    with pytest.raises(ValueError):
        characters.update(settings, ch["id"], voice={"preset_id": edge["id"]})
    out = characters.update(settings, ch["id"], voice={"preset_id": vox["id"]})
    assert out["voice"]["preset_id"] == vox["id"]
    again = next(c for c in characters.sync(settings, "u1", "en") if c["kind"] == "narrator")  # language change keeps it
    assert again["voice"]["preset_id"] == vox["id"]
