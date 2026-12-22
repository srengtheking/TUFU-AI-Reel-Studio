"""Khmer quality director, text library, grounded claim checker and the Gemini model chain. The text AI is mocked here;
scripts/bench_khmer_quality.py measures the real one."""

from __future__ import annotations

import pytest

from tests.test_llm import STORY, FakeResp, _answer, gemini_api  # noqa: F401

CLEAN = "ប្រាសាទអង្គរវត្តស្ថិតនៅខេត្តសៀមរាប។"


def _judge(monkeypatch, rounds: list[list[dict]]):
    from app import khmer_quality

    monkeypatch.setattr(khmer_quality, "can_judge", lambda s: True)
    monkeypatch.setattr(khmer_quality, "judge", lambda *a, **k: rounds.pop(0))


def _issue(quote: str, better: str, severity: str = "error") -> dict:
    return {"quote": quote, "kind": "grammar", "severity": severity, "why": "wrong", "better": better, "by": "ai"}


def test_rules_find_certain_faults():
    from app import khmer_quality as q

    kinds = lambda t: {i["kind"] for i in q.rules(t)["issues"]}  # noqa: E731
    assert kinds(CLEAN) == set()
    assert "script" in kinds("កូន៖ សុំទโทษម៉ាក់")  # Thai letters a cloud model really wrote (2026-12-16)
    assert "repetition" in kinds(f"{CLEAN}\n{CLEAN}")
    assert "incomplete" in kinds("ខ្ញុំទៅផ្សារ និង")
    assert "incomplete" in kinds("") and "mixed_language" in kinds("This is English")
    assert "invented_word" in kinds("ឃ្លឹបស្រោកប្លឺតឆ្មឹងគ្រោសផ្លឺកឡើបស្រឹងថ្លោប។")


def test_dictionary_knows_human_words_and_given_names():
    from app.media import khmer_dict

    assert khmer_dict.unknown(CLEAN)[0] == 0
    share, words = khmer_dict.unknown("ស្រីឃ្លឹបទៅផ្សារ។")
    assert share > 0 and words
    assert khmer_dict.unknown("ស្រីឃ្លឹបទៅផ្សារ។", ("ស្រីឃ្លឹប",))[0] == 0


def test_without_gemini_khmer_is_unchecked_never_passed(settings):
    from app import khmer_quality

    r = khmer_quality.check(settings, CLEAN)
    assert r["status"] == "unchecked" and not r["ai_checked"] and "Gemini" in r["note"]


def test_one_correction_then_checked_again(settings, monkeypatch):
    from app import khmer_quality

    _judge(monkeypatch, [[_issue("ខេត្តសៀមរាប", "ខេត្តសៀមរាបនៃប្រទេសកម្ពុជា")], []])
    r = khmer_quality.improve(settings, CLEAN)
    assert r["status"] == "pass" and r["corrected"] == 1 and "កម្ពុជា" in r["text"] and r["original"] == CLEAN


def test_worse_correction_keeps_the_original(settings, monkeypatch):
    from app import khmer_quality

    _judge(monkeypatch, [[_issue("ស្ថិត", "នៅ")], [_issue("នៅ", "x"), _issue("ខេត្ត", "x")]])
    r = khmer_quality.improve(settings, CLEAN)
    assert r["status"] == "fail" and r["text"] == CLEAN


def test_judge_drops_quotes_that_are_not_in_the_text(settings, gemini_api):  # noqa: F811
    from app import khmer_quality

    gemini_api["answers"].append(_answer({"issues": [
        {"quote": "មិនមាន", "kind": "spelling", "severity": "error", "why": "invented", "better": "មាន"},
        {"quote": "ស្ថិត", "kind": "grammar", "severity": "minor", "why": "awkward", "better": "ឋិត"}]}))
    r = khmer_quality.check(settings, CLEAN)
    assert [i["quote"] for i in r["issues"]] == ["ស្ថិត"] and r["status"] == "pass"
    assert "gemini-3.5-flash-lite" in gemini_api["calls"][0]["url"]  # not the model that usually writes


def test_backup_models_and_fast_failure(settings, gemini_api):  # noqa: F811
    from app.providers import ProviderError, gemini

    over = FakeResp(429, {"error": {"message": "quota"}})
    gemini_api["answers"].append(over)
    assert gemini.generate_json(settings, "p", {"type": "object"})["_model"] == "gemini-3.1-flash-lite"
    assert gemini.generate_json(settings, "p", {"type": "object"})["_model"] == "gemini-3.1-flash-lite"  # the failed one is now last
    gemini_api["answers"] += [over] * 3
    n = len(gemini_api["calls"])
    with pytest.raises(ProviderError, match="429"):
        gemini.generate_json(settings, "p", {"type": "object"})
    assert len(gemini_api["calls"]) == n + 3
    with pytest.raises(ProviderError, match="a moment ago"):
        gemini.generate_json(settings, "p", {"type": "object"})
    assert len(gemini_api["calls"]) == n + 3  # no request at all


def test_broken_khmer_is_asked_again_from_another_model(settings, gemini_api):  # noqa: F811
    from app.providers import gemini, ollama

    km = ollama.km_settings(settings)
    gemini_api["answers"] += [_answer({"text": "ดาวพุธเป็นดาวเคราะห์"}), _answer({"text": CLEAN})]
    d = gemini.generate_json(km, "p", {"type": "object"})
    assert d["text"] == CLEAN and d["_model"] == "gemini-3.1-flash-lite"
    gemini_api["answers"] += [_answer({"text": "កូន៖ សុំទโทษម៉ាក់"})] * 3  # every model fails: the first answer goes to the quality director
    assert gemini.generate_json(km, "p", {"type": "object"})["_model"] == "gemini-3.8-flash"
    gemini_api["answers"].append(_answer({"text": "ดาวพุธ"}))  # a text that is not meant to be Khmer is left alone
    assert gemini.generate_json(settings, "p", {"type": "object"})["text"] == "ดาวพุธ"


def test_khmer_never_falls_back_to_the_local_model(settings, gemini_api, monkeypatch):  # noqa: F811
    from dataclasses import replace

    from app.providers import ProviderError, llm, ollama

    monkeypatch.setattr(ollama, "chat_json", lambda *a, **k: {"who": "local"})
    over = FakeResp(429, {"error": {"message": "quota"}})
    gemini_api["answers"] += [over] * 3
    with pytest.raises(ProviderError):
        llm.generate_json(ollama.km_settings(settings), "p", {"type": "object"})
    assert llm.generate_json(ollama.km_settings(replace(settings, khmer_local_fallback=True)), "p", {"type": "object"})["_llm"].startswith("ollama:")


def test_library_api_keeps_every_version_and_feeds_prompts(client, settings):
    from app import textlibrary

    body = {"lang": "km", "category": "history", "original": "ខុស", "final": CLEAN, "reason": "Wrong word", "ref": "plan:1"}
    a = client.post("/api/text-library", json=body).json()
    b = client.post("/api/text-library", json=body | {"final": CLEAN + " ល្អ។"}).json()
    assert a["id"] != b["id"] and len(client.get("/api/text-library?lang=km").json()) == 2
    assert client.post("/api/text-library", json=body).json()["id"] == a["id"]  # the same text once
    ex = textlibrary.examples(settings, "km", "history")
    assert "Wrong word" in ex and CLEAN not in ex  # not approved yet
    assert client.patch(f"/api/text-library/{a['id']}", json={"approved": True}).json()["approved"] is True
    assert CLEAN in textlibrary.examples(settings, "km", "history")
    assert client.delete(f"/api/text-library/{b['id']}").status_code == 200
    assert client.delete(f"/api/text-library/{b['id']}").status_code == 404
    assert client.post("/api/khmer-quality", json={"text": CLEAN}).json()["status"] == "unchecked"


def test_claims_count_only_with_a_real_quote(settings, monkeypatch):
    from app.assistant import research
    from app.providers import llm

    body = "Angkor Wat was built in the 12th century by Suryavarman II. It is in Siem Reap."
    monkeypatch.setattr(research, "article", lambda *a, **k: body)
    monkeypatch.setattr(research, "search", lambda *a, **k: [{"title": "Angkor Wat"}])
    claims = [{"claim": c, "kind": k, "query": "Angkor Wat"} for c, k in
              (("Built in the 12th century", "fact"), ("Built in 1850", "fact"), ("It has 900 rooms", "fact"), ("Visit it!", "opinion"))]
    quote = "Angkor Wat was built in the 12th century by Suryavarman II."
    answers = [{"claims": claims}, {"results": [
        {"n": 1, "verdict": "supported", "source": 1, "quote": quote, "note": ""},
        {"n": 2, "verdict": "contradicted", "source": 1, "quote": quote, "note": "another century"},
        {"n": 3, "verdict": "supported", "source": 1, "quote": "It has 900 rooms, says the guide.", "note": ""}]}]
    monkeypatch.setattr(llm, "generate_json", lambda *a, **k: answers.pop(0))
    r = research.check_claims(settings, "script", "en")["data"]["claims"]
    assert [c["status"] for c in r] == ["supported", "contradicted", "not_found", "opinion"]
    assert r[0]["match"]["url"].endswith("/Angkor_Wat") and r[2]["match"] is None  # an invented quote is no evidence


def test_rewriting_keeps_the_number_of_lines(settings, monkeypatch):
    from app.assistant import research
    from app.providers import llm

    bad = [{"claim": "x", "status": "not_found", "match": None}]
    monkeypatch.setattr(llm, "generate_json", lambda *a, **k: {"lines": ["One.", "Two."]})
    assert research.without_unproven(settings, "A.\nB.", "en", bad) == "One.\nTwo."
    assert research.without_unproven(settings, "A.\nB.\nC.", "en", bad) == ""
    assert research.without_unproven(settings, "A.", "en", []) == ""


def test_film_lines_are_rewritten_judged_and_flagged(settings, monkeypatch):
    from app import khmer_quality
    from app.moviestudio import screenplay
    from app.providers import llm

    draft, natural = "ខ្ញុំទៅផ្ទះរបស់ខ្ញុំ។", "ខ្ញុំទៅផ្ទះវិញ។"
    scenes = [{"seq": 1, "title": "A", "narration": draft, "narration_en": "I go home.",
               "dialogue": [{"character": "Sok", "line": CLEAN, "line_en": "Angkor Wat is in Siem Reap."}]},
              {"seq": 2, "title": "B", "narration": draft, "narration_en": "I go home.", "edited": 1, "dialogue": []}]
    monkeypatch.setattr(llm, "generate_json", lambda *a, **k: {"lines": [{"id": 0, "khmer": natural}, {"id": 1, "khmer": "ปราสาท នគរវត្ត"}, {"id": 9, "khmer": natural}]})
    _judge(monkeypatch, [[_issue("ខេត្តសៀមរាប", "")]])
    left = screenplay.polish_khmer(settings, {"title": "T", "idea": "I"}, scenes)
    assert scenes[0]["narration"] == natural
    assert scenes[0]["dialogue"][0]["line"] == CLEAN  # the rewrite had Thai letters in it: the draft stays
    assert scenes[1]["narration"] == draft  # the owner's own text is never changed
    assert [(x["scene"], x["code"]) for x in left] == [(1, "khmer")]
    monkeypatch.setattr(khmer_quality, "can_judge", lambda s: False)
    assert khmer_quality.polish_lines(settings, [{"en": "a", "km": draft, "who": "x"}]) == ([draft], [])


def test_fact_check_waits_when_wikipedia_limits_requests(monkeypatch):
    from app.assistant import research

    waits, answers = [], [research.ResearchError("HTTP 429"), research.ResearchError("HTTP 429"), "page"]

    def call():
        a = answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return a

    monkeypatch.setattr(research.time, "sleep", waits.append)
    assert research._patient(call) == "page" and waits == [20, 40]
    answers[:] = [research.ResearchError("HTTP 500")]
    with pytest.raises(research.ResearchError, match="500"):
        research._patient(call)


def test_film_title_is_khmer_or_nothing(settings, monkeypatch):
    from app import khmer_quality
    from app.providers import llm

    monkeypatch.setattr(khmer_quality, "can_judge", lambda s: True)
    answers = iter(["ជាងធ្វើខ្លុយ", "The flute ខ្លុយ"])
    monkeypatch.setattr(llm, "generate_json", lambda *a, **k: {"khmer": next(answers)})
    assert khmer_quality.film_title(settings, "The flute maker") == "ជាងធ្វើខ្លុយ"
    assert khmer_quality.film_title(settings, "The flute maker") == ""  # English left in the title: not used
    assert khmer_quality.film_title(settings, "ខ្លុយ") == ""  # already Khmer: nothing asked


def test_names_are_not_invented_words_and_one_refused_line_spares_nobody(settings, monkeypatch):
    from app import khmer_quality as q
    from app.providers import llm

    assert q.rules("អេម៉ូ?")["issues"] and not q.rules("អេម៉ូ?", q.film_names({"Emo": "អេម៉ូ"}))["issues"]
    natural, judged = "ខ្ញុំទៅផ្ទះវិញ។", []
    monkeypatch.setattr(q, "can_judge", lambda s: True)
    monkeypatch.setattr(q, "judge", lambda s, text, *a, **k: judged.append(text) or [])
    monkeypatch.setattr(llm, "generate_json", lambda *a, **k: {"lines": [
        {"id": 0, "khmer": "អេម៉ូ?", "names": [{"source": "Emo", "khmer": "អេម៉ូ"}, {"source": "Nobody", "khmer": "ក"}]},
        {"id": 1, "khmer": "ปราสาท"}, {"id": 2, "khmer": natural}]})
    found = {}
    lines = [{"source": x, "who": "A"} for x in ("Emo?", "A castle.", "I go home.")]
    texts, issues = q.polish_lines(settings, lines, translate=True, spellings=found)
    assert texts == ["អេម៉ូ?", "", natural] and [x["line"] for x in issues] == [1]
    assert found == {"Emo": "អេម៉ូ"} and judged == [f"អេម៉ូ?\n{natural}"]


def test_gemini_usage_is_counted_only_inside_a_job():
    from app.providers import gemini

    answer = {"usageMetadata": {"promptTokenCount": 10, "candidatesTokenCount": 3, "thoughtsTokenCount": 4}}
    gemini.count("m", answer)
    total: dict = {}
    token = gemini.usage.set(total)
    try:
        gemini.count("m", answer)
        gemini.count("m", {})
    finally:
        gemini.usage.reset(token)
    assert total == {"m": {"requests": 2, "input_tokens": 10, "output_tokens": 7}}


def test_a_name_left_in_latin_letters_is_refused_but_an_abbreviation_is_not(settings, monkeypatch):
    from app import khmer_quality as q
    from app.providers import llm

    monkeypatch.setattr(q, "can_judge", lambda s: True)
    monkeypatch.setattr(q, "judge", lambda *a, **k: [])
    monkeypatch.setattr(llm, "generate_json", lambda *a, **k: {"lines": [
        {"id": 0, "khmer": "Qin Xu ខ្ញុំទៅផ្ទះវិញ។", "names": [{"source": "Who", "khmer": "នរណា"}]}, {"id": 1, "khmer": "CEO ខ្ញុំទៅផ្ទះវិញ។"}]})
    found = {}
    texts, issues = q.polish_lines(settings, [{"source": x, "who": "A"} for x in ("Who, Qin Xu? I go home.", "CEO, I go home.")], translate=True, spellings=found)
    assert texts == ["", "CEO ខ្ញុំទៅផ្ទះវិញ។"] and found == {}
    assert [(x["line"], x["quote"]) for x in issues] == [(0, "Qin Xu")] and "Khmer letters" in issues[0]["why"]
