"""AI Movie Studio phase 3: projects, screenplay generation (fake AI + offline template), story memory, continuity,
resume after restart, scene edits and language rules."""

import pytest

KM = "ខ្មែរ ព្រៃនៅស្ងាត់ស្ងៀមនៅព្រឹកនោះ ហើយថ្មចាស់ៗកំពុងរង់ចាំនរណាម្នាក់មកដល់"  # plausible Khmer for fake translations (passes the broken-Khmer gate)


def _project(client, **kw):  # noqa: ANN001
    body = {"idea": "A young guardian protects a forgotten temple from a greedy treasure hunter", "genre": "fantasy",
            "lang": "en", "minutes": 3} | kw
    r = client.post("/api/movie-projects", json=body)
    assert r.status_code == 201, r.text
    return r.json()


class FakeWriter:
    """Fake text AI: an outline, then scenes per chapter (records every prompt)."""

    def __init__(self, fail_chapter: int | None = None):
        self.prompts: list[str] = []
        self.fail_chapter = fail_chapter

    def __call__(self, settings, prompt, schema, system="", temperature=0.6, extra_options=None):  # noqa: ANN001
        self.prompts.append(prompt)
        if "chapters" in schema["properties"]:
            return {"title": "The Guardian of the Forgotten Temple", "logline": "A guardian and a thief", "synopsis": "Sokha guards a temple.",
                    "conflict": "Vann wants the temple's gold", "ending": "Vann gives the gold back",
                    "characters": [{"name": "Sokha", "role": "guardian", "look": "girl, 12, red scarf", "personality": "brave",
                                    "voice": "female", "motivation": "protect the temple", "speaking_style": "short sentences"},
                                   {"name": "Vann", "role": "treasure hunter", "look": "man, 40, grey hat", "personality": "greedy",
                                    "voice": "male", "motivation": "gold", "speaking_style": "boastful"}],
                    "relationships": [{"a": "Sokha", "b": "Vann", "relation": "rivals"}],
                    "locations": [{"name": "Forgotten Temple", "description": "overgrown stone towers"}],
                    "chapters": [{"act": 1, "title": "Arrival", "summary": "Vann arrives."}, {"act": 2, "title": "Chase", "summary": "Sokha chases him."},
                                 {"act": 3, "title": "Return", "summary": "The gold returns."}],
                    "_llm": "ollama:fake"}
        ch = int(prompt.split("write chapter ")[1].split(" ")[0])
        if self.fail_chapter == ch:
            from app.providers import ProviderError

            raise ProviderError("model crashed")
        first = int(prompt.split("numbered from ")[1].split(",")[0])
        n = int(prompt.split("Write exactly ")[1].split(" ")[0])
        return {"scenes": [{"title": f"S{first + i}", "location": "Forgotten Temple", "characters": ["Sokha"], "summary": f"event {first + i}",
                            "narration": "The jungle was quiet that morning and the old stones waited for someone. " * 2,
                            "dialogue": [{"character": "Vann", "line": f"The gold is mine, number {first + i}!"},
                                         {"character": "Sokha", "line": f"Leave the temple alone, stranger {first + i}."}],
                            "visual": "a girl in a red scarf in front of mossy stone towers", "shot": "wide", "camera": "slow dolly"}
                           for i in range(n)], "_llm": "ollama:fake"}


@pytest.fixture()
def writer(monkeypatch):
    from app.providers import llm

    w = FakeWriter()
    monkeypatch.setattr(llm, "generate_json", w)
    monkeypatch.setattr(llm, "available", lambda s: True)
    return w


def test_plan_counts_and_allocation():
    from app.moviestudio import screenplay

    sec, scenes, chapters = screenplay.plan_counts(3)
    assert (scenes, chapters) == (9, 3) and sec == 20
    assert screenplay.plan_counts(90)[1:] == (120, 18)
    per = screenplay.allocate(10, 3)
    assert sum(per) == 10 and per[1] == max(per)


def test_create_project_validates_language_genre_and_duration(client):
    assert client.post("/api/movie-projects", json={"idea": "a story idea", "lang": "th"}).status_code == 422
    assert client.post("/api/movie-projects", json={"idea": "a story idea", "genre": "nope"}).status_code == 422
    assert client.post("/api/movie-projects", json={"idea": "a story idea", "minutes": 500}).status_code == 422
    p = _project(client, lang="km")
    assert p["lang"] == "km" and p["universe"] == p["id"] and p["status"] == "draft"
    opts = client.get("/api/movie-studio/options").json()
    assert 90 in opts["durations"] and all(x["code"] != "th" for x in opts["languages"])


def test_ai_screenplay_with_memory_and_continuity(client, run_jobs, writer, settings):
    p = _project(client)
    r = client.post(f"/api/movie-projects/{p['id']}/screenplay")
    assert r.status_code == 202 and r.json()["version"] == 1
    run_jobs()
    d = client.get(f"/api/movie-projects/{p['id']}").json()
    sp = d["screenplay"]
    assert d["status"] == "screenplay" and d["title"] == "The Guardian of the Forgotten Temple"
    assert sp["status"] == "ready" and sp["source"] == "ollama:fake" and len(sp["scenes"]) == 9
    assert [s["seq"] for s in sp["scenes"]] == list(range(1, 10)) and {s["act"] for s in sp["scenes"]} == {1, 2, 3}
    assert "Vann" in sp["scenes"][0]["characters"]  # a speaker is added to the scene's cast
    # chapter 2 was written with memory of chapter 1 (retrieved context, not the whole film)
    ch2 = next(x for x in writer.prompts if "write chapter 2" in x)
    assert "Sokha" in ch2 and "event 1" in ch2 and "Open conflicts" in ch2
    mem = client.get(f"/api/movie-projects/{p['id']}/memory").json()["memory"]
    assert {c["name"] for c in mem["character"]} == {"Sokha", "Vann"} and len(mem["event"]) == 9 and mem["ending"]
    codes = {i["code"] for i in sp["data"]["continuity"]}
    assert "repeated_line" not in codes and "unknown_speaker" not in codes


def test_khmer_screenplay_is_translated_and_flagged(client, run_jobs, writer, monkeypatch):
    from app.providers import script

    monkeypatch.setattr(script, "translate_lines", lambda s, lines, t: [f"{KM} {i}។" for i, _ in enumerate(lines)])
    p = _project(client, lang="km")
    client.post(f"/api/movie-projects/{p['id']}/screenplay")
    run_jobs()
    sp = client.get(f"/api/movie-projects/{p['id']}").json()["screenplay"]
    sc = sp["scenes"][0]
    assert sc["narration"].startswith("ខ្មែរ") and sc["narration_en"].startswith("The jungle")
    assert sc["dialogue"][0]["line_en"].startswith("The gold") and any("please read them" in n for n in sp["notes"])


def test_offline_template_without_text_ai(client, run_jobs, monkeypatch):
    from app.providers import llm

    monkeypatch.setattr(llm, "available", lambda s: False)
    p = _project(client, lang="km", characters=[{"name": "សុខា", "look": "girl with a red scarf"}])
    client.post(f"/api/movie-projects/{p['id']}/screenplay")
    run_jobs()
    sp = client.get(f"/api/movie-projects/{p['id']}").json()["screenplay"]
    assert sp["source"] == "template" and len(sp["scenes"]) == 9 and sp["scenes"][0]["characters"][0] == "សុខា"
    assert any("offline" in n for n in sp["notes"])


def test_ai_failure_falls_back_to_template(client, run_jobs, monkeypatch):
    from app.providers import llm

    monkeypatch.setattr(llm, "generate_json", FakeWriter(fail_chapter=2))
    monkeypatch.setattr(llm, "available", lambda s: True)
    p = _project(client)
    client.post(f"/api/movie-projects/{p['id']}/screenplay")
    run_jobs()
    sp = client.get(f"/api/movie-projects/{p['id']}").json()["screenplay"]
    assert sp["source"] == "template" and any("model crashed" in n for n in sp["notes"])
    mem = client.get(f"/api/movie-projects/{p['id']}/memory").json()["memory"]
    assert "Vann" not in {c["name"] for c in mem["character"]}  # the half-written AI cast was dropped


def test_resume_after_restart_keeps_finished_chapters(client, settings, writer):
    from app.context import JobContext
    from app.moviestudio import projects, screenplay
    from app.repository import JobRepo

    p = _project(client)
    client.post(f"/api/movie-projects/{p['id']}/screenplay")
    sp = projects.screenplay(settings, p["id"], 1)
    job = JobRepo(settings).get(sp["job_id"])
    # simulate a run that stopped after the outline and chapter 1
    ol = writer(settings, "outline", screenplay.OUTLINE_SCHEMA)
    for i, ch in enumerate(ol["chapters"]):
        ch["act"] = i + 1
    projects.save_screenplay(settings, p["id"], 1, status="generating", source="ollama:fake", data=ol)
    first = [screenplay._clean(x, i + 1, 1, 1, 20.0, {}) for i, x in enumerate(
        writer(settings, "write chapter 1 of 3, numbered from 1, Write exactly 3 scenes", screenplay.SCENES_SCHEMA)["scenes"])]
    projects.save_scenes(settings, p["id"], 1, first)
    writer.prompts.clear()
    screenplay.run(JobContext(job, settings))
    sp = projects.screenplay(settings, p["id"], 1)
    assert sp["status"] == "ready" and len(sp["scenes"]) == 9 and any("Resumed" in n for n in sp["notes"])
    assert not any("chapters" in x and "Give exactly" in x for x in writer.prompts)  # no new outline
    assert not any("write chapter 1 " in x for x in writer.prompts)  # chapter 1 not rewritten


def test_scene_edit_and_versions(client, run_jobs, writer):
    p = _project(client)
    client.post(f"/api/movie-projects/{p['id']}/screenplay")
    run_jobs()
    assert client.post(f"/api/movie-projects/{p['id']}/screenplay").json()["version"] == 2
    run_jobs()
    d = client.get(f"/api/movie-projects/{p['id']}").json()
    assert [v["version"] for v in d["versions"]] == [2, 1] and d["screenplay_version"] == 2
    r = client.put(f"/api/movie-projects/{p['id']}/screenplays/2/scenes/1",
                   json={"dialogue": [{"character": "Ghost", "line": "Who wakes me?"}], "narration": ""}).json()
    assert r["scene"]["dialogue"][0]["character"] == "Ghost"
    assert any(i["code"] == "unknown_speaker" and i["scene"] == 1 for i in r["continuity"])
    assert client.get(f"/api/movie-projects/{p['id']}/screenplays/2").json()["scenes"][0]["edited"] is True
    assert client.get(f"/api/movie-projects/{p['id']}/screenplays/1").json()["version"] == 1  # old version kept


def test_continuity_detects_repeats_and_empty_scenes(settings):
    from app.moviestudio import memory

    memory.put(settings, "u1", "character", "Dara", {"name": "Dara"})
    scenes = [{"seq": 1, "characters": ["Dara"], "narration": "", "dialogue": [{"character": "Dara", "line": "We must hurry to the river now"}],
               "duration_s": 20},
              {"seq": 2, "characters": ["Dara", "Bopha"], "narration": "", "dialogue": [{"character": "Dara", "line": "We must hurry to the river now"}],
               "duration_s": 20},
              {"seq": 3, "characters": [], "narration": "", "dialogue": [], "duration_s": 20}]
    codes = {(i["code"], i["scene"]) for i in memory.continuity(settings, "u1", scenes, target_seconds=60, lang="en")}
    assert ("repeated_line", 2) in codes and ("unknown_character", 2) in codes and ("empty_scene", 3) in codes


def test_running_screenplay_blocks_a_second_one(client):
    p = _project(client)
    assert client.post(f"/api/movie-projects/{p['id']}/screenplay").status_code == 202
    assert client.post(f"/api/movie-projects/{p['id']}/screenplay").status_code == 409


def test_scenes_without_spoken_text_are_retried_and_alt_keys_mapped(client, run_jobs, monkeypatch):
    """Live bug: qwen2.5:3b filled only the required fields (no narration/dialogue). The schema now requires them, an
    empty chapter is asked again once, and common alternative keys are mapped."""
    from app.moviestudio import screenplay
    from app.providers import llm

    base = FakeWriter()
    calls: dict[int, int] = {}

    def w(settings, prompt, schema, system="", temperature=0.6, extra_options=None):  # noqa: ANN001
        d = base(settings, prompt, schema, system, temperature, extra_options)
        if "chapters" in schema["properties"]:
            return d
        req = schema["properties"]["scenes"]["items"]["required"]
        assert "narration" in req and "dialogue" in req
        ch = int(prompt.split("write chapter ")[1].split(" ")[0])
        calls[ch] = calls.get(ch, 0) + 1
        for s in d["scenes"]:
            if calls[ch] == 1:  # first answer: summary and visual only
                s.pop("narration"), s.pop("dialogue"), s.pop("characters"), s.pop("location")
            elif ch == 2:  # retry answer with other key names
                s["voiceover"], s["lines"], s["setting"] = s.pop("narration"), ["Vann: Mine!", {"Sokha": "Never."}], s.pop("location")
        return d

    monkeypatch.setattr(llm, "generate_json", w)
    monkeypatch.setattr(llm, "available", lambda s: True)
    p = _project(client)
    client.post(f"/api/movie-projects/{p['id']}/screenplay")
    run_jobs()
    sp = client.get(f"/api/movie-projects/{p['id']}").json()["screenplay"]
    assert calls == {1: 2, 2: 2, 3: 2} and sp["source"] == "ollama:fake"
    assert all(s["narration"] for s in sp["scenes"]) and not any(i["code"] == "empty_scene" for i in sp["data"]["continuity"])
    s4 = sp["scenes"][3]
    assert s4["location"] == "Forgotten Temple" and [x["character"] for x in s4["dialogue"]] == ["Vann", "Sokha"] and "Sokha" in s4["characters"]
    assert any("asked again" in n for n in sp["notes"])
    assert "narration" not in screenplay.scenes_schema({"narration": False})["properties"]["scenes"]["items"]["properties"]


def test_translation_timeouts_split_batches_and_failed_version_resumes(client, run_jobs, writer, monkeypatch, settings):
    """Live bug: translating 16 long lines at once timed out and the whole 20-minute screenplay failed. Batches are
    small and split on errors; a line that still fails stays English; a failed version resumes without rewriting."""
    from app.providers import ProviderError, script

    calls: list[int] = []

    def tr(s, lines, t):  # noqa: ANN001
        calls.append(len(lines))
        if len(lines) > 3:
            raise ProviderError("Ollama timed out")
        if any("number 5!" in x for x in lines):
            raise ProviderError("Ollama timed out")
        return [f"{KM} {len(x)}។" for x in lines]

    monkeypatch.setattr(script, "translate_lines", tr)
    p = _project(client, lang="km")
    client.post(f"/api/movie-projects/{p['id']}/screenplay")
    run_jobs()
    sp = client.get(f"/api/movie-projects/{p['id']}").json()["screenplay"]
    assert sp["status"] == "ready" and max(calls) <= 6
    s5 = sp["scenes"][4]
    assert s5["dialogue"][0]["line"].startswith("The gold is mine, number 5")  # kept in English
    assert sp["scenes"][0]["narration"].startswith("ខ្មែរ") and any("still in English" in n for n in sp["notes"])
    # cached translations: a second identical run does not call the AI again for those lines
    n_before = len(calls)
    client.post(f"/api/movie-projects/{p['id']}/screenplay")
    run_jobs()
    assert len(calls) - n_before <= 3  # only the line that failed is retried

    # a failed version (e.g. crash after the chapters) resumes from its saved chapters
    from app.moviestudio import projects

    projects.save_screenplay(settings, p["id"], 2, status="failed", source="ollama:fake",
                             data=projects.screenplay(settings, p["id"], 2)["data"])
    writer.prompts.clear()
    r = client.post(f"/api/movie-projects/{p['id']}/screenplays/2/resume")
    assert r.status_code == 202, r.text
    run_jobs()
    sp = projects.screenplay(settings, p["id"], 2)
    assert sp["status"] == "ready" and any("Resumed" in n for n in sp["notes"]) and not writer.prompts
    assert client.post(f"/api/movie-projects/{p['id']}/screenplays/1/resume").status_code == 409


def test_khmer_topics_are_written_in_english_translated_and_checked(settings, monkeypatch):
    """Live bug: qwen2.5:3b wrote garbled Khmer topics when asked for Khmer directly."""
    from app import topics
    from app.providers import ollama, script

    prompts = []

    def gen(s, prompt, schema, system="", temperature=0.6, extra_options=None):  # noqa: ANN001
        prompts.append(prompt)
        return {"topics": ["How Angkor Wat was built", "Why the Tonle Sap reverses", "How a CPU works"], "_llm": "ollama:qwen2.5:3b"}

    monkeypatch.setattr(ollama, "generate_json", gen)
    # one clean translation, one mixed with Vietnamese letters, one with an acronym (allowed)
    monkeypatch.setattr(script, "translate_lines", lambda s, lines, t: ["របៀបសាងសង់ប្រាសាទអង្គរវត្ត", "ហេតុអ្វីទន្លេសាបហូរ ngược", "CPU ធ្វើការយ៉ាងដូចម្តេច"])
    r = topics.suggest(settings, "history", "km", n=5)
    assert "in English" in prompts[0] and "Khmer script" not in prompts[0]
    assert r["topics"] == ["របៀបសាងសង់ប្រាសាទអង្គរវត្ត", "CPU ធ្វើការយ៉ាងដូចម្តេច"] and "translated to Khmer" in r["source"]
    assert not topics.khmer_topic_ok("ា​ក") and not topics.khmer_topic_ok("Angkor Wat")
    monkeypatch.setattr(script, "translate_lines", lambda s, lines, t: ["ngược ngược"] * len(lines))
    assert topics.suggest(settings, "history", "km", n=5)["source"] == "offline list"  # all bad -> offline list


def test_broken_machine_khmer_is_rejected_and_kept_in_english(client, run_jobs, writer, monkeypatch):
    """Live finding (2026-12-07): qwen2.5:3b 'translated' a narration line into looping, meaningless Khmer."""
    from app.providers import script

    real_bad = "ពិពាល់ទ្រព្យចាស់ចូលជើងស៊ីងៗមានឈ្មោះស្រែងស្រែកមិនមែនមានស៊ីងៗជាផ្សាយមានគ្រាប់ស៊ីងៗស៊ីងៗមានលើផ្ទះស៊ីងៗ"
    assert not script.khmer_translation_ok("The sun sets behind the lush canopy, casting a warm orange glow.", real_bad)
    monkeypatch.setattr(script, "translate_lines", lambda s, lines, t: [real_bad if "jungle was quiet" in x else f"{KM} {i}។"
                                                                        for i, x in enumerate(lines)])
    p = _project(client, lang="km")
    client.post(f"/api/movie-projects/{p['id']}/screenplay")
    run_jobs()
    sp = client.get(f"/api/movie-projects/{p['id']}").json()["screenplay"]
    sc = sp["scenes"][0]
    assert sc["narration"].startswith("The jungle was quiet") and "narration_en" not in sc  # not replaced by garbage
    assert sc["dialogue"][0]["line"].startswith(KM) and any("still in English" in n for n in sp["notes"])


def test_resume_marks_the_version_as_generating(client, run_jobs, writer, settings):
    from app.moviestudio import projects

    p = _project(client)
    client.post(f"/api/movie-projects/{p['id']}/screenplay")
    run_jobs()
    sp = projects.screenplay(settings, p["id"], 1)
    projects.save_screenplay(settings, p["id"], 1, status="failed", source=sp["source"], data=sp["data"])
    assert client.post(f"/api/movie-projects/{p['id']}/screenplays/1/resume").status_code == 202
    assert projects.screenplay(settings, p["id"], 1)["status"] == "generating"
    assert client.post(f"/api/movie-projects/{p['id']}/screenplay").status_code == 409  # no second writer meanwhile


def test_mixed_script_khmer_is_rejected():
    """Live finding (2026-12-07, gemma3:4b): 'Khmer' lines with Thai, Devanagari, Korean, Cyrillic or Arabic words."""
    from app.providers import script

    en = "I am the guardian of this place, child. The temple is not just a temple."
    assert script.khmer_translation_ok(en, KM + "។")
    for slip in ("ลูก", "रक्षक", "건", "пі", "بلکہ", "抜き", "លౌត", "ថాం", "ធម្មជាតិ।"):
        assert not script.khmer_translation_ok(en, f"{KM} {slip}។"), slip
    assert not script.khmer_translation_ok(en, "{" + KM + "}")


def test_retranslate_fixes_only_failing_lines_and_keeps_edits(client, run_jobs, writer, monkeypatch, settings):
    from app.moviestudio import projects
    from app.providers import script

    monkeypatch.setattr(script, "translate_lines", lambda s, lines, t: [f"{KM} {i}។" for i, _ in enumerate(lines)])
    p = _project(client, lang="km")
    client.post(f"/api/movie-projects/{p['id']}/screenplay")
    run_jobs()
    sp = projects.screenplay(settings, p["id"], 1)
    scenes = sp["scenes"]
    good_line = scenes[0]["dialogue"][0]["line"]
    scenes[0]["narration"] = KM + " เพื่อ"  # slipped past the old gate
    scenes[1]["narration_en"] = scenes[1].get("narration_en") or "x"
    scenes[1]["narration"], scenes[1]["edited"] = KM + " 건", True  # edited by hand: kept
    projects.save_scenes(settings, p["id"], 1, scenes)
    assert client.post(f"/api/movie-projects/{p['id']}/screenplays/1/retranslate").status_code == 202
    assert projects.screenplay(settings, p["id"], 1)["status"] == "generating"
    calls = []
    monkeypatch.setattr(script, "translate_lines", lambda s, lines, t: calls.append(lines) or [f"{KM} ថ្មី។" for _ in lines])
    run_jobs()
    sp = projects.screenplay(settings, p["id"], 1)
    assert sp["status"] == "ready"
    assert sp["scenes"][0]["narration"] in (f"{KM} ថ្មី។",) or script.khmer_translation_ok(sp["scenes"][0]["narration_en"], sp["scenes"][0]["narration"])
    assert "เพื่อ" not in sp["scenes"][0]["narration"] and sp["scenes"][0]["narration_en"].startswith("The jungle")
    assert sp["scenes"][1]["narration"] == KM + " 건"  # edited scene untouched
    assert sp["scenes"][0]["dialogue"][0]["line"] == good_line  # good lines are not translated again
    assert any(n.startswith("Re-translated: 1 line") for n in sp["notes"])


def test_retranslate_refuses_english_and_unfinished(client, run_jobs, writer, settings):
    p = _project(client)
    client.post(f"/api/movie-projects/{p['id']}/screenplay")
    run_jobs()
    assert client.post(f"/api/movie-projects/{p['id']}/screenplays/1/retranslate").status_code == 409
    k = _project(client, lang="km")
    assert client.post(f"/api/movie-projects/{k['id']}/screenplays/1/retranslate").status_code == 404


def test_editing_a_translated_scene_keeps_the_english_originals(client, run_jobs, writer, monkeypatch):
    from app.providers import script

    monkeypatch.setattr(script, "translate_lines", lambda s, lines, t: [f"{KM} {i}។" for i, _ in enumerate(lines)])
    p = _project(client, lang="km")
    client.post(f"/api/movie-projects/{p['id']}/screenplay")
    run_jobs()
    sc = client.get(f"/api/movie-projects/{p['id']}/screenplays/1").json()["scenes"][0]
    d0 = sc["dialogue"][0]
    # the page's editor sends only speaker + Khmer text: the English original must survive
    r = client.put(f"/api/movie-projects/{p['id']}/screenplays/1/scenes/1",
                   json={"dialogue": [{"character": d0["character"], "line": "ខ្ញុំកែប្រែ។"}], "narration": "និទានថ្មី។"}).json()
    assert r["scene"]["dialogue"][0]["line_en"] == d0["line_en"] and r["scene"]["narration_en"] == sc["narration_en"]
    # a line that was still English can be given its Khmer text and its English original together
    r = client.put(f"/api/movie-projects/{p['id']}/screenplays/1/scenes/1",
                   json={"narration": "និទាន។", "narration_en": "The jungle.",
                         "dialogue": [{"character": "Sokha", "line": "សួស្តី។", "line_en": "Hello."}]}).json()
    assert r["scene"]["narration_en"] == "The jungle." and r["scene"]["dialogue"][0]["line_en"] == "Hello."


def test_manual_khmer_edit_updates_the_still_in_english_note(client, run_jobs, writer, monkeypatch):
    from app.providers import script

    monkeypatch.setattr(script, "translate_lines", lambda s, lines, t: ["ngược"] * len(lines))  # everything rejected
    p = _project(client, lang="km")
    client.post(f"/api/movie-projects/{p['id']}/screenplay")
    run_jobs()
    sp = client.get(f"/api/movie-projects/{p['id']}/screenplays/1").json()
    assert any("still in English" in n for n in sp["notes"])
    for sc in sp["scenes"]:
        client.put(f"/api/movie-projects/{p['id']}/screenplays/1/scenes/{sc['seq']}",
                   json={"narration": KM + "។", "narration_en": sc["narration"],
                         "dialogue": [d | {"line": KM + "។", "line_en": d["line"]} for d in sc["dialogue"]]})
    notes = client.get(f"/api/movie-projects/{p['id']}/screenplays/1").json()["notes"]
    assert not any("still in English" in n for n in notes)


def test_owner_decides_who_is_seen_before_generation(client, run_jobs, writer):
    p = _project(client)
    client.post(f"/api/movie-projects/{p['id']}/screenplay")
    run_jobs()
    r = client.put(f"/api/movie-projects/{p['id']}/screenplays/1/scenes/1", json={"characters": [" Vann ", "Vann", ""], "visual": "Vann waves."}).json()["scene"]
    assert r["characters"] == ["Vann"] and r["visual"] == "Vann waves." and r["narration"]
