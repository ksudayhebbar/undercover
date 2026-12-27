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


def measures(claims: list[dict[str, Any]]) -> dict[str, float]:
    """Return the measures for a whole evaluation, from its scored claims."""

    def mean(name: str) -> float:
        return sum(claim[name] for claim in claims) / len(claims)

    return {
        "decision_accuracy": mean("decision_right"),
        "accuracy": mean("right"),
        "cost_of_mistakes": sum(claim["mistake_cost"] for claim in claims),
        "straight_through": 1 - mean("referred"),
        "cost_per_claim": mean("cost"),
        "seconds_per_claim": mean("seconds"),
    }


def average(runs: list[dict[str, Any]]) -> dict[str, Any]:
    """Average the measures of several evaluations, with how many there were."""
    return {
        "runs": len(runs),
        **{name: sum(run[name] for run in runs) / len(runs) for name in runs[0]},
    }
