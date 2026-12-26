"""Work that is stopped, as by Ctrl-C or a crash, and carried on by the next run."""

from contextlib import nullcontext

import pytest
from langchain_core.exceptions import ModelRateLimitError
from sqlalchemy import select

from agent import __main__ as cli
from agent import claim, progress
from agent.tests.conftest import (
    BrokenModel,
    StoppingModel,
    decide,
    factory,
    replies,
    script_for,
    swarm,
    work_alone,
)
from backend import db


def split(claim_id, at, **decision):
    """Script a claim agent stopped after some model calls, and the one that follows."""
    script = list(decide(claim_id, **decision).messages)
    return StoppingModel(messages=iter(script[:at])), replies(*script[at:])


def stop(claim_id, model):
    with pytest.raises(KeyboardInterrupt):
        work_alone(claim_id, factory(model))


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
    result = work_alone("CLM-1001", factory(rest))
    assert result == "CLM-1001: approve $420.00, decided"
    assert stored("CLM-1001") == (0, thread_id)
    assert list(saver.storage) == [thread_id]
    steps = contents(api, "CLM-1001")
    assert len(steps) == len(set(steps))
    assert sum(s.startswith("record_decision {") for s in steps) == 1


@pytest.mark.parametrize("payout", [420.0, 3750.0])
def test_a_decision_made_just_before_a_stop_is_not_made_again(api, monkeypatch, payout):
    real = claim.Recorder.record

    def crash(self, found, reply):
        if any(s["content"].startswith("record_decision: ") for s in found):
            raise KeyboardInterrupt
        real(self, found, reply)

    monkeypatch.setattr(claim.Recorder, "record", crash)
    stop("CLM-1003", decide("CLM-1003", payout=payout))
    monkeypatch.setattr(claim.Recorder, "record", real)
    decision = api.get("/api/claims/CLM-1003").json()["decision"]
    if payout > 1000:
        body = {"handler_id": "HND-01"}
        api.post("/api/claims/CLM-1003/sign-off", json=body)
    result = work_alone("CLM-1003", replies)
    assert result == f"CLM-1003: approve ${payout:,.2f}, decided"
    found = api.get("/api/claims/CLM-1003").json()
    assert found["decision"] == decision
    assert found["payment"]["amount"] == payout
    assert contents(api, "CLM-1003").count(f"pay: paid ${payout:,.2f}") == 1


def test_a_failed_claim_starts_afresh(api, saver, capsys):
    broken = BrokenModel(messages=iter([]))
    result = work_alone("CLM-1001", factory(broken, decide("CLM-1001")))
    assert result == "CLM-1001: approve $420.00, decided"
    assert "failed (RuntimeError: provider unavailable)" in capsys.readouterr().out
    assert stored("CLM-1001")[0] == 1
    assert len(saver.storage) == 2


def test_a_claim_that_fails_twice_is_left_for_a_handler(api):
    models = factory(*(BrokenModel(messages=iter([])) for _ in range(2)))
    assert work_alone("CLM-1001", models) == "CLM-1001: needs handler"
    assert stored("CLM-1001") == (2, None)


def test_a_claim_signed_off_while_the_agent_was_away_is_paid(api, monkeypatch):
    work_alone("CLM-1003", factory(decide("CLM-1003", payout=3750.0)))
    api.post("/api/claims/CLM-1003/sign-off", json={"handler_id": "HND-01"})
    monkeypatch.setattr(cli, "model", replies)
    cli.main(["CLM-1003"])
    assert api.get("/api/claims/CLM-1003").json()["payment"]["amount"] == 3750


def test_a_claim_held_elsewhere_is_left_alone(api, monkeypatch):
    monkeypatch.setattr(progress, "saved", lambda _: nullcontext())
    assert work_alone("CLM-1002", factory()) == "CLM-1002: already being worked"


def test_the_cli_keeps_a_rate_limited_claim_in_progress(api, monkeypatch, capsys):
    script = [ModelRateLimitError("429"), *script_for("CLM-1007")]
    monkeypatch.setattr(cli, "model", swarm(n1007=script))
    cli.main(["CLM-1007"])
    assert "CLM-1007: still in progress (429). Run it again" in capsys.readouterr().out
    cli.main(["CLM-1007"])
    assert "CLM-1007: approve $420.00, decided" in capsys.readouterr().out
    assert stored("CLM-1007")[0] == 0
