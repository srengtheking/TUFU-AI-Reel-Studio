"""AI Movie Studio: character library (from story memory), individual voices, reference sheets, voice preview."""

import pytest

from tests.test_moviestudio import KM, FakeWriter, _project


@pytest.fixture()
def writer(monkeypatch):
    from app.providers import llm

    w = FakeWriter()
    monkeypatch.setattr(llm, "generate_json", w)
    monkeypatch.setattr(llm, "available", lambda s: True)
    return w


def _with_screenplay(client, run_jobs, monkeypatch, lang="km"):  # noqa: ANN001
    from app.providers import script

    monkeypatch.setattr(script, "translate_lines", lambda s, lines, t: [f"{KM} {i}។" for i, _ in enumerate(lines)])
    p = _project(client, lang=lang)
    client.post(f"/api/movie-projects/{p['id']}/screenplay")
    run_jobs()
    return p


def test_cast_is_filled_from_the_screenplay_with_distinct_voices(client, run_jobs, writer, monkeypatch):
    p = _with_screenplay(client, run_jobs, monkeypatch)
    r = client.get(f"/api/movie-projects/{p['id']}/characters").json()
    names = [c["name"] for c in r["characters"]]
    assert names == ["Sokha", "Vann", "Narrator"]
    by = {c["name"]: c for c in r["characters"]}
    # "girl, 12" -> a child: the female Khmer voice, higher and a little faster
    assert by["Sokha"]["data"]["voice_type"] == "child" and by["Sokha"]["voice"]["voice_id"] == "km-KH-SreymomNeural"
    assert by["Sokha"]["voice"]["pitch"] > 0 and by["Sokha"]["voice"]["rate"] > 0
    assert by["Vann"]["voice"]["voice_id"] == "km-KH-PisethNeural"
    sounds = {(c["voice"]["voice_id"], c["voice"]["pitch"], c["voice"]["rate"]) for c in r["characters"]}
    assert len(sounds) == 3  # every character sounds different, narrator included
    assert "Sokha" in by["Sokha"]["reference"]["prompt"] and by["Sokha"]["reference"]["seed"] > 0
    assert {v["id"] for v in r["voices"]} == {"km-KH-SreymomNeural", "km-KH-PisethNeural"}


def test_same_type_characters_get_spread_pitches():
    from app.moviestudio import characters

    chars = [{"data": {"voice_type": "female"}, "voice": {}} for _ in range(3)] + [{"data": {"voice_type": "child"}, "voice": {}}]
    v = characters.assign_voices(chars, "km")
    assert len({(x["voice_id"], x["pitch"], x["rate"]) for x in v}) == 4
    assert characters.voice_type("girl, 12, red scarf") == "child" and characters.voice_type("old grandmother") == "elder_female"


def test_edits_are_kept_when_a_new_screenplay_is_written(client, run_jobs, writer, monkeypatch):
    p = _with_screenplay(client, run_jobs, monkeypatch)
    cast = client.get(f"/api/movie-projects/{p['id']}/characters").json()["characters"]
    sokha = next(c for c in cast if c["name"] == "Sokha")
    r = client.put(f"/api/movie-characters/{sokha['id']}", json={"data": {"look": "girl, 12, blue scarf"},
                                                                  "voice": {"lang": "km", "voice_id": "km-KH-SreymomNeural", "pitch": 12, "rate": 5}})
    assert r.status_code == 200 and r.json()["edited"] and "blue scarf" in r.json()["reference"]["prompt"]
    assert client.put(f"/api/movie-characters/{sokha['id']}", json={"voice": {"lang": "km", "voice_id": "th-TH-PremwadeeNeural"}}).status_code == 422
    client.post(f"/api/movie-projects/{p['id']}/screenplay")
    run_jobs()
    again = {c["name"]: c for c in client.get(f"/api/movie-projects/{p['id']}/characters").json()["characters"]}
    assert again["Sokha"]["data"]["look"] == "girl, 12, blue scarf" and again["Sokha"]["voice"]["pitch"] == 12 and len(again) == 3


def test_reference_sheets_use_placeholder_cards_without_image_ai(client, run_jobs, writer, monkeypatch):
    p = _with_screenplay(client, run_jobs, monkeypatch)
    r = client.post(f"/api/movie-projects/{p['id']}/characters/references")
    assert r.status_code == 202
    run_jobs()
    cast = client.get(f"/api/movie-projects/{p['id']}/characters").json()["characters"]
    sokha = next(c for c in cast if c["name"] == "Sokha")
    assert sokha["reference"]["source"] == "placeholder card (no AI image)"  # never labelled as AI imagery
    img = client.get(f"/api/movie-characters/{sokha['id']}/reference")
    assert img.status_code == 200 and img.content[:4] == b"\x89PNG"
    narrator = next(c for c in cast if c["kind"] == "narrator")
    assert client.get(f"/api/movie-characters/{narrator['id']}/reference").status_code == 404


def test_reference_sheet_uses_local_image_ai_when_available(client, run_jobs, writer, monkeypatch, tmp_path):
    from app.providers import imagegen

    seen = {}

    def gen(settings, prompt, out_dir, *, aspect="9:16", seed=None, check=None, **kw):  # noqa: ANN001
        seen[prompt.split(" style character reference sheet of ")[1].split(",")[0]] = (prompt, seed, kw.get("negative", ""))
        f = tmp_path / "x.png"
        f.write_bytes(b"\x89PNG\r\n\x1a\nfake")
        return f, {"checkpoint": "LCM_Dreamshaper_v7", "seed": seed}

    monkeypatch.setattr(imagegen, "generate", gen)
    p = _with_screenplay(client, run_jobs, monkeypatch)
    client.post(f"/api/movie-projects/{p['id']}/characters/references")
    run_jobs()
    sokha = next(c for c in client.get(f"/api/movie-projects/{p['id']}/characters").json()["characters"] if c["name"] == "Sokha")
    assert sokha["reference"]["source"] == "ai_image (LCM_Dreamshaper_v7)" and seen["Sokha"][1] == sokha["reference"]["seed"]
    assert "red scarf" in seen["Sokha"][0] and set(seen) == {"Sokha", "Vann"}
    # a child is drawn as a child in modest clothes (live finding: "young girl" came out with an adult body)
    assert "10-year-old" in seen["Sokha"][0] and "modest" in seen["Sokha"][0] and "adult body" in seen["Sokha"][2]
    assert "10-year-old" not in seen["Vann"][0] and "cleavage" in seen["Vann"][2]


def test_voice_preview_uses_the_characters_own_line(client, run_jobs, writer, monkeypatch, settings):
    from app.providers import tts

    calls = {}

    def prev(s, text, lang, voice, rate, pitch=0):  # noqa: ANN001
        calls.update(text=text, voice=voice, pitch=pitch)
        f = settings.cache_dir / "p.mp3"
        f.write_bytes(b"ID3fake")
        return f

    monkeypatch.setattr(tts, "preview", prev)
    p = _with_screenplay(client, run_jobs, monkeypatch)
    cast = client.get(f"/api/movie-projects/{p['id']}/characters").json()["characters"]
    vann = next(c for c in cast if c["name"] == "Vann")
    r = client.post(f"/api/movie-characters/{vann['id']}/voice-preview")
    assert r.status_code == 200 and calls["voice"] == "km-KH-PisethNeural" and calls["text"].startswith("ខ្មែរ")


def test_characters_from_earlier_versions_are_kept_but_marked(client, run_jobs, writer, monkeypatch, settings):
    """Live finding: v1 and v2 of a story had different casts; the shared library keeps both, the page marks them."""
    from app.moviestudio import memory

    p = _with_screenplay(client, run_jobs, monkeypatch)
    memory.from_outline(settings, p["universe"], {"characters": [{"name": "Khima", "role": "hero of version 1"}]}, "old:v1")
    chars = client.get(f"/api/movie-projects/{p['id']}/characters").json()["characters"]
    assert [c["name"] for c in chars] == ["Sokha", "Vann", "Narrator", "Khima"]
    assert [c["in_screenplay"] for c in chars] == [True, True, True, False]


def test_reference_sheet_for_one_character_only(client, run_jobs, writer, monkeypatch, tmp_path):
    from app.providers import imagegen

    made = []

    def gen(settings, prompt, out_dir, **kw):  # noqa: ANN001
        made.append(prompt)
        f = tmp_path / "x.png"
        f.write_bytes(b"\x89PNG\r\n\x1a\nfake")
        return f, {"checkpoint": "LCM", "seed": kw.get("seed")}

    monkeypatch.setattr(imagegen, "generate", gen)
    p = _with_screenplay(client, run_jobs, monkeypatch)
    sokha = next(c for c in client.get(f"/api/movie-projects/{p['id']}/characters").json()["characters"] if c["name"] == "Sokha")
    assert client.post(f"/api/movie-projects/{p['id']}/characters/references", json={"ids": [sokha["id"]]}).status_code == 202
    run_jobs()
    assert len(made) == 1 and "Sokha" in made[0]
    assert client.post(f"/api/movie-projects/{p['id']}/characters/references", json={"ids": ["f" * 32]}).status_code == 404


def test_humans_are_fully_clothed_animals_not_and_a_rejected_sheet_gets_a_new_seed(client, run_jobs, writer, monkeypatch, tmp_path):
    from app.moviestudio import characters
    from app.providers import imagegen

    assert "fully clothed" in characters.reference_prompt("2d_animation", {"look": "a young man, shabby outfit"}, "Thong")
    assert "fully clothed" not in characters.reference_prompt("2d_animation", {"look": "A majestic stone lion, golden fur."}, "Lao")
    seeds = []

    def gen(settings, prompt, out_dir, **kw):  # noqa: ANN001
        seeds.append(kw.get("seed"))
        f = tmp_path / "x.png"
        f.write_bytes(b"\x89PNG\r\n\x1a\nfake")
        return f, {"checkpoint": "LCM", "seed": kw.get("seed")}

    monkeypatch.setattr(imagegen, "generate", gen)
    p = _with_screenplay(client, run_jobs, monkeypatch)
    vann = next(c for c in client.get(f"/api/movie-projects/{p['id']}/characters").json()["characters"] if c["name"] == "Vann")
    for new in (False, True):
        client.post(f"/api/movie-projects/{p['id']}/characters/references", json={"ids": [vann["id"]], "new_seed": new})
        run_jobs()
    assert seeds[0] == vann["reference"]["seed"] and seeds[1] != seeds[0]


def test_realistic_reference_is_one_person_and_the_best_try_is_kept(client, run_jobs, writer, monkeypatch, tmp_path, settings):
    from app.moviestudio import characters
    from app.providers import imagegen
    from app.realvideo import visualqc

    prompt = characters.reference_prompt("realistic", {"look": "thin old man", "age": "about 70", "voice_type": "elder_male"}, "Ven")
    assert "one person" in prompt and "70 years old" in prompt and "sheet" not in prompt

    def gen(settings, prompt, out_dir, *, seed=None, **kw):  # noqa: ANN001
        f = tmp_path / f"{seed}.png"
        f.write_bytes(str(seed).encode())
        return f, {"checkpoint": "m", "seed": seed}

    faults = iter([["2 figures", "wrong hair"], ["wrong shirt"], ["a", "b"], ["a", "b"], ["a", "b"]] * 9)
    monkeypatch.setattr(imagegen, "generate", gen)
    monkeypatch.setattr(visualqc, "sheet", lambda *a: {"status": "fail", "faults": next(faults), "seen": ""})
    p = _with_screenplay(client, run_jobs, monkeypatch)
    cid = next(c for c in client.get(f"/api/movie-projects/{p['id']}/characters").json()["characters"] if c["name"] == "Sokha")["id"]
    first = characters.get(settings, cid)["reference"]["seed"]
    ref = characters.make_reference(settings, cid)["reference"]
    assert ref["seed"] == first + 1 and ref["check"]["status"] == "fail" and ref["check"]["faults"] == ["wrong shirt"]
