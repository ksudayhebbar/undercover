"""Where the agent's progress is saved: LangGraph's checkpoints in Supabase."""

import os
from collections.abc import Generator
from contextlib import contextmanager
from functools import lru_cache

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.postgres import PostgresSaver
from psycopg import Connection
from psycopg.rows import DictRow, dict_row
from psycopg_pool import ConnectionPool

POOL_SIZE = 3


def check(connection: Connection[DictRow]) -> None:
    """Raise if a connection has dropped, so the pool replaces it."""
    connection.execute("SELECT 1")


@lru_cache
def pool() -> ConnectionPool[Connection[DictRow]]:
    """Open the agent's connections, with the settings the checkpointer needs."""
    return ConnectionPool(
        os.environ["DATABASE_URL"],
        connection_class=Connection[DictRow],
        kwargs={
            "autocommit": True,
            "prepare_threshold": 0,
            "row_factory": dict_row,
            "options": "-c search_path=undercover",
        },
        min_size=1,
        max_size=POOL_SIZE,
        check=check,
        open=True,
    )


def set_up() -> None:
    """Create the checkpointer's tables the first time."""
    with pool().connection() as connection:
        PostgresSaver(connection).setup()


@contextmanager
def saved(name: str) -> Generator[BaseCheckpointSaver[str] | None]:
    """Yield the checkpointer to work on a claim or a run, or None when another process
    holds it. Postgres lets go of the lock when the process ends, however it ends."""
    with pool().connection() as connection:
        query = "SELECT pg_try_advisory_lock(hashtextextended(%s, 0)) AS held"
        found = connection.execute(query, (name,)).fetchone()
        if not found or not found["held"]:
            yield None
            return
        try:
            yield PostgresSaver(connection)
        finally:
            connection.execute("SELECT pg_advisory_unlock_all()")
