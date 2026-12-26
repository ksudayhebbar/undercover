"""Where the agent's progress is saved: LangGraph's checkpoints in Supabase."""

import os
from collections.abc import Generator
from contextlib import contextmanager

import psycopg
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.postgres import PostgresSaver
from psycopg.rows import DictRow, dict_row


@contextmanager
def connect() -> Generator[psycopg.Connection[DictRow]]:
    """Open a connection with the settings the checkpointer needs, in our schema."""
    with psycopg.Connection[DictRow].connect(
        os.environ["DATABASE_URL"],
        autocommit=True,
        prepare_threshold=0,
        row_factory=dict_row,
        options="-c search_path=undercover",
    ) as connection:
        yield connection


def set_up() -> None:
    """Create the checkpointer's tables the first time."""
    with connect() as connection:
        PostgresSaver(connection).setup()


@contextmanager
def saved(thread_id: str) -> Generator[BaseCheckpointSaver[str] | None]:
    """Yield the checkpointer for a thread, or None when another process is working on
    it. Postgres lets go of the thread's lock when the process ends, however it ends."""
    with connect() as connection:
        query = "SELECT pg_try_advisory_lock(hashtextextended(%s, 0)) AS held"
        found = connection.execute(query, (thread_id,)).fetchone()
        if not found or not found["held"]:
            yield None
            return
        try:
            yield PostgresSaver(connection)
        finally:
            connection.execute("SELECT pg_advisory_unlock_all()")
