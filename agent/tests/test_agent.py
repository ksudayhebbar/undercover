from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage

from agent import __main__ as cli
from agent import main


class StubModel(GenericFakeChatModel):
    """A chat model that gives scripted replies in place of a real model."""

    def bind_tools(self, tools, **kwargs):
        return self


def call(name, **args):
    return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": name}])


def script(claim_id, decision, payout, pay):
    replies = [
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
        replies.append(call("pay_claim", claim_id=claim_id, amount=payout))
    replies.append(AIMessage(content=f"{decision.title()}d, ${payout:,.2f}."))
    return StubModel(messages=iter(replies))


def detail(api, claim_id):
    return api.get(f"/api/claims/{claim_id}").json()


def test_approve_and_pay(api):
    reply = main.run("CLM-1001", "t1", script("CLM-1001", "approve", 420.0, pay=True))
    assert reply == "Approved, $420.00."
    found = detail(api, "CLM-1001")
    assert found["claim"]["status"] == "decided"
    assert found["payment"]["amount"] == 420
    assert found["decision"]["policy_section"] == "Section 3, Trip Delay"


def test_over_limit_payment_is_blocked(api):
    main.run("CLM-1003", "t1", script("CLM-1003", "approve", 3750.0, pay=True))
    found = detail(api, "CLM-1003")
    assert found["claim"]["status"] == "awaiting_sign_off"
    assert found["payment"] is None
    results = [s["content"] for s in api.get("/api/claims/CLM-1003/steps").json()]
    assert any(r.startswith("pay_claim: Refused (403)") for r in results)


def test_decline(api):
    main.run("CLM-1005", "t1", script("CLM-1005", "decline", 0.0, pay=False))
    found = detail(api, "CLM-1005")
    assert (found["claim"]["status"], found["decision"]["decision"]) == (
        "decided",
        "decline",
    )


def test_refer(api):
    main.run("CLM-1010", "t1", script("CLM-1010", "refer", 0.0, pay=False))
    assert detail(api, "CLM-1010")["decision"]["decision"] == "refer"


def test_steps_are_recorded(api):
    main.run("CLM-1001", "t1", script("CLM-1001", "approve", 420.0, pay=True))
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
    found = main.read_section.invoke(
        {"claim_id": "CLM-1001", "document": "manual", "section": "99"}
    )
    assert found.startswith("Refused (404)")


def test_instructions_come_from_the_backend(api, monkeypatch):
    seen = {}
    real = main.create_agent

    def spy(llm, tools, system_prompt):
        seen["prompt"] = system_prompt
        return real(llm, tools=tools, system_prompt=system_prompt)

    monkeypatch.setattr(main, "create_agent", spy)
    main.run("CLM-1005", "t1", script("CLM-1005", "decline", 0.0, pay=False))
    assert seen["prompt"] == api.get("/api/instructions").json()["text"]


def test_cli_works_the_waiting_claims_in_order(api, monkeypatch, capsys):
    api.post("/api/claims/CLM-1001/start")
    worked = []
    monkeypatch.setattr(cli, "run", lambda claim_id, _: worked.append(claim_id) or "")
    cli.main([])
    assert worked[:2] == ["CLM-1002", "CLM-1003"]
    assert len(worked) == 24
    worked.clear()
    cli.main(["CLM-1007"])
    assert worked == ["CLM-1007"]
    assert "Working CLM-1007" in capsys.readouterr().out


def test_model_name(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    monkeypatch.delenv("MODEL_NAME", raising=False)
    assert main.model().model_name == "openai/gpt-6-luna"
    monkeypatch.setenv("MODEL_NAME", "openrouter/free")
    assert main.model().model_name == "openrouter/free"
