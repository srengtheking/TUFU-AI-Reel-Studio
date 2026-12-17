import pytest

from app import lexicon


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
