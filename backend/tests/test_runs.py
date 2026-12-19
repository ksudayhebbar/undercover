TODOS = [
    {"content": "Work CLM-1001", "status": "done"},
    {"content": "Work CLM-1002", "status": "in_progress"},
    {"content": "Work CLM-1003", "status": "to_do"},
    {"content": "Work CLM-1004", "status": "left_for_handler"},
]
DECISION = {
    "decision": "decline",
    "payout": 0,
    "reason": "Not covered.",
    "policy_section": "Section 9",
}


def status(client, claim_id):
    return client.get(f"/api/claims/{claim_id}").json()["claim"]["status"]


def test_no_run_yet(client):
    assert client.get("/api/runs/current").json() is None


def test_todos_are_stored_in_order(client):
    run_id = client.post("/api/runs", json={"cap": 5}).json()["run_id"]
    client.put(f"/api/runs/{run_id}/todos", json={"todos": TODOS[:1]})
    assert client.put(f"/api/runs/{run_id}/todos", json={"todos": TODOS}).is_success
    run = client.get("/api/runs/current").json()
    assert (run["run_id"], run["cap"], run["summary"]) == (run_id, 5, None)
    assert run["todos"] == TODOS


def test_current_run_is_the_latest(client):
    client.post("/api/runs", json={"cap": 5})
    latest = client.post("/api/runs", json={"cap": 2}).json()["run_id"]
    assert client.get("/api/runs/current").json()["run_id"] == latest


def test_finish_run(client):
    run_id = client.post("/api/runs", json={"cap": 1}).json()["run_id"]
    client.post(f"/api/runs/{run_id}/finish", json={"summary": "One claim worked."})
    run = client.get("/api/runs/current").json()
    assert run["summary"] == "One claim worked."
    assert run["finished_at"]


def test_unknown_run(client):
    assert client.put("/api/runs/99/todos", json={"todos": []}).status_code == 404


def test_cap_must_be_positive(client):
    assert client.post("/api/runs", json={"cap": 0}).status_code == 422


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


def test_a_decided_claim_cannot_be_released_or_decided_again(client):
    client.post("/api/claims/CLM-1005/start")
    client.post("/api/claims/CLM-1005/decision", json=DECISION)
    assert client.post("/api/claims/CLM-1005/release").status_code == 409
    again = client.post("/api/claims/CLM-1005/decision", json=DECISION)
    assert again.status_code == 409
    assert status(client, "CLM-1005") == "decided"


def test_an_approval_cannot_be_recorded_twice(client):
    client.post("/api/claims/CLM-1001/start")
    approval = {**DECISION, "decision": "approve", "payout": 420}
    client.post("/api/claims/CLM-1001/decision", json=approval)
    again = client.post("/api/claims/CLM-1001/decision", json=approval)
    assert again.status_code == 409
    client.post("/api/claims/CLM-1001/payment", json={"amount": 420})
    paid = client.post("/api/claims/CLM-1001/payment", json={"amount": 420})
    assert paid.status_code == 409


def test_a_waiting_claim_cannot_be_released(client):
    assert client.post("/api/claims/CLM-1002/release").status_code == 409
