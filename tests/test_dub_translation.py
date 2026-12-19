from types import SimpleNamespace

from app.providers.transcribe import subtitle_segments


def test_word_boundaries():
    words = [SimpleNamespace(start=i, end=i+1, word=w) for i, w in enumerate(["Hi!", " Wow,"] + [" a"]*7 + [" b"*39, " end"])]
    result = list(subtitle_segments([SimpleNamespace(words=words)]))
    assert [(s.start, s.end) for s in result] == [(0, 1), (1, 2), (2, 8), (8, 10), (10, 11)]
    assert all(len(s.text.strip()) <= 80 for s in result)
