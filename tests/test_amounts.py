import pytest

from app.amounts import fault, khmer_amounts, source_amounts, spoken


@pytest.mark.parametrize("text,wanted", [
    ("She borrowed 30K last year.", {30000}), ("another 30 grand", {30000}), ("Three hundred eighty thousand,", {380000}),
    ("Three hundred and eighty thousand", {380000}), ("1.5 million", {1500000}), ("5,000 or twenty-five thousand", {5000, 25000}), ("three to five hundred grand", {500000}),
    ("三十万 30万", {300000}), ("tens of millions", set()), ("a multi-million case", set()), ("two hours, 16 months", set()), ("two three thousand", set()),
])  # fmt: skip
def test_source(text, wanted):
    assert source_amounts(text) == wanted


@pytest.mark.parametrize("text,wanted", [
    ("ខ្ចីសាមសិបម៉ឺនរឿងការងារ", {300000}), ("៣ ម៉ឺន", {30000}), ("បីម៉ឺន", {30000}), ("បីរយប៉ែតសិបម៉ឺន", {3800000}), ("សាមសិបប្រាំបីម៉ឺន", {380000}),
    ("បីសែនប៉ែតសិបពាន់", {380000}), ("បីទៅប្រាំរយម៉ឺន", {5000000}), ("រាប់សិបលាន", set()), ("រយៈពេល៣ឆ្នាំ", set()), ("សែនស្អាត", set()), ("ពីរបីពាន់", set()),
])  # fmt: skip
def test_khmer(text, wanted):
    assert khmer_amounts(text) == wanted


def test_only_a_clear_difference_is_a_fault():
    assert "30,000" in fault("She borrowed 30K.", "ខ្ចីសាមសិបម៉ឺន")["why"] and spoken(380000) == "៣៨ ម៉ឺន"
    for source, km in [("She borrowed 30K.", "ខ្ចីបីម៉ឺន"), ("She borrowed 30K.", "ខ្ចីលុយ"), ("tens of millions", "រាប់សិបលាន"),
                       ("three to five hundred grand", "បីសែនទៅប្រាំសែន"), ("Give me 5,000 or 7,000.", "ឱ្យខ្ញុំ៥ពាន់")]:  # fmt: skip
        assert fault(source, km) is None


def test_a_wrong_sum_is_refused_and_a_correction_may_not_bring_one(settings, monkeypatch):
    from app import khmer_quality as q
    from app.providers import llm

    monkeypatch.setattr(q, "can_judge", lambda s: True)
    good = "ខ្ញុំខ្ចីបីម៉ឺន។"
    monkeypatch.setattr(q, "judge", lambda *a, **k: [{"quote": "បីម៉ឺន", "better": "សាមសិបម៉ឺន", "severity": "minor", "kind": "meaning", "why": "x", "by": "judge"}])
    monkeypatch.setattr(llm, "generate_json", lambda *a, **k: {"lines": [{"id": 0, "khmer": "ខ្ញុំខ្ចីសាមសិបម៉ឺន។"}, {"id": 1, "khmer": good}]})
    texts, issues = q.polish_lines(settings, [{"source": "I borrowed 30K.", "who": "A"}] * 2, translate=True)
    assert texts == ["", good] and [x["line"] for x in issues] == [0] and "30,000" in issues[0]["why"]
