"""Film texts wait for a text service, not for the picture: they run beside a long render."""
import time

from app import worker as worker_module
from app.repository import JobRepo
from app.worker import Worker


def test_only_text_jobs_are_taken_by_the_text_lane(client, settings):
    repo = JobRepo(settings)
    made = [repo.create(kind, params)["id"] for kind, params in (
        ("anime_dub", {}), ("dub_director", {"task": "fit"}), ("dub_voices", {}), ("dub_director", {"task": "translate"}), ("episode_text", {}))]
    assert [repo.claim_next("lane", True)["id"] for _ in range(2)] == made[3:]
    assert repo.claim_next("lane", True) is None
    assert repo.claim_next("main")["id"] == made[0]


def test_a_text_is_written_while_another_job_runs(client, settings, monkeypatch):
    repo = JobRepo(settings)
    seen = []

    def work(ctx):
        seen.append(ctx.job["kind"])
        if ctx.job["kind"] == "anime_dub":
            for _ in range(200):
                if repo.get(text)["status"] == "done":
                    return [], {"beside": True}
                time.sleep(0.05)
        return [], {}

    monkeypatch.setattr(worker_module, "handle", work)
    monkeypatch.setattr(Worker, "background_once", lambda self: None)
    monkeypatch.setattr(Worker, "agent_once", lambda self: None)
    film = repo.create("anime_dub", {})["id"]
    text = repo.create("episode_text", {})["id"]
    main = Worker(settings, "main")
    import threading

    thread = threading.Thread(target=main.run_forever, kwargs={"poll": 0.05})
    thread.start()
    try:
        for _ in range(300):
            if repo.get(film)["status"] == "done":
                break
            time.sleep(0.05)
    finally:
        main.stop.set()
        thread.join(timeout=20)
    assert repo.get(film)["result"] == {"beside": True} and seen == ["anime_dub", "episode_text"]
