from unittest.mock import MagicMock

from agent import progress


def test_a_process_shares_four_connections(monkeypatch):
    opened = MagicMock()
    monkeypatch.setattr(progress, "ConnectionPool", MagicMock(return_value=opened))
    monkeypatch.setenv("DATABASE_URL", "stub")
    progress.pool.cache_clear()
    assert progress.pool() is progress.pool() is opened
    assert progress.POOL_SIZE == 4
    assert progress.SETTINGS["prepare_threshold"] is None
    progress.pool.cache_clear()
