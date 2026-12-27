import json
import re
from contextlib import nullcontext
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import AIMessage, ToolMessage
from sqlalchemy import select

from agent import claim, improver, main, service
from agent.tests.conftest import USAGE, StubModel, call, swarm
from backend import agent_service, db
from backend.tests.rounds import CHANGE, current, latest, small_sets

__all__ = ["small_sets"]

RECIPE = {"recipe": "1. Look for causes, not cases.", "reason": "Rules overfit."}
DONE = AIMessage("Done.", response_metadata={"token_usage": USAGE})


@pytest.fixture
def client(api):
    return api


@pytest.fixture
def agent(api, small_sets, monkeypatch):
    """The agent's service on stub models, working before it answers, and reached by
    the backend as it is in the product."""
    monkeypatch.setattr(service, "claim_model", swarm())
    monkeypatch.setattr(service, "in_background", lambda work: work())
    monkeypatch.setattr(main, "stopped_rounds", set())
    for module in (service, main):
        monkeypatch.setattr(module, "stopped_rounds", main.stopped_rounds)
    found = TestClient(service.app)
    monkeypatch.setattr(
        agent_service, "post", lambda path, body: found.post(path, json=body)
    )
    return found


@pytest.fixture
def script(monkeypatch):
    """Give the improver its replies. One model serves every stretch of its work."""

    def give(*messages):
        model = Watched(messages=iter(messages), seen=[])
        monkeypatch.setattr(service, "improver_model", lambda: model)
        return model

    return give


class Watched(StubModel):
    """A stub model that keeps the conversations it is given."""

    seen: list

    def _generate(self, messages, *args, **kwargs):
        self.seen.append(messages)
        return super()._generate(messages, *args, **kwargs)


def answer(api, decision="approve", reason=""):
    found = latest(api)
    body = {"proposal": found["proposal"]["number"], "decision": decision}
    path = f"/api/agent/rounds/{found['round_id']}/decision"
    return api.post(path, json={**body, "reason": reason})


def told(model):
    """Return the last thing a tool told the improver."""
    return next(m for m in reversed(model.seen[-1]) if isinstance(m, ToolMessage)).text


def test_a_whole_round(api, agent, script, saver):
    model = script(
        call("read_results"),
        call("propose_change", **CHANGE),
        call("run_evaluation"),
        call("propose_recipe", **RECIPE),
        DONE,
    )
    assert api.post("/api/agent/round").status_code == 202
    found = latest(api)
    assert found["stage"] == "change_waiting"
    assert [run["claim_set"] for run in found["evaluations"]] == [
        *("evaluation", "held_out", "held_out")
    ]
    assert "evaluation_set" in json.loads(told(model))
    assert "add a rule to the instructions" in model.seen[0][0].text
    # While it waits, other work can go on
    assert not service.RUN.lock.locked()
    assert current(api) == 1

    answer(api)
    found = latest(api)
    assert found["stage"] == "recipe_waiting"
    assert len(found["evaluations"]) == 6
    assert {run["version"] for run in found["evaluations"][3:]} == {2}
    assert (found["verdict"], found["version"]) == ("rolled_back", 2)
    assert json.loads(told(model))["verdict"] == "rolled_back"

    answer(api)
    found = latest(api)
    assert found["stage"] == "finished"
    assert found["costs"]["improver"] == pytest.approx(0.005)
    assert api.get("/api/recipes").json()[0]["recipe"] == RECIPE["recipe"]
    # The improver has one thread, named after its round, and the copies left none
    assert [name[:8] for name in saver.storage if saver.storage[name]] == ["round-1-"]


def test_a_rejection_reaches_the_improver(api, agent, script):
    model = script(
        call("propose_change", **CHANGE), call("propose_change", **CHANGE), DONE
    )
    api.post("/api/agent/round")
    answer(api, "reject", "Say why the dates matter.")
    assert "Say why the dates matter." in told(model)
    found = latest(api)
    assert found["stage"] == "change_waiting"
    assert len(api.get("/api/configurations").json()) == 1


def test_a_proposal_we_do_not_allow_never_reaches_a_handler(api, agent, script):
    model = script(
        call("propose_change", **{**CHANGE, "model": "openai/gpt-7"}),
        call("propose_change", model="openai/gpt-6-luna"),
        DONE,
    )
    api.post("/api/agent/round")
    assert "isn't allowed" in " ".join(m.text for m in model.seen[1])
    found = latest(api)
    assert (found["stage"], found["decisions"], found["version"]) == (
        "finished",
        [],
        None,
    )


def test_two_proposals_in_one_reply_are_sent_back(api, agent, script):
    both = call("propose_change", **CHANGE)
    both.tool_calls.append({**both.tool_calls[0], "id": "second"})
    model = script(both, DONE)
    api.post("/api/agent/round")
    assert improver.ONE_AT_A_TIME in told(model)
    assert latest(api)["stage"] == "finished"


def test_an_approval_waits_while_a_dispatch_runs(api, agent, script):
    script(call("propose_change", **CHANGE), DONE)
    api.post("/api/agent/round")
    service.RUN.take("A dispatch is running")
    refused = answer(api)
    service.RUN.release()
    assert refused.status_code == 409
    assert refused.json()["detail"].startswith("A dispatch is running")
    found = latest(api)
    assert (found["stage"], found["decisions"]) == ("change_waiting", [])


def test_a_refused_answer_lets_the_next_work_start(api, agent, script):
    script(call("propose_change", **CHANGE), DONE)
    api.post("/api/agent/round")
    assert answer(api, "reject", " ").status_code == 422
    second = api.post("/api/agent/round")
    assert (second.status_code, second.json()["detail"]) == (
        409,
        "Round 1 is still open",
    )
    assert not service.RUN.lock.locked()


def test_a_round_that_cannot_afford_its_first_evaluations_stops(api, agent, script):
    script(DONE)
    api.put("/api/settings/spending_limit", json={"value": 0})
    api.post("/api/agent/round")
    found = latest(api)
    assert found["stage"] == "stopped"
    assert "could cost about" in found["note"]


def test_a_version_cut_short_by_the_limit_is_rolled_back(
    api, agent, script, monkeypatch
):
    model = script(call("propose_change", **CHANGE), call("run_evaluation"), DONE)
    api.post("/api/agent/round")
    # Leave room for half an evaluation, which the estimate lets start
    found = latest(api)
    half = found["costs"]["evaluations"] / 6
    limited = {"agents": 1, "spending_limit": found["cost"] + half}
    with db.engine().begin() as conn:
        lower = {**found["settings"], **limited}
        conn.execute(db.rounds.update().values(settings=lower))
    monkeypatch.setattr("backend.improvement.estimate", lambda *_: 0.0)
    answer(api)
    found = latest(api)
    assert found["evaluations"][-1]["status"] == "stopped"
    assert found["verdict"] == "rolled_back"
    assert "spending limit" in found["why"]
    assert "stopped" in json.loads(told(model))["problem"]
    assert current(api) == 1


def test_a_stopped_round_starts_no_more_claims_or_model_calls(api, agent, script):
    model = script(call("propose_change", **CHANGE), call("run_evaluation"), DONE)
    api.post("/api/agent/round")
    calls = []

    def stopping(version):
        claim_model = swarm()(version)
        if not calls:
            assert api.post("/api/rounds/1/stop").is_success
        calls.append(version)
        return claim_model

    service.claim_model = stopping
    before = len(model.seen)
    answer(api)
    found = latest(api)
    assert (found["stage"], found["verdict"]) == ("stopped", "rolled_back")
    assert len(model.seen) == before + 1
    with db.engine().connect() as conn:
        last = found["evaluations"][-1]["run_id"]
        worked = conn.execute(select(db.work).where(db.work.c.run_id == last)).all()
    assert worked == []
    assert not service.RUN.lock.locked()


def test_a_waiting_round_survives_a_restart(api, agent, script, monkeypatch):
    script(call("propose_change", **CHANGE))
    api.post("/api/agent/round")
    monkeypatch.setattr(service.progress, "set_up", lambda: None)
    with TestClient(service.app):
        assert latest(api)["stage"] == "change_waiting"
    # A new process builds the improver again from its saved thread
    model = script(DONE)
    answer(api, "reject", "Not this one.")
    assert "Not this one." in told(model)
    assert latest(api)["stage"] == "finished"


def test_a_round_that_breaks_is_stopped(api, agent, script):
    script()
    api.post("/api/agent/round")
    assert latest(api)["stage"] == "stopped"
    assert not service.RUN.lock.locked()


def test_the_improvers_calls_are_limited(api, agent, script, monkeypatch):
    monkeypatch.setattr(improver, "MODEL_CALL_LIMIT", 3)
    model = script(*(call("read_results") for _ in range(10)))
    api.post("/api/agent/round")
    assert len(model.seen) == 3
    assert latest(api)["stage"] == "finished"


class Tags(BaseCallbackHandler):
    """Keeps the tags that Langfuse would be given."""

    def __init__(self):
        self.found = set()

    def on_chain_start(self, *_, metadata=None, **__):
        self.found.add(tuple((metadata or {}).get("langfuse_tags", ())))


def test_a_round_is_traced_in_one_session(api, agent, script, monkeypatch):
    claims, rounds, sessions = Tags(), Tags(), []

    def tracing(session):
        sessions.append(session)
        return nullcontext([rounds])

    monkeypatch.setattr(claim, "tracing", lambda _: nullcontext([claims]))
    monkeypatch.setattr(improver, "tracing", tracing)
    script(call("propose_change", **CHANGE), DONE)
    api.post("/api/agent/round")
    answer(api, "reject", "Not this one.")
    assert claims.found == {(f"run-{run}", "round-1") for run in (1, 2, 3)}
    assert rounds.found == {("round-1",)}
    assert len(sessions) == 2
    assert len(set(sessions)) == 1


def test_the_improvers_model(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    monkeypatch.delenv("MODEL_NAME", raising=False)
    model = main.improver_model()
    assert (model.model_name, model.reasoning_effort) == ("openai/gpt-6-luna", "medium")
    assert model.model_kwargs == {"parallel_tool_calls": False}
    monkeypatch.setenv("MODEL_NAME", "openrouter/free")
    model = main.improver_model()
    assert (model.model_name, model.reasoning_effort) == ("openrouter/free", None)


def test_the_improver_can_change_only_what_it_proposes():
    source = Path("agent/improver_api.py").read_text()
    paths = re.findall(r'"(/api/[^"]*)"', source)
    assert paths
    assert all(path.startswith("/api/rounds") for path in paths)
    assert "settings" not in source
