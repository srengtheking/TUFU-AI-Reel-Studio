"""Copyright and monetization readiness: licences, imported-footage confirmation gate, originality, near-duplicates."""

from __future__ import annotations

import json
import shutil
import subprocess
import time

import pytest

from app.assistant import rights


def _mp4(path, src: str) -> None:
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", f"{src}=s=720x1280:r=30,trim=duration=4",
                    "-f", "lavfi", "-i", "sine=f=440:d=4:sample_rate=48000", "-c:v", "libx264", "-preset", "ultrafast",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(path)], check=True, timeout=120)


@pytest.fixture(scope="module")
def clips(tmp_path_factory):
    d = tmp_path_factory.mktemp("rights")
    a, b = d / "a.mp4", d / "b.mp4"
    _mp4(a, "testsrc")
    _mp4(b, "mandelbrot")
    return a, b


def _job(settings, video, kind="story", params=None, meta=None, title="Angkor"):
    from app.repository import JobRepo

    repo = JobRepo(settings)
    j = repo.create(kind, params or {"mode": "text"}, title=title)
    out = settings.jobs_dir / j["id"] / "out"
    out.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(video, out / "reel.mp4")
    if meta is not None:
        (out / "metadata.json").write_text(json.dumps(meta), encoding="utf-8")
    repo.finish(j["id"], ["reel.mp4"], {"storyboard": {"title": title, "lang": "en", "scenes": [{"narration": "Angkor Wat at dawn."}]}})
    return j["id"]


def test_classify_license():
    c = rights.classify_license
    assert c("CC BY-NC 4.0")["code"] == "non_commercial" and c("CC BY-NC 4.0")["commercial"] is False
    assert c("CC BY-ND 4.0")["derivatives"] is False
    assert c("CC BY-SA 4.0")["code"] == "cc_by" and c("CC BY 4.0")["needs_credit"] is True
    assert c("CC0 (generated locally by TUFU)")["code"] == "public_domain"
    assert c("Pexels License")["commercial"] is True and c("user-owned")["code"] == "own"
    assert c("")["commercial"] is None and c("some custom deal")["code"] == "other"


def test_licences_attribution_and_non_commercial(client, settings, clips):
    meta = {"visuals": ["stock photo (animated still: zoom) from Pexels"], "assets": [
        {"asset_id": "x1", "name": "temple.jpg", "source": "wikimedia", "license": "CC BY-SA 4.0", "attribution": ""},
        {"asset_id": "x2", "name": "song.mp3", "source": "upload", "license": "CC BY-NC 3.0", "attribution": "Song by A"},
        {"asset_id": "x3", "name": "sky.jpg", "source": "pexels", "license": "Pexels License", "attribution": ""}]}
    jid = _job(settings, clips[0], meta=meta)
    r = client.post("/api/assistant/rights", json={"job_id": jid, "file": "reel.mp4"}).json()
    by = {x["name"]: x for x in r["licences"]}
    assert by["temple.jpg"]["status"] == "warn" and "credit text is missing" in by["temple.jpg"]["note"]
    assert by["song.mp3"]["status"] == "warn" and by["sky.jpg"]["status"] == "pass"
    assert any(i["id"] == "nc" and i["status"] == "fail" for i in r["platforms"]["youtube"])
    assert r["blockers"] == [] and r["credits"] == ["Song by A"]
    assert r["platforms"]["youtube"][0]["source"]["url"].startswith("https://support.google.com/")
    assert "not a guarantee" in r["note"]


def test_no_derivatives_blocks(settings, clips):
    jid = _job(settings, clips[0], meta={"assets": [{"name": "art.png", "license": "CC BY-ND 4.0"}]})
    assert "no-derivatives" in rights.blockers(settings, jid, "reel.mp4")[0]


def test_imported_footage_needs_confirmation_before_publishing(client, settings, clips, media_dir):
    from tests.test_publish import _account  # noqa: PLC0415

    from app.publish import service

    a = client.post("/api/assets", files={"file": ("talk.mp4", (media_dir / "long.mp4").read_bytes(), "video/mp4")}).json()
    jid = _job(settings, clips[0], kind="reels", params={"asset_id": a["id"]})
    assert "imported footage" in rights.blockers(settings, jid, "reel.mp4")[0]
    r = client.post("/api/assistant/rights", json={"job_id": jid, "file": "reel.mp4", "duplicates": False}).json()
    assert r["status"] == "blocked" and r["originality"]["risk"] == "high" and r["source_video"]["name"] == "talk.mp4"

    acc = _account(settings)
    job, _ = service.create(settings, video_job_id=jid, account_id=acc["id"], title="T", privacy="private", approve=True)
    assert job["status"] == "awaiting_approval" and job["message"].startswith("Rights check")  # explicit approve is held
    with pytest.raises(service.PublishError, match="Rights check|imported footage"):
        service.approve(settings, job["id"])

    assert client.post("/api/assistant/rights/confirm", json={"job_id": jid, "file": "reel.mp4", "basis": "bogus"}).status_code == 422
    client.post("/api/assistant/rights/confirm", json={"job_id": jid, "file": "reel.mp4", "basis": "licensed", "note": "Email from owner"})
    r = client.post("/api/assistant/rights", json={"job_id": jid, "file": "reel.mp4", "duplicates": False}).json()
    assert r["blockers"] == [] and r["originality"]["risk"] == "high"  # permission does not make reused clips original
    client.post("/api/assistant/rights/confirm", json={"job_id": jid, "file": "reel.mp4", "basis": "own"})
    r = client.post("/api/assistant/rights", json={"job_id": jid, "file": "reel.mp4", "duplicates": False}).json()
    assert r["originality"]["risk"] == "low" and r["confirmation"]["basis"] == "own"
    assert service.approve(settings, job["id"])["status"] == "queued"
    assert client.delete("/api/assistant/rights/confirm", params={"job_id": jid, "file": "reel.mp4"}).json()["revoked"] is True


def test_near_duplicates_by_frame_hashes(client, settings, clips):
    a1 = _job(settings, clips[0], title="First")
    _job(settings, clips[0], title="Same again")
    _job(settings, clips[1], title="Different")
    r = client.post("/api/assistant/rights", json={"job_id": a1, "file": "reel.mp4"}).json()
    d = r["duplicates"]
    assert d["compared"] == 2 and d["frames"] >= 8
    assert [m["title"] for m in d["matches"]] == ["Same again"] and d["matches"][0]["level"] == "duplicate"
    assert any("Duplicate of" in w for w in r["warnings"])
    t = time.time()
    client.post("/api/assistant/rights", json={"job_id": a1, "file": "reel.mp4"})  # hashes cached
    assert time.time() - t < 5


def test_similarity_ignores_flat_frames():
    assert rights.similarity([0, 0, 0, 0, 0], [0]) is None
    assert rights.similarity([1, 2, 3, 4], [1, 2, 3, 4]) == 1.0
    assert rights.similarity([0xFFFF0000FFFF0000] * 4, [0x0000FFFF0000FFFF]) == 0.0


def test_ai_disclosure_items(client, settings, clips):
    meta = {"visuals": ["AI-generated video (wan; generative motion)"], "voice": {"provider": "edge"}, "assets": []}
    jid = _job(settings, clips[1], kind="auto", meta=meta)
    r = client.post("/api/assistant/rights", json={"job_id": jid, "file": "reel.mp4", "duplicates": False}).json()
    whats = [d["what"] for d in r["disclosure"]]
    assert any("generative motion" in w for w in whats) and any("Synthetic voice" in w for w in whats) and "AI-written script" in whats
    yt = {i["id"]: i for i in r["platforms"]["youtube"]}
    assert yt["yt_disclosure"]["status"] == "manual"
    tt = {i["id"]: i for i in r["platforms"]["tiktok"]}
    assert tt["tt_length"]["status"] == "info" and tt["tt_aigc"]["status"] == "manual"
