from types import SimpleNamespace

from app.providers.transcribe import subtitle_segments


def test_word_boundaries():
    words = [SimpleNamespace(start=i, end=i+1, word=w) for i, w in enumerate(["Hi!", " Wow,"] + [" a"]*7 + [" b"*39, " end"])]
    result = list(subtitle_segments([SimpleNamespace(words=words)]))
    assert [(s.start, s.end) for s in result] == [(0, 1), (1, 2), (2, 8), (8, 10), (10, 11)]
    assert all(len(s.text.strip()) <= 80 for s in result)


def test_context_and_retry(settings, monkeypatch):
    import pytest

    from app.assistant.translate import khmer_subtitles
    from app.providers import ProviderError, gemini

    answers = iter(["a\n ", "សួស្តី\nបាទ", "", "a"])
    monkeypatch.setattr(gemini, "subtitle_text", lambda *args: next(answers))
    rows = [{"start": i, "end": i+1, "text": "Hello"} for i in range(2)]
    assert khmer_subtitles(settings, rows, None)[0] == ["សួស្តី", "បាទ"]
    with pytest.raises(ProviderError, match="twice"):
        khmer_subtitles(settings, rows, None)


def test_picture_filter():
    import subprocess

    from app.assistant.translate import picture_filter

    for mode in ("box", "blur"):
        region = dict(mode=mode, x=10, y=50, w=80, h=50)
        graph = picture_filter((320, 180), region, "ass=captions.ass")
        assert ("drawbox=x=32:y=90:w=256:h=90" if mode == "box" else "crop=256:90:32:90") in graph
        assert graph.index("drawbox" if mode == "box" else "overlay") < graph.index("ass=")
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=320x180:duration=0.1",
                        "-vf", picture_filter((320, 180), region), "-f", "null", "-"], check=True)


def test_alphabet_and_counting_are_spoken_as_ranges():
    from string import ascii_uppercase

    from app.assistant.translate import group_lists

    words = ["Sing A,", *(c + "," for c in ascii_uppercase[1:-1]), "to Z,", "Then stop."]
    cues = [dict(start=i*.25, end=i*.25+.2, text=w) for i, w in enumerate(words)]
    result = group_lists(cues)
    assert [x["text"] for x in result] == ["Sing", "A to Z", "Then stop."]
    assert result[1]["start"] == cues[0]["end"] and result[1]["end"] == cues[-2]["end"]
    assert result[-1] == cues[-1] and cues[0]["text"] == "Sing A,"
    assert group_lists(cues[1:4]) == cues[1:4]
    numbers = [dict(start=i, end=i+.6, text=str(i)+",") for i in range(1, 6)]
    assert group_lists(numbers)[0]["text"] == "1 to 5"
    numbers[2]["text"] = "9,"
    assert group_lists(numbers) == numbers


def test_khmer_retry_for_latin_letters(monkeypatch, settings):
    from app.assistant.translate import khmer_subtitles
    from app.providers import gemini

    replies = iter(["A ដល់ Z", "អេ ដល់ ហ្ស៊ី"])
    monkeypatch.setattr(gemini, "subtitle_text", lambda *args: next(replies))
    texts, _ = khmer_subtitles(settings, [dict(start=0, end=3, text="A to Z")], None)
    assert texts == ["អេ ដល់ ហ្ស៊ី"]


def test_subtitle_quota_preserves_retry_details(settings, monkeypatch):
    import httpx
    import pytest

    from app.providers import gemini

    monkeypatch.setattr(gemini, "_slow", {})
    monkeypatch.setattr(gemini, "api_key", lambda s: "test")
    for detail, expected in [
        ({"retryDelay": "8.2s"}, "9 seconds"),
        ({"violations": [{"quotaId": "RequestsPerDayPerProject"}]}, "Daily limit"),
        ({}, "No reset time"),
    ]:
        error = {"message": "private " * 80, "details": [detail]}
        response = httpx.Response(429, json={"error": error})
        monkeypatch.setattr(gemini.httpx, "post", lambda *args, response=response, **kw: response)
        with pytest.raises(gemini.QuotaExceeded, match=expected) as exc:
            gemini.subtitle_text(settings, "gemini-test", "test", "test")
        assert "private" not in str(exc.value) and "429" in str(exc.value)


def test_batch_review_keeps_segment_boundaries(settings, monkeypatch):
    from app import khmer_quality
    from app.assistant.translate import khmer_subtitles
    from app.providers import gemini

    calls = []
    monkeypatch.setattr(gemini, "subtitle_text", lambda *a: "សួស្តី\nបាទ")

    def review(s, text, **kwargs):
        calls.append(text)
        return {"text": "សួស្តីបាទ"}

    monkeypatch.setattr(khmer_quality, "improve", review)
    rows = [dict(start=i, end=i+1, text="Test") for i in range(2)]
    assert khmer_subtitles(settings, rows, None)[0] == ["សួស្តី", "បាទ"]
    assert calls == ["សួស្តី\nបាទ"]


def test_a_daily_limit_is_asked_once_and_names_its_end(settings, monkeypatch):
    import httpx
    import pytest

    from app.providers import gemini

    monkeypatch.setattr(gemini, "api_key", lambda s: "test")
    asked = []

    def post(url, **kw):
        asked.append(url.split("models/")[1].split(":")[0])
        return httpx.Response(429, json={"error": {"message": "quota", "details": [
            {"violations": [{"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}]}, {"retryDelay": "21600s"}]}})

    monkeypatch.setattr(gemini.httpx, "post", post)
    with pytest.raises(gemini.ProviderError, match=r"about 6\.0 hours"):
        gemini.generate_json(settings, "x", {"type": "object"})
    first = len(asked)
    assert first == len(set(asked)) >= 2  # every model once
    with pytest.raises(gemini.QuotaExceeded, match=r"about 6\.0 hours.*Finished work is kept"):
        gemini.generate_json(settings, "x", {"type": "object"})
    assert len(asked) == first
