import pytest
from fastapi.testclient import TestClient

from agent import claim, main, service
from agent.tests.conftest import decide, factory, swarm, work_alone
from backend.tests.sign_in import API_KEY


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


def test_a_signed_off_claim_is_resumed_beside_a_run(api, agent, monkeypatch, saver):
    work_alone("CLM-1003", factory(decide("CLM-1003", payout=3750.0)))
    early = agent.post("/claims/CLM-1003/resume")
    assert early.status_code == 409
    assert "CLM-1003 isn't paused" in early.json()["detail"]
    api.post("/api/claims/CLM-1003/sign-off")
    service.RUN.take("A dispatch is running")
    assert agent.post("/claims/CLM-1003/resume").status_code == 202
    service.RUN.release()
    (thread_id,) = saver.storage
    assert not claim.is_paused(thread_id, saver)
    assert agent.post("/claims/CLM-1003/resume").status_code == 409
    assert agent.post("/claims/CLM-9999/resume").status_code == 409


def test_a_claim_that_cannot_be_resumed_keeps_its_place(api, agent, monkeypatch, saver):
    work_alone("CLM-1003", factory(decide("CLM-1003", payout=3750.0)))
    api.post("/api/claims/CLM-1003/sign-off")

    def broken(_):
        raise RuntimeError("no model")

    monkeypatch.setattr(service, "claim_model", broken)
    assert agent.post("/claims/CLM-1003/resume").status_code == 202
    (thread_id,) = saver.storage
    assert claim.is_paused(thread_id, saver)
