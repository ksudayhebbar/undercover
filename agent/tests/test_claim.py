import json
import re
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import MagicMock

import httpx
import pytest
from langchain_core.runnables import RunnableConfig
from sqlalchemy import select

from agent import claim, main, tools
from agent import tracing as agent_tracing
from agent.direct import Direct
from agent.tests.conftest import (
    JOB,
    BrokenModel,
    StoppingModel,
    call,
    decide,
    factory,
    replies,
    script_for,
    work_alone,
)
from agent.tracing import tracing
from backend import db
from backend.tests.decisions import record


def detail(api, claim_id):
    return api.get(f"/api/claims/{claim_id}").json()


def looking(times):
    """Script a model that never gets past reading the claim."""
    return [call("get_claim") for _ in range(times)]


def thread_of(saver) -> RunnableConfig:
    """Return the config of the one thread saved."""
    return {"configurable": {"thread_id": next(iter(saver.storage))}}


def test_approve_and_pay(api):
    result = work_alone("CLM-1001", factory(decide("CLM-1001")))
    assert result == "CLM-1001: approve $420.00, decided"
    found = detail(api, "CLM-1001")
    assert found["payment"]["amount"] == 420
    decision = found["decision"]
    assert decision["section"] == "Section 3, Trip Delay"
    assert decision["decided_by"] == "UnderCover Agent, configuration version 1"
    assert decision["calculation"]["payout"] == 420
    assert decision["manual_version"] == "2026.2"


def test_over_the_limit_waits_unpaid(api, saver):
    result = work_alone("CLM-1003", factory(decide("CLM-1003", payout=3750.0)))
    assert result == "CLM-1003: approve $3,750.00, awaiting sign off"
    assert detail(api, "CLM-1003")["payment"] is None
    graph = claim.build_graph(JOB, replies(), saver)
    paused = graph.get_state(thread_of(saver))
    assert paused.next == ("wait_for_sign_off",)
    assert len(paused.interrupts) == 1


def test_an_agent_back_after_a_sign_off_makes_no_payment(api, monkeypatch):
    work_alone("CLM-1003", factory(decide("CLM-1003", payout=3750.0)))
    api.post("/api/claims/CLM-1003/sign-off")
    paid = detail(api, "CLM-1003")["payment"]
    calls, real = [], main.request

    def watched(method, path, body=None):
        calls.append(path)
        return real(method, path, body)

    monkeypatch.setattr(main, "request", watched)
    result = work_alone("CLM-1003", factory(replies()))
    assert result == "CLM-1003: approve $3,750.00, decided"
    assert calls
    assert not [path for path in calls if path.endswith("/payment")]
    assert detail(api, "CLM-1003")["payment"] == paid


def test_a_limit_lowered_before_the_payment_leaves_the_claim_for_a_handler(api):
    script = list(decide("CLM-1001").messages)
    with pytest.raises(KeyboardInterrupt):
        work_alone("CLM-1001", factory(StoppingModel(messages=iter(script[:3]))))
    record(api, "CLM-1001")
    api.put("/api/settings/approval_limit", json={"value": 400})
    result = work_alone("CLM-1001", factory(replies(script[3])))
    assert result == "CLM-1001: approve $420.00, needs handler"
    assert detail(api, "CLM-1001")["payment"] is None


def test_decline(api):
    work_alone("CLM-1005", factory(decide("CLM-1005", "decline", 0.0)))
    found = detail(api, "CLM-1005")
    assert (found["claim"]["status"], found["decision"]["decision"]) == (
        "decided",
        "decline",
    )


def test_refer(api):
    work_alone("CLM-1010", factory(decide("CLM-1010", "refer", 0.0)))
    assert detail(api, "CLM-1010")["decision"]["decision"] == "refer"


def test_steps_and_reads_are_recorded(api):
    work_alone("CLM-1001", factory(decide("CLM-1001")))
    steps = api.get("/api/claims/CLM-1001/steps").json()
    assert steps.pop(0)["kind"] == "check"
    assert [s["kind"] for s in steps] == [
        *["tool_call", "tool_result"] * 2,
        *["tool_call", "lookup"],
        *["tool_call", "tool_result"],
        "tool_result",
    ]
    assert steps[0]["content"] == "get_claim {}"
    assert '"payout": 420.0' in steps[3]["content"]
    assert steps[5]["content"] == "Section 3, Trip Delay"
    detail = steps[5]["detail"]
    assert "We pay when your carrier delays you" in detail["result"]
    (source,) = detail["sources"]
    assert (source["file"], source["owner"]) == ("policy_wording.md", "Legal")
    assert source["system"] == "Published policy documents"
    assert steps[4]["detail"] is None
    assert steps[-1]["content"] == "pay_claim: paid $420.00"


def test_an_unknown_section_goes_back_to_the_model(api):
    unknown = call("read_section", document="claims_manual", number=99)
    work_alone("CLM-1001", factory(replies(unknown, *script_for("CLM-1001"))))
    steps = [s["content"] for s in api.get("/api/claims/CLM-1001/steps").json()]
    assert "No section 99 in the Claims manual" in steps[2]


def test_a_provider_error_is_retried(api):
    model = BrokenModel(messages=decide("CLM-1001").messages, failures=2)
    result = work_alone("CLM-1001", factory(model))
    assert result == "CLM-1001: approve $420.00, decided"


def test_the_model_call_limit_stops_a_claim(api, monkeypatch, capsys):
    monkeypatch.setattr(claim, "MODEL_CALL_LIMIT", 3)
    models = factory(replies(*looking(10)), replies(*looking(10)))
    assert work_alone("CLM-1001", models) == "CLM-1001: needs handler"
    assert capsys.readouterr().out.count("TooManyModelCalls: 3 model calls") == 2
    steps = api.get("/api/claims/CLM-1001/steps").json()
    assert [s["kind"] for s in steps].count("tool_call") == 6


def test_the_model_calls_are_counted_across_a_resume(api, monkeypatch, saver):
    monkeypatch.setattr(claim, "MODEL_CALL_LIMIT", 3)
    api.post("/api/claims/CLM-1001/start")
    stopped = StoppingModel(messages=iter(looking(2)))
    with pytest.raises(KeyboardInterrupt):
        claim.work(JOB, "Work it.", stopped, saver)
    with pytest.raises(claim.TooManyModelCalls):
        claim.work(JOB, "Work it.", replies(*looking(2)), saver)


def test_thirty_model_calls_fit_in_the_graph(api, saver):
    api.post("/api/claims/CLM-1001/start")
    with pytest.raises(claim.TooManyModelCalls, match="30 model calls"):
        claim.work(JOB, "Work it.", replies(*looking(31)), saver)


def test_a_refused_decision_goes_back_to_the_model(api, monkeypatch):
    refused = call(
        "record_decision",
        decision="approve",
        payout=-5,
        reason="",
        section="",
    )
    model = replies(refused, *decide("CLM-1001").messages)
    assert work_alone("CLM-1001", factory(model)).endswith("$420.00, decided")
    steps = [s["content"] for s in api.get("/api/claims/CLM-1001/steps").json()]
    assert steps[2].startswith("record_decision: Refused (422)")
    assert steps[2].count("Claims manual section 14: the record needs") == 2


def test_an_approval_with_no_calculation_is_put_right(api):
    too_soon = script_for("CLM-1001")[-1]
    model = replies(too_soon, *script_for("CLM-1001"))
    assert work_alone("CLM-1001", factory(model)).endswith("$420.00, decided")
    steps = api.get("/api/claims/CLM-1001/steps").json()
    assert steps[2]["kind"] == "refusal"
    assert steps[2]["detail"]["by_gateway"] is False
    assert "section 14: an approval needs its calculation" in steps[2]["content"]


def test_a_dropped_connection_is_tried_again(api, monkeypatch):
    failures = [httpx.ConnectError("dropped")]
    real = main.request

    def flaky(method, path, body=None):
        if path.endswith("/payment") and failures:
            raise failures.pop()
        return real(method, path, body)

    monkeypatch.setattr(main, "request", flaky)
    result = work_alone("CLM-1001", factory(decide("CLM-1001")))
    assert result == "CLM-1001: approve $420.00, decided"


def test_a_settled_claim_is_left_as_it_is(api):
    work_alone("CLM-1001", factory(decide("CLM-1001")))
    assert work_alone("CLM-1001", factory()) == "CLM-1001: approve $420.00, decided"


def test_cost_and_time_are_recorded_with_no_run(api):
    work_alone("CLM-1001", factory(decide("CLM-1001")))
    with db.engine().connect() as conn:
        rows = conn.execute(select(db.work)).all()
    assert {row.run_id for row in rows} == {None}
    assert sum(row.cost for row in rows) == pytest.approx(0.004)
    assert sum(row.input_tokens for row in rows) == 400
    assert sum(row.output_tokens for row in rows) == 40
    assert all(row.seconds > 0 for row in rows)


def test_instructions_come_from_the_backend(api, saver):
    work_alone("CLM-1005", factory(decide("CLM-1005", "decline", 0.0)))
    messages = saver.get(thread_of(saver))["channel_values"]["messages"]
    assert messages[0].text.startswith("# Working a claim")
    assert "pay_claim" not in messages[0].text
    assert messages[0].text.endswith("14. Records\n")


def test_the_model_comes_from_the_version(api, monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    monkeypatch.delenv("MODEL_NAME", raising=False)
    version = main.claim_model(main.configuration("CLM-1001"))
    assert (version.model_name, version.reasoning_effort) == (
        "openai/gpt-6-luna",
        "low",
    )
    monkeypatch.setenv("MODEL_NAME", "openrouter/free")
    chosen = main.claim_model(main.configuration("CLM-1001"))
    assert (chosen.model_name, chosen.reasoning_effort) == ("openrouter/free", None)


def test_the_payout_tool_applies_the_rules(api):
    by_name = {tool.name: tool for tool in tools.app_tools(JOB, Direct())}
    found = by_name["calculate_payout"].invoke(
        {
            "benefit": "trip_delay",
            "lines": [
                {"description": "Hotel", "amount": 900, "kind": "hotel", "nights": 1}
            ],
        }
    )
    assert json.loads(found)["payout"] == 350


def test_a_claim_is_worked_with_the_payout_tool(api):
    lines = [{"description": "Hotel", "amount": 420, "kind": "expense"}]
    script = script_for("CLM-1001")
    del script[1]
    payout = call("calculate_payout", benefit="trip_delay", lines=lines)
    work_alone("CLM-1001", factory(replies(payout, *script)))
    steps = [s["content"] for s in api.get("/api/claims/CLM-1001/steps").json()]
    assert '"payout": 420.0' in steps[2]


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
    monkeypatch.setattr(agent_tracing, "client", MagicMock())
    with tracing("CLM-1001-test") as callbacks:
        assert callbacks == ["handler"]
    assert seen == ["CLM-1001-test"]


def test_the_claim_agent_has_no_way_to_the_scores():
    parts = ("check", "claim", "harness", "dispatcher", "main", "tools", "direct")
    parts += ("gateway", "mcp_client", "memory", "steps")
    source = "".join(Path(f"agent/{part}.py").read_text() for part in parts)
    paths = re.findall(r'"(/api/[^"]*)"', source)
    assert "/api/claims/{claim_id}/configuration" in paths
    kept_away = ("evaluation", "round", "configurations", "settings", "recipe")
    assert not [path for path in paths if any(word in path for word in kept_away)]
