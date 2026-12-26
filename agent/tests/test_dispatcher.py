import time
from collections import Counter
from contextlib import nullcontext
from threading import Lock

import pytest
from langchain_core.exceptions import ModelRateLimitError, ModelTimeoutError
from sqlalchemy import select, update

from agent import dispatcher, harness, progress
from agent.tests.conftest import ClaimModel, StoppingModel, factory, script_for, swarm
from backend import db


def dispatch(api, agents, make_model):
    """Create a dispatch, work it and return it."""
    new = {"agents": agents, "model": "stub", "effort": None}
    run_id = api.post("/api/dispatches", json=new).json()["run_id"]
    dispatcher.work_run(run_id, agents, make_model)
    found = api.get("/api/dispatches/current").json()
    return {**found, "by_id": {c["claim_id"]: c for c in found["claims"]}}


@pytest.fixture
def short_queue(api):
    """Settle all but the first five claims, to keep a test quick."""
    query = update(db.claims).where(db.claims.c.position >= 5)
    with db.engine().begin() as conn:
        conn.execute(query.values(status="decided"))


def attempts(claim_id):
    query = select(db.claims.c.attempts).where(db.claims.c.claim_id == claim_id)
    with db.engine().connect() as conn:
        return conn.scalar(query)


@pytest.mark.parametrize("agents", [1, 4])
def test_never_more_than_n_claims_at_once_and_oldest_first(api, monkeypatch, agents):
    guard, going, most, order = Lock(), [0], [0], []

    def stand_in(claim_id, run_id, make_model):
        with guard:
            order.append(claim_id)
            going[0] += 1
            most[0] = max(most[0], going[0])
        time.sleep(0.02)
        with guard:
            going[0] -= 1
        return claim_id

    monkeypatch.setattr(harness, "work_claim", stand_in)
    dispatch(api, agents, swarm())
    assert most == [agents]
    dates = {c["claim_id"]: c["submitted_on"] for c in api.get("/api/claims").json()}
    if agents == 1:
        assert [dates[c] for c in order] == sorted(dates.values())
    assert sorted(order) == sorted(dates)


@pytest.mark.parametrize("error", [ModelRateLimitError, ModelTimeoutError])
@pytest.mark.usefixtures("short_queue")
def test_a_rate_limited_claim_carries_on_as_the_same_attempt(api, saver, error):
    script = script_for("CLM-1001")
    script.insert(2, error("wait"))
    found = dispatch(api, 5, swarm(n1001=script))
    assert found["by_id"]["CLM-1001"]["status"] == "decided"
    assert attempts("CLM-1001") == 0
    assert Counter(t[:8] for t in saver.storage)["CLM-1001"] == 1
    steps = api.get("/api/claims/CLM-1001/steps").json()
    contents = [s["content"] for s in steps]
    assert sum(c.startswith("record_decision {") for c in contents) == 1
    assert contents.count('get_claim {"claim_id": "CLM-1001"}') == 1


@pytest.mark.usefixtures("short_queue")
def test_a_claim_still_rate_limited_waits_for_the_next_dispatch(api):
    script = [*(ModelRateLimitError("429") for _ in range(4)), *script_for("CLM-1001")]
    found = dispatch(api, 5, swarm(n1001=script))
    assert found["status"] == "finished"
    assert found["by_id"]["CLM-1001"]["status"] == "in_progress"
    assert [c["claim_id"] for c in found["summary"]["unfinished"]] == ["CLM-1001"]
    assert found["summary"]["approved"] == 4
    again = dispatch(api, 3, swarm())
    assert list(again["by_id"]) == ["CLM-1001"]
    assert again["by_id"]["CLM-1001"]["status"] == "decided"
    assert attempts("CLM-1001") == 0


@pytest.mark.usefixtures("short_queue")
def test_a_failed_claim_is_tried_once_more_in_the_same_dispatch(api):
    once = [*(RuntimeError("bad") for _ in range(4)), *script_for("CLM-1001")]
    always = [ValueError("bad")] * 8
    found = dispatch(api, 5, swarm(n1001=once, n1002=always))
    claims = found["by_id"]
    # Each attempt calls the model up to four times before the claim fails
    assert claims["CLM-1001"]["status"] == "decided"
    assert claims["CLM-1002"]["status"] == "needs_handler"
    assert (attempts("CLM-1001"), attempts("CLM-1002")) == (1, 2)
    assert [c["claim_id"] for c in found["summary"]["needs_handler"]] == ["CLM-1002"]


@pytest.mark.usefixtures("short_queue")
def test_a_failed_attempt_counts_towards_the_run(api):
    first, *rest = script_for("CLM-1001")
    # The claim fails after four tries at its second model call
    script = [first, *(RuntimeError("bad") for _ in range(4)), *rest]
    found = dispatch(api, 5, swarm(n1001=script))
    assert attempts("CLM-1001") == 1
    assert found["by_id"]["CLM-1001"]["cost"] == pytest.approx(0.005)
    assert found["by_id"]["CLM-1002"]["cost"] == pytest.approx(0.004)


@pytest.mark.usefixtures("short_queue")
def test_a_dispatch_carries_on_a_stopped_claim(api, saver):
    stopped = StoppingModel(messages=iter(script_for("CLM-1001")[:2]))
    with pytest.raises(KeyboardInterrupt):
        harness.work_claim("CLM-1001", None, factory(stopped))
    (thread_id,) = saver.storage
    found = dispatch(api, 3, swarm())
    assert found["by_id"]["CLM-1001"]["status"] == "decided"
    assert [t for t in saver.storage if t.startswith("CLM-1001")] == [thread_id]
    assert attempts("CLM-1001") == 0
    # The first two model calls were made outside this run
    assert found["by_id"]["CLM-1001"]["cost"] == pytest.approx(0.002)


@pytest.mark.usefixtures("short_queue")
def test_an_error_in_one_claim_never_stops_the_dispatch(api, monkeypatch):
    real = harness.work_claim

    def flaky(claim_id, run_id, make_model):
        if claim_id == "CLM-1001":
            raise RuntimeError("backend away")
        return real(claim_id, run_id, make_model)

    monkeypatch.setattr(harness, "work_claim", flaky)
    found = dispatch(api, 5, swarm())
    assert found["status"] == "finished"
    assert found["by_id"]["CLM-1001"]["status"] == "waiting"
    assert found["summary"]["approved"] == 4


@pytest.mark.usefixtures("short_queue")
def test_the_summary_comes_from_the_records(api):
    scripts = {
        "n1001": script_for("CLM-1001", payout=3750.0),
        "n1002": script_for("CLM-1002", "decline", 0.0),
        "n1003": script_for("CLM-1003", "refer", 0.0),
    }
    found = dispatch(api, 5, swarm(**scripts))
    assert found["summary"] == {
        "approved": 3,
        "declined": 1,
        "referred": 1,
        "awaiting_sign_off": [{"claim_id": "CLM-1001", "payout": 3750.0}],
        "needs_handler": [],
        "unfinished": [],
    }
    assert found["seconds"] > 0


@pytest.mark.usefixtures("short_queue")
def test_a_claim_the_service_is_resuming_is_skipped(api, monkeypatch, saver):
    def saved(claim_id):
        return nullcontext(None if claim_id == "CLM-1001" else saver)

    monkeypatch.setattr(progress, "saved", saved)
    found = dispatch(api, 5, swarm())
    assert found["by_id"]["CLM-1001"]["status"] == "waiting"
    assert found["summary"]["approved"] == 4


def test_an_evaluation_leaves_the_queue_as_it_was(api, saver):
    before = api.get("/api/claims").json()
    new = {"agents": 5, "model": "stub", "effort": None}
    new |= {"claim_set": "evaluation", "tiny": True}
    run_id = api.post("/api/evaluations", json=new).json()["run_id"]
    ids = api.get(f"/api/runs/{run_id}/claims").json()
    held = script_for(ids[0], payout=3750.0)
    dispatcher.work_run(
        run_id, 5, lambda: ClaimModel(messages=iter([]), scripts={ids[0]: held})
    )

    (found,) = api.get("/api/evaluations").json()
    assert found["status"] == "finished"
    assert found["measures"]["cost_per_claim"] == pytest.approx(0.004)
    detail = api.get(f"/api/claims/{ids[0]}").json()
    assert detail["claim"]["status"] == "awaiting_sign_off"
    assert not any(saver.storage.values())
    assert api.get("/api/claims").json() == before
