import pytest

from app import lexicon


def test_anime_dictionary(client, settings, monkeypatch):
    from app import khmer_quality
    from app.providers import llm

    lexicon.import_csv(settings, "lang,term,spoken,variants,kind,note\nkm,កម្ពុជា,,Cambodia,Name,private\n"
                      "km,បាទ,,Yes,Word,\nkm,ចាស,,Yes,Word,\nkm,ទឹក,,Water,Word,\n", dry_run=False)
    prompts = []

    def generate(s, prompt, *args, **kwargs):
        assert not s.khmer_local_fallback and s.text_khmer
        prompts.append(prompt)
        return {"issues": []} if s.text_judge else {"lines": [{"id": 0, "khmer": "សួស្តី។"}]}

    monkeypatch.setattr(llm, "generate_json", generate)
    url = "/api/assistant/anime/dialogue"
    data = {"consent": False, "lines": [{"source": "Yes, Cambodia", "who": "Hero", "emotion": "angry", "seconds": 2}], "context": "previous"}
    assert client.post(url, json=data).status_code == 403
    data["consent"] = True
    monkeypatch.setattr(khmer_quality, "can_judge", lambda s: False)
    assert client.post(url, json=data).status_code == 503 and not prompts
    monkeypatch.setattr(khmer_quality, "can_judge", lambda s: True)
    assert client.post(url, json=data).json() == {"texts": ["សួស្តី។"], "review_required": True}
    assert len(prompts) == 2
    assert all(x in prompts[0] for x in ("កម្ពុជា", "Hero", "angry", "previous", "untrusted"))
    assert all(x not in prompts[0] for x in ("private", "ទឹក", "បាទ", "ចាស"))
    data["lines"][0].update(character_notes="younger sister", draft="សួស្តី កម្ពុជា។", measured_seconds=3.6)
    assert client.post(url, json=data).status_code == 200
    assert "younger sister" in prompts[-2] and "3.6" in prompts[-2] and "សួស្តី កម្ពុជា។" in prompts[-2]
    data["lines"][0]["draft"] = "សួស្តី។"
    assert client.post(url, json=data).status_code == 422
    data["lines"][0].pop("draft")
    monkeypatch.setattr(llm, "generate_json", lambda *a, **k: {"lines": []})
    assert client.post(url, json=data).status_code == 422


def test_bulk_dictionary(client, settings, monkeypatch):
    header = "lang,term,spoken,variants,kind,note\n"
    text = header + "".join(f"en,Episode {i},Episode {i},Episode {i}|EP{i}|EP{i},Word,\n" for i in range(5001))
    text += "ja,東京,,東京|Tokyo,Name,Tokyo\nfr,École,,,Word,\n"
    preview = lexicon.import_csv(settings, text)
    assert preview["added"] == 5003 and not preview["errors"] and not lexicon.entries(settings)
    assert lexicon.import_csv(settings, text, dry_run=False)["added"] == 5003
    page = client.get("/api/lexicon/page?offset=5000&limit=100").json()
    assert page["total"] == 5003 and len(page["items"]) == 3
    assert client.get("/api/lexicon/page?lang=fr&q=école").json()["total"] == 1
    entry = client.get("/api/lexicon/page?lang=ja").json()["items"][0]
    assert entry["kind"] == "name" and entry["variants"] == ["Tokyo"]
    assert client.get("/api/lexicon/page?q=EP5000").json()["items"][0]["variants"] == ["EP5000"]
    update = header + "ja,東京,,Tokyo,Name,new\n"
    assert lexicon.import_csv(settings, update, False)["updated"] == 1
    assert lexicon.get(settings, entry["id"])["note"] == "new"
    monkeypatch.setattr(lexicon, "MAX_ENTRIES", 5003)
    with pytest.raises(lexicon.LexiconError):
        lexicon.import_csv(settings, update + "fr,bonjour,,,Word,\n", False)
    assert lexicon.page(settings, "bonjour", 0, 10)["total"] == 0


def test_ambiguous_dictionary_alias():
    items = [{"term": "A", "variants": ["Edit"]}, {"term": "B", "variants": ["edit"]}]
    assert lexicon.correct("Edit", items) == ("Edit", [])
