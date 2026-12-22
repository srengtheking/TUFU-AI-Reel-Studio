"""Fast unit tests (no rendering)."""
from __future__ import annotations

import time

import pytest

from app.media import captions as cap
from app.validation import sniff

KHMER = "សួស្តីពិភពលោក ការអប់រំគឺជាគន្លឹះនៃអនាគត។ ស្ត្រីខ្មែរមានភាពក្លាហាន។"


def test_clusters_keep_khmer_coeng_and_vowels_together():
    cl = cap.clusters("ស្ត្រី")
    # ស + ្ត + ្រ + ី must stay as a single cluster
    assert cl == ["ស្ត្រី"]
    for c in cap.clusters(KHMER):
        assert not c.startswith("្"), "cluster must not start with COENG"
        assert not c.endswith("្"), "cluster must not end with COENG"


@pytest.mark.parametrize("width", [5, 8, 12, 20])
def test_wrap_khmer_never_splits_clusters(width):
    lines = cap.wrap(KHMER, width)
    assert "".join(lines).replace(" ", "") == KHMER.replace(" ", "")
    for ln in lines:
        assert cap.display_len(ln) <= width
        assert not ln.startswith("្") and ln[0] not in "ាិីឹេំ"


def test_wrap_english_on_spaces():
    lines = cap.wrap("The quick brown fox jumps over the lazy dog again and again", 16)
    assert all(len(ln) <= 16 for ln in lines)
    assert " ".join(lines) == "The quick brown fox jumps over the lazy dog again and again"


def test_sentence_split_khmer_and_english():
    assert cap.split_sentences("Hello there. How are you? Fine!") == ["Hello there.", "How are you?", "Fine!"]
    parts = cap.split_sentences(KHMER)
    assert len(parts) == 2 and parts[0].endswith("។")


def test_chunk_cues_cover_span():
    cues = cap.chunk_cues("one two three four five six seven eight nine ten", 2.0, 6.0, 10)
    assert cues[0].start == 2.0 and cues[-1].end == 6.0
    assert all(a.end <= b.start + 1e-6 for a, b in zip(cues, cues[1:]))


def test_srt_vtt_roundtrip():
    cues = [cap.Cue(0.0, 1.5, "Hello"), cap.Cue(1.5, 3.25, "សួស្តី\nline two")]
    for text in (cap.to_srt(cues), cap.to_vtt(cues)):
        back = cap.parse_subtitles(text)
        assert [(c.start, c.end, c.text) for c in back] == [(c.start, c.end, c.text) for c in cues]


def test_ass_escapes_braces_and_newlines():
    ass = cap.to_ass([cap.Cue(0, 1, "a {b}\nc")], (1080, 1920), font="Noto Sans Khmer", font_size=60)
    assert "PlayResX: 1080" in ass and "a (b)\\Nc" in ass


def test_sniff_signatures():
    assert sniff(b"\xff\xd8\xff\xe0" + b"0" * 20) == ("image", "jpeg")
    assert sniff(b"\x89PNG\r\n\x1a\n" + b"0" * 20) == ("image", "png")
    assert sniff(b"RIFF1234WEBP" + b"0" * 20) == ("image", "webp")
    assert sniff(b"RIFF1234WAVE" + b"0" * 20) == ("audio", "wav")
    assert sniff(b"\x00\x00\x00\x18ftypisom" + b"0" * 20) == ("container", "mp4")
    assert sniff(b"ID3\x04" + b"0" * 20) == ("audio", "mp3")
    assert sniff(b"MZ\x90\x00" + b"0" * 20) is None
    assert sniff(b"<html>" + b"0" * 20) is None


def test_job_queue_claim_cancel_retry_recover(settings):
    from app.repository import JobRepo

    repo = JobRepo(settings)
    a = repo.create("story", {"x": 1}, title="A")
    time.sleep(0.01)
    b = repo.create("story", {"x": 2}, title="B")
    first = repo.claim_next("w1")
    assert first["id"] == a["id"] and first["status"] == "running" and first["attempts"] == 1
    second = repo.claim_next("w2")
    assert second["id"] == b["id"]
    assert repo.claim_next("w3") is None  # nothing left: no duplicate claims
    # cancellation of running job sets flag; of queued job cancels immediately
    repo.request_cancel(a["id"])
    assert repo.is_cancel_requested(a["id"])
    c = repo.create("story", {}, title="C")
    assert repo.request_cancel(c["id"])["status"] == "cancelled"
    assert repo.retry(c["id"])["status"] == "queued"
    # stale running job b is re-queued (attempts 1 < max 2), then failed after max attempts
    repo.recover_stale(-1)
    assert repo.get(b["id"])["status"] == "queued"
    assert repo.get(a["id"])["status"] == "cancelled"
    repo.claim_next("w4")  # c (older) or b
    repo.claim_next("w4")
    repo.recover_stale(-1)
    assert repo.get(b["id"])["status"] == "failed"


def test_concurrent_claims_are_unique(settings):
    import threading

    from app.repository import JobRepo

    repo = JobRepo(settings)
    ids = {repo.create("story", {})["id"] for _ in range(15)}
    got: list[str] = []
    lock = threading.Lock()

    def worker(n: int) -> None:
        r = JobRepo(settings)
        while (j := r.claim_next(f"w{n}")) is not None:
            with lock:
                got.append(j["id"])

    ts = [threading.Thread(target=worker, args=(i,)) for i in range(5)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert sorted(got) == sorted(ids) and len(got) == len(set(got))


def test_storyboard_from_script_khmer(settings):
    from app.providers import script
    from app.schemas import StoryboardRequest

    sb = script.generate(settings, StoryboardRequest(topic=KHMER, lang="km", seconds=20, provider="manual"))
    assert sb.lang == "km" and sb.scenes
    assert "".join(s.narration for s in sb.scenes).replace(" ", "") == KHMER.replace(" ", "")
    assert sb.total_duration >= 10


def test_template_storyboard_offline(settings):
    from app.providers import script
    from app.schemas import StoryboardRequest

    sb = script.generate(settings, StoryboardRequest(topic="healthy sleep", lang="en", seconds=24, provider="template"))
    assert sb.source == "template" and len(sb.scenes) >= 2
    assert all(s.template for s in sb.scenes)


def test_ollama_unavailable_is_clear_error(settings):
    from app.providers import ProviderError, script
    from app.schemas import StoryboardRequest

    with pytest.raises(ProviderError, match="not reachable"):
        script.generate(settings, StoryboardRequest(topic="x", provider="ollama"))


def test_ollama_malformed_and_valid_json(settings, monkeypatch):
    from app.providers import ProviderError, ollama, script

    monkeypatch.setattr(ollama, "status", lambda s, max_age=0: {"reachable": True, "model_available": True})

    class R:
        status_code = 200

        def __init__(self, content):
            self.content = content

        def raise_for_status(self):
            pass

        def json(self):
            return {"message": {"content": self.content}}

    monkeypatch.setattr(ollama.httpx, "post", lambda *a, **k: R("sorry, no json here"))
    with pytest.raises(ProviderError, match="malformed"):
        script.from_ollama(settings, "cats", "en", 20, [])
    good = '{"title":"Cats","scenes":[{"narration":"Cats sleep a lot.","visual_prompt":"cat","duration":5},{"narration":"Follow for more.","visual_prompt":"cat","duration":"bad"}]}'
    monkeypatch.setattr(ollama.httpx, "post", lambda *a, **k: R("Here you go: " + good))
    sb = script.from_ollama(settings, "cats", "en", 20, [])
    assert sb.source == "ollama" and len(sb.scenes) == 2 and sb.title == "Cats"
    assert sb.warnings == []
    km = '{"title":"ឆ្មា","scenes":[{"narration":"ឆ្មាដេកច្រើន។","visual_prompt":"cat","duration":5},{"narration":"Follow us","visual_prompt":"cat","duration":5}]}'
    monkeypatch.setattr(ollama.httpx, "post", lambda *a, **k: R(km))
    sb = script.from_ollama(settings, "ឆ្មា", "km", 20, [])
    assert any("Scene(s) 2" in w for w in sb.warnings)
    assert any("Read and edit" in w for w in sb.warnings)


def test_khmer_cleanup_and_ollama_retry(settings, monkeypatch):
    import json as _json

    from app.providers import ollama, script

    assert script.foreign_letters("ធ្វើម្ហូបខ្លួនឯង! 100 រៀល") == ""
    assert "T" in script.foreign_letters("មិនត្រូវThrow Away")
    monkeypatch.setattr(ollama, "status", lambda s, max_age=0: {"reachable": True, "model_available": True})
    calls = []

    class R:
        def __init__(self, content, code=200):
            self.content, self.status_code = content, code

        def raise_for_status(self):
            if self.status_code >= 400:
                raise ollama.httpx.HTTPStatusError("boom", request=None, response=None)  # type: ignore[arg-type]

        def json(self):
            return {"message": {"content": self.content}}

    sb_json = _json.dumps({"title": "សន្សំ", "scenes": [
        {"narration": "ធ្វើម្ហូបខ្លួនឯង។", "visual_prompt": "cooking", "duration": 5},
        {"narration": "កុំ Throw Away វត្ថុចាស់។", "visual_prompt": "old things", "duration": 5},
    ]}, ensure_ascii=False)
    fix_json = _json.dumps({"lines": ["កុំបោះចោលវត្ថុចាស់។"]}, ensure_ascii=False)
    replies = [R("", 500), R(sb_json), R(fix_json)]

    def post(*a, **k):
        calls.append(k["json"]["options"]["temperature"])
        return replies.pop(0)

    monkeypatch.setattr(ollama.httpx, "post", post)
    sb = script.from_ollama(settings, "សន្សំលុយ", "km", 20, [])
    assert len(calls) == 3 and calls[1] > calls[0]  # 500 -> one retry at a different temperature
    assert sb.scenes[1].narration == "កុំបោះចោលវត្ថុចាស់។"
    assert any("rewritten in Khmer" in w for w in sb.warnings)
    assert not any("still contain" in w for w in sb.warnings)


def test_highlight_scoring_prefers_loud_section():
    from app.media.long import candidates

    energy = [-40.0] * 30 + [-10.0] * 30 + [-40.0] * 30
    cands = candidates(90, 20, energy, [30.0, 60.0], [], "en", 3)
    assert cands and 28 <= cands[0]["start"] <= 42
    assert all(cands[i]["score"] >= cands[i + 1]["score"] for i in range(len(cands) - 1))


def test_piecewise_crop_expression():
    from app.media.long import piecewise_expr

    e = piecewise_expr([(0, 0.2), (1, 0.8)], max_x=1000, src_w=2000, out_w=500)
    assert e.startswith("if(lt(t,1.00),150+(1000)") or "if(lt(t,1.00)" in e


def test_khmer_ratio_flags_romanized_transcripts():
    from app.providers.transcribe import khmer_ratio

    assert khmer_ratio("សូមស្វាគមន៍មកកាន់កម្មវិធី") > 0.95
    assert khmer_ratio("Somswa kum mokkan kambithi") == 0.0
    assert khmer_ratio("") == 0.0


def test_whisper_model_found_in_hf_cache_layout(settings, monkeypatch):
    from app.providers import transcribe

    snap = settings.models_dir / "models--Systran--faster-whisper-base" / "snapshots" / "abc"
    snap.mkdir(parents=True)
    (snap / "model.bin").write_bytes(b"x")
    import dataclasses

    assert transcribe._local_model_dir(dataclasses.replace(settings, whisper_model="base")) == snap


def test_edge_tts_retries_transient_failures(settings, monkeypatch, tmp_path):
    import subprocess

    from app.providers import tts

    calls = {"n": 0}

    async def flaky(text, voice, rate, path, pitch=0):
        calls["n"] += 1
        if calls["n"] < 3:
            raise ConnectionError("closed before audio")
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "sine=d=1", str(path)], check=True)
        return [(0.0, 1.0, text)]

    monkeypatch.setattr(tts, "_edge", flaky)
    monkeypatch.setattr(tts, "TTS_BACKOFF", 0.01)
    res = tts.synthesize(settings, "hello", "en", "", 0, tmp_path / "v.mp3")
    assert calls["n"] == 3 and res.duration > 0.5
    calls["n"] = -100  # always failing
    with pytest.raises(tts.ProviderError, match="after 6 attempts"):
        tts.synthesize(settings, "hello", "en", "", 0, tmp_path / "w.mp3")


def test_word_timed_cues_and_exact_karaoke():
    from app.media import captions as cap

    text = "Cook at home and save money every week. Then relax!"
    raw = [(0.1, 0.36, "Cook"), (0.38, 0.45, "at"), (0.46, 0.74, "home"), (0.75, 0.86, "and"), (0.88, 1.14, "save"),
           (1.15, 1.46, "money"), (1.48, 1.78, "every"), (1.79, 2.23, "week"), (2.6, 2.9, "Then"), (2.95, 3.3, "relax")]
    words = cap.align_words(text, raw)
    assert words[7][2] == "week." and words[-1][2] == "relax!"  # punctuation recovered from the source text
    cues = cap.cues_from_words(words, 16, 5.0)
    assert cues[0].start == 0.1 and all(len(c.text.split("\n")) <= 2 for c in cues)
    assert not any("week." in c.text and "Then" in c.text for c in cues), "never crosses a sentence end"
    assert all(a.end <= b.start + 1e-6 for a, b in zip(cues, cues[1:]))
    k = cap.animate(cues[0], "karaoke", (0, 0), 60)
    assert k.startswith(r"{\kf28}Cook") and r"\N" in k
    # Khmer phrases (Edge gives phrase boundaries): text and shaping units preserved
    km = "ធ្វើម្ហូបនៅផ្ទះ ហើយសន្សំលុយរៀងរាល់សប្តាហ៍។"
    kw = cap.align_words(km, [(0.1, 1.11, "ធ្វើម្ហូបនៅផ្ទះ"), (1.14, 2.91, "ហើយសន្សំលុយរៀងរាល់សប្តាហ៍។")])
    kc = cap.cues_from_words(kw, 14, 4.0)
    kk = cap.animate(kc[0], "karaoke", (0, 0), 60)
    assert "ធ្វើម្ហូបនៅផ្ទះ" in kk and kk.count(r"\kf") == 2
    # service normalised "3" -> "three": alignment refuses, callers fall back
    assert cap.align_words("I have 3 cats.", [(0, 0.2, "I"), (0.2, 0.4, "have"), (0.4, 0.6, "three"), (0.6, 0.9, "cats")]) is None


def test_khmer_audio_routes_to_khmer_whisper_model(settings, monkeypatch, tmp_path):
    import sys
    import types
    import wave

    from app import config
    from app.providers import transcribe

    loaded = []
    calls = []

    class Seg:
        def __init__(self, a, b, t):
            self.start, self.end, self.text = a, b, t

    class FakeModel:
        def __init__(self, src, **kw):
            self.src = src
            loaded.append(src)

        def transcribe(self, samples, language=None, **kw):
            calls.append((self.src, kw.get("chunk_length")))
            info = types.SimpleNamespace(language="km", duration=2.0)
            text = "សួស្តី ពិភពលោក" if "khmer" in self.src else "Suosdei piphup lok"
            return iter([Seg(0.0, 2.0, text)]), info

    monkeypatch.setitem(sys.modules, "faster_whisper", types.SimpleNamespace(WhisperModel=FakeModel))
    monkeypatch.setattr(transcribe, "_model_cache", {})
    monkeypatch.setattr(transcribe, "_speech_spans", lambda samples: [(0.0, 1.0)])
    wav = tmp_path / "a.wav"
    with wave.open(str(wav), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\x00\x00" * 16000)
    for k, v in {"WHISPER_MODEL": "base", "WHISPER_ALLOW_DOWNLOAD": "true"}.items():
        monkeypatch.setenv(k, v)
    config.get_settings.cache_clear()
    r = transcribe.transcribe(config.get_settings(), wav, None)
    assert r["notes"] and "romanized" in r["notes"][0]  # general model only -> warning
    monkeypatch.setenv("WHISPER_MODEL_KM", "someone/whisper-small-khmer-ct2")
    config.get_settings.cache_clear()
    r = transcribe.transcribe(config.get_settings(), wav, None)
    # word spaces between Khmer letters become zero-width spaces; a review note is shown
    assert r["segments"][0]["text"] == "សួស្តី​ពិភពលោក"
    assert len(r["notes"]) == 1 and "review" in r["notes"][0]
    assert r["model"] == "someone/whisper-small-khmer-ct2" and loaded[-1] == "someone/whisper-small-khmer-ct2"
    assert calls[-1] == ("someone/whisper-small-khmer-ct2", 6)  # short windows for the Khmer model
    calls.clear()
    transcribe.transcribe(config.get_settings(), wav, "km")  # Khmer chosen: general model not used
    assert [c[0] for c in calls] == ["someone/whisper-small-khmer-ct2"]
    assert transcribe.khmer_unspace("Hello world ក ខ�") == "Hello world ក​ខ"


def test_khmer_windows_are_cut_in_pauses():
    import numpy as np

    from app.providers.transcribe import khmer_windows

    x = np.ones(16000 * 14, dtype="float32") * 0.3
    x[int(4.5 * 16000): int(4.8 * 16000)] = 0.001  # a short pause inside a long stretch of speech
    got = khmer_windows(x, [(0.5, 9.0), (9.3, 10.0), (12.5, 13.5)], 6.0)
    assert abs(got[0][1] - 4.65) < 0.12 and got[0][0] == 0.5  # cut in the pause, not after exactly 6 s
    assert got[1][0] == got[0][1] and got[1][1] == 10.0  # the short piece after a 0.3 s gap is joined
    assert got[2] == (12.5, 13.5)  # a real pause stays outside
    assert all(b - a <= 6.0 for a, b in got) and khmer_windows(x, [], 6.0) == []


def test_looping_khmer_window_is_decoded_again_in_smaller_pieces(monkeypatch):
    import types

    import numpy as np

    from app.providers import transcribe

    asked = []

    class Model:
        def transcribe(self, y, **kw):
            assert kw["condition_on_previous_text"] is False
            asked.append(round(len(y) / 16000, 1))
            long = len(y) > 4 * 16000
            return [types.SimpleNamespace(text="រ រ រ រ រ រ រ រ" if long else "ទន្លេ")], None

    monkeypatch.setattr(transcribe, "_speech_spans", lambda samples: [(0.0, 5.0)])
    got = list(transcribe._khmer_segments(Model(), np.zeros(5 * 16000, dtype="float32"), 6))
    assert asked[0] == 5.0 and len(asked) > 2 and max(asked[1:]) <= 3.0 and {g.text for g in got} == {"ទន្លេ"}
    assert got[0].start == 0.0 and got[-1].end == 5.0 and got[0].end == got[1].start


def test_realign_corrected_khmer_script_to_whisper_timing():
    from app.media.captions import realign_text

    km = ("សូមស្វាគមន៍មកកាន់កម្មវិធីធ្វើម្ហូបប្រចាំសប្តាហ៍របស់យើង។ ថ្ងៃនេះយើងនឹងធ្វើស៊ុបបន្លែងាយៗ។ ជាដំបូង ហាន់ខ្ទឹមបារាំងពីរ "
          "និងការ៉ុតបី។ ហេតុអ្វីបានជារឿងនេះសំខាន់? ព្រោះដុំតូចៗឆ្អិនលឿន ហើយមានរសជាតិផ្អែមជាង។ "
          "នេះគឺជាអាថ៌កំបាំងដែលមនុស្សភាគច្រើនមិនដឹង៖ ដាក់ទឹកក្រូចឆ្មាមួយស្លាបព្រានៅចុងក្រោយ។ ចុងក្រោយ "
          "សូមញ៉ាំវាក្តៅៗជាមួយនំបុ័ងស្រស់។ អរគុណសម្រាប់ការទស្សនា។")
    # timing of the (romanised) Whisper base segments measured on the real 23 s test clip
    cues = realign_text([(0.0, 10.0), (10.0, 23.0)], km)
    assert cues[0].text.endswith("សំខាន់?") and cues[1].text.startswith("ព្រោះដុំតូចៗ")
    assert "".join(c.text for c in cues).replace(" ", "") == km.replace(" ", "")
    assert realign_text([(0, 1), (1, 2), (2, 3)], "one")[0].text == "one"


def test_khmer_scripts_use_khmer_model_when_installed(settings, monkeypatch):
    from dataclasses import replace

    from app.providers import ollama, script

    s = replace(settings, ollama_model="qwen2.5:3b", ollama_model_km="gemma3:4b")

    class R:
        def __init__(self, names):
            self.names = names

        def raise_for_status(self):
            pass

        def json(self):
            return {"models": [{"name": n} for n in self.names]}

    monkeypatch.setattr(ollama, "_status_cache", {})
    monkeypatch.setattr(ollama.httpx, "get", lambda *a, **k: R(["qwen2.5:3b"]))
    assert script.khmer_settings(s).ollama_model == "qwen2.5:3b"  # not installed -> unchanged
    st = ollama.status(s, max_age=0)
    assert st["model_available"] and not st["model_km_available"]
    monkeypatch.setattr(ollama.httpx, "get", lambda *a, **k: R(["qwen2.5:3b", "gemma3:4b"]))
    ollama.status(s, max_age=0)
    assert script.khmer_settings(s).ollama_model == "gemma3:4b"


def test_khmer_model_falls_back_to_gpu_ollama_when_main_lacks_it(settings, monkeypatch):
    from dataclasses import replace

    from app.assistant.common import llm_settings
    from app.providers import ollama, script

    main, gpu = "http://ollama:11434", "http://host.docker.internal:11434"
    s = replace(settings, ollama_url=main, ollama_model="qwen2.5:3b", ollama_model_km="gemma3:4b", ollama_gpu_url=gpu)
    tags = {main: ["qwen2.5:3b"], gpu: ["gemma3:4b"]}

    class R:
        def __init__(self, names):
            self.names = names

        def raise_for_status(self):
            pass

        def json(self):
            return {"models": [{"name": n} for n in self.names]}

    monkeypatch.setattr(ollama, "_status_cache", {})
    monkeypatch.setattr(ollama.httpx, "get", lambda url, **k: R(tags[url.removesuffix("/api/tags")]))
    km = script.khmer_settings(s)
    assert (km.ollama_model, km.ollama_url) == ("gemma3:4b", gpu)
    assert llm_settings(s, "km").ollama_url == gpu and llm_settings(s, "en") is s  # English stays on the main Ollama
    assert ollama.gpu_status(s)["reachable"] and ollama.status(s)["url"] == main  # per-URL cache keeps both
    tags[main] = ["qwen2.5:3b", "gemma3:4b"]
    ollama._status_cache.clear()
    assert script.khmer_settings(s).ollama_url == main  # installed on the main Ollama -> no detour
    tags[main], tags[gpu] = ["qwen2.5:3b"], ["llama3"]
    ollama._status_cache.clear()
    assert script.khmer_settings(s) == replace(s, text_khmer=True)  # nowhere -> the models stay unchanged
    for off in ("off", "false", main):
        assert ollama.gpu_url(replace(s, ollama_gpu_url=off)) == ""
    assert ollama.gpu_url(replace(s, ollama_gpu_url="auto")) == ("" if not __import__("os").path.exists("/.dockerenv") else gpu)


def test_khmer_wrap_prefers_break_before_joining_word():
    from app.media.captions import clusters, wrap

    t = "ការផឹកទឹកគ្រប់គ្រាន់អាចធ្វើឲ្យរាង្គឌីសើមល្អនិងបង្កើនមុខងាររំលាយអាហារ"
    lines = wrap(t, 22)
    assert lines[1].startswith("និង") and "".join(lines) == t
    # no joining word nearby: falls back to a cluster boundary, never splitting a cluster
    plain = "សួស្តី" * 10
    assert all(len(clusters(x)) <= 8 for x in wrap(plain, 8)) and "".join(wrap(plain, 8)) == plain


def test_edge_request_that_hangs_is_given_up_early(settings, tmp_path, monkeypatch):
    import asyncio

    from app.providers import tts

    limits = []

    async def hangs(work, limit):
        work.close()
        limits.append(limit)
        raise TimeoutError

    monkeypatch.setattr(asyncio, "wait_for", hangs)
    monkeypatch.setattr(tts, "TTS_BACKOFF", 0.0)
    with pytest.raises(tts.ProviderError, match="after 6 attempts"):
        tts.synthesize(settings, "ទេ!", "km", "", 0, tmp_path / "v.mp3")
    assert len(limits) == 6 and max(limits) < 20
