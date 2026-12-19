from langchain_core.messages import AIMessage

from agent import claim, main
from agent.queue import work_safely
from agent.tests.conftest import BrokenModel, call, decide, factory, replies


def detail(api, claim_id):
    return api.get(f"/api/claims/{claim_id}").json()


def test_approve_and_pay(api):
    result = work_safely("CLM-1001", factory(decide("CLM-1001")))
    assert result == "CLM-1001: approve $420.00, decided"
    found = detail(api, "CLM-1001")
    assert found["payment"]["amount"] == 420
    assert found["decision"]["policy_section"] == "Section 3, Trip Delay"


def test_over_limit_payment_is_blocked(api):
    result = work_safely("CLM-1003", factory(decide("CLM-1003", payout=3750.0)))
    assert result == "CLM-1003: approve $3,750.00, awaiting sign off"
    assert detail(api, "CLM-1003")["payment"] is None
    results = [s["content"] for s in api.get("/api/claims/CLM-1003/steps").json()]
    assert any(r.startswith("pay_claim: Refused (403)") for r in results)


def test_decline(api):
    work_safely("CLM-1005", factory(decide("CLM-1005", "decline", 0.0, pay=False)))
    found = detail(api, "CLM-1005")
    assert (found["claim"]["status"], found["decision"]["decision"]) == (
        "decided",
        "decline",
    )


def test_refer(api):
    work_safely("CLM-1010", factory(decide("CLM-1010", "refer", 0.0, pay=False)))
    assert detail(api, "CLM-1010")["decision"]["decision"] == "refer"


def test_steps_and_reads_are_recorded(api):
    work_safely("CLM-1001", factory(decide("CLM-1001")))
    steps = api.get("/api/claims/CLM-1001/steps").json()
    assert [s["kind"] for s in steps] == [
        *["tool_call", "tool_result"] * 2,
        "tool_call",
        "read",
        "tool_result",
        *["tool_call", "tool_result"] * 2,
        "reply",
    ]
    assert steps[0]["content"] == 'get_claim {"claim_id": "CLM-1001"}'
    assert "9. Repeat claims" in steps[3]["content"]
    assert steps[5]["content"] == "Policy wording 3. Trip Delay"
    assert steps[6]["content"].startswith("read_section: 3. Trip Delay")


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


def test_a_claim_that_never_finishes_is_stopped(api, monkeypatch):
    monkeypatch.setattr(claim, "STEP_LIMIT", 6)
    model = replies(*[call("get_claim", claim_id="CLM-1001")] * 10)
    result = work_safely("CLM-1001", factory(model))
    assert result.startswith("CLM-1001: failed (GraphRecursionError")
    assert result.endswith("back in the queue")


def test_a_claim_not_waiting_is_refused(api):
    api.post("/api/claims/CLM-1001/start")
    result = work_safely("CLM-1001", factory())
    assert result.startswith("CLM-1001: Refused (409)")


def test_instructions_come_from_the_backend(api, monkeypatch):
    seen = {}
    real = claim.create_agent

    def spy(llm, tools, system_prompt, middleware):
        seen["prompt"] = system_prompt
        return real(
            llm, tools=tools, system_prompt=system_prompt, middleware=middleware
        )

    monkeypatch.setattr(claim, "create_agent", spy)
    work_safely("CLM-1005", factory(decide("CLM-1005", "decline", 0.0, pay=False)))
    assert seen["prompt"] == api.get("/api/instructions").json()["claim"]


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
