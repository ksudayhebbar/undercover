from collections.abc import Iterator
from contextlib import nullcontext

import pytest
from fastapi.testclient import TestClient
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import InMemorySaver

from agent import claim, main, progress
from backend import main as backend
from backend.main import app


@pytest.fixture
def saver(monkeypatch) -> InMemorySaver:
    """Save the agent's progress in memory, for as long as the test runs."""
    memory = InMemorySaver()
    monkeypatch.setattr(progress, "saved", lambda _: nullcontext(memory))
    monkeypatch.delenv("LANGFUSE_PUBLIC_KEY", raising=False)
    return memory


@pytest.fixture
def api(tmp_path, monkeypatch, saver) -> Iterator[TestClient]:
    """Point the agent at a backend seeded fresh in a temporary database."""
    monkeypatch.setenv("UNDERCOVER_DB", str(tmp_path / "test.db"))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setattr(main, "RETRY_DELAY", 0)
    monkeypatch.setattr(claim, "RETRY_DELAY", 0)
    monkeypatch.setattr(backend, "call_agent", lambda _: None)
    with TestClient(app) as client:
        monkeypatch.setattr(main, "backend", lambda: client)
        yield client


class StubModel(GenericFakeChatModel):
    """A chat model that gives scripted replies in place of a real model."""

    def bind_tools(self, tools, **kwargs):
        return self


class BrokenModel(StubModel):
    """A stub model whose provider fails on the first calls."""

    failures: int = 100

    def _generate(self, *args, **kwargs):
        if self.failures:
            self.failures -= 1
            raise RuntimeError("provider unavailable")
        return super()._generate(*args, **kwargs)


class StoppingModel(StubModel):
    """A stub model that is stopped, as by Ctrl-C, when its script runs out."""

    def _generate(self, *args, **kwargs):
        try:
            return super()._generate(*args, **kwargs)
        except (StopIteration, RuntimeError):
            raise KeyboardInterrupt from None


def call(name, **args):
    return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": name}])


def replies(*messages):
    return StubModel(messages=iter(messages))


def decide(claim_id, decision="approve", payout=420.0):
    """Script a claim agent that works one claim to a decision."""
    script = [
        call("get_claim", claim_id=claim_id),
        call("list_sections", document="manual"),
        call("read_section", claim_id=claim_id, document="wording", section="3"),
        call(
            "record_decision",
            claim_id=claim_id,
            decision=decision,
            payout=payout,
            reason="The reason.",
            policy_section="Section 3, Trip Delay",
        ),
    ]
    return replies(*script)


def factory(*models):
    """Hand out the given models in turn, one each time a model is made."""
    found = iter(models)
    return lambda: next(found)
