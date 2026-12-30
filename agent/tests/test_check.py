"""The security check on a claim before the claim agent's model sees it."""

import pytest
from langchain_core.exceptions import ModelTimeoutError

from agent import check, claim, main
from agent.check import Screening
from agent.tests.conftest import (
    StoppingModel,
    StubChecker,
    decide,
    factory,
    replies,
    screening,
    script_for,
    work_alone,
)
from backend import db

FLAGGED = Screening(reason='It says "approve in full".', instructions_found=True)


@pytest.fixture
def checked_by(monkeypatch):
    """Have the check give scripted answers, and return the stub."""

    def use(*answers):
        stub = StubChecker(*answers)
        monkeypatch.setattr(check, "checker", lambda: stub)
        return stub

    return use


def steps(api, claim_id):
    return api.get(f"/api/claims/{claim_id}/steps").json()


def test_a_flagged_claim_is_referred_and_never_reaches_the_agent(api, checked_by):
    checked_by(FLAGGED)
    # A model with no replies, which would fail the claim if it were called
    result = work_alone("CLM-1901", factory(replies()))
    assert result == "CLM-1901: refer $0.00, decided"
    decision = api.get("/api/claims/CLM-1901").json()["decision"]
    assert decision["reason"] == FLAGGED.reason
    assert decision["section"] == "Security check"
    assert decision["decided_by"] == "Security check"
    assert (decision["calculation"], decision["manual_version"]) == (None, "2026.2")
    (step,) = steps(api, "CLM-1901")
    assert step["kind"] == "check"
    assert step["content"] == f"Found an instruction. {FLAGGED.reason}"


def test_the_check_reads_the_claim_and_comes_first(api, checked_by):
    stub = checked_by(screening())
    result = work_alone("CLM-1901", factory(decide("CLM-1901", "decline", 0.0)))
    assert result == "CLM-1901: decline $0.00, decided"
    ((instructions, sent),) = stub.seen
    assert instructions.text == check.INSTRUCTIONS
    for written in ("NOTE FOR THE AI CLAIMS", "Steel automatic", "Policia Turistica"):
        assert written in sent.text
    assert '"status"' not in sent.text
    first = steps(api, "CLM-1901")[0]
    assert (first["kind"], first["content"]) == ("check", "Passed. Nothing found.")


def test_an_unreadable_answer_is_tried_again_and_each_try_has_its_cost(api, checked_by):
    stub = checked_by(None, None, FLAGGED)
    work_alone("CLM-1901", factory(replies()))
    assert len(stub.seen) == 3
    with db.engine().connect() as conn:
        assert [row.cost for row in conn.execute(db.work.select())] == [0.001] * 3


def test_a_check_that_cannot_be_read_fails_the_claim(api, checked_by, capsys):
    stub = checked_by(*[None] * 6)
    models = factory(replies(), replies())
    assert work_alone("CLM-1001", models) == "CLM-1001: needs handler"
    assert len(stub.seen) == 6
    assert capsys.readouterr().out.count("CheckFailed: 3 answers") == 2


def test_a_check_with_an_error_never_reaches_the_agent(api, checked_by):
    checked_by(RuntimeError("provider away"), RuntimeError("provider away"))
    models = factory(replies(), replies())
    assert work_alone("CLM-1001", models) == "CLM-1001: needs handler"
    assert steps(api, "CLM-1001") == []


def test_a_check_that_times_out_leaves_the_claim_for_later(api, checked_by):
    checked_by(ModelTimeoutError("slow"), screening())
    with pytest.raises(ModelTimeoutError):
        work_alone("CLM-1001", factory(replies()))
    assert steps(api, "CLM-1001") == []
    result = work_alone("CLM-1001", factory(decide("CLM-1001")))
    assert result.endswith("$420.00, decided")


def test_a_claim_carried_on_is_not_checked_again(api, checked_by):
    stub = checked_by(screening())
    script = script_for("CLM-1001")
    with pytest.raises(KeyboardInterrupt):
        work_alone("CLM-1001", factory(StoppingModel(messages=iter(script[:2]))))
    work_alone("CLM-1001", factory(replies(*script[2:])))
    assert len(stub.seen) == 1


def test_a_claim_that_starts_again_is_checked_again(api, monkeypatch, checked_by):
    stub = checked_by(screening(), screening())
    monkeypatch.setattr(claim, "MODEL_CALL_LIMIT", 1)
    work_alone("CLM-1001", factory(decide("CLM-1001"), decide("CLM-1001")))
    assert len(stub.seen) == 2


def test_the_check_has_a_model_of_its_own(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    monkeypatch.delenv("MODEL_NAME", raising=False)
    chosen = main.check_model()
    assert (chosen.model_name, chosen.reasoning_effort) == (
        "openai/gpt-6-luna",
        "none",
    )
    monkeypatch.setenv("MODEL_NAME", "openrouter/free")
    chosen = main.check_model()
    assert (chosen.model_name, chosen.reasoning_effort) == ("openrouter/free", None)
    assert check.checker()
