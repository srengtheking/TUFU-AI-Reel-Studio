"""Khmer/English quality tools: dictionary, pronunciation mapping, proofreading, caption timing, review gate."""

from __future__ import annotations

from app import lexicon, textcheck
from tests.test_rights import _job, _mp4


def _clip(tmp_path):
    p = tmp_path / "a.mp4"
    _mp4(p, "testsrc")
    return p


def test_dictionary_crud_csv_and_correction(client, settings):
    r = client.post("/api/lexicon", json={"lang": "km", "term": "អង្គរវត្ត", "variants": ["អង្គរវត", "អង្គវត្ត"], "kind": "place"})
    assert r.status_code == 201
    eid = r.json()["id"]
    assert client.post("/api/lexicon", json={"lang": "km", "term": "អង្គរវត្ត"}).status_code == 400  # duplicate
    assert client.post("/api/lexicon", json={"lang": "km", "term": "x", "variants": ["x"]}).status_code == 400
    client.post("/api/lexicon", json={"lang": "en", "term": "Siem Reap", "spoken": "See-em Ree-up", "variants": ["Siem Riep"], "kind": "place"})
    assert lexicon.correct_for(settings, "ទៅអង្គរវត ថ្ងៃនេះ", "km")[0] == "ទៅអង្គរវត្ត ថ្ងៃនេះ"
    assert lexicon.correct_for(settings, "ទៅអង្គរវត្ត ថ្ងៃនេះ", "km")[1] == []  # wrong form is a prefix of the right one
    txt, hits = lexicon.correct_for(settings, "We flew to siem riep, not Siem Riepa.", "en")
    assert txt == "We flew to Siem Reap, not Siem Riepa." and len(hits) == 1  # whole words only
    # CSV round trip (formula-safe) and dry-run import
    csv_text = client.get("/api/lexicon/export.csv").text
    assert "Siem Reap" in csv_text and "អង្គរវត្ត" in csv_text
    imp = "lang,term,spoken,variants,kind,note\nen,=cmd,,,vocab,\nen,Tonle Sap,Ton-lay Sap,Tonle Sab|Tonlesap,place,lake\nxx,bad,,,vocab,\n"
    d = client.post("/api/lexicon/import", files={"file": ("d.csv", imp.encode(), "text/csv")}).json()
    assert d["dry_run"] and d["added"] == 2 and len(d["errors"]) == 1
    assert not any(e["term"] == "Tonle Sap" for e in client.get("/api/lexicon?lang=en").json())
    client.post("/api/lexicon/import?dry_run=false", files={"file": ("d.csv", imp.encode(), "text/csv")})
    assert any(e["term"] == "Tonle Sap" and e["variants"] == ["Tonle Sab", "Tonlesap"] for e in client.get("/api/lexicon?lang=en").json())
    r = client.put(f"/api/lexicon/{eid}", json={"lang": "km", "term": "អង្គរវត្ត", "spoken": "អង់គ្រវត្ត", "kind": "place"})
    assert r.json()["spoken"] == "អង់គ្រវត្ត" and r.json()["variants"] == []
    assert client.delete(f"/api/lexicon/{eid}").status_code == 200
    assert client.delete(f"/api/lexicon/{eid}").status_code == 404
    assert "whisper" not in lexicon.whisper_prompt(settings, "en") and "Siem Reap" in lexicon.whisper_prompt(settings, "en")


def test_pronunciation_applied_to_tts_and_mapped_back(client, settings, monkeypatch, tmp_path):
    from app import voices
    from app.providers import tts

    client.post("/api/lexicon", json={"lang": "en", "term": "Siem Reap", "spoken": "See-em Ree-up", "kind": "place"})
    client.post("/api/lexicon", json={"lang": "en", "term": "TUFU", "spoken": "too foo", "kind": "brand"})
    seen = {}

    def fake(settings_, spec, text, lang, path, check=None, whole=False):
        seen["text"] = text
        words, t = [], 0.0
        for w in text.split():
            words.append((t, t + 0.4, w))
            t += 0.5
        return tts.TTSResult(path, t, [(0.0, t, text)], words)

    monkeypatch.setattr(voices, "_narrate", fake)
    res = voices.narrate(settings, voices.VoiceSpec("edge", "en-US-AriaNeural", 0), "TUFU visits Siem Reap.", "en", tmp_path / "v")
    assert seen["text"] == "too foo visits See-em Ree-up."
    assert [w[2] for w in res.words] == ["TUFU", "visits", "Siem Reap."]
    assert res.words[0][:2] == (0.0, 0.9) and res.sentences[0][2] == "TUFU visits Siem Reap."
    assert client.post("/api/lexicon/spoken", json={"text": "Siem Reap", "lang": "en"}).json()["text"] == "See-em Ree-up"


def test_proofread_khmer_and_english(client, settings):
    r = textcheck.proofread("ខ្ញុំំ ទៅ ទៅ សាលាំា.", "km")
    kinds = {i["kind"] for i in r["issues"]}
    assert {"double_sign", "order", "punct"} <= kinds
    assert "ំំ" not in r["corrected"] and r["corrected"].endswith("ាំ។") and r["counts"]["error"] >= 2
    assert any(i["kind"] == "coeng" for i in textcheck.proofread("ក្ ", "km")["issues"])
    assert any(i["kind"] == "broken" for i in textcheck.proofread("ក�ខ", "km")["issues"])
    # live gemma3:4b slips (2026-12-11): Korean inside a Khmer word is an error, Latin words only a warning (names)
    mixed = textcheck.proofread("ភ្លៀងរហ강យ៉ាង ព្យុះ menjelang bencana។ José មកដល់។", "km")["issues"]
    assert [(i["kind"], i["text"], i["severity"]) for i in mixed if i["kind"] in ("script", "latin")] == [
        ("script", "강", "error"), ("latin", "menjelang bencana", "warn"), ("latin", "José", "warn")]
    assert not [i for i in textcheck.proofread("ខ្ញុំទៅសាលា ១២ ថ្ងៃ។", "km")["issues"] if i["kind"] in ("script", "latin")]
    # live agent script (2026-12-16) and a common typing error: the subscript belongs before the vowel; two marks never share a letter
    late = textcheck.proofread("បរិសា្ថនថ្មី", "km")
    assert late["corrected"] == "បរិស្ថានថ្មី" and late["counts"]["error"] == 1
    assert [i["kind"] for i in textcheck.proofread("ស្ថាបត៌៍អង្គរវត្ត", "km")["issues"]] == ["marks"]
    assert textcheck.proofread("ធម៌ ទូរស័ព្ទ ប្រយោជន៍ ស្ត្រី កម្ពុជា", "km")["counts"]["error"] == 0
    e = textcheck.proofread("This is is a test .  the end", "en")
    assert e["corrected"].startswith("This is a test.") and any(i["kind"] == "case" and i["fix"] is None for i in e["issues"])
    client.post("/api/lexicon", json={"lang": "en", "term": "Angkor", "variants": ["Ankor"]})
    d = client.post("/api/proofread", json={"text": "Ankor at dawn.", "lang": "en"}).json()
    assert d["corrected"] == "Angkor at dawn." and d["ai"] is None


def test_fix_timing():
    out = textcheck.fix_timing([{"start": 0, "end": 0.3, "text": "Hello there friends"}, {"start": 0.2, "end": 4, "text": "Second"},
                                {"start": 3.5, "end": 3.5, "text": ""}, {"start": 9, "end": 12, "text": "late"},
                                {"start": 11, "end": 12, "text": "after end"}], duration=10)
    cues = out["cues"]
    assert len(cues) == 3 and cues[0]["end"] <= cues[1]["start"] and cues[0]["end"] - cues[0]["start"] >= 0.9
    assert cues[-1]["end"] <= 10 and not out["warnings"]
    fast = textcheck.fix_timing([{"start": 0, "end": 0.5, "text": "x" * 60}, {"start": 0.5, "end": 3, "text": "y" * 50}])
    assert any("Too fast" in w["what"] for w in fast["warnings"])
    touching = [{"start": 0.1, "end": 1.75, "text": "សូមស្វាគមន៍មកកាន់ TUFU។"}, {"start": 1.75, "end": 5.35, "text": "ថ្ងៃនេះយើងទៅទស្សនាប្រាសាទ"}]
    assert textcheck.fix_timing(touching, 11.2)["changes"] == []  # back-to-back cues measured on a real Khmer render are fine
    shifted = textcheck.fix_timing([{"start": 1, "end": 2, "text": "a b"}], offset=-0.5)["cues"][0]
    assert shifted["start"] == 0.5


def test_khmer_review_gates_publishing_and_caption_edits(client, settings, tmp_path):
    from app.assistant import rights

    jid = _job(settings, _clip(tmp_path), params={"mode": "text", "lang": "km"})
    srt = settings.jobs_dir / jid / "out" / "reel.srt"
    srt.write_text("1\n00:00:00,000 --> 00:00:01,500\nអង្គរវត\n\n2\n00:00:01,000 --> 00:00:03,000\nសួស្តី\n", encoding="utf-8")
    block = rights.blockers(settings, jid, "reel.mp4")
    assert any("Khmer text not yet checked" in b for b in block)
    assert rights.blockers(settings, jid, "reel.mp4", include_review=False) == []
    assert client.get("/api/assistant/export.zip", params={"job_id": jid, "file": "reel.mp4"}).status_code == 400
    vids = client.get("/api/language/reviews").json()["videos"]
    assert any(v["job_id"] == jid and v["review"]["status"] == "needs_review" for v in vids)
    client.post("/api/lexicon", json={"lang": "km", "term": "អង្គរវត្ត", "variants": ["អង្គរវត"]})
    d = client.get("/api/language/captions", params={"job_id": jid, "file": "reel.mp4"}).json()
    assert len(d["cues"]) == 2 and any(i["kind"] == "dictionary" and i["index"] == 0 for i in d["issues"])
    assert d["review"]["required"] is True and d["duration"] > 3
    r = client.post("/api/language/review", json={"job_id": jid, "file": "reel.mp4", "status": "approved"}).json()
    assert r["status"] == "approved" and rights.blockers(settings, jid, "reel.mp4") == []
    fixed = client.post("/api/captions/fix-timing", json={"cues": d["cues"], "duration": d["duration"]}).json()["cues"]
    fixed[0]["text"] = "អង្គរវត្ត"
    saved = client.put("/api/language/captions", json={"job_id": jid, "file": "reel.mp4", "cues": fixed}).json()
    assert saved["edited"] and saved["cues"][0]["text"] == "អង្គរវត្ត" and saved["cues"][0]["end"] <= saved["cues"][1]["start"]
    assert (srt.parent / "reel.orig.srt").read_text(encoding="utf-8").count("អង្គរវត\n") == 1 and (srt.parent / "reel.vtt").is_file()
    assert saved["review"]["status"] == "changed"  # edits after the check need a new check
    assert any("captions changed" in b for b in rights.blockers(settings, jid, "reel.mp4"))
    client.post("/api/language/review", json={"job_id": jid, "file": "reel.mp4", "status": "approved"})
    assert client.get("/api/assistant/export.zip", params={"job_id": jid, "file": "reel.mp4"}).status_code == 200
    assert client.put("/api/language/captions", json={"job_id": jid, "file": "../x.mp4", "cues": fixed}).status_code == 422
    bad = client.put("/api/language/captions", json={"job_id": jid, "file": "reel.mp4", "cues": [{"start": 2, "end": 1, "text": "x"}]})
    assert bad.status_code == 400
    # English videos and REQUIRE_KHMER_REVIEW=false are not gated
    en = _job(settings, _clip(tmp_path))
    assert rights.blockers(settings, en, "reel.mp4") == []
    import dataclasses

    off = dataclasses.replace(settings, require_khmer_review=False)
    assert rights.blockers(off, jid2 := _job(settings, _clip(tmp_path), params={"mode": "text", "lang": "km"}), "reel.mp4") == []
    assert rights.blockers(settings, jid2, "reel.mp4") != []


def test_transcription_uses_dictionary(settings, monkeypatch, tmp_path):
    import sys
    import types
    import wave

    from app import config
    from app.providers import transcribe

    calls = []

    class Seg:
        def __init__(self, a, b, t):
            self.start, self.end, self.text = a, b, t

    class FakeModel:
        def __init__(self, src, **kw):
            self.src = src

        def transcribe(self, samples, language=None, **kw):
            calls.append((self.src, kw.get("initial_prompt")))
            if "khmer" in self.src:
                return iter([Seg(0.0, 2.0, "ទៅ អង្គរវត ថ្ងៃនេះ")]), types.SimpleNamespace(language="km", duration=2.0)
            return iter([Seg(0.0, 2.0, "We visit Siem Riep today")]), types.SimpleNamespace(language="en", duration=2.0)

    monkeypatch.setitem(sys.modules, "faster_whisper", types.SimpleNamespace(WhisperModel=FakeModel))
    monkeypatch.setattr(transcribe, "_model_cache", {})
    monkeypatch.setattr(transcribe, "_speech_spans", lambda samples: [(0.0, 1.0)])  # the real voice detector belongs to faster-whisper
    wav = tmp_path / "a.wav"
    with wave.open(str(wav), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\x00\x00" * 16000)
    for k, v in {"WHISPER_MODEL": "base", "WHISPER_ALLOW_DOWNLOAD": "true", "WHISPER_MODEL_KM": "someone/whisper-small-khmer-ct2"}.items():
        monkeypatch.setenv(k, v)
    config.get_settings.cache_clear()
    s = config.get_settings()
    lexicon.add(s, lexicon.EntryIn(lang="en", term="Siem Reap", variants=["Siem Riep"], kind="place"))
    lexicon.add(s, lexicon.EntryIn(lang="km", term="អង្គរវត្ត", variants=["អង្គរវត"], kind="place"))
    r = transcribe.transcribe(s, wav, "en")
    assert r["segments"][0]["text"] == "We visit Siem Reap today" and "corrected 1" in r["notes"][0]
    assert calls[-1] == ("base", "Siem Reap")  # vocabulary hint for the general model
    r = transcribe.transcribe(s, wav, "km")
    assert r["segments"][0]["text"] == "ទៅ​អង្គរវត្ត​ថ្ងៃនេះ"
    assert calls[-1] == ("someone/whisper-small-khmer-ct2", None)  # no prompt: it would cost the Khmer model output tokens


def test_real_asr_output_cases():
    """Strings from the khmer Whisper model on real FLEURS km_kh speech (CC BY 4.0)."""
    items = [{"term": "រ៉កខាមថុន", "variants": ["រកខែមថន"], "spoken": ""}, {"term": "Mount Vinson", "variants": ["mount vinson"], "spoken": ""},
             {"term": "NSA", "variants": ["nsa"], "spoken": ""}]
    text = "ភាគ​ឃើង​នៃ​ពីក្រុង​រក​ខែម​ថន ភ្នំ mount vinsonស្វី លោក nsa"
    fixed, hits = lexicon.correct(text, items)
    assert [h["term"] for h in hits] == ["រ៉កខាមថុន", "Mount Vinson", "NSA"]  # across zero-width spaces; Latin touching Khmer
    assert "ពីក្រុង​រ៉កខាមថុន" in fixed and "Mount Vinsonស្វី" in fixed
    tail = "ឆ្នាំ​៧៧៩ស្លីស្ស​ស្លីស្លីស្លីស្លីស្រី​ប៉ុន្ដីស្រេស ពីស្សុវីស្សីលីលីលីលីលីស"
    assert len(textcheck.loops(tail)) == 2
    r = textcheck.proofread(tail, "km")
    assert [i["kind"] for i in r["issues"]].count("loop") == 2 and not any(i["kind"] == "repeat" for i in r["issues"])
    for ok in ("ម្ដងៗ លឿនៗ យឺតៗ​យឺតៗ", "ហាហាហា", "ឆ្នាំ 1111 និង ២០០០០", "ក្នុងចំណោមប្រជាជន 1,400 នាក់"):
        assert textcheck.loops(ok) == []
    # real Whisper segments overlap; touching is fine, overlaps are fixable
    segs = [{"start": 0.56, "end": 6.7, "text": "ក្នុង​នាម​ជា NSA លោក​បាន​ជួយ"}, {"start": 6.56, "end": 12.56, "text": "ការទូត​វិភពលោក"}]
    out = textcheck.fix_timing(segs, 25.68)
    assert out["cues"][0]["end"] <= out["cues"][1]["start"] and any("Overlap" in c["what"] for c in out["changes"])
