from itertools import chain, repeat
from unittest.mock import MagicMock

import pytest
from psycopg import OperationalError

from agent import progress


@pytest.fixture
def server(monkeypatch):
    """A stand-in for the lock connection, on which every lock is free."""
    connection = MagicMock()
    connection.execute.return_value.fetchone.return_value = {"held": True}
    opened = MagicMock()
    opened.connect.return_value = connection
    stub = MagicMock()
    stub.__getitem__.return_value = opened
    monkeypatch.setattr(progress, "Connection", stub)
    monkeypatch.setenv("DATABASE_URL", "stub")
    return opened.connect, connection


def test_all_locks_share_one_connection(server):
    connect, _ = server
    locks = progress.Locks()
    assert locks.take("CLM-1001")
    assert locks.take("CLM-1002")
    # Postgres would give the same connection the lock again
    assert not locks.take("CLM-1001")
    locks.release("CLM-1001")
    assert locks.take("CLM-1001")
    assert connect.call_count == 1


def test_a_lock_held_by_another_process_is_refused(server):
    _, connection = server
    connection.execute.return_value.fetchone.return_value = {"held": False}
    locks = progress.Locks()
    assert not locks.take("CLM-1001")
    assert locks.held == set()


def test_a_dropped_connection_is_opened_again_with_its_locks(server):
    connect, connection = server
    locks = progress.Locks()
    locks.take("CLM-1001")
    connection.execute.reset_mock()
    answer = connection.execute.return_value
    connection.execute.side_effect = chain(
        [OperationalError("dropped")], repeat(answer)
    )
    assert locks.take("CLM-1002")
    assert connect.call_count == 2
    calls = [call.args for call in connection.execute.call_args_list]
    locked = [args[1][0] for args in calls if len(args) > 1]
    assert locked == ["CLM-1001", "CLM-1002"]


def test_a_claim_is_let_go_after_its_work(monkeypatch):
    locks = MagicMock()
    monkeypatch.setattr(progress, "LOCKS", locks)
    monkeypatch.setattr(progress, "pool", MagicMock())
    monkeypatch.setattr(progress, "PostgresSaver", MagicMock())
    with progress.saved("CLM-1001") as saver:
        assert saver
        locks.release.assert_not_called()
    locks.release.assert_called_once_with("CLM-1001")
    locks.take.return_value = False
    with progress.saved("CLM-1001") as saver:
        assert saver is None
