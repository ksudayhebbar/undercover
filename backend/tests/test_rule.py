import pytest

from backend import db, scoring

SETTINGS = {"approval_limit": 1000, **db.load("improvement.json")}
OLD = {
    "accuracy": 0.72,
    "grade": 1.6,
    "cost_per_claim": 0.002,
    "seconds_per_claim": 20.0,
}


@pytest.mark.parametrize(
    ("change", "kept", "why"),
    [
        # Accuracy up 0.12, over its noise of 0.1
        ({"accuracy": 0.84}, True, "accuracy improved"),
        # Up 0.1 exactly is no more than the noise
        ({"accuracy": 0.82}, False, "no measure improved"),
        ({"grade": 1.76}, True, "the grade improved"),
        ({"grade": 1.75}, False, "no measure improved"),
        # A fifth cheaper: 0.0016 against 0.002, over the noise of 15%
        ({"cost_per_claim": 0.0016}, True, "the cost per claim improved"),
        ({"cost_per_claim": 0.0018}, False, "no measure improved"),
        ({"seconds_per_claim": 16.0}, True, "the time per claim improved"),
        # Better on one and just inside the tolerance on the rest
        (
            {
                "accuracy": 0.84,
                "grade": 1.45,
                "cost_per_claim": 0.004,
                "seconds_per_claim": 25.0,
            },
            True,
            "accuracy improved",
        ),
        ({"accuracy": 0.84, "grade": 1.44}, False, "the grade got worse"),
        (
            {"accuracy": 0.84, "cost_per_claim": 0.0041},
            False,
            "the cost per claim got worse",
        ),
        (
            {"accuracy": 0.84, "seconds_per_claim": 25.2},
            False,
            "the time per claim got worse",
        ),
        ({"accuracy": 0.61, "grade": 2.0}, False, "accuracy got worse"),
        ({"accuracy": 0.59, "grade": 2.0}, False, "missed the objective on accuracy"),
        ({"accuracy": 0.84, "grade": 0.9}, False, "missed the objective on the grade"),
        ({"accuracy": 0.84, "grade": None}, False, "it has no grade"),
    ],
)
def test_the_rule_on_measures_worked_out_by_hand(change, kept, why):
    found = scoring.keep_or_roll_back({**OLD, **change}, OLD, SETTINGS)
    assert found[0] is kept
    assert why in found[1]


def test_the_rule_works_to_the_settings_it_is_given():
    new = {**OLD, "accuracy": 0.77}
    assert not scoring.keep_or_roll_back(new, OLD, SETTINGS)[0]
    assert scoring.keep_or_roll_back(new, OLD, {**SETTINGS, "noise.accuracy": 0.04})[0]


def test_a_version_is_judged_without_an_old_grade():
    old = {**OLD, "grade": None}
    assert scoring.keep_or_roll_back({**OLD, "accuracy": 0.84}, old, SETTINGS)[0]
