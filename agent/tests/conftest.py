import pytest
from fastapi.testclient import TestClient
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage

from agent import main
from backend.main import app


@pytest.fixture
def api(tmp_path, monkeypatch) -> TestClient:
    """Point the agent at a backend seeded fresh in a temporary database."""
    monkeypatch.setenv("UNDERCOVER_DB", str(tmp_path / "test.db"))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setattr(main, "backend", lambda: TestClient(app))
    monkeypatch.setattr(main, "RETRY_DELAY", 0)
    with TestClient(app) as client:
        return client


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


def call(name, **args):
    return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": name}])


def replies(*messages):
    return StubModel(messages=iter(messages))


def decide(claim_id, decision="approve", payout=420.0, pay=True):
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
    if pay:
        script.append(call("pay_claim", claim_id=claim_id, amount=payout))
    script.append(AIMessage(content=f"{decision.title()}d, ${payout:,.2f}."))
    return replies(*script)


def factory(*models):
    """Hand out the given models in turn, one each time a model is made."""
    found = iter(models)
    return lambda: next(found)
