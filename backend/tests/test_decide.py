import httpx
import pytest

from backend import agent_service
from backend.tests.sign_in import signed_in

RESUME = agent_service.resume

APPROVE = {"decision": "approve", "reason": "Covered.", "policy_section": "Section 3"}


def decide(client, claim_id, payout, decision="approve"):
    assert client.post(f"/api/claims/{claim_id}/start").status_code == 200
    body = {**APPROVE, "decision": decision, "payout": payout}
    return client.post(f"/api/claims/{claim_id}/decision", json=body)


def status(client, claim_id):
    return client.get(f"/api/claims/{claim_id}").json()["claim"]["status"]


def test_approve_and_pay_under_limit(client):
    assert decide(client, "CLM-1001", 420).json()["status"] == "in_progress"
    paid = client.post("/api/claims/CLM-1001/payment", json={"amount": 420})
    assert paid.json()["status"] == "decided"
    detail = client.get("/api/claims/CLM-1001").json()
    assert detail["payment"]["amount"] == 420
    assert detail["payment"]["signed_off_by"] is None
    assert detail["decision"]["policy_section"] == "Section 3"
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


def pay(client, amount=3750):
    return client.post("/api/claims/CLM-1003/payment", json={"amount": amount})


def test_a_sign_off_lets_the_agent_pay(client):
    decide(client, "CLM-1003", 3750)
    assert sign_off(client).json()["status"] == "in_progress"
    detail = client.get("/api/claims/CLM-1003").json()
    assert detail["payment"] is None
    assert detail["sign_off"]["signed_off_by"] == "HND-01"
    assert sign_off(client).status_code == 409
    assert pay(client).json()["status"] == "decided"
    payment = client.get("/api/claims/CLM-1003").json()["payment"]
    assert (payment["amount"], payment["signed_off_by"]) == (3750, "HND-01")
    assert payment["signed_off_at"] == detail["sign_off"]["signed_off_at"]


def test_the_thread_says_where_a_claim_stands(client):
    before = client.get("/api/claims/CLM-1003/thread").json()
    assert (before["status"], before["thread_id"]) == ("waiting", None)
    decide(client, "CLM-1003", 3750)
    sign_off(client)
    found = client.get("/api/claims/CLM-1003/thread").json()
    assert (found["status"], found["signed_off_by"]) == ("in_progress", "HND-01")
    assert found["thread_id"].startswith("CLM-1003-")
    assert client.get("/api/claims/CLM-9999/thread").status_code == 404


def test_the_agent_is_called_once_the_sign_off_is_saved(client, monkeypatch):
    calls = []

    def post(url, json, timeout):
        saved = client.get("/api/claims/CLM-1003").json()
        calls.append((url, saved["claim"]["status"]))
        return httpx.Response(202, request=httpx.Request("POST", url))

    monkeypatch.setattr(agent_service, "resume", RESUME)
    monkeypatch.setattr(agent_service.httpx, "post", post)
    monkeypatch.setenv("UNDERCOVER_AGENT", "http://agent.test")
    decide(client, "CLM-1003", 3750)
    sign_off(client)
    assert calls == [("http://agent.test/claims/CLM-1003/resume", "in_progress")]


def test_the_sign_off_stands_when_the_agent_is_away(client, monkeypatch, caplog):
    def post(url, json, timeout):
        raise httpx.ConnectError("no answer")

    monkeypatch.setattr(agent_service, "resume", RESUME)
    monkeypatch.setattr(agent_service.httpx, "post", post)
    decide(client, "CLM-1003", 3750)
    assert sign_off(client).status_code == 200
    assert "did not hear /claims/CLM-1003/resume" in caplog.text
    assert status(client, "CLM-1003") == "in_progress"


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
    assert decide(client, "CLM-1005", 243, decision).json()["status"] == "decided"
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
    body = {**APPROVE, "payout": payout}
    again = client.post("/api/claims/CLM-1001/decision", json=body)
    assert again.json() == first
    assert first["status"] == status
    for other in ({"payout": 1}, {"decision": "decline"}):
        refused = client.post("/api/claims/CLM-1001/decision", json={**body, **other})
        assert refused.status_code == 409


def test_each_start_gets_its_own_thread(client):
    first = client.post("/api/claims/CLM-1001/start").json()["thread_id"]
    client.post("/api/claims/CLM-1001/release")
    second = client.post("/api/claims/CLM-1001/start").json()["thread_id"]
    assert first.startswith("CLM-1001-")
    assert first != second


def test_decision_needs_a_claim_in_progress(client):
    body = {**APPROVE, "payout": 10}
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
    step = {"kind": "reply", "content": "Hi"}
    client.post("/api/claims/CLM-1001/work", json={**WORK, "steps": [step]})
    steps = client.get("/api/claims/CLM-1001/steps").json()
    assert [(s["kind"], s["content"]) for s in steps] == [("reply", "Hi")]
    assert status(client, "CLM-1001") == "waiting"
    assert client.get("/api/claims/CLM-9999/steps").status_code == 404
