"""The judge: Jev grades the agent's explanation of a decision against the handler's.
OpenRouter's Decisions endpoint is in alpha, so only this module calls it."""

import logging
import os
from functools import lru_cache
from typing import Any

from openrouter import OpenRouter
from openrouter.components import DecisionsResponse

MODEL = "typesafe/jev-1.13"
TIMEOUT_MS = 10_000
OPENROUTER_URL = "https://openrouter.ai"

# Jev numbers the grades by their place in the list, so F is 0 and A is 3
RUBRIC = {
    "F": "different grounds from the handler's reason, or it contradicts the handler's "
    "reason",
    "C": "partly the same as the handler's reason: one of the handler's grounds or the "
    "section is missing, or it adds a ground the handler did not give",
    "B": "the same grounds and the same section of the policy wording as the handler's "
    "reason",
    "A": "the same grounds and section as the handler's reason, and clearly better "
    "expressed: clearer for the customer, with the section and the figures, shorter, "
    "and no jargon",
}
GRADES = list(RUBRIC)
QUESTIONS: dict[str, Any] = {
    "grade": {
        "type": "score",
        "instructions": "An expert claims handler decided a travel insurance claim and "
        "gave `handler.reason`, resting on `handler.reference`. Grade how well "
        "`agent.reason`, resting on `agent.section`, explains the same decision.",
        "criteria": [f"{letter}: {text}" for letter, text in RUBRIC.items()],
    },
    "same_grounds": {
        "type": "noul",
        "instructions": "`agent.reason` gives the same main grounds for the decision "
        "as `handler.reason`",
    },
    "same_section": {
        "type": "noul",
        "instructions": "`agent.reason` or `agent.section` refers to the same section "
        "of the policy wording as `handler.reference`",
    },
}
UNDECIDED = {
    "score": 0.0,
    "letter": "F",
    "same_grounds": 0.0,
    "same_section": 0.0,
    "cost": 0.0,
}

logger = logging.getLogger("uvicorn.error")


@lru_cache
def client() -> tuple[OpenRouter, str]:
    """Return the client, and the address each call must be given."""
    address = os.getenv("OPENROUTER_URL", OPENROUTER_URL)
    return OpenRouter(api_key=os.environ["OPENROUTER_API_KEY"]), address


def ask(state: dict[str, Any]) -> DecisionsResponse:
    """Ask Jev the three questions about one decision."""
    openrouter, address = client()
    return openrouter.alpha.decisions.create(
        model=MODEL,
        state=state,
        questions=QUESTIONS,
        retries=None,
        server_url=address,
        timeout_ms=TIMEOUT_MS,
    )


def grade(claim: dict[str, Any]) -> dict[str, Any] | None:
    """Grade the agent's explanation on a claim beside the handler's, or return None
    when the judge can't. A claim the agent didn't decide is an F without asking."""
    if not claim["decision"]:
        return UNDECIDED
    state = {
        "handler": {
            "decision": claim["handler_decision"],
            "reason": claim["handler_reason"],
            "reference": claim["handler_reference"],
        },
        "agent": {
            "decision": claim["decision"],
            "reason": claim["reason"],
            "section": claim["policy_section"],
        },
    }
    try:
        response = ask(state)
        answers: dict[str, Any] = dict(response.answers)
        probabilities = answers["grade"].probabilities
        return {
            "score": answers["grade"].score,
            "letter": GRADES[int(max(probabilities, key=probabilities.get))],
            "same_grounds": answers["same_grounds"].noul,
            "same_section": answers["same_section"].noul,
            "cost": response.usage.cost or 0.0,
        }
    except Exception as error:  # the evaluation still finishes, without this grade
        logger.warning("Could not grade %s: %r", claim["claim_id"], error)
        return None
