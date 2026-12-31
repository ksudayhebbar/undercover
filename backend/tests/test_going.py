"""One piece of the agent's work goes at a time, and work it goes quiet on ends."""

from datetime import timedelta
from threading import Barrier, Thread

import pytest
from sqlalchemy import select, update

from backend import agent_service, db
from backend.agent_service import NoAnswer, NotTaken
from backend.tests import start
from backend.tests.rounds import CHANGE, current, evaluate, latest, post, small_sets

__all__ = ["small_sets"]
pytestmark = pytest.mark.usefixtures("small_sets")

EVALUATION = {"claim_set": "held_out", "tiny": True, "agents": 5}
STARTS = [
    ("/api/agent/dispatch", {"agents": 7}),
    ("/api/agent/evaluation", EVALUATION),
    ("/api/agent/round", None),
]
AWAY = NotTaken(503, "The agent isn't running")


def ask(client, work):
    path, body = work
    return client.post(path, json=body)


def runs(**which):
    """Return the runs, newest first."""
    query = select(db.runs).filter_by(**which).order_by(db.runs.c.run_id.desc())
    with db.engine().connect() as conn:
        return [dict(row) for row in conn.execute(query).mappings()]


def go_quiet(table, minutes=6):
    with db.engine().begin() as conn:
        then = db.now() - timedelta(minutes=minutes)
        conn.execute(update(table).values(heard_at=then))


def fails_with(monkeypatch, error):
    def failing(*_, **__):
        raise error

    monkeypatch.setattr(agent_service, "ask", failing)


def waiting_round(client):
    """Open a round, and leave its change waiting for a handler."""
    round_id = start.open_round()
    evaluate(client, round_id)
    post(client, round_id, "change", CHANGE)
    return round_id


def answer(client, decision="approve", reason=""):
    found = latest(client)
    body = {"proposal": found["proposal"]["number"], "decision": decision}
    path = f"/api/agent/rounds/{found['round_id']}/decision"
    return client.post(path, json={**body, "reason": reason})


def test_the_app_makes_the_work_before_it_asks_the_agent(client, taken):
    assert ask(client, STARTS[0]).json() == {"run_id": 1}
    (run,) = runs()
    assert (run["kind"], run["agents"], run["status"]) == ("dispatch", 7, "running")
    client.post("/api/runs/1/finish")
    assert ask(client, STARTS[1]).json() == {"run_id": 2}
    assert len(client.get("/api/runs/2/claims").json()) == 5
    assert taken == [
        {"operation": "work_run", "run_id": 1},
        {"operation": "work_run", "run_id": 2},
    ]


@pytest.mark.parametrize("second", STARTS)
@pytest.mark.parametrize(
    ("first", "going"),
    [
        (STARTS[0], "Dispatch 1 is running"),
        (STARTS[1], "Evaluation 1 is running"),
        (STARTS[2], "Round 1 is working"),
    ],
)
def test_a_second_start_is_refused(client, taken, first, second, going):
    assert ask(client, first).status_code == 202
    refused = ask(client, second)
    assert refused.status_code == 409
    assert refused.json()["detail"] == f"{going}. Try again when it's done"
    assert len(taken) == 1


def test_an_answer_waits_while_a_dispatch_runs(client, taken):
    waiting_round(client)
    # A waiting round lets other work start, but not another round
    assert ask(client, STARTS[0]).status_code == 202
    refused = answer(client)
    assert refused.status_code == 409
    assert refused.json()["detail"].startswith("Dispatch 4 is running")
    assert latest(client)["stage"] == "change_waiting"
    client.post("/api/runs/4/finish")
    assert ask(client, STARTS[2]).json()["detail"] == "Round 1 is still open"
    assert answer(client).status_code == 202
    refused = ask(client, STARTS[0])
    assert refused.json()["detail"].startswith("Round 1 is working")


def test_of_two_starts_at_the_same_moment_one_goes(client, taken):
    together, answers = Barrier(2), []

    def begin():
        together.wait()
        answers.append(ask(client, STARTS[0]).status_code)

    threads = [Thread(target=begin) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(answers) == [202, 409]
    assert len(runs()) == len(taken) == 1


@pytest.mark.parametrize("work", STARTS[:2])
def test_a_run_gone_quiet_makes_way(client, taken, work):
    ask(client, work)
    claim_id = client.get("/api/runs/1/claims").json()[0]
    for holder in ("run-1-abc", "run-11-abc"):
        held = client.post(f"/api/claims/{claim_id}/take", json={"holder": holder})
        claim_id = client.get("/api/runs/1/claims").json()[1]
        assert held.is_success
    go_quiet(db.runs, 4)
    assert ask(client, STARTS[1]).status_code == 409
    go_quiet(db.runs)
    assert ask(client, STARTS[1]).status_code == 202
    old = runs(run_id=1)[0]
    assert (old["status"], old["note"]) == ("stopped", "The agent stopped answering")
    # Its claims are free, and another run's are not
    with db.engine().connect() as conn:
        query = select(db.claims.c.held_by).where(db.claims.c.held_by.is_not(None))
        assert list(conn.scalars(query)) == ["run-11-abc"]
    # The agent learns it if it was only slow
    assert client.post("/api/runs/1/working").status_code == 409


def test_word_from_the_agent_keeps_work_going(client, taken):
    ask(client, STARTS[0])
    go_quiet(db.runs)
    assert client.post("/api/runs/1/working").json() == {"agents": 7}
    assert ask(client, STARTS[0]).status_code == 409


def test_a_round_gone_quiet_is_stopped_with_its_evaluation(client, taken):
    round_id = waiting_round(client)
    answer(client)
    run_id = post(client, round_id, "evaluations").json()["run_id"]
    # A quiet evaluation says nothing about its round
    go_quiet(db.runs)
    assert ask(client, STARTS[0]).status_code == 409
    assert runs(run_id=run_id)[0]["status"] == "running"
    go_quiet(db.rounds)
    assert ask(client, STARTS[0]).status_code == 202
    found = latest(client)
    assert (found["stage"], found["note"]) == ("stopped", "The agent stopped answering")
    assert (found["verdict"], current(client)) == ("rolled_back", 1)
    assert runs(run_id=run_id)[0]["status"] == "stopped"
    assert post(client, round_id, "working").status_code == 409


def test_a_waiting_round_never_goes_quiet(client, taken):
    round_id = waiting_round(client)
    go_quiet(db.rounds)
    assert ask(client, STARTS[0]).status_code == 202
    assert latest(client)["stage"] == "change_waiting"
    assert post(client, round_id, "working").json() == {"stage": "change_waiting"}
    client.post("/api/runs/4/finish")
    # Its answer starts the clock again
    answer(client)
    assert ask(client, STARTS[0]).status_code == 409


# When the agent doesn't take the work


@pytest.mark.parametrize("work", STARTS[:2])
def test_a_run_the_agent_did_not_take_is_stopped(client, monkeypatch, work):
    fails_with(monkeypatch, AWAY)
    refused = ask(client, work)
    assert (refused.status_code, refused.json()["detail"]) == (503, AWAY.detail)
    (run,) = runs()
    assert (run["status"], run["note"]) == ("stopped", AWAY.detail)


def test_a_round_the_agent_did_not_take_is_stopped(client, monkeypatch):
    fails_with(monkeypatch, AWAY)
    assert ask(client, STARTS[2]).status_code == 503
    found = latest(client)
    assert (found["stage"], found["note"]) == ("stopped", AWAY.detail)


@pytest.mark.parametrize("decision", ["approve", "reject"])
def test_an_answer_the_agent_did_not_take_is_cleared(client, monkeypatch, decision):
    waiting_round(client)
    before = latest(client)
    with monkeypatch.context() as patched:
        fails_with(patched, AWAY)
        assert answer(client, decision, "Because.").status_code == 503
    assert latest(client) == before
    assert len(client.get("/api/configurations").json()) == 1
    monkeypatch.setattr(agent_service, "ask", lambda *_, **__: None)
    assert answer(client).status_code == 202
    assert latest(client)["version"] == 2


def test_a_recipe_the_agent_did_not_take_is_cleared(client, monkeypatch, taken):
    round_id = waiting_round(client)
    answer(client)
    evaluate(client, round_id)
    post(client, round_id, "verdict")
    recipe = {"recipe": "1. Look for causes.", "reason": "Rules overfit."}
    assert post(client, round_id, "recipe", recipe).is_success
    before = latest(client)
    fails_with(monkeypatch, AWAY)
    assert answer(client).status_code == 503
    assert latest(client) == before
    assert len(client.get("/api/recipes").json()) == 1
    assert len(client.get("/api/configurations").json()) == 2


def test_a_timeout_leaves_the_work_going(client, monkeypatch):
    waiting_round(client)
    fails_with(monkeypatch, NoAnswer())
    for work in (STARTS[0], STARTS[1]):
        late = ask(client, work)
        assert late.status_code == 504
        assert "Reload the page" in late.json()["detail"]
        newest = runs()[0]
        assert newest["status"] == "running"
        client.post(f"/api/runs/{newest['run_id']}/finish")
    assert answer(client).status_code == 504
    found = latest(client)
    assert (found["stage"], found["version"]) == ("improver_working", 2)
    post(client, found["round_id"], "finish")
    assert ask(client, STARTS[2]).status_code == 504
    assert latest(client)["stage"] == "first_evaluations"


def test_a_failure_stops_only_its_own_run(client, taken):
    first, second = start.dispatch(), start.evaluation()
    failed = client.post(f"/api/runs/{first}/fail", json={"note": "It broke"})
    assert failed.json() == {"status": "stopped"}
    assert [run["status"] for run in runs()] == ["running", "stopped"]
    client.post(f"/api/runs/{second}/finish")
    # A run that is over stays as it is
    late = client.post(f"/api/runs/{second}/fail", json={"note": "Too late"})
    assert late.json() == {"status": "finished"}
    assert client.post("/api/runs/99/working").status_code == 404
