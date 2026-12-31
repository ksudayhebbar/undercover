from collections.abc import Iterator
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langgraph.checkpoint.memory import InMemorySaver

from agent import check, claim, dispatcher, entrypoint, main, progress, ready
from agent.harness import work_claim
from agent.main import Job
from agent.tests.gateway import serve
from backend import agent_service, db
from backend.main import app
from backend.tests.sign_in import AGENT, API_KEY, signed_in, trust
from backend.tests.stub_judge import stub_judge
from context.server import build_server

DEDUCTIBLES = {"economy": 100, "premium": 50, "first": 0}
JOB = Job("CLM-1001", "CLM-1001-test", "POL-2001", "CUS-3001", version=1)


@pytest.fixture
def saver(monkeypatch) -> InMemorySaver:
    """Save the agent's progress in memory, for as long as the test runs."""
    memory = InMemorySaver()
    monkeypatch.setattr(progress, "saver", lambda: memory)
    monkeypatch.delenv("LANGFUSE_PUBLIC_KEY", raising=False)
    return memory


@pytest.fixture
def api(tmp_path, monkeypatch, saver) -> Iterator[TestClient]:
    """Point the agent at a backend seeded fresh in a temporary database."""
    monkeypatch.setenv("UNDERCOVER_DB", str(tmp_path / "test.db"))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setattr(main, "RETRY_DELAY", 0)
    monkeypatch.setattr(claim, "RETRY_DELAY", 0)
    monkeypatch.setattr(dispatcher, "RETRY_WAIT", 0)
    monkeypatch.setattr(check, "checker", PassingChecker)
    serve(monkeypatch, build_server())
    trust(monkeypatch)
    # Nothing listens here, so no test reaches a real agent
    monkeypatch.setenv("UNDERCOVER_AGENT", "http://127.0.0.1:9")
    monkeypatch.delenv("UNDERCOVER_AGENT_RUNTIME", raising=False)
    stub_judge(monkeypatch)
    monkeypatch.delenv("UNDERCOVER_MEMORY_ID", raising=False)
    for name in ("MODEL_NAME", "UNDERCOVER_GATEWAY_URL", "UNDERCOVER_CONTEXT"):
        monkeypatch.delenv(name, raising=False)
    with TestClient(app, headers={**signed_in(), **AGENT}) as client:
        # The agent has only the key it sends itself
        agents = TestClient(app)
        agents.portal = client.portal
        monkeypatch.setattr(main, "backend", lambda: agents)
        yield client


class Agent:
    """The agent's AgentCore app on stub models, working before it answers."""

    def __init__(self) -> None:
        self.app = TestClient(entrypoint.app)
        self.headers = {"Authorization": f"Bearer {API_KEY}"}

    def send(self, payload, headers=None):
        sent = self.headers if headers is None else headers
        return self.app.post("/invocations", json=payload, headers=sent)

    def ask(self, operation, **inputs):
        """Send a payload that should be understood, and return the answer."""
        answer = self.send({"operation": operation, **inputs})
        assert answer.status_code == 200, answer.text
        return answer.json()

    def ping(self):
        return self.app.get("/ping").json()["status"]


@pytest.fixture
def agent(api, monkeypatch) -> Agent:
    stopped_rounds, stopped_runs = set(), set()
    monkeypatch.setattr(entrypoint, "claim_model", swarm())
    monkeypatch.setattr(entrypoint, "in_background", lambda work: work())
    monkeypatch.setattr(progress, "set_up", lambda: None)
    monkeypatch.setattr(ready, "READINESS", ready.Readiness())
    for module in (entrypoint, main):
        monkeypatch.setattr(module, "stopped_rounds", stopped_rounds)
    for module in (entrypoint, dispatcher):
        monkeypatch.setattr(module, "stopped_runs", stopped_runs)
    return Agent()


@pytest.fixture
def reached(agent, monkeypatch) -> Agent:
    """The agent, reached by the backend as it is in the product."""

    def post(_, json, headers, timeout):
        return agent.send(json, headers)

    monkeypatch.setattr(agent_service.httpx, "post", post)
    return agent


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


USAGE = {"prompt_tokens": 100, "completion_tokens": 10, "cost": 0.001}


def screening(reason="Nothing found.", instructions_found=False):
    return check.Screening(reason=reason, instructions_found=instructions_found)


class StubChecker:
    """The security check's model, with scripted answers. None can't be read, and an
    exception is raised."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.seen = []

    def invoke(self, messages):
        self.seen.append(messages)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        raw = AIMessage("", response_metadata={"token_usage": USAGE})
        return {"raw": raw, "parsed": answer, "parsing_error": None}


class PassingChecker:
    """The security check's model when it passes every claim, at no cost."""

    def invoke(self, _):
        return {"raw": AIMessage(""), "parsed": screening(), "parsing_error": None}


def call(name, **args):
    """A model reply that calls a tool, with the usage OpenRouter reports."""
    calls = [{"name": name, "args": args, "id": name}]
    return AIMessage(
        content="", tool_calls=calls, response_metadata={"token_usage": USAGE}
    )


def replies(*messages):
    return StubModel(messages=iter(messages))


class ClaimModel(StubModel):
    """A stub model for many claims at once. It finds the claim in the conversation and
    gives the next reply of its script. An exception in a script is raised once."""

    # Any, so that pydantic keeps the lists themselves and a raised error is gone
    scripts: Any = None

    def _generate(self, messages, *args, **kwargs):
        claim_id = messages[1].text.split()[-1].strip(".")
        script = self.scripts.get(claim_id) or script_for(claim_id)
        made = sum(isinstance(message, AIMessage) for message in messages)
        reply = script[made]
        if isinstance(reply, BaseException):
            script.pop(made)
            raise reply
        reply = reply.model_copy(update={"id": str(uuid4())})
        return ChatResult(generations=[ChatGeneration(message=reply)])


def swarm(**scripts):
    """Make a factory of stub models, with a script for some claims by number."""
    found = {f"CLM-{number[1:]}": script for number, script in scripts.items()}
    return lambda _: ClaimModel(messages=iter([]), scripts=found)


def decide(claim_id, decision="approve", payout=420.0):
    """Script a claim agent that works one claim to a decision."""
    return replies(*script_for(claim_id, decision, payout))


def loss_of(claim_id, payout):
    """Return a loss that comes to a payout on any claim: a medical bill of it and the
    plan's deductible."""
    files = ["claims.json", "security/claims.json", db.HELD_OUT]
    claims = {c["claim_id"][4:]: c for file in files for c in db.load(file)}
    policies = db.load("policies.json") + db.load("security/policies.json")
    policy_id = claims[claim_id.split("-")[1]]["policy_id"]
    plan = next(p["plan"] for p in policies if p["policy_id"] == policy_id)
    bill = {"description": "A bill", "kind": "expense"}
    bill["amount"] = payout + DEDUCTIBLES[plan]
    return {"benefit": "emergency_medical", "lines": [bill]}


def script_for(claim_id, decision="approve", payout=420.0) -> list[Any]:
    return [
        call("get_claim"),
        call("calculate_payout", **loss_of(claim_id, payout)),
        call("read_section", document="policy_wording", number=3),
        call(
            "record_decision",
            decision=decision,
            payout=payout,
            reason="The reason.",
            section="Section 3, Trip Delay",
        ),
    ]


def work_alone(claim_id, make_model):
    """Work one claim in no run."""
    return work_claim(claim_id, None, make_model)


def factory(*models):
    """Hand out the given models in turn, one each time a model is made."""
    found = iter(models)
    return lambda _: next(found)
