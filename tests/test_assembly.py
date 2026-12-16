"""AI Movie Studio A12: movie assembly — title card, credits, music + ambience under the voices, loudness and
subtitles (real FFmpeg, fake text AI / TTS / image service)."""

import json
import subprocess

from tests.test_storyboard import _storyboard, fakes, writer  # noqa: F401 - pytest fixtures


def _two_scenes(client, run_jobs, monkeypatch, settings):  # noqa: ANN001
    """A storyboard cut down to its first two scenes (keeps the test fast), both rendered in preview."""
    from app.moviestudio import storyboard

    p, sb = _storyboard(client, run_jobs, monkeypatch)
    storyboard.save(settings, p["id"], 1, frames=sb["frames"][:2])
    assert client.post(f"/api/movie-projects/{p['id']}/storyboards/1/render", json={"quality": "preview"}).status_code == 202
    run_jobs()
    return p


def _streams(path) -> list[dict]:  # noqa: ANN001
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,codec_name:stream_tags=language",
                          "-of", "json", str(path)], capture_output=True, text=True, check=True).stdout
    return json.loads(out)["streams"]


def test_movie_has_titles_credits_music_ambience_and_subtitles(client, run_jobs, writer, monkeypatch, fakes, settings):  # noqa: F811
    from app.media.ffmpeg import media_info
    from app.moviestudio import assembly

    p = _two_scenes(client, run_jobs, monkeypatch, settings)
    pid = p["id"]
    r = client.post(f"/api/movie-projects/{pid}/storyboards/1/assemble", json={"music": "calm"})
    assert r.status_code == 202, r.text
    assert client.post(f"/api/movie-projects/{pid}/storyboards/1/assemble", json={}).status_code == 409  # one job at a time
    run_jobs()
    sb = client.get(f"/api/movie-projects/{pid}/storyboards/1").json()
    job = client.get(f"/api/jobs/{sb['job_id']}").json()
    assert job["status"] == "done", job["error"]
    m = sb["movie"]["preview"]
    assert sb["status"] == "ready" and m["scenes"] == 2 and "not AI video" in m["label"]
    clips = sum(f["render"]["preview"]["duration"] for f in sb["frames"])
    assert abs(m["duration"] - (m["title_seconds"] + clips + m["credits_seconds"])) < 1.0
    assert (m["title_seconds"], m["credits_seconds"]) == assembly.card_seconds(clips, 99)  # shortened with the film
    assert "CC0" in m["music"] and m["ducking"] is True and set(m["ambience"]) == {"1", "2"}  # one bed per scene
    # loudness-normalised for phones (EBU R128 measured on the result)
    assert m["lufs"] is not None and -19 <= m["lufs"] <= -13 and m["true_peak"] <= 0

    path = settings.data_dir / "movies" / pid / m["file"]
    info = media_info(path)
    assert (info.width, info.height) == (720, 1280) and info.has_audio and info.vcodec == "h264"
    kinds = [(x["codec_type"], x.get("codec_name"), (x.get("tags") or {}).get("language")) for x in _streams(path)]
    assert ("subtitle", "mov_text", "khm") in kinds and ("subtitle", "mov_text", "eng") in kinds

    # subtitle files on the movie timeline: Khmer lines and their English originals, starting after the title card
    km = (settings.data_dir / "movies" / pid / m["subtitles"]["km"]).read_text(encoding="utf-8")
    en = (settings.data_dir / "movies" / pid / m["subtitles"]["en"]).read_text(encoding="utf-8")
    assert "ក" <= km.split("\n")[2][0] <= "៿" and "00:00:04," in km.split("\n")[1]
    assert en.count("-->") >= 2 and not any("ក" <= ch <= "៿" for ch in en)
    assert (settings.data_dir / "movies" / pid / m["subtitles"]["km"].replace(".srt", ".vtt")).read_text(encoding="utf-8").startswith("WEBVTT")

    files = f"/api/movie-projects/{pid}/movie-files"
    assert client.get(f"{files}/{m['file']}").status_code == 200
    assert client.get(f"{files}/{m['subtitles']['km']}").status_code == 200
    assert client.get(f"{files}/roughcut-sb1-preview.mp4").status_code == 404  # only finished movie files here
    assert client.get(f"{files}/..%2F..%2Fstudio.db").status_code in (404, 422)


def test_assembly_needs_rendered_unchanged_scenes_and_valid_music(client, run_jobs, writer, monkeypatch, fakes, settings):  # noqa: F811
    from app.moviestudio import storyboard

    p, sb = _storyboard(client, run_jobs, monkeypatch)
    pid = p["id"]
    storyboard.save(settings, pid, 1, frames=sb["frames"][:2])
    r = client.post(f"/api/movie-projects/{pid}/storyboards/1/assemble", json={})
    assert r.status_code == 409 and "render it in preview quality first" in r.text
    client.post(f"/api/movie-projects/{pid}/storyboards/1/render", json={})
    run_jobs()
    assert client.post(f"/api/movie-projects/{pid}/storyboards/1/assemble", json={"quality": "final"}).status_code == 409
    assert client.post(f"/api/movie-projects/{pid}/storyboards/1/assemble", json={"music": "0" * 32}).status_code == 422
    assert client.post(f"/api/movie-projects/{pid}/storyboards/1/assemble", json={"music_volume": 3}).status_code == 422
    # a camera move changed after the render: that scene must be rendered again first
    client.put(f"/api/movie-projects/{pid}/storyboards/1/frames/2", json={"move": "pan_up"})
    r = client.post(f"/api/movie-projects/{pid}/storyboards/1/assemble", json={})
    assert r.status_code == 409 and "Scene 2 changed after it was rendered" in r.text
    # a new picture must be looked at again
    client.post(f"/api/movie-projects/{pid}/storyboards/1/approve", json={"seqs": [1], "approved": False})
    assert "Scene 1: approve its picture first" in client.post(f"/api/movie-projects/{pid}/storyboards/1/assemble", json={}).text


def test_no_music_and_no_titles(client, run_jobs, writer, monkeypatch, fakes, settings):  # noqa: F811
    p = _two_scenes(client, run_jobs, monkeypatch, settings)
    client.post(f"/api/movie-projects/{p['id']}/storyboards/1/assemble",
                json={"music": "none", "titles": False, "credits": False, "ambience": False, "ducking": False})
    run_jobs()
    m = client.get(f"/api/movie-projects/{p['id']}/storyboards/1").json()["movie"]["preview"]
    assert m["music"] is None and m["title_seconds"] == 0 and m["credits_seconds"] == 0 and m["ambience"] == {}
    assert m["lufs"] is not None


def test_ambience_credits_and_cards():
    from app.moviestudio import assembly

    assert assembly.ambience_for({"location": "The Hidden Temple"}) == "temple"
    assert assembly.ambience_for({"location": "Jungle", "lighting": "moonlight at night"}) == "night"
    assert assembly.ambience_for({"location": "New World", "visual": "a radiant portal"}) == "magic"
    assert assembly.ambience_for({"location": "Market"}) == "room"
    # live finding: the location decides ("glowing" in a jungle scene made it "magic"); whole words only ("stark")
    assert assembly.ambience_for({"location": "Jungle", "visual": "the stone tablet glowing", "lighting": "a stark contrast"}) == "jungle"
    assert assembly.ambience_for({"location": "ព្រៃ"}) == "jungle"
    ass = assembly._ass((720, 1280), "Noto Sans Khmer", {"Title": (54, "&H00FFFFFF", True)}, "x", 4.5)
    assert "Dialogue: 0,0:00:00.00,0:00:04.50,Title" in ass and "PlayResX: 720" in ass
    text, styles, n = assembly.credits_text([("", "Title"), ("Cast", "")] + [("", f"Name {i}") for i in range(40)], (720, 1280))
    assert n == 44 and styles["Line"][0] * 1.5 * n <= 1280 * 0.86 + 30  # 42 rows + a gap before "Cast" and the last line
    assert assembly._esc("a {\\b1} b") == "a (/b1) b"  # no ASS override injection from story text


def test_cards_are_in_proportion_and_a_khmer_film_opens_in_khmer():
    from app.moviestudio import assembly

    assert assembly.card_seconds(300, 20) == (4.5, 9.0)
    assert assembly.card_seconds(21, 20) == (2.52, 4.2)  # 20 s of story: no 10 s of still credits
    sp = {"data": {"title": "The flute maker", "title_km": "ជាងខ្លុយ"}}
    text, _ = assembly.title_text({"title": "The flute maker"}, sp, (1080, 1920))
    assert text.startswith("ជាងខ្លុយ") and "The flute maker" in text
    assert assembly.title_text({"title": "ខ្លុយ"}, sp, (1080, 1920))[0].startswith("ខ្លុយ")  # the owner's Khmer title stays


def test_poster_frame_is_taken_where_no_caption_is_shown():
    from app.media.captions import Cue
    from app.moviestudio.promo import clean_moment

    at, clean = clean_moment(4.5, 14.5, [Cue(4.9, 8.6, "a"), Cue(9.0, 11.0, "b")])
    assert clean and 11.0 < at < 14.0
    assert clean_moment(0, 4, [Cue(0, 4, "a")]) == (2.0, False)
