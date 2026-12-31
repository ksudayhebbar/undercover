from backend.tests import start
from backend.tests.decisions import record

DECISION = {"decision": "decline", "payout": 0, "reason": "Not covered."}
NEW = {"agents": 3}


def create(client):
    return start.dispatch(NEW["agents"])


def test_no_dispatch_yet(client):
    assert client.get("/api/dispatches/current").json() is None


def test_a_dispatch_takes_the_claims_in_progress_and_waiting(client):
    client.post("/api/claims/CLM-1001/start")
    client.post("/api/claims/CLM-1005/start")
    record(client, "CLM-1005", **DECISION)
    run_id = create(client)
    found = client.get(f"/api/runs/{run_id}/claims").json()
    assert len(found) == 25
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
    run_id = create(client)
    client.post(f"/api/runs/{run_id}/fail", json={"note": "It broke"})
    found = client.get("/api/dispatches/current").json()
    assert (found["status"], found["seconds"]) == ("stopped", None)
    assert found["note"] == "It broke"


def test_unknown_run(client):
    assert client.post("/api/runs/99/finish").status_code == 404


def test_the_number_of_agents_has_limits(client, taken):
    for agents in (0, 26):
        body = {"agents": agents}
        assert client.post("/api/agent/dispatch", json=body).status_code == 422
    assert taken == []
