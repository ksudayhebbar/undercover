"""The agent's hold on a claim, which one worker has at a time."""

from datetime import timedelta

import httpx
import pytest
from sqlalchemy import select, update

from agent import hold, main
from agent.tests.conftest import JOB, factory, replies, script_for, work_alone
from backend import db

pytestmark = pytest.mark.usefixtures("api")


def take(claim_id="CLM-1001") -> hold.Hold:
    held = hold.take(claim_id, None)
    assert held
    return held


def is_fresh():
    then = held_at()
    return bool(then) and then > db.now() - timedelta(minutes=1)


def held_at(claim_id="CLM-1001"):
    query = select(db.claims.c.held_at).where(db.claims.c.claim_id == claim_id)
    with db.engine().connect() as conn:
        return conn.scalar(query)


def go_quiet(minutes, claim_id="CLM-1001"):
    then = db.now() - timedelta(minutes=minutes)
    query = update(db.claims).where(db.claims.c.claim_id == claim_id)
    with db.engine().begin() as conn:
        conn.execute(query.values(held_at=then))


def test_only_one_worker_has_a_claim():
    first = hold.take("CLM-1001", 7)
    assert first
    assert hold.take("CLM-1001", None) is None
    with first:
        assert hold.take("CLM-1001", None) is None
    assert hold.take("CLM-1001", None)


def test_a_hold_is_kept_while_we_say_so():
    first = take()
    go_quiet(4)
    assert hold.take("CLM-1001", None) is None
    assert first.tell()
    assert is_fresh()


def test_a_claim_we_went_quiet_on_is_lost(monkeypatch):
    first = take()
    go_quiet(6)
    second = take()
    assert not first.tell()
    with pytest.raises(main.ClaimLost):
        main.check_going(JOB)
    # Letting go of a claim we lost leaves the other worker's hold alone
    first.let_go()
    assert held_at()
    second.let_go()
    assert held_at() is None


def test_a_backend_that_is_away_costs_nothing(monkeypatch):
    first = take()

    def away(*_):
        raise httpx.ConnectError("away")

    monkeypatch.setattr(hold, "call", away)
    assert first.tell()
    first.let_go()


def test_work_says_so_every_minute(monkeypatch):
    monkeypatch.setattr(hold, "EVERY", 0.01)
    first = take()
    go_quiet(4)
    with first:
        for _ in range(200):
            if is_fresh():
                break
            first.over.wait(0.01)
        assert is_fresh()


def test_a_claim_is_free_after_its_work():
    work_alone("CLM-1001", factory(replies(*script_for("CLM-1001"))))
    assert held_at() is None


def test_an_unknown_claim_is_refused():
    with pytest.raises(main.BackendError, match="No claim CLM-9999"):
        hold.take("CLM-9999", None)
