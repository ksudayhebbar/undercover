"""Where the agent's progress is saved: LangGraph's checkpoints in Supabase. A process
shares a few connections between its claims."""

import os
from functools import lru_cache
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.postgres import PostgresSaver
from psycopg import Connection
from psycopg.rows import DictRow, dict_row
from psycopg_pool import ConnectionPool

POOL_SIZE = 4
POOL_TIMEOUT = 300
# The app waits 10 seconds for an answer, and a first request sets up before it answers
SET_UP_TIMEOUT = 8
SETTINGS: dict[str, Any] = {
    "autocommit": True,
    # The transaction pooler Runtime goes through can't keep prepared statements
    "prepare_threshold": None,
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


def set_up() -> None:
    """Create the checkpointer's tables the first time."""
    with pool().connection(timeout=SET_UP_TIMEOUT) as connection:
        PostgresSaver(connection).setup()


def saver() -> BaseCheckpointSaver[str]:
    """Return a checkpointer for one claim or round. One shared by many claims would
    make them take turns."""
    return PostgresSaver(pool())
