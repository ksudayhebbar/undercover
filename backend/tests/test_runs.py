import httpx

from backend import agent_service

DECISION = {
    "decision": "decline",
    "payout": 0,
    "reason": "Not covered.",
    "policy_section": "Section 9",
}


NEW = {"agents": 3, "model": "stub", "effort": "low"}


def create(client):
    return client.post("/api/dispatches", json=NEW).json()["run_id"]


def test_no_dispatch_yet(client):
    assert client.get("/api/dispatches/current").json() is None


def test_a_dispatch_takes_the_claims_in_progress_and_waiting(client):
    client.post("/api/claims/CLM-1001/start")
    client.post("/api/claims/CLM-1005/start")
    client.post("/api/claims/CLM-1005/decision", json=DECISION)
    run_id = create(client)
    found = client.get(f"/api/runs/{run_id}/claims").json()
    assert len(found) == 24
    assert "CLM-1001" in found
    assert "CLM-1005" not in found
    current = client.get("/api/dispatches/current").json()
    assert (current["run_id"], current["status"]) == (run_id, "running")
    assert (current["summary"], current["cost"]) == (None, 0)


def test_cost_and_time_belong_to_their_run(client):
    first = create(client)
    work = {"input_tokens": 1, "output_tokens": 1, "steps": []}
    for run_id, cost in ((first, 0.5), (first, 0.25), (None, 9)):
        body = {**work, "run_id": run_id, "cost": cost, "seconds": 2}
        assert client.post("/api/claims/CLM-1001/work", json=body).is_success
    client.post(f"/api/runs/{first}/finish")
    found = client.get("/api/dispatches/current").json()
    claim = next(c for c in found["claims"] if c["claim_id"] == "CLM-1001")
    assert (claim["cost"], claim["seconds"], found["cost"]) == (0.75, 4, 0.75)
    assert claim["started_at"]
    assert found["finished_at"]
    create(client)
    assert client.get("/api/dispatches/current").json()["cost"] == 0


def test_a_stopped_run_has_no_end(client):
    create(client)
    client.post("/api/runs/stop")
    found = client.get("/api/dispatches/current").json()
    assert (found["status"], found["seconds"]) == ("stopped", None)


def test_unknown_run(client):
    assert client.post("/api/runs/99/finish").status_code == 404


def answer(code, body, calls):
    def post(url, json, timeout):
        calls.append((url, json))
        return httpx.Response(code, json=body, request=httpx.Request("POST", url))

    return post


def test_asking_for_a_dispatch_passes_the_number_of_agents(client, monkeypatch):
    calls = []
    post = answer(202, {"status": "accepted"}, calls)
    monkeypatch.delenv("UNDERCOVER_AGENT", raising=False)
    monkeypatch.setattr(agent_service.httpx, "post", post)
    asked = client.post("/api/agent/dispatch", json={"agents": 7})
    assert asked.status_code == 202
    for agents in (0, 26):
        body = {"agents": agents}
        assert client.post("/api/agent/dispatch", json=body).status_code == 422
    assert calls == [("http://127.0.0.1:8002/dispatches", {"agents": 7})]


def test_the_agents_refusal_is_passed_on(client, monkeypatch):
    post = answer(409, {"detail": "A run is already going"}, [])
    monkeypatch.setattr(agent_service.httpx, "post", post)
    refused = client.post("/api/agent/dispatch", json={"agents": 3})
    assert (refused.status_code, refused.json()["detail"]) == (
        409,
        "A run is already going",
    )


def test_the_start_says_when_the_service_is_not_running(client, monkeypatch):
    def post(url, json, timeout):
        raise httpx.ConnectError("no answer")

    monkeypatch.setattr(agent_service.httpx, "post", post)
    refused = client.post("/api/agent/dispatch", json={"agents": 3})
    assert refused.status_code == 503
    assert refused.json()["detail"] == "The agent's service isn't running"


def status(client, claim_id):
    return client.get(f"/api/claims/{claim_id}").json()["claim"]["status"]


def test_release_retries_once_then_leaves_for_a_handler(client):
    client.post("/api/claims/CLM-1001/start")
    assert client.post("/api/claims/CLM-1001/release").json() == {"status": "waiting"}
    client.post("/api/claims/CLM-1001/start")
    released = client.post("/api/claims/CLM-1001/release").json()
    assert released == {"status": "needs_handler"}
    assert client.post("/api/claims/CLM-1001/start").status_code == 409


def test_release_after_an_approval_leaves_it_for_a_handler(client):
    client.post("/api/claims/CLM-1001/start")
    approval = {**DECISION, "decision": "approve", "payout": 420}
    client.post("/api/claims/CLM-1001/decision", json=approval)
    assert client.post("/api/claims/CLM-1001/release").json() == {
        "status": "needs_handler"
    }
    paid = client.post("/api/claims/CLM-1001/payment", json={"amount": 420})
    assert paid.status_code == 409


def test_a_decided_claim_cannot_be_released_or_decided_differently(client):
    client.post("/api/claims/CLM-1005/start")
    client.post("/api/claims/CLM-1005/decision", json=DECISION)
    assert client.post("/api/claims/CLM-1005/release").status_code == 409
    other = {**DECISION, "decision": "refer"}
    again = client.post("/api/claims/CLM-1005/decision", json=other)
    assert again.status_code == 409
    assert status(client, "CLM-1005") == "decided"


def test_a_waiting_claim_cannot_be_released(client):
    assert client.post("/api/claims/CLM-1002/release").status_code == 409
