import json
from contextlib import nullcontext
from unittest.mock import MagicMock

import httpx
import pytest
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableConfig

from agent import claim, main
from agent import tracing as agent_tracing
from agent.queue import work_safely
from agent.tests.conftest import (
    BrokenModel,
    StoppingModel,
    call,
    decide,
    factory,
    replies,
)
from agent.tracing import tracing


def detail(api, claim_id):
    return api.get(f"/api/claims/{claim_id}").json()


def looking(times):
    """Script a model that never gets past reading the claim."""
    return [call("get_claim", claim_id="CLM-1001") for _ in range(times)]


def thread_of(saver) -> RunnableConfig:
    """Return the config of the one thread saved."""
    return {"configurable": {"thread_id": next(iter(saver.storage))}}


def test_approve_and_pay(api):
    result = work_safely("CLM-1001", factory(decide("CLM-1001")))
    assert result == "CLM-1001: approve $420.00, decided"
    found = detail(api, "CLM-1001")
    assert found["payment"]["amount"] == 420
    assert found["decision"]["policy_section"] == "Section 3, Trip Delay"


def test_over_the_limit_waits_unpaid(api, saver):
    result = work_safely("CLM-1003", factory(decide("CLM-1003", payout=3750.0)))
    assert result == "CLM-1003: approve $3,750.00, awaiting sign off"
    assert detail(api, "CLM-1003")["payment"] is None
    graph = claim.build_graph(replies(), saver)
    assert graph.get_state(thread_of(saver)).next == ("approval",)


def test_decline(api):
    work_safely("CLM-1005", factory(decide("CLM-1005", "decline", 0.0)))
    found = detail(api, "CLM-1005")
    assert (found["claim"]["status"], found["decision"]["decision"]) == (
        "decided",
        "decline",
    )


def test_refer(api):
    work_safely("CLM-1010", factory(decide("CLM-1010", "refer", 0.0)))
    assert detail(api, "CLM-1010")["decision"]["decision"] == "refer"


def test_steps_and_reads_are_recorded(api):
    work_safely("CLM-1001", factory(decide("CLM-1001")))
    steps = api.get("/api/claims/CLM-1001/steps").json()
    assert [s["kind"] for s in steps] == [
        *["tool_call", "tool_result"] * 2,
        "tool_call",
        "read",
        "tool_result",
        *["tool_call", "tool_result"],
        "tool_result",
    ]
    assert steps[0]["content"] == 'get_claim {"claim_id": "CLM-1001"}'
    assert "9. Repeat claims" in steps[3]["content"]
    assert steps[5]["content"] == "Policy wording 3. Trip Delay"
    assert steps[6]["content"].startswith("read_section: 3. Trip Delay")
    assert steps[-1]["content"] == "pay: paid $420.00"


def test_an_unknown_section_is_refused(api):
    found = claim.read_section.invoke(
        {"claim_id": "CLM-1001", "document": "manual", "section": "99"}
    )
    assert found.startswith("Refused (404)")


def test_a_backend_error_goes_back_to_the_model(api):
    model = replies(call("get_claim", claim_id="CLM-9999"), AIMessage("Stopped."))
    result = work_safely("CLM-1001", factory(model))
    steps = [s["content"] for s in api.get("/api/claims/CLM-1001/steps").json()]
    assert steps[1].startswith(
        "get_claim: Error: GET /api/claims/CLM-9999: Refused (404)"
    )
    assert "the agent stopped before finishing: Stopped." in result


def test_a_provider_error_is_retried(api):
    model = BrokenModel(messages=decide("CLM-1001").messages, failures=2)
    result = work_safely("CLM-1001", factory(model))
    assert result == "CLM-1001: approve $420.00, decided"


def test_the_model_call_limit_stops_a_claim(api, monkeypatch):
    monkeypatch.setattr(claim, "MODEL_CALL_LIMIT", 3)
    model = replies(*looking(10))
    result = work_safely("CLM-1001", factory(model))
    assert result.startswith("CLM-1001: failed (TooManyModelCalls: 3 model calls")
    assert result.endswith("back in the queue")
    steps = api.get("/api/claims/CLM-1001/steps").json()
    assert [s["kind"] for s in steps].count("tool_call") == 3


def test_the_model_calls_are_counted_across_a_resume(api, monkeypatch, saver):
    monkeypatch.setattr(claim, "MODEL_CALL_LIMIT", 3)
    thread_id = api.post("/api/claims/CLM-1001/start").json()["thread_id"]
    stopped = StoppingModel(messages=iter(looking(2)))
    with pytest.raises(KeyboardInterrupt):
        claim.work("CLM-1001", thread_id, stopped, saver, None)
    with pytest.raises(claim.TooManyModelCalls):
        claim.work("CLM-1001", thread_id, replies(*looking(2)), saver, None)


def test_thirty_model_calls_fit_in_the_graph(api):
    model = replies(*looking(31))
    result = work_safely("CLM-1001", factory(model))
    assert "TooManyModelCalls: 30 model calls" in result


def test_a_refused_decision_goes_back_to_the_model(api, monkeypatch):
    refused = call(
        "record_decision",
        claim_id="CLM-1001",
        decision="approve",
        payout=-5,
        reason="",
        policy_section="",
    )
    model = replies(refused, *decide("CLM-1001").messages)
    assert work_safely("CLM-1001", factory(model)).endswith("$420.00, decided")
    steps = [s["content"] for s in api.get("/api/claims/CLM-1001/steps").json()]
    assert steps[1].startswith("record_decision: Refused (422)")


def test_a_dropped_connection_is_tried_again(api, monkeypatch):
    failures = [httpx.ConnectError("dropped")]
    real = main.request

    def flaky(method, path, body=None):
        if path.endswith("/payment") and failures:
            raise failures.pop()
        return real(method, path, body)

    monkeypatch.setattr(main, "request", flaky)
    result = work_safely("CLM-1001", factory(decide("CLM-1001")))
    assert result == "CLM-1001: approve $420.00, decided"


def test_a_claim_not_waiting_is_refused(api):
    api.post("/api/claims/CLM-1001/start")
    result = work_safely("CLM-1001", factory())
    assert result.startswith("CLM-1001: Refused (409)")


def test_instructions_come_from_the_backend(api, saver):
    work_safely("CLM-1005", factory(decide("CLM-1005", "decline", 0.0)))
    messages = saver.get(thread_of(saver))["channel_values"]["messages"]
    assert messages[0].text == api.get("/api/instructions").json()["claim"]
    assert "pay_claim" not in messages[0].text


def test_model_name(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    monkeypatch.delenv("MODEL_NAME", raising=False)
    default = main.model()
    assert (default.model_name, default.reasoning_effort) == (
        "deepseek/deepseek-v4.1-flash",
        "low",
    )
    monkeypatch.setenv("MODEL_NAME", "openrouter/free")
    assert main.model().model_name == "openrouter/free"


def test_the_payout_tool_applies_the_rules(api):
    found = claim.calculate_payout.invoke(
        {
            "claim_id": "CLM-1001",
            "benefit": "trip_delay",
            "lines": [
                {"description": "Hotel", "amount": 900, "kind": "hotel", "nights": 1}
            ],
        }
    )
    assert json.loads(found)["payout"] == 350


def test_a_claim_is_worked_with_the_payout_tool(api):
    lines = [{"description": "Hotel", "amount": 420, "kind": "expense"}]
    script = list(decide("CLM-1001").messages)
    payout = call(
        "calculate_payout", claim_id="CLM-1001", benefit="trip_delay", lines=lines
    )
    work_safely("CLM-1001", factory(replies(payout, *script)))
    steps = [s["content"] for s in api.get("/api/claims/CLM-1001/steps").json()]
    assert '"payout": 420.0' in steps[1]


def test_tracing_is_off_without_keys(monkeypatch):
    monkeypatch.delenv("LANGFUSE_PUBLIC_KEY", raising=False)
    with tracing("CLM-1001-test") as callbacks:
        assert callbacks == []


def test_a_claim_is_traced_in_the_session_of_its_thread(monkeypatch):
    seen = []
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "test")
    monkeypatch.setattr(agent_tracing, "CallbackHandler", lambda: "handler")
    monkeypatch.setattr(
        agent_tracing,
        "propagate_attributes",
        lambda **kwargs: seen.append(kwargs["session_id"]) or nullcontext(),
    )
    monkeypatch.setattr(agent_tracing, "Langfuse", MagicMock())
    with tracing("CLM-1001-test") as callbacks:
        assert callbacks == ["handler"]
    assert seen == ["CLM-1001-test"]
