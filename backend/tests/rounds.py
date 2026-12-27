"""Plays rounds of improvement out through the API, in place of the agent's service."""

import pytest
from sqlalchemy import delete

from backend import db

ANSWERS = {made["claim_id"]: made for name in db.ANSWER_KEY for made in db.load(name)}
DANA = {"handler_id": "HND-01"}
CHANGE = {
    "instructions": "# Working a claim\nCheck the dates first.",
    "model": "openai/gpt-6-luna",
    "reasoning_effort": "low",
    "reason": "It missed two late claims.",
}


@pytest.fixture
def small_sets(client):
    """Keep only the five tiny claims in each set, to keep a test quick."""
    with db.engine().begin() as conn:
        conn.execute(
            delete(db.handler_decisions).where(db.handler_decisions.c.tiny.is_(False))
        )


def post(client, round_id, path, body=None):
    return client.post(f"/api/rounds/{round_id}/{path}", json=body)


def play(client, run_id, right=5, cost=0.01, seconds=10.0):
    """Work an evaluation's claims, the first few of them right, and finish it."""
    claims = client.get(f"/api/runs/{run_id}/claims").json()
    for number, claim_id in enumerate(claims):
        expected = ANSWERS[f"CLM-{claim_id.split('-')[1]}"]
        decision = expected["decision"]
        if number >= right:
            decision = "decline" if decision == "refer" else "refer"
        client.post(f"/api/claims/{claim_id}/start")
        work = {"run_id": run_id, "input_tokens": 1, "output_tokens": 1, "steps": []}
        work |= {"cost": cost, "seconds": seconds}
        client.post(f"/api/claims/{claim_id}/work", json=work)
        made = {"decision": decision, "payout": expected["payout"]}
        made |= {"reason": "Because.", "policy_section": "Section 3"}
        client.post(f"/api/claims/{claim_id}/decision", json=made)
    return client.post(f"/api/runs/{run_id}/finish").json()["status"]


def evaluate(client, round_id, *each, **every):
    """Play the evaluations a round needs, with the numbers for each if given."""
    numbers = iter(each)
    while run_id := post(client, round_id, "evaluations").json()["run_id"]:
        assert play(client, run_id, **{**every, **next(numbers, {})}) == "finished"


def start(client, **numbers):
    """Open a round, with the current version's evaluations played if it needs any."""
    round_id = client.post("/api/rounds", json=DANA).json()["round_id"]
    evaluate(client, round_id, **numbers)
    return round_id


def answer(client, round_id, decision="approve", reason=""):
    """Answer the proposal that is waiting, as the service records it."""
    number = latest(client)["proposal"]["number"]
    body = {**DANA, "proposal": number, "decision": decision, "reason": reason}
    return post(client, round_id, "decision", body)


def latest(client):
    return client.get("/api/rounds").json()[0]


def current(client):
    listed = client.get("/api/configurations").json()
    return next(version["version"] for version in listed if version["current"])


def try_change(client, round_id, **numbers):
    """Propose a change, approve it, evaluate it and return the verdict."""
    assert post(client, round_id, "change", CHANGE).is_success
    assert answer(client, round_id).is_success
    evaluate(client, round_id, **numbers)
    return post(client, round_id, "verdict").json()
