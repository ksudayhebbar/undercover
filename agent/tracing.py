"""Tracing in Langfuse, when its keys are in the environment."""

import os
from collections.abc import Generator
from contextlib import contextmanager
from functools import lru_cache

from langchain_core.callbacks import BaseCallbackHandler
from langfuse import Langfuse, propagate_attributes
from langfuse.langchain import CallbackHandler

TIMEOUT = 30


@lru_cache
def client() -> Langfuse:
    return Langfuse(timeout=TIMEOUT)


@contextmanager
def tracing(thread_id: str) -> Generator[list[BaseCallbackHandler]]:
    """Yield the callbacks that trace a thread's work in the session of its name."""
    if not os.getenv("LANGFUSE_PUBLIC_KEY"):
        yield []
        return
    client()
    with propagate_attributes(session_id=thread_id, trace_name=thread_id):
        yield [CallbackHandler()]


def flush() -> None:
    """Send any traces still waiting to go."""
    if os.getenv("LANGFUSE_PUBLIC_KEY"):
        client().flush()
