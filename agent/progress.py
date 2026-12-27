"""Where the agent's progress is saved: LangGraph's checkpoints in Supabase. A process
uses one connection for its locks and shares the rest between its claims."""

import os
from collections.abc import Generator
from contextlib import contextmanager
from functools import lru_cache
from threading import Lock
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.postgres import PostgresSaver
from psycopg import Connection, OperationalError
from psycopg.rows import DictRow, dict_row
from psycopg_pool import ConnectionPool

POOL_SIZE = 3
POOL_TIMEOUT = 300
SETTINGS: dict[str, Any] = {
    "autocommit": True,
    "prepare_threshold": 0,
    "row_factory": dict_row,
    "options": "-c search_path=undercover",
}


def check(connection: Connection[DictRow]) -> None:
    """Raise if a connection has dropped, so the pool replaces it."""
    connection.execute("SELECT 1")


@lru_cache
def pool() -> ConnectionPool[Connection[DictRow]]:
    """Open the connections for the checkpoints. Claims wait for a free one."""
    return ConnectionPool(
        os.environ["DATABASE_URL"],
        connection_class=Connection[DictRow],
        kwargs=SETTINGS,
        min_size=1,
        max_size=POOL_SIZE,
        timeout=POOL_TIMEOUT,
        check=check,
        open=True,
    )


class Locks:
    """The names this process holds, locked in Postgres on one connection. Postgres
    lets go of them when the process ends, however it ends."""

    def __init__(self) -> None:
        self.guard = Lock()
        self.held: set[str] = set()
        self.connection: Connection[DictRow] | None = None

    def try_lock(self, name: str) -> bool:
        query = "SELECT pg_try_advisory_lock(hashtextextended(%s, 0)) AS held"
        found = self.connected().execute(query, (name,)).fetchone()
        return bool(found and found["held"])

    def connected(self) -> Connection[DictRow]:
        """Return the connection, opened again with its locks if it has dropped."""
        if self.connection:
            try:
                check(self.connection)
                return self.connection
            except OperationalError:
                self.connection.close()
        url = os.environ["DATABASE_URL"]
        self.connection = Connection[DictRow].connect(url, **SETTINGS)
        for name in self.held:
            self.try_lock(name)
        return self.connection

    def take(self, name: str) -> bool:
        with self.guard:
            if name in self.held or not self.try_lock(name):
                return False
            self.held.add(name)
            return True

    def release(self, name: str) -> None:
        with self.guard:
            self.held.discard(name)
            query = "SELECT pg_advisory_unlock(hashtextextended(%s, 0))"
            self.connected().execute(query, (name,))


LOCKS = Locks()


def set_up() -> None:
    """Create the checkpointer's tables the first time."""
    with pool().connection() as connection:
        PostgresSaver(connection).setup()


def improver_saver() -> BaseCheckpointSaver[str]:
    """Return a checkpointer for the improver, which gives each round a thread."""
    return PostgresSaver(pool())


@contextmanager
def saved(claim_id: str) -> Generator[BaseCheckpointSaver[str] | None]:
    """Yield a checkpointer to work on a claim, or None when it is already being
    worked. Each claim has its own, since one shared would make them take turns."""
    if not LOCKS.take(claim_id):
        yield None
        return
    try:
        yield PostgresSaver(pool())
    finally:
        LOCKS.release(claim_id)
