"""Animated word-level captions and the progress-bar effect."""

from __future__ import annotations

import subprocess

from app.media import captions as cap
from app.media.ffmpeg import media_info

BS = "\\"


def test_word_highlight_uses_word_timings_and_colours_one_word():
    c = cap.Cue(1.0, 3.0, "Drink water\nevery morning",
                words=[(1.1, 1.5, "Drink"), (1.5, 2.0, "water"), (2.0, 2.4, "every"), (2.4, 2.9, "morning")])
    ev = cap.word_events(c, "word_highlight", "#FFD400")
    assert [round(a, 2) for a, _, _ in ev] == [1.0, 1.5, 2.0, 2.4]  # line shown from the cue start
    assert ev[-1][1] == 3.0
    for _, _, text in ev:
        assert text.count(BS + "c&H00D4FF&") == 1  # #FFD400 -> BGR 00D4FF, exactly one highlighted word
        assert BS + "N" in text  # line break kept
        plain = "".join(p.split("}", 1)[-1] for p in text.split("{"))
        assert plain.replace(BS + "N", "\n") == "Drink water\nevery morning"
    spoken = [t.split("c&H00D4FF&", 1)[1].split("}", 1)[1].split("{", 1)[0] for _, _, t in ev]
    assert spoken == ["Drink", "water", "every", "morning"]


def test_typewriter_and_word_pop_hide_later_words_without_reflow():
    c = cap.Cue(0.0, 2.0, "one two three")
    tw = cap.word_events(c, "typewriter")
    assert len(tw) == 3
    assert cap.HIDDEN in tw[0][2] and cap.HIDDEN in tw[1][2] and cap.HIDDEN not in tw[2][2]
    assert tw[0][2].index("one") < tw[0][2].index(cap.HIDDEN) < tw[0][2].index("two")  # later words laid out, hidden
    pop = cap.word_events(c, "word_pop")
    assert all(cap.POP_IN in t for _, _, t in pop)
    assert pop[1][2].index(cap.POP_IN) < pop[1][2].index("two")


def test_khmer_word_animation_never_splits_grapheme_clusters():
    text = "ស្ត្រីខ្មែរនិងការអប់រំគឺជាគន្លឹះ"
    c = cap.Cue(0.0, 3.0, text)
    for anim in cap.WORD_ANIMATIONS:
        ev = cap.word_events(c, anim, "#FFD400")
        assert len(ev) >= 2
        for _, _, t in ev:
            pieces = [p.split("}", 1)[1] if "}" in p else p for p in t.split("{")]
            assert "".join(pieces) == text
            for piece in pieces:  # no piece starts with a COENG or dependent vowel sign
                if piece:
                    assert piece[0] != cap.COENG and not ("ា" <= piece[0] <= "៓")


def test_to_ass_emits_one_event_per_unit_for_word_animations():
    cues = [cap.Cue(0, 2, "Hello there friend"), cap.Cue(2, 3, "Bye")]
    ass = cap.to_ass(cues, (1080, 1920), font="Noto Sans Khmer", font_size=60, animation="word_pop")
    assert ass.count("Dialogue: 0,") == 4
    assert "word_highlight" in cap.ANIMATIONS and "typewriter" in cap.ANIMATIONS


def _frame(path, t: float, out):
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-ss", str(t), "-i", str(path), "-frames:v", "1", str(out)],
                   check=True)
    from PIL import Image

    return Image.open(out).convert("RGB")


def test_progress_bar_and_word_captions_render(client, settings, run_jobs, tmp_path):
    from test_api_render import wait_done

    sb = {"lang": "en", "scenes": [{"duration": 2, "narration": "First scene words."},
                                   {"duration": 2, "narration": "Second scene words."}]}
    body = {"mode": "text", "storyboard": sb, "options": {
        "quality": "preview", "voice": {"provider": "none"},
        "effects": {"progress_bar": True}, "brand": {"accent": "#FF0000"},
        "captions": {"animation": "word_highlight"}}}
    jid = client.post("/api/render/story", json=body).json()["id"]
    run_jobs()
    job = wait_done(client, jid)
    assert job["status"] == "done", job
    out = settings.jobs_dir / jid / "out" / "reel.mp4"
    info = media_info(out)
    assert (info.width, info.height) == (720, 1280)
    total = info.duration

    def red_width(t: float) -> int:
        im = _frame(out, t, tmp_path / f"f{t}.png")
        y = im.height - 3
        return sum(1 for x in range(im.width) if (lambda p: p[0] > 180 and p[1] < 90 and p[2] < 90)(im.getpixel((x, y))))

    early, late = red_width(total * 0.25), red_width(total * 0.75)
    assert 0.15 * 720 < early < 0.35 * 720, early
    assert 0.65 * 720 < late < 0.85 * 720, late


def test_boxed_word_captions_draw_one_box_per_line():
    cues = [cap.Cue(0, 2, "Hello there friend")]
    ass = cap.to_ass(cues, (1080, 1920), font="Noto Sans", font_size=60, style="boxed", animation="word_highlight")
    lines = [ln for ln in ass.splitlines() if ln.startswith("Dialogue:")]
    assert len(lines) == 4  # one background box event + one event per word
    assert lines[0].startswith("Dialogue: 0,") and lines[0].endswith("Hello there friend")
    words = lines[1:]
    assert all(ln.startswith("Dialogue: 1,") and cap.NO_BOX in ln for ln in words)
    assert all("fscx110" not in ln for ln in words)  # a scaled word would outgrow the shared box
    # after the highlighted word the style reset must keep the box hidden
    assert all(ln.count("3a&HFF&") == 2 for ln in words)
    plain = cap.to_ass(cues, (1080, 1920), font="Noto Sans", font_size=60, style="bold", animation="word_highlight")
    assert "fscx110" in plain and cap.NO_BOX not in plain
