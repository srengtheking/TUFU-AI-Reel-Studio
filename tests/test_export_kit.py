"""Manual publishing kit (ZIP) and language-specific default accounts."""

from __future__ import annotations

import io
import json
import zipfile

from tests.test_publish import _account  # noqa: F401
from tests.test_rights import _job, _mp4


def _clip(tmp_path):
    p = tmp_path / "a.mp4"
    _mp4(p, "testsrc")
    return p


def test_export_kit_contents(client, settings, tmp_path):
    jid = _job(settings, _clip(tmp_path), kind="auto",
               meta={"visuals": ["AI-generated video (wan; generative motion)"], "voice": {"provider": "edge"},
                     "assets": [{"name": "temple.jpg", "license": "CC BY 4.0", "attribution": "Photo by A (CC BY 4.0)"}]})
    out = settings.jobs_dir / jid / "out"
    (out / "captions.srt").write_text("1\n00:00:00,000 --> 00:00:02,000\nAngkor\n", encoding="utf-8")
    (out / "CREDITS.txt").write_text("Photo by A (CC BY 4.0)\n", encoding="utf-8")
    client.put("/api/assistant/meta", json={"job_id": jid, "file": "reel.mp4", "data": {
        "title": "Angkor at dawn", "lang": "km", "hashtags": "#Angkor #Cambodia",
        "descriptions": {"youtube": "YouTube text", "tiktok": "TikTok text"}}})
    r = client.get("/api/assistant/export.zip", params={"job_id": jid, "file": "reel.mp4", "platforms": "youtube,tiktok"})
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    assert "Angkor-at-dawn" in r.headers["content-disposition"]
    z = zipfile.ZipFile(io.BytesIO(r.content))
    names = set(z.namelist())
    assert {"video.mp4", "captions.srt", "CREDITS.txt", "youtube/post.txt", "tiktok/post.txt", "rights.json", "README.txt"} <= names
    assert "facebook/post.txt" not in names
    yt = z.read("youtube/post.txt").decode()
    assert "TITLE:\nAngkor at dawn" in yt and "YouTube text" in yt and "#Angkor #Cambodia" in yt and "LANGUAGE: km" in yt
    assert "altered or synthetic" in yt and "support.google.com" in yt  # AI video → disclosure setting listed
    assert "Photo by A (CC BY 4.0)" in yt and "STEPS:" in yt
    assert "TikTok text" in z.read("tiktok/post.txt").decode()
    assert json.loads(z.read("rights.json"))["status"] in ("review", "ready", "risky")
    assert z.getinfo("video.mp4").file_size == (out / "reel.mp4").stat().st_size


def test_export_refused_with_rights_blocker(client, settings, tmp_path, media_dir):
    a = client.post("/api/assets", files={"file": ("talk.mp4", (media_dir / "long.mp4").read_bytes(), "video/mp4")}).json()
    jid = _job(settings, _clip(tmp_path), kind="reels", params={"asset_id": a["id"]})
    r = client.get("/api/assistant/export.zip", params={"job_id": jid, "file": "reel.mp4"})
    assert r.status_code == 400 and "imported footage" in r.json()["detail"]
    client.post("/api/assistant/rights/confirm", json={"job_id": jid, "file": "reel.mp4", "basis": "own"})
    assert client.get("/api/assistant/export.zip", params={"job_id": jid, "file": "reel.mp4"}).status_code == 200
    assert client.get("/api/assistant/export.zip", params={"job_id": jid, "file": "../x.mp4"}).status_code == 422


def test_language_specific_accounts(client, settings, tmp_path):
    from tests.test_publish import _account as acc

    km = acc(settings, remote="UCkm", name="Khmer channel")
    en = acc(settings, remote="UCen", name="English channel")
    anyl = acc(settings, remote="UCany", name="Any channel")
    r = client.patch(f"/api/publish/accounts/{km['id']}", json={"langs": ["km", "km", "xx"]})
    assert r.json()["langs"] == ["km"]
    client.patch(f"/api/publish/accounts/{en['id']}", json={"langs": ["en"]})
    assert client.patch("/api/publish/accounts/" + "0" * 32, json={"langs": ["en"]}).status_code == 404
    jid = _job(settings, _clip(tmp_path))
    client.put("/api/assistant/meta", json={"job_id": jid, "file": "reel.mp4", "data": {"title": "T", "lang": "km"}})
    p = client.get("/api/assistant/preview", params={"job_id": jid, "file": "reel.mp4", "platform": "youtube"}).json()
    assert [a["name"] for a in p["accounts"]] == ["Khmer channel", "Any channel", "English channel"]
    assert p["accounts"][2]["other_language"] is True and p["accounts"][0]["other_language"] is False
    # reconnecting (OAuth save) keeps the language setting
    acc(settings, remote="UCkm", name="Khmer channel")
    assert next(a for a in client.get("/api/publish/accounts").json() if a["id"] == km["id"])["langs"] == ["km"]
    assert anyl["langs"] == []
