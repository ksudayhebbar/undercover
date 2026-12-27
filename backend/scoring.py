"""Scores an evaluation against the handlers' decisions, with our team's measures."""

from typing import Any

WRONGFUL_DECLINE = 1500.0
NEEDLESS_REFERRAL = 50.0

Answer = dict[str, Any]


def mistake_cost(answer: Answer, expected: Answer) -> float:
    """Return what the agent's answer costs UnderCover, against the handler's."""
    if answer["decision"] == expected["decision"]:
        return abs(answer["payout"] - expected["payout"])
    if answer["decision"] == "decline":
        return WRONGFUL_DECLINE
    if answer["decision"] == "approve":
        return answer["payout"]
    return NEEDLESS_REFERRAL


def score(claim: Answer, expected: Answer) -> dict[str, Any]:
    """Score one claim. A claim the agent didn't decide counts as a referral."""
    answer = {
        "decision": claim["decision"] or "refer",
        "payout": claim["payout"] or 0.0,
    }
    decision_right = answer["decision"] == expected["decision"]
    payout_right = abs(answer["payout"] - expected["payout"]) <= 1
    return {
        "decision_right": decision_right,
        "right": decision_right and payout_right,
        "referred": answer["decision"] == "refer",
        "mistake_cost": mistake_cost(answer, expected),
    }


def measures(claims: list[dict[str, Any]]) -> dict[str, Any]:
    """Return the measures for a whole evaluation, from its scored claims. The grade is
    the average of the claims the judge graded, or None if there are none."""

    def mean(name: str) -> float:
        return sum(claim[name] for claim in claims) / len(claims)

    graded = [claim["grade"]["score"] for claim in claims if claim["grade"]]
    return {
        "decision_accuracy": mean("decision_right"),
        "accuracy": mean("right"),
        "grade": average_of(graded),
        "cost_of_mistakes": sum(claim["mistake_cost"] for claim in claims),
        "straight_through": 1 - mean("referred"),
        "cost_per_claim": mean("cost"),
        "seconds_per_claim": mean("seconds"),
    }


def average_of(values: list[Any]) -> float | None:
    """Average the values there are, or return None when there are none."""
    found = [value for value in values if value is not None]
    return sum(found) / len(found) if found else None


def average(runs: list[dict[str, Any]]) -> dict[str, Any]:
    """Average the measures of several evaluations, with how many there were."""
    return {
        "runs": len(runs),
        **{name: average_of([run[name] for run in runs]) for name in runs[0]},
    }
