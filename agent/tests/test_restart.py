"""Work that is stopped, as by Ctrl-C or a crash, and carried on by the next run."""

from contextlib import nullcontext

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
from sqlalchemy import select

from agent import __main__ as cli
from agent import claim, progress, queue, service
from agent.tests.conftest import (
    BrokenModel,
    StoppingModel,
    call,
    decide,
    factory,
    replies,
)
from backend import db


def split(claim_id, at, **decision):
    """Script a claim agent stopped after some model calls, and the one that follows."""
    script = list(decide(claim_id, **decision).messages)
    return StoppingModel(messages=iter(script[:at])), replies(*script[at:])


def stop(claim_id, model):
    with pytest.raises(KeyboardInterrupt):
        queue.work_safely(claim_id, factory(model))


def stored(claim_id):
    """Return a claim's attempts and thread."""
    query = select(db.claims.c.attempts, db.claims.c.thread_id)
    with db.engine().connect() as conn:
        return tuple(conn.execute(query.where(db.claims.c.claim_id == claim_id)).one())


def contents(api, claim_id):
    return [s["content"] for s in api.get(f"/api/claims/{claim_id}/steps").json()]


def test_a_stopped_claim_carries_on_from_its_last_step(api, saver):
    first, rest = split("CLM-1001", 2)
    stop("CLM-1001", first)
    attempts, thread_id = stored("CLM-1001")
    assert (attempts, list(saver.storage)) == (0, [thread_id])
    result = queue.carry_on_all(factory(rest))
    assert result == {"CLM-1001": "CLM-1001: approve $420.00, decided"}
    assert stored("CLM-1001") == (0, thread_id)
    assert list(saver.storage) == [thread_id]
    steps = contents(api, "CLM-1001")
    assert len(steps) == len(set(steps))
    assert sum(s.startswith("record_decision {") for s in steps) == 1


@pytest.mark.parametrize("payout", [420.0, 3750.0])
def test_a_decision_made_just_before_a_stop_is_not_made_again(api, monkeypatch, payout):
    real = claim.record

    def crash(claim_id, messages):
        if any(getattr(m, "name", "") == "record_decision" for m in messages):
            raise KeyboardInterrupt
        real(claim_id, messages)

    monkeypatch.setattr(claim, "record", crash)
    stop("CLM-1003", decide("CLM-1003", payout=payout))
    monkeypatch.setattr(claim, "record", real)
    decision = api.get("/api/claims/CLM-1003").json()["decision"]
    if payout > 1000:
        body = {"handler_id": "HND-01"}
        api.post("/api/claims/CLM-1003/sign-off", json=body)
    result = queue.carry_on("CLM-1003", replies)
    assert result == f"CLM-1003: approve ${payout:,.2f}, decided"
    found = api.get("/api/claims/CLM-1003").json()
    assert found["decision"] == decision
    assert found["payment"]["amount"] == payout
    assert contents(api, "CLM-1003").count(f"pay: paid ${payout:,.2f}") == 1


def test_a_failed_claim_starts_afresh(api, saver):
    broken = BrokenModel(messages=iter([]))
    assert "back in the queue" in queue.work_safely("CLM-1001", factory(broken))
    assert stored("CLM-1001") == (1, None)
    assert queue.carry_on_all(factory()) == {}
    queue.work_safely("CLM-1001", factory(decide("CLM-1001")))
    assert len(saver.storage) == 2


def test_a_claim_signed_off_while_the_agent_was_away_is_paid(api, monkeypatch):
    queue.work_safely("CLM-1003", factory(decide("CLM-1003", payout=3750.0)))
    api.post("/api/claims/CLM-1003/sign-off", json={"handler_id": "HND-01"})
    monkeypatch.setattr(cli, "model", replies)
    cli.main(["CLM-1003"])
    assert api.get("/api/claims/CLM-1003").json()["payment"]["amount"] == 3750


def work(*claims):
    """Script a queue agent working some claims."""
    return [call("work_claim", claim_id=c) for c in claims]


def test_a_stopped_run_is_finished_by_the_next(api, capsys):
    first, rest = split("CLM-1002", 2)
    ends = [call("finish_run", summary="Done."), AIMessage(content="Done.")]
    script = [*work("CLM-1001", "CLM-1002", "CLM-1003"), *ends]
    models = factory(replies(*script[:2]), decide("CLM-1001"), first)
    with pytest.raises(KeyboardInterrupt):
        queue.run_queue(2, models)
    stopped = api.get("/api/runs/current").json()
    assert (stopped["worked"], stopped["finished_at"]) == (
        ["CLM-1001", "CLM-1002"],
        None,
    )

    queue.carry_on_all(factory(rest))
    capsys.readouterr()
    assert queue.run_queue(9, factory(replies(*script[2:]))) == "Done."
    out = capsys.readouterr().out
    assert "Not waiting. CLM-1002: approve $420.00, decided" in out
    assert "CLM-1003: refused, the run has reached its cap of 2." in out
    run = api.get("/api/runs/current").json()
    assert (run["run_id"], run["cap"]) == (stopped["run_id"], 2)
    assert run["finished_at"]


def test_a_claim_held_in_a_run_is_picked_up_by_the_service(api, monkeypatch):
    models = factory(
        replies(*work("CLM-1003"), AIMessage(content="One waits.")),
        decide("CLM-1003", payout=3750.0),
    )
    queue.run_queue(1, models)
    api.post("/api/claims/CLM-1003/sign-off", json={"handler_id": "HND-01"})
    monkeypatch.setattr(service, "model", replies)
    TestClient(service.app).post("/claims/CLM-1003/resume")
    found = api.get("/api/claims/CLM-1003").json()
    assert found["payment"]["amount"] == 3750
    assert stored("CLM-1003")[0] == 0


def test_work_held_by_another_process_is_left_alone(api, monkeypatch, capsys):
    stop("CLM-1001", split("CLM-1001", 2)[0])
    monkeypatch.setattr(progress, "saved", lambda _: nullcontext())
    busy = {"CLM-1001": "CLM-1001: already being worked"}
    assert queue.carry_on_all(factory()) == busy
    assert queue.work_safely("CLM-1002", factory()) == "CLM-1002: already being worked"
    queue.run_queue(1, factory())
    assert "Another run is working the queue." in capsys.readouterr().out
