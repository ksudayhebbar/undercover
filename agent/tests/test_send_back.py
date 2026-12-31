"""A decision a senior handler sends back, and the agent deciding again."""

from threading import Barrier, Thread

import pytest
from langchain_core.messages import HumanMessage

from agent import claim, dispatcher, entrypoint, harness, memory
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
from agent.tests.test_memory import StandInMemory

NOTE = "The airline already paid $350. Please take it off."
CLAIM = "/api/claims/CLM-1003"


@pytest.fixture
def paused(api):
    """A claim over the limit, waiting for its sign-off."""
    work_alone("CLM-1003", factory(decide("CLM-1003", payout=3750.0)))
    return api


def send_back(api, note=NOTE):
    sent = api.post(f"{CLAIM}/send-back", json={"note": note})
    assert sent.json()["status"] == "sent_back"


def resume(*script):
    return harness.resume("CLM-1003", factory(replies(*script)))()


def messages(saver):
    (thread,) = [t for t in saver.storage if t.startswith("CLM-1003")]
    config = {"configurable": {"thread_id": thread}}
    return saver.get(config)["channel_values"]["messages"]


def test_the_agent_decides_again_and_the_new_payout_is_paid(paused, saver):
    send_back(paused)
    result = resume(*script_for("CLM-1003", payout=900.0)[1:])
    assert result == "CLM-1003: approve $900.00, decided"
    found = paused.get(CLAIM).json()
    assert found["payment"]["amount"] == 900
    (sent,) = found["sent_back"]
    assert (sent["payout"], sent["note"]) == (3750, NOTE)
    (review,) = [m.text for m in messages(saver)[2:] if isinstance(m, HumanMessage)]
    assert review.startswith("Dana Whitfield sent your decision back")
    for part in ("$3,750.00", NOTE, "senior handler's review", "policy wording"):
        assert part in review
    steps = paused.get(f"{CLAIM}/steps").json()
    assert ("sent_back", f"Dana Whitfield: {NOTE}") in [
        (s["kind"], s["content"]) for s in steps
    ]


def test_a_new_payout_over_the_limit_waits_and_can_be_sent_back_again(paused):
    for payout in (3400.0, 3300.0):
        send_back(paused)
        result = resume(*script_for("CLM-1003", payout=payout)[1:])
        assert result == f"CLM-1003: approve ${payout:,.2f}, awaiting sign off"
    found = paused.get(CLAIM).json()
    assert [sent["payout"] for sent in found["sent_back"]] == [3400, 3750]
    assert found["payment"] is None
    paused.post(f"{CLAIM}/sign-off")
    assert resume() == "CLM-1003: approve $3,300.00, decided"
    assert paused.get(CLAIM).json()["payment"]["amount"] == 3300


def test_a_new_decision_needs_a_new_calculation(paused):
    send_back(paused)
    script = script_for("CLM-1003", payout=3750.0)
    resume(script[-1], *script_for("CLM-1003", payout=3750.0)[1:])
    refused = [
        s["content"]
        for s in paused.get(f"{CLAIM}/steps").json()
        if s["kind"] == "refusal"
    ]
    assert len(refused) == 1
    assert "an approval needs its calculation" in refused[0]


def test_the_agent_has_all_its_model_calls_again(paused, monkeypatch):
    monkeypatch.setattr(claim, "MODEL_CALL_LIMIT", 4)
    send_back(paused)
    result = resume(*script_for("CLM-1003", "refer", 0.0))
    assert result == "CLM-1003: refer $0.00, decided"


def test_the_next_dispatch_works_a_send_back_nobody_received(paused):
    send_back(paused)
    run_id = paused.post("/api/dispatches", json={"agents": 3}).json()["run_id"]
    assert "CLM-1003" in paused.get(f"/api/runs/{run_id}/claims").json()
    models = swarm(n1003=[None] * 4 + script_for("CLM-1003", "decline", 0.0))
    dispatcher.work_run(run_id, 3, models)
    found = paused.get(CLAIM).json()
    assert found["decision"]["decision"] == "decline"
    assert len(found["sent_back"]) == 1


def test_a_dispatch_leaves_a_claim_being_resumed_alone(paused):
    send_back(paused)
    work = harness.resume(
        "CLM-1003", factory(replies(*script_for("CLM-1003", "refer", 0.0)))
    )
    run_id = paused.post("/api/dispatches", json={"agents": 3}).json()["run_id"]
    assert "CLM-1003" not in paused.get(f"/api/runs/{run_id}/claims").json()
    assert harness.work_claim("CLM-1003", run_id, factory()).endswith("being worked")
    assert work() == "CLM-1003: refer $0.00, decided"


def test_a_resume_cut_off_before_it_began_is_carried_on(paused):
    send_back(paused)
    stopped = factory(StoppingModel(messages=iter([])))
    with pytest.raises(KeyboardInterrupt):
        harness.resume("CLM-1003", stopped)()
    assert paused.get(CLAIM).json()["claim"]["status"] == "in_progress"
    result = work_alone(
        "CLM-1003", factory(replies(*script_for("CLM-1003", "refer", 0.0)))
    )
    assert result == "CLM-1003: refer $0.00, decided"


def test_only_one_of_two_takes_a_sent_back_claim(paused):
    send_back(paused)
    together, took = Barrier(2), []

    def ask():
        together.wait()
        try:
            took.append(harness.resume("CLM-1003", factory()))
        except harness.CannotResume as error:
            took.append(str(error))

    threads = [Thread(target=ask) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    refused = [found for found in took if isinstance(found, str)]
    assert len(refused) == 1
    assert "being worked" in refused[0] or "isn't paused" in refused[0]


def test_a_failure_keeps_the_note_for_a_second_try(paused, saver):
    send_back(paused)
    broken = BrokenModel(messages=iter([]))
    again = replies(*script_for("CLM-1003", "refer", 0.0))
    result = harness.resume("CLM-1003", factory(broken, again))()
    assert result == "CLM-1003: refer $0.00, decided"
    threads = [t for t in saver.storage if t.startswith("CLM-1003")]
    assert len(threads) == 2
    config = {"configurable": {"thread_id": threads[-1]}}
    assert NOTE in saver.get(config)["channel_values"]["messages"][2].text


def test_a_second_failure_leaves_it_for_a_handler(paused):
    send_back(paused)
    models = factory(*(BrokenModel(messages=iter([])) for _ in range(2)))
    assert harness.resume("CLM-1003", models)() == "CLM-1003: needs handler"


def test_only_the_last_decision_is_remembered(api, monkeypatch):
    store = StandInMemory()
    monkeypatch.setenv("UNDERCOVER_MEMORY_ID", "undercover_memory-test")
    monkeypatch.setattr(memory, "open_store", lambda _: store)
    work_alone("CLM-1003", factory(decide("CLM-1003", payout=3750.0)))
    send_back(api)
    resume(*script_for("CLM-1003", payout=900.0)[1:])
    _, (_, decision) = store.events
    assert "payout $900.00" in decision.text


def test_the_agent_refuses_a_claim_already_taken(paused, agent, monkeypatch):
    send_back(paused)
    monkeypatch.setattr(entrypoint, "in_background", lambda work: None)
    assert agent.ask("resume_claim", claim_id="CLM-1003") == {"accepted": True}
    refused = agent.ask("resume_claim", claim_id="CLM-1003")
    assert "already being worked" in refused["refused"]
