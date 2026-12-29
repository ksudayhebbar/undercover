import pytest
from fastapi.testclient import TestClient

from agent import claim, main, service
from agent.tests.conftest import decide, factory, replies, swarm, work_alone
from backend import agent_service
from backend.tests.sign_in import API_KEY


@pytest.fixture
def held(api, monkeypatch) -> TestClient:
    """Leave CLM-1003 waiting for a sign-off, and return the agent's service."""
    work_alone("CLM-1003", factory(decide("CLM-1003", payout=3750.0)))
    monkeypatch.setattr(service, "claim_model", replies)
    return TestClient(service.app)


def sign_off(api):
    return api.post("/api/claims/CLM-1003/sign-off").json()


def detail(api):
    return api.get("/api/claims/CLM-1003").json()


def test_a_sign_off_resumes_the_claim_and_pays_it(api, held, monkeypatch, saver):
    monkeypatch.setattr(
        agent_service, "resume", lambda c: held.post(f"/claims/{c}/resume")
    )
    assert sign_off(api)["status"] == "in_progress"
    found = detail(api)
    assert found["claim"]["status"] == "decided"
    assert found["payment"]["amount"] == 3750
    assert found["payment"]["signed_off_by"] == "HND-01"
    assert found["payment"]["signed_off_at"]
    (thread_id,) = saver.storage
    graph = claim.build_graph(
        claim.Job("CLM-1003", thread_id, None, None), replies(), saver
    )
    state = graph.get_state({"configurable": {"thread_id": thread_id}})
    assert (state.next, state.values["approved_by"]) == ((), "HND-01")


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


@pytest.fixture
def agent(api, monkeypatch) -> TestClient:
    """The agent's service on a stub model, working runs before it answers."""
    monkeypatch.setattr(service, "claim_model", swarm())
    monkeypatch.setattr(service, "in_background", lambda work: work())
    monkeypatch.setenv("MODEL_NAME", "stub")
    return TestClient(service.app)


def test_a_dispatch_works_every_claim(api, agent):
    assert agent.post("/dispatches", json={"agents": 25}).status_code == 202
    found = api.get("/api/dispatches/current").json()
    assert (found["status"], found["agents"]) == ("finished", 25)
    assert (found["model"], found["effort"]) == ("stub", "default")
    assert found["cost"] == pytest.approx(0.104)
    assert found["summary"]["approved"] == 26


def test_a_second_start_is_refused_while_a_run_is_going(api, agent):
    service.RUN.take("An evaluation is running")
    refused = agent.post("/dispatches", json={"agents": 3})
    service.RUN.release()
    assert refused.status_code == 409
    assert refused.json()["detail"].startswith("An evaluation is running")
    assert api.get("/api/dispatches/current").json() is None
    assert agent.post("/dispatches", json={"agents": 3}).status_code == 202


@pytest.mark.parametrize("agents", [0, 26])
def test_the_number_of_agents_is_limited(agent, agents):
    assert agent.post("/dispatches", json={"agents": agents}).status_code == 422


def test_a_run_that_breaks_is_marked_stopped(api, agent, monkeypatch):
    def broken(*_):
        raise RuntimeError("broken")

    monkeypatch.setattr(service, "work_run", broken)
    agent.post("/dispatches", json={"agents": 3})
    assert api.get("/api/dispatches/current").json()["status"] == "stopped"
    assert not service.RUN.lock.locked()


def test_a_run_left_running_is_stopped_when_the_service_starts(api, monkeypatch):
    api.post("/api/dispatches", json={"agents": 3})
    monkeypatch.setattr(service.progress, "set_up", lambda: None)
    monkeypatch.setattr(service, "in_background", lambda work: work())
    with TestClient(service.app):
        assert api.get("/api/dispatches/current").json()["status"] == "stopped"


def test_the_service_needs_the_key_to_start(api, monkeypatch):
    monkeypatch.delenv("UNDERCOVER_API_KEY")
    with (
        pytest.raises(RuntimeError, match="UNDERCOVER_API_KEY is missing"),
        TestClient(service.app),
    ):
        pass


def test_a_wrong_key_gets_the_agent_nowhere(api, monkeypatch):
    monkeypatch.setenv("UNDERCOVER_API_KEY", "another-key")
    sent = main.request("GET", "/api/claims/CLM-1001")
    assert sent.request.headers["X-API-Key"] == "another-key"
    monkeypatch.setenv("UNDERCOVER_API_KEY", API_KEY)
    assert main.request("GET", "/api/claims/CLM-1001").is_success
