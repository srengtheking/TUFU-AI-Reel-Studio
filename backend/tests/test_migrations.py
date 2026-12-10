from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Barrier

from app import db


def test_shared_database_upgrades_once_during_concurrent_startup(settings, tmp_path, monkeypatch):
    data_dir = tmp_path / "upgrade"
    data_dir.mkdir()
    upgrade_settings = replace(settings, data_dir=data_dir)
    migrations = db.MIGRATIONS
    with monkeypatch.context() as patch:
        patch.setattr(db, "MIGRATIONS", migrations[:24])
        assert db.migrate(upgrade_settings) == 24

    ready = Barrier(3)

    def upgrade() -> int:
        ready.wait(timeout=5)
        return db.migrate(upgrade_settings)

    with ThreadPoolExecutor(max_workers=3) as pool:
        clients = [pool.submit(upgrade) for _ in range(3)]
        assert [client.result(timeout=40) for client in clients] == [len(migrations)] * 3

    with db.session(upgrade_settings) as conn:
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert not conn.execute("PRAGMA foreign_key_check").fetchall()
