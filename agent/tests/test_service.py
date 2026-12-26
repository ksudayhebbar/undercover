import pytest
from fastapi.testclient import TestClient

from agent import claim, queue, service
from agent.tests.conftest import decide, factory, replies
from backend import main as backend


@pytest.fixture
def held(api, monkeypatch) -> TestClient:
    """Leave CLM-1003 waiting for a sign-off, and return the agent's service."""
    queue.work_safely("CLM-1003", factory(decide("CLM-1003", payout=3750.0)))
    monkeypatch.setattr(service, "model", replies)
    return TestClient(service.app)


def sign_off(api):
    body = {"handler_id": "HND-02"}
    return api.post("/api/claims/CLM-1003/sign-off", json=body).json()


def detail(api):
    return api.get("/api/claims/CLM-1003").json()


def test_a_sign_off_resumes_the_claim_and_pays_it(api, held, monkeypatch, saver):
    monkeypatch.setattr(
        backend, "call_agent", lambda c: held.post(f"/claims/{c}/resume")
    )
    assert sign_off(api)["status"] == "in_progress"
    found = detail(api)
    assert found["claim"]["status"] == "decided"
    assert found["payment"]["amount"] == 3750
    assert found["payment"]["signed_off_by"] == "HND-02"
    assert found["payment"]["signed_off_at"]
    (thread_id,) = saver.storage
    graph = claim.build_graph(replies(), saver)
    state = graph.get_state({"configurable": {"thread_id": thread_id}})
    assert (state.next, state.values["approved_by"]) == ((), "HND-02")


def test_a_second_call_pays_nothing_more(api, held, capsys):
    sign_off(api)
    assert held.post("/claims/CLM-1003/resume").status_code == 202
    paid = detail(api)["payment"]
    assert paid
    held.post("/claims/CLM-1003/resume")
    assert detail(api)["payment"] == paid
    steps = api.get("/api/claims/CLM-1003/steps").json()
    assert [s["content"] for s in steps].count("pay: paid $3,750.00") == 1
    assert capsys.readouterr().out.count("approve $3,750.00, decided") == 2


def test_nothing_is_paid_before_the_sign_off(api, held):
    held.post("/claims/CLM-1003/resume")
    found = detail(api)
    assert (found["claim"]["status"], found["payment"]) == ("awaiting_sign_off", None)
