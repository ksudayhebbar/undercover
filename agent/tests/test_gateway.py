"""The claim agent's tools and its payment on both routes."""

import asyncio

import httpx
import pytest
from mcp.shared.exceptions import McpError
from mcp.types import ErrorData

from agent import harness, main, mcp_client, tools
from agent.direct import Direct
from agent.gateway import Gateway, Signature
from agent.tests.conftest import (
    JOB,
    call,
    decide,
    factory,
    replies,
    script_for,
    work_alone,
)
from agent.tests.gateway import APP, CONTEXT, URL, StandInGateway, serve

ROUTES = ["direct", "gateway"]


@pytest.fixture
def aws(monkeypatch):
    """Credentials and a region, as aws configure leaves them."""
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "a-key-id")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "a-secret")
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")


@pytest.fixture
def gateway(api, aws, monkeypatch):
    """Put the agent on the Gateway's route, with a stand-in for the Gateway."""
    stand_in = StandInGateway(api)
    serve(monkeypatch, stand_in.server)
    monkeypatch.setenv("UNDERCOVER_GATEWAY_URL", URL)
    return stand_in


@pytest.fixture
def on(request, api):
    """Put the agent on the route a test is given."""
    if request.param == "gateway":
        request.getfixturevalue("gateway")
    return api


def shapes(route):
    return {t.name: t.tool_call_schema.model_json_schema() for t in route}


def recorded(api, claim_id):
    return api.get(f"/api/claims/{claim_id}/steps").json()


def contents(api, claim_id):
    return [step["content"] for step in recorded(api, claim_id)]


def test_both_routes_give_the_model_the_same_tools(aws):
    direct = shapes(tools.make_tools(JOB, Direct(), None))
    assert direct == shapes(tools.make_tools(JOB, Gateway(URL), None))
    assert len(direct) == 12
    assert set(direct) > {
        "get_claim",
        "get_policy",
        "get_claim_history",
        "calculate_payout",
        "record_decision",
    }
    for schema in direct.values():
        inputs = schema.get("properties", {})
        assert not [name for name in inputs if name.endswith("_id")]


@pytest.mark.usefixtures("aws")
def test_the_route_is_read_when_a_graph_is_built(monkeypatch):
    monkeypatch.delenv("UNDERCOVER_GATEWAY_URL", raising=False)
    monkeypatch.setenv("UNDERCOVER_CONTEXT", "http://context.test/mcp")
    route = tools.find_route()
    assert isinstance(route, Direct)
    assert route.context == "http://context.test/mcp"
    monkeypatch.setenv("UNDERCOVER_GATEWAY_URL", URL)
    assert isinstance(tools.find_route(), Gateway)


def test_a_claim_is_worked_and_paid_through_the_gateway(api, gateway):
    result = work_alone("CLM-1001", factory(decide("CLM-1001")))
    assert result == "CLM-1001: approve $420.00, decided"
    called = [name for name, _ in gateway.calls]
    assert called[0] == f"{APP}get_claim"
    assert f"{CONTEXT}read_section" in called
    assert called[-2:] == [f"{APP}record_decision", f"{APP}pay_claim"]
    assert gateway.calls[-1][1] == {"claim_id": "CLM-1001", "amount": 420}
    steps = contents(api, "CLM-1001")
    assert steps[-1] == f"{APP}pay_claim: paid $420.00"
    assert steps[1] == f"{APP}get_claim {{}}"
    assert any(step.startswith(f"{CONTEXT}read_section {{") for step in steps)


@pytest.mark.parametrize("on", ROUTES, indirect=True)
def test_the_model_reads_only_its_own_claim_on_either_route(on):
    model = replies(
        call("get_claim", claim_id="CLM-1002"),
        call("get_policy", policy_id="POL-2002"),
        call("get_claim_history", customer_id="CUS-3002"),
        *script_for("CLM-1001"),
    )
    work_alone("CLM-1001", factory(model))
    found = on.get("/api/claims/CLM-1001").json()
    results = "\n".join(contents(on, "CLM-1001")[2:7:2])
    assert '"claim_id": "CLM-1001"' in results
    assert f'"policy_id": "{found["policy"]["policy_id"]}"' in results
    assert '"claim_id": "CLM-1002"' not in results
    assert '"policy_id": "POL-2002"' not in results
    assert found["claim"]["story"][:40] in results


@pytest.mark.parametrize("on", ROUTES, indirect=True)
def test_the_apps_refusal_reaches_the_model_on_either_route(on):
    blank = call("record_decision", decision="maybe", payout=0, reason="", section="")
    lines = [{"description": "Hotel", "amount": -5, "kind": "expense"}]
    refused = call("calculate_payout", benefit="trip_delay", lines=lines)
    model = replies(blank, refused, *script_for("CLM-1001"))
    result = work_alone("CLM-1001", factory(model))
    assert result == "CLM-1001: approve $420.00, decided"
    steps = recorded(on, "CLM-1001")
    assert [steps[n]["kind"] for n in (2, 4)] == ["refusal", "refusal"]
    assert steps[4]["detail"]["by_gateway"] is False
    assert "greater than or equal to 0" in steps[4]["content"]


def test_the_gateways_refusal_of_a_tool_is_recorded_and_the_work_goes_on(api, gateway):
    gateway.denied = {f"{APP}get_policy"}
    model = replies(call("get_policy"), *script_for("CLM-1001"))
    result = work_alone("CLM-1001", factory(model))
    assert result == "CLM-1001: approve $420.00, decided"
    step = recorded(api, "CLM-1001")[2]
    assert (step["kind"], step["detail"]["by_gateway"]) == ("refusal", True)
    assert "Refused by the Gateway: Tool Execution Denied" in step["content"]


def test_a_payment_the_gateway_refuses_waits_for_a_sign_off(api, gateway):
    api.put("/api/settings/approval_limit", json={"value": 5000})
    result = work_alone("CLM-1003", factory(decide("CLM-1003", payout=3750.0)))
    assert result == "CLM-1003: approve $3,750.00, awaiting sign off"
    found = api.get("/api/claims/CLM-1003").json()
    assert found["payment"] is None
    assert found["decision"]["payout"] <= found["approval_limit"]
    step = recorded(api, "CLM-1003")[-1]
    assert (step["kind"], step["detail"]["by_gateway"]) == ("refusal", True)
    with pytest.raises(harness.CannotResume):
        harness.resume("CLM-1003", factory())
    assert api.post("/api/claims/CLM-1003/sign-off").is_success
    result = harness.resume("CLM-1003", factory(replies()))()
    assert result == "CLM-1003: approve $3,750.00, decided"
    paid = api.get("/api/claims/CLM-1003").json()["payment"]
    assert (paid["amount"], paid["signed_off_by"]) == (3750, "HND-01")


@pytest.mark.parametrize("on", ROUTES, indirect=True)
def test_the_context_layers_refusal_reaches_the_model_on_either_route(on):
    unknown = call("read_section", document="claims_manual", number=99)
    model = replies(unknown, *script_for("CLM-1001"))
    assert work_alone("CLM-1001", factory(model)).endswith("$420.00, decided")
    assert "No section 99 in the Claims manual" in contents(on, "CLM-1001")[2]


@pytest.mark.usefixtures("aws")
def test_another_error_from_the_gateway_is_not_a_refusal(monkeypatch):
    def broken(*_):
        raise McpError(ErrorData(code=-32603, message="Internal error"))

    monkeypatch.setattr(mcp_client, "call_tool", broken)
    with pytest.raises(McpError):
        Gateway(URL).call(tools.APP, "get_claim", {})


@pytest.mark.usefixtures("aws")
def test_each_request_is_signed_for_the_gateway():
    request = httpx.Request("POST", URL, json={"jsonrpc": "2.0"})
    signed = next(Signature().auth_flow(request))
    signature = signed.headers["Authorization"]
    assert signature.startswith("AWS4-HMAC-SHA256 Credential=a-key-id/")
    assert "/us-east-1/bedrock-agentcore/aws4_request" in signature
    assert signed.headers["X-Amz-Date"]


def test_a_dropped_connection_looks_like_one_and_leaves_the_threads_loop():
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    with pytest.raises(httpx.TransportError):
        mcp_client.call_tool("http://127.0.0.1:9/mcp", "lookup_term", {})
    assert asyncio.get_event_loop_policy().get_event_loop() is loop
    asyncio.set_event_loop(None)
    loop.close()


def test_the_app_can_be_elsewhere(monkeypatch):
    main.backend.cache_clear()
    monkeypatch.setenv("UNDERCOVER_API", "https://app.test")
    assert str(main.backend().base_url) == "https://app.test"
    main.backend.cache_clear()
