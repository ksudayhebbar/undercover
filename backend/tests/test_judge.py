import json
import threading
import time

import httpx
import pytest
from openrouter import OpenRouter

from backend import db, judge
from backend.tests.decisions import record
from backend.tests.stub_judge import answer, stub_judge
from backend.tests.test_evaluations import APPROVAL, claim_ids, create

CLAIM = {
    "claim_id": "EV1-1001",
    "decision": "approve",
    "reason": "The delay was over six hours.",
    "section": "Section 3",
    "handler_decision": "approve",
    "handler_reason": "A 19 hour delay.",
    "handler_reference": "Policy wording, section 3",
}


def decide(client, claim_id):
    client.post(f"/api/claims/{claim_id}/start")
    record(client, claim_id, **APPROVAL)


def finish(client, run_id):
    return client.post(f"/api/runs/{run_id}/finish").json()["status"]


def found(client, run_id):
    evaluation = client.get(f"/api/evaluations/{run_id}").json()
    return evaluation, {c["claim_id"]: c["grade"] for c in evaluation["claims"]}


def test_the_letter_is_the_most_likely_level_not_the_score_rounded(monkeypatch):
    chances = {"0": 0.4, "1": 0.05, "2": 0.2, "3": 0.35}
    stub_judge(monkeypatch, lambda _: answer(1.5, chances))
    graded = judge.grade(CLAIM)
    assert graded
    assert (graded["score"], graded["letter"]) == (1.5, "F")


def test_the_judge_sees_the_agents_answer_beside_the_handlers(monkeypatch):
    seen = []
    stub_judge(monkeypatch, lambda state: seen.append(state) or answer())
    judge.grade(CLAIM)
    assert seen == [
        {
            "handler": {
                "decision": "approve",
                "reason": "A 19 hour delay.",
                "reference": "Policy wording, section 3",
            },
            "agent": {
                "decision": "approve",
                "reason": "The delay was over six hours.",
                "section": "Section 3",
            },
        }
    ]


def test_an_evaluation_is_graded_as_it_finishes(client, monkeypatch):
    run_id = create(client, tiny=True)
    first, second, *rest = claim_ids(client, run_id)
    for claim_id in (first, second):
        decide(client, claim_id)
    graded = []

    def ask(state):
        graded.append(state)
        if len(graded) == 1:
            return answer(3.0)
        raise httpx.ReadTimeout("no answer")

    monkeypatch.setattr(judge, "ask", ask)
    assert finish(client, run_id) == "finished"
    evaluation, grades = found(client, run_id)
    # An undecided claim is an F without asking, and the ungraded one doesn't count
    assert len(graded) == 2
    assert [grades[claim_id]["letter"] for claim_id in rest] == ["F"] * 3
    assert sorted(bool(grades[c]) for c in (first, second)) == [False, True]
    assert evaluation["measures"]["grade"] == pytest.approx(3 / 4)
    assert evaluation["judge_cost"] == pytest.approx(0.00003)
    assert evaluation["cost"] == 0
    listed = client.get("/api/evaluations").json()[0]
    assert listed["judge_cost"] == pytest.approx(0.00003)


def test_with_model_name_set_the_judge_is_not_asked(client, monkeypatch):
    monkeypatch.setenv("MODEL_NAME", "openrouter/free")
    stub_judge(monkeypatch, lambda _: pytest.fail("the judge was asked"))
    run_id = create(client, tiny=True)
    decide(client, claim_ids(client, run_id)[0])
    finish(client, run_id)
    evaluation, grades = found(client, run_id)
    assert set(grades.values()) == {None}
    assert evaluation["measures"]["grade"] is None


def test_grading_works_in_parallel_and_holds_no_connection(client, monkeypatch):
    run_id = create(client)
    for claim_id in claim_ids(client, run_id):
        decide(client, claim_id)
    together = threading.Barrier(25, timeout=10)
    held = []

    def ask(_):
        together.wait()
        held.append(db.engine().pool.checkedout())  # type: ignore[attr-defined]
        return answer()

    monkeypatch.setattr(judge, "ask", ask)
    finish(client, run_id)
    assert held == [0] * 25
    assert found(client, run_id)[0]["measures"]["grade"] == 2


def test_a_judge_that_hangs_leaves_the_claims_ungraded(client, monkeypatch):
    """A real client against an address that never answers."""

    class Hangs(httpx.BaseTransport):
        def handle_request(self, request):
            limit = request.extensions["timeout"]["read"]
            time.sleep(limit)
            raise httpx.ReadTimeout("no answer", request=request)

    calls = httpx.Client(transport=Hangs())
    openrouter = OpenRouter(api_key="stub", client=calls)
    monkeypatch.setattr(judge, "ask", ASK)
    monkeypatch.setattr(judge, "client", lambda: (openrouter, "http://judge.test"))
    monkeypatch.setattr(judge, "TIMEOUT_MS", 300)
    run_id = create(client)
    for claim_id in claim_ids(client, run_id):
        decide(client, claim_id)
    started = time.perf_counter()
    assert finish(client, run_id) == "finished"
    # Each call is tried once, and all of them wait at the same time
    assert time.perf_counter() - started < 3
    assert found(client, run_id)[0]["measures"]["grade"] is None


ASK = judge.ask


def test_the_judges_address_comes_from_the_environment(monkeypatch):
    seen = []

    def handle(request):
        seen.append((str(request.url), json.loads(request.content)["model"]))
        return httpx.Response(500, json={"error": {"code": 500, "message": "away"}})

    monkeypatch.setenv("OPENROUTER_API_KEY", "stub")
    monkeypatch.setenv("OPENROUTER_URL", "http://judge.test")
    judge.client.cache_clear()
    openrouter, address = judge.client()
    openrouter.sdk_configuration.client = httpx.Client(
        transport=httpx.MockTransport(handle)
    )
    assert judge.grade(CLAIM) is None
    judge.client.cache_clear()
    assert address == "http://judge.test"
    assert seen == [("http://judge.test/api/alpha/decisions", "typesafe/jev-1.13")]


def test_a_finished_or_stopped_run_stays_as_it_is(client):
    run_id = create(client, tiny=True)
    client.post(f"/api/runs/{run_id}/fail", json={"note": "It broke"})
    assert finish(client, run_id) == "stopped"


def test_the_handlers_reasons_stay_in_the_backend(client):
    """Nothing the claim agent or the dashboard reads holds a handler's reason."""
    reasons = [made["reason"] for name in db.ANSWER_KEY for made in db.load(name)]
    run_id = create(client, "held_out")
    first = claim_ids(client, run_id)[0]
    finish(client, run_id)
    paths = [
        f"/api/claims/{first}",
        f"/api/claims/{first}/configuration",
        f"/api/claims/{first}/thread",
        f"/api/runs/{run_id}/claims",
        "/api/evaluations",
        f"/api/evaluations/{run_id}",
        "/api/configurations",
    ]
    for path in paths:
        text = client.get(path).text
        assert not [reason for reason in reasons if json.dumps(reason) in text], path
