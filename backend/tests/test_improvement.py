import json

import httpx
import pytest

from backend import agent_service, db
from backend.tests.rounds import (
    ANSWERS,
    CHANGE,
    DANA,
    answer,
    current,
    evaluate,
    latest,
    play,
    post,
    small_sets,
    start,
    try_change,
)
from backend.tests.sign_in import signed_in
from backend.tests.stub_judge import answer as graded
from backend.tests.stub_judge import stub_judge

__all__ = ["small_sets"]
pytestmark = pytest.mark.usefixtures("small_sets")

RECIPE = {"recipe": "1. Look for causes, not cases.", "reason": "Rules overfit."}


def change_setting(client, name, value):
    assert client.put(f"/api/settings/{name}", json={"value": value}).is_success


def test_a_better_version_is_kept(client):
    round_id = start(client, right=3)
    found = try_change(client, round_id, right=5)
    assert found["verdict"] == "kept"
    assert "accuracy improved" in found["why"]
    assert (found["before"]["accuracy"], found["after"]["accuracy"]) == (0.6, 1.0)
    assert (found["before"]["runs"], found["after"]["runs"]) == (2, 2)
    assert current(client) == found["current_version"] == 2
    post(client, round_id, "finish")
    listed = latest(client)
    assert (listed["stage"], listed["verdict"]) == ("finished", "kept")
    assert (listed["recipe_version"], listed["base_version"]) == (1, 1)
    assert listed["tried"]["reason"] == CHANGE["reason"]
    assert [run["claim_set"] for run in listed["evaluations"]] == [
        *("evaluation", "held_out", "held_out"),
        *("evaluation", "held_out", "held_out"),
    ]


def test_a_worse_version_is_rolled_back(client):
    round_id = start(client, right=5)
    found = try_change(client, round_id, right=3)
    assert found["verdict"] == "rolled_back"
    assert "accuracy got worse" in found["why"]
    assert current(client) == 1
    assert client.get("/api/configurations").json()[0]["verdict"] == "rolled_back"


def test_a_version_with_no_grade_is_rolled_back(client, monkeypatch):
    round_id = start(client, right=3)
    monkeypatch.setattr("backend.judge.ask", lambda _: 1 / 0)
    found = try_change(client, round_id, right=5)
    assert (found["verdict"], found["why"]) == ("rolled_back", "it has no grade")


def test_only_whole_evaluations_that_rounds_ran_count(client):
    for tiny in (True, False):
        body = {"claim_set": "held_out", "tiny": tiny, "agents": 5}
        run_id = client.post("/api/evaluations", json=body).json()["run_id"]
        play(client, run_id, right=0)
    assert client.get("/api/configurations").json()[0]["scores"] == {}
    round_id = client.post("/api/rounds", json=DANA).json()["round_id"]
    evaluate(client, round_id, {"right": 5}, {"right": 4}, {"right": 3})
    scores = client.get("/api/configurations").json()[0]["scores"]
    assert scores["evaluation"]["accuracy"] == 1
    assert scores["held_out"]["accuracy"] == pytest.approx(0.7)
    # The next round has what it needs already
    post(client, round_id, "finish")
    start(client)
    assert latest(client)["evaluations"] == []


def test_the_improver_sees_only_scores_from_the_held_out_set(client):
    round_id = start(client, right=2)
    found = client.get(f"/api/rounds/{round_id}/results").json()
    text = json.dumps(found)
    held_out = {claim["claim_id"] for claim in db.load(db.HELD_OUT)}
    for claim_id, made in ANSWERS.items():
        if claim_id in held_out:
            assert claim_id not in text
            assert json.dumps(made["reason"]) not in text
    assert found["scores"]["held_out"]["accuracy"] == 0.4
    wrong = found["evaluation_set"]["wrong"]
    assert len(wrong) == 3
    assert len(found["evaluation_set"]["explained_least_well"]) == 2
    first = wrong[0]
    assert first["handler"]["reason"] == ANSWERS[first["claim_id"]]["reason"]
    assert first["handler"]["reference"]
    assert first["judge"] == {
        "score": 2.0,
        "letter": "B",
        "same_grounds": True,
        "same_section": False,
    }
    assert found["noise"]["accuracy"] == 0.1
    assert found["objectives_on_the_held_out_set"] == {"accuracy": 0.6, "grade": 1.0}
    # Three evaluations of five claims at a cent each, and the judge
    assert found["budget_left"] == pytest.approx(0.35 - 15 * 0.00003, abs=1e-4)
    assert len(found["models_allowed"]) == 3


def test_the_improver_sees_the_five_right_claims_explained_least_well(
    client, monkeypatch
):
    scores = iter([2.0, 0.5, 3.0, 1.0, 1.5, *[2.0] * 10])
    monkeypatch.setattr("backend.evaluations.ThreadPoolExecutor", InTurn)
    stub_judge(monkeypatch, lambda _: graded(next(scores)))
    round_id = start(client, right=5)
    found = client.get(f"/api/rounds/{round_id}/results").json()["evaluation_set"]
    assert found["wrong"] == []
    weakest = [claim["judge"]["score"] for claim in found["explained_least_well"]]
    assert weakest == [0.5, 1.0, 1.5, 2.0, 3.0]


class InTurn:
    """An executor that works one thing at a time, in order."""

    def __init__(self, _):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    map = staticmethod(map)


def test_nothing_changes_until_a_handler_approves(client):
    round_id = start(client)
    assert post(client, round_id, "change", CHANGE).json() == {
        "stage": "change_waiting"
    }
    shown = latest(client)["proposal"]
    assert shown["from"]["version"] == 1
    assert {"kind": "added", "text": "Check the dates first."} in shown["changes"]
    assert len(client.get("/api/configurations").json()) == 1
    assert answer(client, round_id, "reject", " Too narrow. ").is_success
    assert len(client.get("/api/configurations").json()) == 1
    (made,) = latest(client)["decisions"]
    assert (made["decision"], made["reason"], made["decided_by"]) == (
        "reject",
        "Too narrow.",
        "HND-01",
    )
    assert made["proposed"] == CHANGE["reason"]
    post(client, round_id, "change", CHANGE)
    answer(client, round_id)
    newest = client.get("/api/configurations").json()[0]
    assert (newest["version"], newest["approved_by"], newest["verdict"]) == (
        2,
        "HND-01",
        "testing",
    )
    # Approved, but not kept yet
    assert current(client) == 1


def test_a_rejection_needs_a_reason(client):
    round_id = start(client)
    post(client, round_id, "change", CHANGE)
    assert answer(client, round_id, "reject", " ").status_code == 422
    assert latest(client)["stage"] == "change_waiting"


def test_an_answer_to_an_old_proposal_is_refused(client):
    round_id = start(client)
    post(client, round_id, "change", CHANGE)
    seen = latest(client)["proposal"]["number"]
    answer(client, round_id, "reject", "Shorter, please.")
    post(client, round_id, "change", CHANGE)
    late = {**DANA, "proposal": seen, "decision": "approve", "reason": ""}
    assert post(client, round_id, "decision", late).status_code == 409
    assert latest(client)["version"] is None


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        ({"model": "openai/gpt-7"}, "isn't allowed"),
        ({"reasoning_effort": "high"}, "isn't allowed"),
        ({"instructions": None}, "same as the current version"),
    ],
)
def test_a_proposal_that_cannot_stand_is_refused(client, change, problem):
    round_id = start(client)
    if "instructions" in change:
        listed = client.get("/api/configurations").json()
        change = {"instructions": listed[0]["instructions"]}
    refused = post(client, round_id, "change", {**CHANGE, **change})
    assert refused.status_code == 422
    assert problem in refused.json()["detail"]
    assert latest(client)["proposal"] is None


def test_a_round_tries_one_version(client):
    round_id = start(client)
    try_change(client, round_id)
    refused = post(client, round_id, "change", CHANGE)
    assert refused.status_code == 409
    assert "already tried version 2" in refused.json()["detail"]


def test_a_recipe_is_approved_like_a_change(client):
    round_id = start(client)
    assert post(client, round_id, "change", CHANGE).is_success
    answer(client, round_id)
    # Its change comes first
    assert post(client, round_id, "recipe", RECIPE).status_code == 409
    evaluate(client, round_id)
    post(client, round_id, "verdict")
    assert post(client, round_id, "recipe", RECIPE).is_success
    shown = latest(client)
    assert shown["stage"] == "recipe_waiting"
    assert {"kind": "added", "text": RECIPE["recipe"]} in shown["proposal"]["changes"]
    answer(client, round_id)
    newest, first = client.get("/api/recipes").json()
    assert (newest["version"], newest["approved_by"]) == (2, "HND-01")
    assert (first["changes"], first["recipe"][:2]) == (None, "1.")
    assert post(client, round_id, "recipe", RECIPE).status_code == 409
    post(client, round_id, "finish")
    start(client)
    assert latest(client)["recipe_version"] == 2


def test_an_evaluation_the_round_cannot_afford_is_refused(client):
    # The first three cost 15 cents, so three more could cost 15 again
    round_id = start(client, cost=0.01)
    change_setting(client, "spending_limit", 5)
    post(client, round_id, "finish")
    change_setting(client, "spending_limit", 0.14)
    round_id = start(client)
    post(client, round_id, "change", CHANGE)
    answer(client, round_id)
    refused = post(client, round_id, "evaluations")
    assert refused.status_code == 409
    assert "could cost about $0.15, and $0.14" in refused.json()["detail"]
    found = post(client, round_id, "verdict").json()
    assert found["verdict"] == "rolled_back"
    assert "spending limit" in found["why"]
    assert current(client) == 1


def test_a_new_models_estimate_is_scaled_by_its_prices(client):
    round_id = start(client, cost=0.01)
    dearer = {"model": "google/gemini-3.5-flash-lite", "reasoning_effort": "low"}
    post(client, round_id, "change", {**CHANGE, **dearer})
    answer(client, round_id)
    # 15 claims at a cent, times five for the output price: 2.50 against 0.50
    refused = post(client, round_id, "evaluations").json()["detail"]
    assert "could cost about $0.75" in refused


def test_an_evaluation_cut_short_by_the_limit_is_stopped(client):
    round_id = client.post("/api/rounds", json=DANA).json()["round_id"]
    run_id = post(client, round_id, "evaluations").json()["run_id"]
    # The third claim takes the round to its limit, so the last two never start
    assert play(client, run_id, cost=0.17) == "stopped"
    listed = client.get("/api/evaluations").json()[0]
    assert (listed["status"], listed["measures"]) == ("stopped", None)
    detail = client.get(f"/api/evaluations/{run_id}").json()["claims"]
    assert sum(claim["status"] == "waiting" for claim in detail) == 2
    waiting = next(c["claim_id"] for c in detail if c["status"] == "waiting")
    refused = client.post(f"/api/claims/{waiting}/start")
    assert refused.status_code == 409
    assert post(client, round_id, "evaluations").status_code == 409


def test_the_improvers_own_calls_count(client):
    round_id = start(client)
    post(client, round_id, "work", {"cost": 0.2})
    post(client, round_id, "work", {"cost": 0.1})
    found = latest(client)
    assert found["costs"]["improver"] == pytest.approx(0.3)
    assert found["costs"]["evaluations"] == pytest.approx(0.15)
    assert found["cost"] == pytest.approx(0.45 + 15 * 0.00003)


def test_a_round_stopped_before_its_verdict_changes_nothing(client, monkeypatch):
    told = []
    monkeypatch.setattr(agent_service, "notify", told.append)
    round_id = start(client)
    post(client, round_id, "change", CHANGE)
    answer(client, round_id)
    run_id = post(client, round_id, "evaluations").json()["run_id"]
    assert post(client, round_id, "stop").json() == {"stage": "stopped"}
    assert told == [f"/rounds/{round_id}/stop"]
    found = latest(client)
    assert (found["stage"], found["note"]) == ("stopped", "Stopped by Dana Whitfield")
    assert (found["verdict"], current(client)) == ("rolled_back", 1)
    assert client.get(f"/api/evaluations/{run_id}").json()["status"] == "stopped"
    claim_id = client.get(f"/api/runs/{run_id}/claims").json()[0]
    assert client.post(f"/api/claims/{claim_id}/start").status_code == 409
    for path, body in (
        ("evaluations", None),
        ("verdict", None),
        ("recipe", RECIPE),
        ("work", {"cost": 1}),
        ("finish", None),
        ("stop", None),
    ):
        assert post(client, round_id, path, body).status_code == 409
    # Another can start now
    assert client.post("/api/rounds", json=DANA).is_success


def test_a_round_stopped_after_its_verdict_keeps_it(client):
    round_id = start(client, right=3)
    try_change(client, round_id, right=5)
    post(client, round_id, "stop")
    found = latest(client)
    assert (found["stage"], found["verdict"], current(client)) == (
        "stopped",
        "kept",
        2,
    )


def test_a_restart_stops_a_working_round_and_leaves_a_waiting_one(client):
    round_id = start(client)
    post(client, round_id, "change", CHANGE)
    client.post("/api/runs/stop")
    assert latest(client)["stage"] == "change_waiting"
    answer(client, round_id)
    client.post("/api/runs/stop")
    found = latest(client)
    assert (found["stage"], found["note"]) == ("stopped", "The agent's service stopped")
    assert current(client) == 1


def test_a_round_keeps_the_settings_it_started_with(client):
    round_id = start(client, right=4)
    change_setting(client, "noise.accuracy", 0.5)
    change_setting(client, "objective.accuracy", 1.0)
    # Up 0.2, over the noise of 0.1 it started with
    assert try_change(client, round_id, right=5)["verdict"] == "kept"
    assert latest(client)["settings"]["noise.accuracy"] == 0.1


def test_a_round_that_proposes_nothing_tries_no_version(client):
    round_id = start(client)
    post(client, round_id, "finish")
    found = latest(client)
    assert (found["stage"], found["version"], found["verdict"]) == (
        "finished",
        None,
        None,
    )


def test_a_version_nobody_evaluated_is_rolled_back(client):
    round_id = start(client)
    post(client, round_id, "change", CHANGE)
    answer(client, round_id)
    post(client, round_id, "finish")
    assert latest(client)["why"] == "it was never evaluated"
    assert current(client) == 1


def test_one_round_is_open_at_a_time(client):
    round_id = start(client)
    refused = client.post("/api/rounds", json=DANA)
    assert refused.status_code == 409
    assert refused.json()["detail"] == f"Round {round_id} is still open"
    assert client.get("/api/rounds/99").status_code == 404


def test_the_next_round_sees_the_ones_before(client):
    round_id = start(client, right=5)
    try_change(client, round_id, right=3)
    post(client, round_id, "finish")
    round_id = start(client)
    (before,) = client.get(f"/api/rounds/{round_id}/results").json()["earlier_rounds"]
    assert (before["verdict"], before["tried"]["version"]) == ("rolled_back", 2)
    assert before["after"]["accuracy"] == 0.6


ANSWER = {"proposal": 1, "decision": "approve", "reason": ""}


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("/api/agent/round", None),
        ("/api/agent/rounds/1/decision", ANSWER),
        ("/api/rounds/1/stop", None),
    ],
)
def test_only_a_senior_handler_runs_a_round(client, path, body):
    marcus = client.post(path, json=body, headers=signed_in("marcus"))
    assert marcus.status_code == 403
    nobody = client.post(path, json=body, headers={"Authorization": ""})
    assert nobody.status_code == 401


def test_an_answer_goes_to_the_agent_with_the_handler(client, monkeypatch):
    calls = []

    def stand_in(url, json, timeout):
        calls.append((url.split("8002")[1], json))
        request = httpx.Request("POST", url)
        return httpx.Response(202, json={"status": "accepted"}, request=request)

    monkeypatch.delenv("UNDERCOVER_AGENT", raising=False)
    monkeypatch.setattr(agent_service.httpx, "post", stand_in)
    assert client.post("/api/agent/round").status_code == 202
    client.post("/api/agent/rounds/7/decision", json=ANSWER)
    assert calls == [
        ("/rounds", DANA),
        ("/rounds/7/decision", {**ANSWER, **DANA}),
    ]
