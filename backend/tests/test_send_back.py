"""Sending a decision back to the agent, instead of signing it off."""

from threading import Barrier, Thread

import pytest

from backend import agent_service
from backend.tests.decisions import record
from backend.tests.sign_in import AGENT, signed_in

CLAIM = "/api/claims/CLM-1003"
NOTE = {"note": "  Look at the receipt again.  "}


@pytest.fixture
def held(client):
    """A claim whose payout waits for a sign-off."""
    client.post(f"{CLAIM}/start")
    record(client, "CLM-1003", payout=3750)
    return client


def test_a_decision_is_kept_with_its_note(held, monkeypatch, caplog):
    told = []

    def ask(operation, **inputs):
        told.append((operation, inputs))
        raise agent_service.NotTaken(503, "away")

    monkeypatch.setattr(agent_service, "ask", ask)
    sent = held.post(f"{CLAIM}/send-back", json=NOTE)
    assert (sent.status_code, sent.json()["status"]) == (200, "sent_back")
    assert told == [("resume_claim", {"claim_id": "CLM-1003"})]
    assert "The agent did not hear" in caplog.text
    found = held.get(CLAIM).json()
    assert (found["decision"], found["payment"]) == (None, None)
    (kept,) = found["sent_back"]
    assert (kept["payout"], kept["note"]) == (3750, "Look at the receipt again.")
    assert (kept["sent_back_by"], kept["calculation"]["payout"]) == ("HND-01", 3750)
    assert kept["sent_back_at"] > kept["decided_at"]
    (step,) = held.get(f"{CLAIM}/steps").json()
    assert step["kind"] == "sent_back"
    assert step["content"] == "Dana Whitfield: Look at the receipt again."
    queue = {c["claim_id"]: c for c in held.get("/api/claims").json()}
    assert queue["CLM-1003"]["status"] == "sent_back"
    thread = held.get(f"{CLAIM}/thread").json()
    assert thread["review"]["by"] == "Dana Whitfield"


@pytest.mark.parametrize("note", ["", "   ", "x" * 1001])
def test_a_send_back_needs_a_note_of_some_length(held, note):
    assert held.post(f"{CLAIM}/send-back", json={"note": note}).status_code == 422


def test_a_send_back_needs_a_senior_handler(held):
    refused = held.post(f"{CLAIM}/send-back", json=NOTE, headers=signed_in("marcus"))
    assert refused.status_code == 403


def test_a_send_back_needs_a_claim_waiting_for_a_sign_off(client):
    refused = client.post("/api/claims/CLM-1001/send-back", json=NOTE)
    assert refused.status_code == 409
    assert refused.json()["detail"] == (
        "Claim CLM-1001 is waiting, not awaiting_sign_off"
    )


def test_a_copy_is_never_sent_back(client):
    new = {"claim_set": "evaluation", "tiny": True, "agents": 1}
    run_id = client.post("/api/evaluations", json=new).json()["run_id"]
    copy = client.get(f"/api/runs/{run_id}/claims").json()[0]
    client.post(f"/api/claims/{copy}/start")
    record(client, copy, payout=3750)
    refused = client.post(f"/api/claims/{copy}/send-back", json=NOTE)
    assert refused.status_code == 409
    assert "part of an evaluation" in refused.json()["detail"]
    assert client.get(f"/api/claims/{copy}").json()["decision"]["payout"] == 3750


def test_a_sign_off_and_a_send_back_at_once_cannot_both_happen(held):
    together, answers = Barrier(2), {}

    def ask(path, body):
        together.wait()
        answers[path] = held.post(f"{CLAIM}/{path}", json=body).status_code

    asked = [("sign-off", None), ("send-back", NOTE)]
    threads = [Thread(target=ask, args=each) for each in asked]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(answers.values()) == [200, 409]
    found = held.get(CLAIM).json()
    signed_off = answers["sign-off"] == 200
    assert bool(found["payment"]) == signed_off
    assert len(found["sent_back"]) == (0 if signed_off else 1)


def test_a_sent_back_claim_is_reopened_once_and_only_by_the_agent(held):
    held.post(f"{CLAIM}/send-back", json=NOTE)
    thread_id = held.get(f"{CLAIM}/thread").json()["thread_id"]
    nobody = {"X-API-Key": "", **signed_in()}
    assert held.post(f"{CLAIM}/reopen", headers=nobody).status_code == 401
    opened = held.post(f"{CLAIM}/reopen", headers=AGENT)
    assert opened.json() == {"status": "in_progress", "thread_id": thread_id}
    assert held.post(f"{CLAIM}/reopen").status_code == 409


def test_a_review_is_over_once_the_claim_is_decided_again(held):
    held.post(f"{CLAIM}/send-back", json=NOTE)
    held.post(f"{CLAIM}/reopen")
    record(held, "CLM-1003", decision="decline", payout=0)
    assert held.get(f"{CLAIM}/thread").json()["review"] is None
    assert len(held.get(CLAIM).json()["sent_back"]) == 1
