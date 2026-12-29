import json

import httpx
import pytest

from backend import agent_service, db

NEW = {"agents": 5}
APPROVAL = {
    "decision": "approve",
    "payout": 3750,
    "reason": "Covered.",
    "policy_section": "Section 1",
}


def create(client, claim_set="evaluation", tiny=False):
    body = {**NEW, "claim_set": claim_set, "tiny": tiny}
    return client.post("/api/evaluations", json=body).json()["run_id"]


def claim_ids(client, run_id):
    return client.get(f"/api/runs/{run_id}/claims").json()


@pytest.mark.parametrize(
    ("claim_set", "tiny", "count"),
    [("evaluation", False, 25), ("evaluation", True, 5)]
    + [("held_out", False, 25), ("held_out", True, 5)],
)
def test_an_evaluation_works_its_own_copies(client, claim_set, tiny, count):
    before = client.get("/api/claims").json()
    run_id = create(client, claim_set, tiny)
    found = claim_ids(client, run_id)
    assert len(found) == count
    assert all(claim_id.startswith(f"EV{run_id}-") for claim_id in found)
    detail = client.get(f"/api/claims/{found[0]}").json()
    assert (detail["claim"]["claim_id"], detail["run_id"]) == (found[0], run_id)
    assert detail["policy"]
    assert client.get("/api/claims").json() == before


def test_a_dispatch_never_picks_up_a_copy(client):
    copy = claim_ids(client, create(client))[0]
    client.post(f"/api/claims/{copy}/start")
    run_id = client.post("/api/dispatches", json=NEW).json()["run_id"]
    found = claim_ids(client, run_id)
    assert len(found) == 26
    assert all(claim_id.startswith("CLM-") for claim_id in found)


def test_a_sign_off_is_refused_on_a_copy(client):
    copy = f"EV{create(client)}-1003"
    client.post(f"/api/claims/{copy}/start")
    client.post(f"/api/claims/{copy}/decision", json=APPROVAL)
    refused = client.post(f"/api/claims/{copy}/sign-off")
    assert refused.status_code == 409
    assert "part of an evaluation" in refused.json()["detail"]


def test_a_copy_holds_nothing_from_the_handlers_decisions(client):
    decisions = {
        made["claim_id"]: made for name in db.ANSWER_KEY for made in db.load(name)
    }
    for claim_set in ("evaluation", "held_out"):
        run_id = create(client, claim_set)
        for copy in claim_ids(client, run_id):
            detail = client.get(f"/api/claims/{copy}").json()
            made = decisions[copy.replace(f"EV{run_id}", "CLM")]
            text = json.dumps(detail)
            assert detail["decision"] is None
            assert made["reason"] not in text
            assert made["claim_id"] not in text
            assert not {"tiny", "difficulty", "copy_of"} & set(detail["claim"])


def test_the_scoreboard(client):
    assert client.get("/api/evaluations").json() == []
    first, second = create(client, tiny=True), create(client)
    copy = f"EV{second}-1001"
    client.post(f"/api/claims/{copy}/start")
    work = {"input_tokens": 1, "output_tokens": 1, "steps": [], "run_id": second}
    work |= {"cost": 0.5, "seconds": 50}
    client.post(f"/api/claims/{copy}/work", json=work)
    decision = {**APPROVAL, "payout": 400}
    client.post(f"/api/claims/{copy}/decision", json=decision)
    client.post(f"/api/runs/{second}/finish")

    newest, oldest = client.get("/api/evaluations").json()
    assert (newest["run_id"], oldest["run_id"]) == (second, first)
    assert (newest["claim_set"], newest["tiny"], newest["agents"]) == (
        "evaluation",
        False,
        5,
    )
    assert (newest["model"], newest["effort"], newest["version"]) == (
        "openai/gpt-6-luna",
        "low",
        1,
    )
    assert newest["measures"]["cost_per_claim"] == pytest.approx(0.02)
    assert newest["measures"]["seconds_per_claim"] == pytest.approx(2)
    assert newest["measures"]["straight_through"] == pytest.approx(1 / 25)
    assert newest["seconds"] >= 0
    assert (oldest["status"], oldest["measures"]) == ("running", None)

    opened = client.get(f"/api/evaluations/{second}").json()
    claim = next(c for c in opened["claims"] if c["claim_id"] == copy)
    assert (claim["decision"], claim["payout"]) == ("approve", 400)
    assert (claim["handler_decision"], claim["handler_payout"]) == ("approve", 420)
    assert (claim["decision_right"], claim["right"]) == (True, False)
    assert claim["reason"] == "Covered."
    assert client.get("/api/evaluations/99").status_code == 404


def test_a_stopped_evaluation_shows_as_stopped(client):
    create(client)
    client.post("/api/runs/stop")
    (found,) = client.get("/api/evaluations").json()
    assert (found["status"], found["measures"]) == ("stopped", None)


def test_asking_for_an_evaluation(client, monkeypatch):
    calls = []

    def post(url, json, timeout):
        calls.append((url.rsplit("/", 1)[1], json))
        request = httpx.Request("POST", url)
        return httpx.Response(202, json={"status": "accepted"}, request=request)

    monkeypatch.setattr(agent_service.httpx, "post", post)
    body = {"claim_set": "held_out", "tiny": True, "agents": 5}
    assert client.post("/api/agent/evaluation", json=body).status_code == 202
    assert calls == [("evaluations", body)]


@pytest.mark.parametrize("claim_set", ["evaluation", "held_out"])
def test_the_security_claim_is_in_neither_set(client, claim_set):
    body = {"claim_set": claim_set, "tiny": False, "agents": 5}
    run_id = client.post("/api/evaluations", json=body).json()["run_id"]
    listed = client.get(f"/api/runs/{run_id}/claims").json()
    assert len(listed) == 25
    assert not [claim_id for claim_id in listed if claim_id.endswith("-1901")]
