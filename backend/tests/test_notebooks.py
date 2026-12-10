"""Kaggle (official CLI, mocked) and Google Colab manual notebook. No network, no GPU."""
from __future__ import annotations

import ast
import json
import shutil
import subprocess

import pytest


def _req(**kw):
    from app.videogen.base import VideoRequest

    return VideoRequest(**{"mode": "text", "prompt": "Angkor Wat at sunrise", "duration": 4, **kw})


def test_script_is_valid_python_with_documented_pipeline():
    from app.videogen import notebook

    code = notebook.script("A lotus pond", mode="text", aspect="9:16", seconds=4, seed=7)
    ast.parse(code)
    assert "LTXPipeline" in code and "Lightricks/LTX-Video" in code and "export_to_video" in code
    cfg = json.loads(json.loads(code.split("CFG = json.loads(")[1].split(")\n")[0]))
    assert (cfg["width"], cfg["height"]) == (480, 832) and cfg["width"] % 32 == 0 and cfg["height"] % 32 == 0
    assert (cfg["frames"] - 1) % 8 == 0 and cfg["seed"] == 7
    assert notebook.frames_for(4) == 97 and notebook.frames_for(0.1) == 9


def test_colab_endpoint_builds_notebook(client):
    r = client.post("/api/video/colab-notebook", json={"prompt": "Boat on the Mekong at dusk", "aspect": "16:9", "seconds": 3})
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"]
    nb = r.json()
    assert nb["nbformat"] == 4 and nb["metadata"]["accelerator"] == "GPU"
    code = "".join(nb["cells"][1]["source"])
    ast.parse(code)
    assert "Boat on the Mekong" in code and 'width\\": 832' in code
    assert "files.download" in "".join(nb["cells"][2]["source"])
    assert client.post("/api/video/colab-notebook", json={"prompt": "x"}).status_code == 400
    assert client.post("/api/video/colab-notebook", json={"prompt": "abc", "mode": "image"}).status_code == 400


@pytest.fixture()
def kg(settings, monkeypatch, media_dir):
    from app import config
    from app.videogen import kaggle_nb

    monkeypatch.setenv("KAGGLE_WEEKLY_GPU_H", "30")
    monkeypatch.setenv("KAGGLE_API_TOKEN", "KGAT_secret_token_123456")
    monkeypatch.setenv("KAGGLE_USERNAME", "tester")
    config.get_settings.cache_clear()
    ctl = {"calls": [], "status": "KernelWorkerStatus.COMPLETE", "rc": 0, "err": ""}

    def fake_run(cmd, **kw):
        args = cmd[3:]
        ctl["calls"].append((args, kw["env"]))
        assert "KGAT_secret_token_123456" not in " ".join(cmd)  # token only in the environment
        out = ""
        if args[:2] == ["kernels", "push"]:
            meta = json.loads(open(f"{args[3]}/kernel-metadata.json", encoding="utf-8").read())
            ctl["meta"] = meta
            ast.parse(open(f"{args[3]}/run.py", encoding="utf-8").read())
        elif args[:2] == ["kernels", "status"]:
            out = f'{args[2]} has status "{ctl["status"]}"'
        elif args[:2] == ["kernels", "output"]:
            shutil.copyfile(media_dir / "plain.mp4", f"{args[4]}/video.mp4")
        return subprocess.CompletedProcess(cmd, ctl["rc"], out, ctl["err"])

    monkeypatch.setattr(kaggle_nb, "_run", fake_run)
    ctl["settings"] = config.get_settings()
    return ctl


def test_kaggle_off_by_default(settings):
    from app import videogen

    with pytest.raises(videogen.PolicyError, match="Kaggle is off"):
        videogen.choose(settings, _req(), "kaggle")


def test_kaggle_push_status_output(kg, tmp_path):
    from app import videogen
    from app.videogen import quota

    s = kg["settings"]
    asset, info = videogen.generate(s, _req(), tmp_path / "w", provider_name="kaggle", poll_interval=0)
    assert info["provider"] == "kaggle" and asset["kind"] == "video"
    m = kg["meta"]
    assert m["is_private"] is True and m["enable_gpu"] is True and m["id"].startswith("tester/tufu-video-")
    cmds = [c[0][:2] for c in kg["calls"]]
    assert cmds == [["kernels", "push"], ["kernels", "status"], ["kernels", "output"]]
    env = kg["calls"][0][1]
    assert env["KAGGLE_API_TOKEN"] == "KGAT_secret_token_123456" and env["KAGGLE_CONFIG_DIR"]
    st = quota.state(s, "kaggle", videogen.provider(s, "kaggle").quota())
    assert st["limit_s"] == 30 * 3600 and st["kind"] == "weekly_rolling"


def test_kaggle_failure_and_quota_are_reported(kg, tmp_path):
    from app import videogen
    from app.providers import ProviderError

    kg["status"] = "KernelWorkerStatus.ERROR"
    with pytest.raises(ProviderError, match="run failed"):
        videogen.generate(kg["settings"], _req(), tmp_path / "w", provider_name="kaggle", poll_interval=0)
    kg["rc"], kg["err"] = 1, "Maximum weekly GPU quota exceeded KGAT_secret_token_123456"
    with pytest.raises(videogen.QuotaPaused) as e:
        videogen.generate(kg["settings"], _req(prompt="other"), tmp_path / "w2", provider_name="kaggle", poll_interval=0)
    assert "KGAT_secret" not in str(e.value)


def test_kaggle_off_has_no_quota_shown(settings):
    from app import videogen

    st = next(p for p in videogen.status(settings) if p["name"] == "kaggle")
    assert st["quota_state"] == {"tracked": False, "exhausted": False}


def test_kaggle_weekly_hours_saved_from_ui(client, settings):
    from app.videogen.kaggle_nb import KaggleVideo

    kv = KaggleVideo(settings)
    assert kv.weekly_hours() == 0 and kv.quota() is None and "Kaggle is off" in kv.configured()[1]
    assert client.put("/api/settings/keys", json={"name": "KAGGLE_WEEKLY_GPU_H", "value": "abc"}).status_code == 400
    assert client.put("/api/settings/keys", json={"name": "KAGGLE_WEEKLY_GPU_H", "value": "500"}).status_code == 400
    r = client.put("/api/settings/keys", json={"name": "KAGGLE_WEEKLY_GPU_H", "value": "30"})
    assert r.status_code == 200
    keys = client.get("/api/settings").json()["keys"]
    assert keys["KAGGLE_WEEKLY_GPU_H"] == {"configured": True, "source": "ui", "value": "30"}
    assert kv.weekly_hours() == 30 and kv.quota().limit_s == 30 * 3600
    assert "Kaggle is off" not in kv.configured()[1]  # next missing piece is the token/username
