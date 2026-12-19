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
