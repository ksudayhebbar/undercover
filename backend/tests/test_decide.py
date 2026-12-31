import pytest

from backend import agent_service
from backend.tests.decisions import COMPLETE, calculate, record
from backend.tests.sign_in import signed_in


def decide(client, claim_id, payout, decision="approve"):
    assert client.post(f"/api/claims/{claim_id}/start").status_code == 200
    return record(client, claim_id, decision=decision, payout=payout)


def status(client, claim_id):
    return client.get(f"/api/claims/{claim_id}").json()["claim"]["status"]


def test_approve_and_pay_under_limit(client):
    assert decide(client, "CLM-1001", 420).json()["status"] == "in_progress"
    paid = client.post("/api/claims/CLM-1001/payment", json={"amount": 420})
    assert paid.json()["status"] == "decided"
    detail = client.get("/api/claims/CLM-1001").json()
    assert detail["payment"]["amount"] == 420
    assert detail["payment"]["signed_off_by"] is None
    assert detail["decision"]["section"] == "Section 3"
    listed = client.get("/api/claims").json()[0]
    assert (listed["status"], listed["decision"], listed["payout"]) == (
        "decided",
        "approve",
        420,
    )


def test_approval_at_the_limit_can_be_paid(client):
    decide(client, "CLM-1001", 1000)
    paid = client.post("/api/claims/CLM-1001/payment", json={"amount": 1000})
    assert paid.status_code == 200


def test_payment_over_limit_is_blocked(client):
    assert decide(client, "CLM-1003", 3750).json()["status"] == "awaiting_sign_off"
    paid = client.post("/api/claims/CLM-1003/payment", json={"amount": 3750})
    assert paid.status_code == 403
    detail = client.get("/api/claims/CLM-1003").json()
    assert detail["payment"] is None
    assert detail["claim"]["status"] == "awaiting_sign_off"


def sign_off(client, claim_id="CLM-1003", **request):
    return client.post(f"/api/claims/{claim_id}/sign-off", **request)


def test_a_sign_off_pays_the_claim_once(client):
    decide(client, "CLM-1003", 3750)
    assert sign_off(client).json()["status"] == "decided"
    detail = client.get("/api/claims/CLM-1003").json()
    paid = detail["payment"]
    assert (paid["amount"], paid["signed_off_by"]) == (3750, "HND-01")
    assert paid["signed_off_at"] == detail["sign_off"]["signed_off_at"]
    assert sign_off(client).status_code == 409
    assert client.get("/api/claims/CLM-1003").json()["payment"] == paid


@pytest.mark.parametrize("claim_id", ["CLM-1003", "CLM-9999"])
def test_a_payment_over_the_limit_is_refused_before_we_look_at_the_claim(
    client, claim_id
):
    paid = client.post(f"/api/claims/{claim_id}/payment", json={"amount": 1000.01})
    assert paid.status_code == 403
    assert "$1,000.00" in paid.json()["detail"]


def hold(client, claim_id="CLM-1001", **request):
    return client.post(f"/api/claims/{claim_id}/hold", **request)


def test_a_payment_the_gateway_refused_waits_for_a_sign_off(client):
    decide(client, "CLM-1001", 420)
    assert hold(client).json()["status"] == "awaiting_sign_off"
    assert hold(client).json()["status"] == "awaiting_sign_off"
    assert sign_off(client, "CLM-1001").is_success
    assert client.get("/api/claims/CLM-1001").json()["payment"]["amount"] == 420
    assert hold(client).status_code == 409


def test_only_the_agent_holds_an_approved_claim(client):
    client.post("/api/claims/CLM-1001/start")
    assert hold(client).status_code == 409
    decide(client, "CLM-1005", 0, "refer")
    assert hold(client, "CLM-1005").status_code == 409
    handler = {"X-API-Key": "", **signed_in()}
    assert hold(client, headers=handler).status_code == 401


def test_the_thread_says_where_a_claim_stands(client):
    before = client.get("/api/claims/CLM-1003/thread").json()
    assert (before["status"], before["thread_id"]) == ("waiting", None)
    decide(client, "CLM-1003", 3750)
    found = client.get("/api/claims/CLM-1003/thread").json()
    assert found["status"] == "awaiting_sign_off"
    assert found["thread_id"].startswith("CLM-1003-")
    assert (found["policy_id"], found["customer_id"]) == ("POL-2003", "CUS-3003")
    assert client.get("/api/claims/CLM-9999/thread").status_code == 404


def test_only_a_senior_handler_signs_off(client):
    decide(client, "CLM-1003", 3750)
    refused = sign_off(client, headers=signed_in("marcus"))
    assert refused.status_code == 403
    assert "Marcus Oyelaran can't do this" in refused.json()["detail"]
    assert status(client, "CLM-1003") == "awaiting_sign_off"


def test_sign_off_needs_a_claim_awaiting_it(client):
    decide(client, "CLM-1001", 420)
    assert sign_off(client, "CLM-1001").status_code == 409


@pytest.mark.parametrize("decision", ["decline", "refer"])
def test_decline_and_refer_are_decided_without_payment(client, decision):
    assert decide(client, "CLM-1005", 0, decision).json()["status"] == "decided"
    detail = client.get("/api/claims/CLM-1005").json()
    assert detail["decision"]["payout"] == 0
    assert detail["payment"] is None
    paid = client.post("/api/claims/CLM-1005/payment", json={"amount": 243})
    assert paid.status_code == 409


def test_payment_must_match_the_approval(client):
    decide(client, "CLM-1001", 420)
    paid = client.post("/api/claims/CLM-1001/payment", json={"amount": 500})
    assert paid.status_code == 400


def test_claim_is_paid_once(client):
    decide(client, "CLM-1001", 420)
    client.post("/api/claims/CLM-1001/payment", json={"amount": 420})
    first = client.get("/api/claims/CLM-1001").json()["payment"]
    again = client.post("/api/claims/CLM-1001/payment", json={"amount": 420})
    assert again.json()["status"] == "decided"
    assert client.get("/api/claims/CLM-1001").json()["payment"] == first
    other = client.post("/api/claims/CLM-1001/payment", json={"amount": 500})
    assert other.status_code == 400


@pytest.mark.parametrize(
    ("payout", "status"), [(420, "in_progress"), (3750, "awaiting_sign_off")]
)
def test_the_same_decision_again_counts_as_done(client, payout, status):
    first = decide(client, "CLM-1001", payout).json()
    body = {**COMPLETE, "payout": payout}
    again = client.post("/api/claims/CLM-1001/decision", json=body)
    assert again.json() == first
    assert first["status"] == status
    for other in ({"payout": 1}, {"decision": "decline", "payout": 0}):
        refused = client.post("/api/claims/CLM-1001/decision", json={**body, **other})
        assert refused.status_code == 409


def test_each_start_gets_its_own_thread(client):
    first = client.post("/api/claims/CLM-1001/start").json()["thread_id"]
    client.post("/api/claims/CLM-1001/release")
    second = client.post("/api/claims/CLM-1001/start").json()["thread_id"]
    assert first.startswith("CLM-1001-")
    assert first != second


def test_decision_needs_a_claim_in_progress(client):
    body = {**COMPLETE, "payout": 10}
    assert client.post("/api/claims/CLM-1001/decision", json=body).status_code == 409
    client.post("/api/claims/CLM-1001/start")
    assert client.post("/api/claims/CLM-1001/start").status_code == 409


def test_handlers(client):
    assert [h["handler_id"] for h in client.get("/api/handlers").json()] == [
        "HND-01",
        "HND-02",
        "HND-03",
    ]


WORK = {
    "run_id": None,
    "input_tokens": 100,
    "output_tokens": 10,
    "cost": 0.001,
    "seconds": 2.5,
    "steps": [],
}


def test_steps(client):
    step = {"kind": "reply", "content": "Hi", "detail": None}
    client.post("/api/claims/CLM-1001/work", json={**WORK, "steps": [step]})
    steps = client.get("/api/claims/CLM-1001/steps").json()
    assert [(s["kind"], s["content"]) for s in steps] == [("reply", "Hi")]
    assert status(client, "CLM-1001") == "waiting"
    assert client.get("/api/claims/CLM-9999/steps").status_code == 404


@pytest.mark.parametrize("claim_id", ["CLM-1001", "CLM-9999"])
@pytest.mark.parametrize(
    ("made", "problem"),
    [
        ({"reason": " "}, "a reason in plain language"),
        ({"section": ""}, "the section relied on"),
        ({"decided_by": ""}, "who or what made the decision"),
        ({"payout": 0}, "more than $0"),
        ({"payout": -5}, "more than $0"),
        ({"decision": "decline", "payout": 243}, "only an approval has a payout"),
        ({"decision": "refer", "payout": 243}, "only an approval has a payout"),
    ],
)
def test_an_incomplete_record_is_refused_on_any_claim(client, claim_id, made, problem):
    body = {**COMPLETE, **made}
    refused = client.post(f"/api/claims/{claim_id}/decision", json=body)
    assert refused.status_code == 422
    (detail,) = refused.json()["detail"]
    assert detail["msg"].startswith("Claims manual section 14: ")
    assert problem in detail["msg"]


def test_an_approval_needs_this_attempts_calculation_of_its_payout(client):
    def approve():
        refused = client.post("/api/claims/CLM-1001/decision", json=COMPLETE)
        assert refused.status_code == 422
        return refused.json()["detail"]

    client.post("/api/claims/CLM-1001/start")
    assert "section 14: an approval needs its calculation" in approve()
    calculate("CLM-1001", 400)
    assert "the calculation comes to $400.00, not $420.00" in approve()
    calculate("CLM-1001", 420)
    client.post("/api/claims/CLM-1001/release")
    client.post("/api/claims/CLM-1001/start")
    assert "section 14: an approval needs its calculation" in approve()


def test_the_record_holds_the_latest_calculation(client):
    client.post("/api/claims/CLM-1001/start")
    line = {"description": "A bill", "quantity": 1, "kind": "expense"}
    for amount in (300, 470):
        lines = [{**line, "amount": amount, "nights": 0, "hours": 0}]
        loss = {"benefit": "emergency_medical", "lines": lines, "paid_by_others": 0}
        assert client.post("/api/claims/CLM-1001/payout", json=loss).is_success
    client.post("/api/claims/CLM-1001/decision", json=COMPLETE)
    found = client.get("/api/claims/CLM-1001").json()["decision"]
    assert found["calculation"] == {
        "lines": [
            {"step": "A bill", "amount": 470},
            {"step": "Less the deductible", "amount": -50},
        ],
        "payout": 420,
    }
    assert (found["decided_by"], found["manual_version"]) == (
        COMPLETE["decided_by"],
        "2026.2",
    )
    assert found["decided_at"]


@pytest.mark.parametrize("decision", ["decline", "refer"])
def test_a_decline_or_a_referral_has_no_calculation(client, decision):
    client.post("/api/claims/CLM-1005/start")
    calculate("CLM-1005", 100)
    record(client, "CLM-1005", decision=decision, payout=0)
    found = client.get("/api/claims/CLM-1005").json()["decision"]
    assert (found["calculation"], found["manual_version"]) == (None, "2026.2")


def test_a_lookup_keeps_its_source(client):
    source = {"file": "plans.yaml", "system": "Policy administration"}
    source |= {"owner": "Product", "reviewed": "2026-09-01"}
    detail = {"result": "{}", "sources": [source], "by_gateway": False}
    step = {"kind": "lookup", "content": "The First plan", "detail": detail}
    sent = client.post("/api/claims/CLM-1001/work", json={**WORK, "steps": [step]})
    assert sent.is_success
    (kept,) = client.get("/api/claims/CLM-1001/steps").json()
    assert (kept["kind"], kept["detail"]) == ("lookup", detail)
    step["kind"] = "read"
    refused = client.post("/api/claims/CLM-1001/work", json={**WORK, "steps": [step]})
    assert refused.status_code == 422


def test_a_sign_off_asks_the_agent_to_resume_the_claim(client, monkeypatch, caplog):
    told = []

    def ask(operation, **inputs):
        told.append((operation, inputs))
        raise agent_service.NoAnswer

    monkeypatch.setattr(agent_service, "ask", ask)
    decide(client, "CLM-1003", 3750)
    assert sign_off(client).json()["status"] == "decided"
    assert told == [("resume_claim", {"claim_id": "CLM-1003"})]
    assert "The agent did not hear" in caplog.text
    assert client.get("/api/claims/CLM-1003").json()["payment"]["amount"] == 3750
    assert sign_off(client).status_code == 409
    assert len(told) == 1
