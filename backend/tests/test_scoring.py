import pytest

from backend import scoring


def claim(decision, payout, expected, expected_payout):
    answer = {"decision": decision, "payout": payout, "cost": 0.02, "seconds": 30.0}
    answer["grade"] = None
    handler = {"decision": expected, "payout": expected_payout}
    return {**answer, **scoring.score(answer, handler)}


@pytest.mark.parametrize(
    ("answer", "right", "cost"),
    [
        (("approve", 100.0, "approve", 100.0), (True, True), 0),
        (("approve", 100.5, "approve", 100.0), (True, True), 0.5),
        (("approve", 150.0, "approve", 100.0), (True, False), 50),
        (("decline", 0.0, "approve", 100.0), (False, False), 1500),
        (("approve", 700.0, "decline", 0.0), (False, False), 700),
        (("approve", 700.0, "refer", 0.0), (False, False), 700),
        (("refer", 0.0, "approve", 100.0), (False, False), 50),
        (("refer", 0.0, "refer", 0.0), (True, True), 0),
        ((None, None, "refer", 0.0), (True, True), 0),
        ((None, None, "decline", 0.0), (False, False), 50),
    ],
)
def test_each_kind_of_mistake(answer, right, cost):
    found = claim(*answer)
    assert (found["decision_right"], found["right"]) == right
    assert found["mistake_cost"] == cost


def test_the_measures_match_ones_worked_out_by_hand():
    claims = [
        claim("approve", 100.0, "approve", 100.0),
        claim("approve", 150.0, "approve", 100.0),
        claim("decline", 0.0, "approve", 100.0),
        claim("approve", 700.0, "decline", 0.0),
        claim(None, None, "decline", 0.0),
    ]
    claims[0] |= {"cost": 0.07, "seconds": 80.0, "grade": {"score": 3.0}}
    claims[1] |= {"grade": {"score": 0.5}}
    assert scoring.measures(claims) == {
        "decision_accuracy": pytest.approx(0.4),
        "accuracy": pytest.approx(0.2),
        "grade": pytest.approx(1.75),
        "cost_of_mistakes": 50 + 1500 + 700 + 50,
        "straight_through": pytest.approx(0.8),
        "cost_per_claim": pytest.approx(0.03),
        "seconds_per_claim": pytest.approx(40),
    }
