"""Picture options of a finished episode: a separate copy, the episode itself stays untouched."""
import hashlib
import subprocess

import pytest

from app.assistant.episode_look import Look, on_screen, one_at_a_time
from app.media.captions import Cue
from app.media.ffmpeg import probe
from conftest import upload
from test_episodes import KM, URL, film, packets, plan, project, silent_bed  # noqa: F401

BOX = {"mode": "box", "x": 0, "y": 80, "w": 100, "h": 20}


def pixels(path, at, crop):
    """Mean colour (r, g, b) of a piece of one picture."""
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(at), "-i", str(path), "-vf", f"crop={crop},scale=1:1:flags=area,format=rgb24", "-frames:v", "1", "-f", "rawvideo", "-"],
                         capture_output=True, check=True).stdout
    return tuple(raw[:3])


def brightest(path, at, crop):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(at), "-i", str(path), "-vf", f"crop={crop},format=gray", "-frames:v", "1", "-f", "rawvideo", "-"],
                         capture_output=True, check=True).stdout
    return max(raw)


@pytest.fixture()
def logo(client, tmp_path):
    from PIL import Image

    im = Image.new("RGBA", (200, 100), (0, 0, 0, 0))
    im.paste((255, 0, 0, 255), (0, 0, 100, 100))  # right half is transparent
    im.save(tmp_path / "logo.png")
    return upload(client, tmp_path / "logo.png")["id"]


def test_copy_with_cover_captions_and_logo(client, run_jobs, film, logo, settings, fake_tts, silent_bed):  # noqa: F811
    pid, _ = project(client, film, [(35, 38), (70, 72)])
    out = plan(client, run_jobs, title="Family", asset_id=film, project_id=pid, mode="manual", cuts=[30, 60])
    eid, (quiet, second, _) = out["id"], (x["id"] for x in out["parts"])
    client.post(f"/api/assistant/dubbing-projects/{pid}/voices", json={"authorized": True, "online_voice": True})
    run_jobs()
    look = {"region": BOX, "captions": True, "logo": logo, "corner": "top-left", "logo_width": 20}
    body = {"look": look, "parts": [second], "authorized": True}
    assert client.post(f"{URL}/{eid}/look", json=body).status_code == 409  # the episode does not exist yet
    client.post(f"{URL}/{eid}/make", json={"source": "project", "authorized": True, "online_voice": True})
    run_jobs()
    before = client.get(f"{URL}/{eid}").json()["parts"]
    assert [x["state"] for x in before] == ["done"] * 3 and before[1]["looks"] == {}
    episode = settings.jobs_dir / before[1]["job"] / "out" / "Family_EP02.mp4"
    same = hashlib.sha256(episode.read_bytes()).hexdigest()

    assert client.post(f"{URL}/{eid}/look", json=body | {"authorized": False}).status_code == 403
    assert client.post(f"{URL}/{eid}/look", json=body | {"look": {}}).status_code == 422
    assert client.post(f"{URL}/{eid}/look", json=body | {"look": look | {"region": BOX | {"h": 30}}}).status_code == 422
    assert client.post(f"{URL}/{eid}/look", json=body | {"look": look | {"logo": film}}).status_code == 422
    silent = client.post(f"{URL}/{eid}/look", json=body | {"parts": [quiet]})
    assert silent.status_code == 409 and "EP01" in silent.json()["detail"]

    for sample in (True, False):
        assert client.post(f"{URL}/{eid}/look", json=body | {"sample": sample}).status_code == 201
        assert client.post(f"{URL}/{eid}/look", json=body).status_code == 409
        run_jobs()
    row = client.get(f"{URL}/{eid}").json()["parts"][1]
    assert {k: v["state"] for k, v in row["looks"].items()} == {"full": "done", "sample": "done"}, row["looks"]
    assert row["looks"]["full"]["current"]
    copy = settings.jobs_dir / row["looks"]["full"]["id"] / "out" / "Family_EP02_KH.mp4"
    short = settings.jobs_dir / row["looks"]["sample"]["id"] / "out" / "Family_EP02_sample.mp4"
    assert client.get(row["looks"]["full"]["video"]).status_code == 200
    assert hashlib.sha256(episode.read_bytes()).hexdigest() == same and packets(copy) == packets(episode)
    assert [x["codec_type"] for x in probe(copy)["streams"]] == ["video", "audio", "audio"]
    assert float(probe(short)["format"]["duration"]) == pytest.approx(20, abs=0.3)
    # Covered: black without speech, light letters while somebody speaks (line at 35 to 38 s of the film, episode starts at 30 s).
    band = "160:14:0:74"
    assert brightest(copy, 20, band) < 30 and brightest(episode, 20, band) > 60
    assert brightest(copy, 6.2, band) > 90
    # The logo keeps its transparent half and does not hide the rest of the picture.
    red, green, blue = pixels(copy, 20, "10:10:6:5")
    assert red > 180 and green < 70 and blue < 70
    for a, b in zip(pixels(copy, 20, "10:10:22:5"), pixels(episode, 20, "10:10:22:5"), strict=True):
        assert abs(a - b) < 25

    from app.publish.service import PublishError, video_path

    with pytest.raises(PublishError):
        video_path(settings, row["looks"]["full"]["id"], copy.name)
    # A new version of the episode: the old copy no longer belongs to it.
    client.post(f"{URL}/{eid}/make", json={"source": "original", "authorized": True, "parts": [second]})
    assert client.get(f"{URL}/{eid}").json()["parts"][1]["looks"] == {}


def test_development_mode_stops_the_fourth_episode(client, run_jobs, film):  # noqa: F811
    pid, _ = project(client, film, [(5, 7)])
    out = plan(client, run_jobs, title="Family", asset_id=film, project_id=pid, mode="fixed", minutes=0.5)
    client.post(f"{URL}/{out['id']}/make", json={"source": "original", "authorized": True})
    run_jobs()
    body = {"look": {"region": BOX}, "authorized": True}
    assert client.post(f"{URL}/{out['id']}/look", json=body | {"parts": [out["parts"][3]["id"]]}).status_code == 403
    allowed = client.post(f"{URL}/{out['id']}/look", json=body | {"parts": [out["parts"][2]["id"]]})
    assert allowed.status_code == 201 and [bool(x["looks"]) for x in allowed.json()["parts"]] == [False, False, True, False]


def test_no_caption_is_lost_or_drawn_over_another():
    cues = one_at_a_time([Cue(0, 3, "ក"), Cue(2, 4, "ខ"), Cue(2.3, 5, "គ"), Cue(6, 7, "ឃ")])
    assert [(c.start, c.end, c.text) for c in cues] == [(0, 2, "ក"), (2, 5, "ខ\nគ"), (6, 7, "ឃ")]
    long = [Cue(0, 9, (KM + " ") * 12)]
    for region, rows in ((None, 2), ({**BOX, "y": 85, "h": 10}, 1), (BOX, 2)):
        shown, _, at = on_screen(long, Look(region=region, captions=True), (1920, 1080))
        assert max(c.text.count("\n") + 1 for c in shown) <= rows and all(a.end <= b.start for a, b in zip(shown, shown[1:]))
        assert "".join("".join(c.text.split()) for c in shown).replace("\u200b", "") == "".join(long[0].text.split()).replace("\u200b", "")
        assert (at is None) == (region is None)
