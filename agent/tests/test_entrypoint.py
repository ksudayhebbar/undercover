"""The agent's AgentCore app, with stand-ins for the work and for Identity."""

import subprocess
import sys
import time

import pytest

from agent import claim, dispatcher, entrypoint, hold, main, progress, ready
from agent.tests.conftest import decide, factory, work_alone
from backend.tests import start
from backend.tests.sign_in import API_KEY

QUIETLY = """
import socket
import boto3

def refuse(*_, **__):
    raise AssertionError("something was opened")

socket.socket.connect = refuse
boto3.client = boto3.Session.client = refuse
from runtime.main import app
from agent import progress, ready
assert app.handlers["main"]
assert not ready.READINESS.done
assert progress.pool.cache_info().currsize == 0
"""


@pytest.fixture
def identity(monkeypatch):
    """Put the agent on Runtime, with a stand-in for AgentCore Identity."""
    fetched = []

    def fetch(provider):
        fetched.append(provider)
        return f"the value of {provider}"

    for name in ("DATABASE_URL", "OPENROUTER_API_KEY"):
        monkeypatch.setenv(name, "")
        monkeypatch.setenv(f"AGENTCORE_CREDENTIAL_{name}_NAME", f"a-{name}")
    monkeypatch.setattr(ready, "fetch", fetch)
    return fetched


def test_importing_the_agent_opens_nothing():
    done = subprocess.run(  # noqa: S603
        [sys.executable, "-c", QUIETLY], capture_output=True, text=True, check=False
    )
    assert done.returncode == 0, done.stderr


def test_the_first_request_on_runtime_fetches_each_credential_once(agent, identity):
    assert ready.on_runtime()
    for _ in range(2):
        assert agent.send({"operation": "health"}, {}).json() == {"healthy": True}
    assert sorted(identity) == ["a-DATABASE_URL", "a-OPENROUTER_API_KEY"]
    assert ready.os.environ["DATABASE_URL"] == "the value of a-DATABASE_URL"


def test_getting_ready_is_tried_again_after_it_fails(agent, monkeypatch):
    failures = [RuntimeError("the database is away")]

    def set_up():
        if failures:
            raise failures.pop()

    monkeypatch.setattr(progress, "set_up", set_up)
    failed = agent.send({"operation": "health"})
    assert (failed.status_code, failed.json()) == (
        500,
        {"error": "the database is away"},
    )
    assert agent.ask("health") == {"healthy": True}


def test_the_agent_needs_its_key(agent, monkeypatch):
    monkeypatch.delenv("UNDERCOVER_API_KEY")
    failed = agent.send({"operation": "health"})
    assert "UNDERCOVER_API_KEY is missing" in failed.json()["error"]


@pytest.mark.parametrize("sent", ["", "Bearer another-key", API_KEY])
def test_off_runtime_a_request_needs_the_key(agent, sent):
    headers = {"Authorization": sent}
    refused = agent.send({"operation": "stop_round", "round_id": 1}, headers)
    assert refused.status_code == 401
    assert agent.send({"operation": "health"}, headers).is_success


def test_on_runtime_no_key_is_asked_for(agent, identity):
    asked = agent.send({"operation": "stop_round", "round_id": 1}, {})
    assert asked.json() == {"accepted": True}


@pytest.mark.parametrize(
    ("payload", "problem"),
    [
        ({"operation": "nonsense"}, "No operation 'nonsense'"),
        ({}, "No operation None"),
        (["health"], "No operation None"),
        ({"operation": "resume_claim"}, "claim_id: Field required"),
        ({"operation": "stop_round", "round_id": "one"}, "round_id: Input should be"),
    ],
)
def test_a_payload_we_cannot_read_gets_a_400(agent, payload, problem):
    refused = agent.send(payload)
    assert refused.status_code == 400
    assert problem in refused.json()["error"]


@pytest.mark.parametrize("breaks", [False, True])
def test_the_ping_is_busy_while_work_goes_on(agent, monkeypatch, breaks):
    seen = []

    def work():
        seen.append(agent.ping())
        if breaks:
            raise RuntimeError("broken")

    assert agent.ping() == "Healthy"
    entrypoint.start("Some work", work)
    assert seen == ["HealthyBusy"]
    assert agent.ping() == "Healthy"


# The work itself


def dispatch(api, agents=3):
    return api.post("/api/agent/dispatch", json={"agents": agents})


def test_a_dispatch_works_every_claim(api, reached, monkeypatch):
    monkeypatch.setenv("MODEL_NAME", "stub")
    assert dispatch(api, 25).json() == {"run_id": 1}
    found = api.get("/api/dispatches/current").json()
    assert (found["status"], found["agents"]) == ("finished", 25)
    assert (found["model"], found["effort"]) == ("stub", "default")
    assert found["cost"] == pytest.approx(0.104)
    assert found["summary"]["approved"] == 26


def test_an_evaluation_is_worked_by_its_id(api, reached):
    body = {"claim_set": "evaluation", "tiny": True, "agents": 5}
    assert api.post("/api/agent/evaluation", json=body).is_success
    (found,) = api.get("/api/evaluations").json()
    assert (found["status"], found["tiny"]) == ("finished", True)


def test_work_that_is_over_is_refused(api, agent):
    run_id = start.dispatch()
    api.post(f"/api/runs/{run_id}/finish")
    refused = agent.ask("work_run", run_id=run_id)
    assert refused == {"refused": f"Run {run_id} is finished"}
    round_id = start.open_round()
    api.post(f"/api/rounds/{round_id}/stop")
    assert "refused" in agent.ask("work_round", round_id=round_id)
    assert "refused" in agent.ask("work_round", round_id=99)


def test_a_run_that_breaks_stops_only_itself(api, reached, monkeypatch):
    def broken(*_):
        raise RuntimeError("broken")

    monkeypatch.setattr(entrypoint.dispatcher, "work_run", broken)
    other = start.evaluation()
    run_id = start.dispatch()
    assert reached.ask("work_run", run_id=run_id) == {"accepted": True}
    found = api.get("/api/dispatches/current").json()
    assert (found["status"], found["note"]) == ("stopped", "RuntimeError('broken')")
    assert api.get(f"/api/evaluations/{other}").json()["status"] == "running"


def test_getting_ready_stops_nothing(api, agent):
    start.dispatch()
    agent.ask("health")
    assert api.get("/api/dispatches/current").json()["status"] == "running"


def test_a_run_we_learn_was_stopped_starts_no_more_claims(api, reached, monkeypatch):
    monkeypatch.setattr(hold, "EVERY", 0.01)
    list_claims = dispatcher.list_claims

    def stopped_meanwhile(state):
        run_id = state["run_id"]
        api.post(f"/api/runs/{run_id}/fail", json={"note": "Stopped"})
        for _ in range(500):
            if run_id in dispatcher.stopped_runs:
                break
            time.sleep(0.01)
        return list_claims(state)

    monkeypatch.setattr(dispatcher, "list_claims", stopped_meanwhile)
    dispatch(api)
    found = api.get("/api/dispatches/current").json()
    assert (found["status"], found["note"]) == ("stopped", "Stopped")
    assert {claim["status"] for claim in found["claims"]} == {"waiting"}


def test_a_signed_off_claim_is_resumed_beside_a_run(api, agent, saver):
    work_alone("CLM-1003", factory(decide("CLM-1003", payout=3750.0)))
    early = agent.ask("resume_claim", claim_id="CLM-1003")
    assert "CLM-1003 isn't paused" in early["refused"]
    api.post("/api/claims/CLM-1003/sign-off")
    start.dispatch()
    assert agent.ask("resume_claim", claim_id="CLM-1003") == {"accepted": True}
    (thread_id,) = saver.storage
    assert not claim.is_paused(thread_id, saver)
    for claim_id in ("CLM-1003", "CLM-9999"):
        assert "refused" in agent.ask("resume_claim", claim_id=claim_id)


def test_a_claim_that_cannot_be_resumed_keeps_its_place(api, agent, monkeypatch, saver):
    work_alone("CLM-1003", factory(decide("CLM-1003", payout=3750.0)))
    api.post("/api/claims/CLM-1003/sign-off")

    def broken(_):
        raise RuntimeError("no model")

    monkeypatch.setattr(entrypoint, "claim_model", broken)
    assert agent.ask("resume_claim", claim_id="CLM-1003") == {"accepted": True}
    (thread_id,) = saver.storage
    assert claim.is_paused(thread_id, saver)


def test_a_wrong_key_gets_the_agent_nowhere(api, monkeypatch):
    monkeypatch.setenv("UNDERCOVER_API_KEY", "another-key")
    sent = main.request("GET", "/api/claims/CLM-1001")
    assert sent.request.headers["X-API-Key"] == "another-key"
    monkeypatch.setenv("UNDERCOVER_API_KEY", API_KEY)
    assert main.request("GET", "/api/claims/CLM-1001").is_success
