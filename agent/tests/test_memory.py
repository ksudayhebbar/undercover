"""The agent's memory of each customer, with a stand-in for AgentCore Memory."""

import pytest
from botocore.exceptions import EndpointConnectionError
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.store.base import SearchItem
from langgraph.store.memory import InMemoryStore

from agent import dispatcher, memory
from agent.direct import Direct
from agent.main import Refused
from agent.tests.conftest import (
    JOB,
    StoppingModel,
    StubChecker,
    call,
    decide,
    factory,
    replies,
    screening,
    script_for,
    swarm,
    work_alone,
)
from agent.tools import make_tools
from backend import db
from backend.tests import start

OWN = "/customers/CUS-3005/claims/CLM-1006/"
FACTS = "/customers/CUS-3005/facts/"


class StandInMemory(InMemoryStore):
    """Keeps the events saved, and finds the memories it was given."""

    def __init__(self) -> None:
        super().__init__()
        self.events = []
        self.searches = []
        self.memories = []
        self.away = False

    def answer(self) -> None:
        if self.away:
            raise EndpointConnectionError(endpoint_url="https://agentcore.test")

    def put(self, namespace, key, value, *args, **kwargs):
        self.answer()
        self.events.append((namespace, value["message"]))

    def search(self, namespace_prefix, /, *, query=None, limit=10, **kwargs):
        self.answer()
        self.searches.append((namespace_prefix, query))
        made = db.now()
        return [
            SearchItem(
                namespace=namespace_prefix,
                key=text,
                value={"content": text, "namespaces": [namespace]},
                created_at=made,
                updated_at=made,
            )
            for namespace, text in self.memories[:limit]
        ]


@pytest.fixture
def store(api, monkeypatch):
    """Turn memory on."""
    stand_in = StandInMemory()
    monkeypatch.setenv("UNDERCOVER_MEMORY_ID", "undercover_memory-test")
    monkeypatch.setattr(memory, "open_store", lambda _: stand_in)
    return stand_in


def contents(api, claim_id):
    return [s["content"] for s in api.get(f"/api/claims/{claim_id}/steps").json()]


def test_a_decided_claim_is_saved_as_two_events(api, store):
    work_alone("CLM-1005", factory(decide("CLM-1005", "decline", 0.0)))
    (first, claim), (second, decision) = store.events
    assert first == second == ("CUS-3005", "CLM-1005")
    assert isinstance(claim, HumanMessage)
    assert isinstance(decision, AIMessage)
    found = api.get("/api/claims/CLM-1005").json()["claim"]
    for kept in ("summary", "incident_date", "incident_location"):
        assert found[kept] in claim.text
    assert found["items"][0]["description"] in claim.text
    assert decision.text.startswith("Decision on claim CLM-1005: decline, payout $0.00")
    assert "The reason." in decision.text
    saved = claim.text + decision.text
    assert found["story"] not in saved
    assert not [d for d in found["documents"] if d["content"] in saved]


def test_an_approval_is_saved_and_paid(api, store):
    result = work_alone("CLM-1001", factory(decide("CLM-1001")))
    assert result == "CLM-1001: approve $420.00, decided"
    assert len(store.events) == 2
    (saved,) = [
        s
        for s in api.get("/api/claims/CLM-1001/steps").json()
        if s["kind"] == "memory_save"
    ]
    for _, message in store.events:
        assert message.text in saved["detail"]["result"]


def test_a_claim_is_saved_once_it_is_signed_off(api, store):
    work_alone("CLM-1003", factory(decide("CLM-1003", payout=3750.0)))
    assert store.events == []
    api.post("/api/claims/CLM-1003/sign-off")
    work_alone("CLM-1003", factory(replies()))
    assert len(store.events) == 2
    work_alone("CLM-1003", factory())
    assert len(store.events) == 2


def test_nothing_is_saved_for_a_claim_the_check_referred(api, store, monkeypatch):
    stub = StubChecker(screening("It instructs us.", instructions_found=True))
    monkeypatch.setattr("agent.check.checker", lambda: stub)
    work_alone("CLM-1901", factory(replies()))
    assert store.events == []


def test_nothing_is_saved_without_a_decision(api, store):
    models = factory(replies(AIMessage("I stop.")), replies(AIMessage("I stop.")))
    assert work_alone("CLM-1001", models) == "CLM-1001: needs handler"
    assert store.events == []


def test_an_evaluation_neither_saves_nor_searches(api, store):
    new = {"agents": 5, "claim_set": "evaluation", "tiny": True}
    run_id = start.evaluation(**new)
    (first, *_) = api.get(f"/api/runs/{run_id}/claims").json()
    dispatcher.work_run(run_id, 5, swarm())
    assert api.get(f"/api/claims/{first}").json()["decision"]
    assert (store.events, store.searches) == ([], [])


def test_a_claim_carried_on_is_saved_once(api, store):
    script = script_for("CLM-1001")
    with pytest.raises(KeyboardInterrupt):
        work_alone("CLM-1001", factory(StoppingModel(messages=iter(script[:3]))))
    assert store.events == []
    work_alone("CLM-1001", factory(replies(*script[3:])))
    assert len(store.events) == 2
    work_alone("CLM-1001", factory())
    assert len(store.events) == 2


def test_a_search_keeps_to_the_customer_and_leaves_out_this_claim(api, store):
    store.memories = [(OWN, "This very claim."), (FACTS, "A giraffe ate a passport.")]
    model = replies(call("search_memory", query="passport"), *script_for("CLM-1006"))
    work_alone("CLM-1006", factory(model))
    assert store.searches == [(("customers", "CUS-3005"), "passport")]
    steps = api.get("/api/claims/CLM-1006/steps").json()
    assert (steps[2]["kind"], steps[2]["content"]) == (
        "memory_search",
        'A search for "passport"',
    )
    assert steps[2]["detail"]["result"] == "A giraffe ate a passport."


def test_the_memory_tool_is_there_only_when_memory_is_on(store, monkeypatch):
    def names(job):
        return {t.name for t in make_tools(job, Direct(), memory.find_store(job))}

    evaluation = type(JOB)(**{**vars(JOB), "evaluation": True})
    assert "search_memory" in names(JOB)
    assert "search_memory" not in names(evaluation)
    monkeypatch.delenv("UNDERCOVER_MEMORY_ID")
    assert "search_memory" not in names(JOB)


def test_with_agentcore_away_the_decision_stands(api, store, caplog):
    store.away = True
    model = replies(call("search_memory", query="passport"), *script_for("CLM-1001"))
    result = work_alone("CLM-1001", factory(model))
    assert result == "CLM-1001: approve $420.00, decided"
    assert "the memory can't be reached" in contents(api, "CLM-1001")[2]
    assert "Could not save CLM-1001 to memory" in caplog.text
    with pytest.raises(Refused):
        memory.search(store, JOB, "passport")


def test_the_store_is_agentcores(monkeypatch):
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")
    memory.open_store.cache_clear()
    opened = memory.open_store("undercover_memory-test")
    assert isinstance(opened, memory.AgentCoreMemoryStore)
    assert opened.memory_id == "undercover_memory-test"
    memory.open_store.cache_clear()
