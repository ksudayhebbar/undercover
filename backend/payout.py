"""UnderCover's payout rules for an approved claim.

The rules come from section 10 of the policy wording, the plans that seeding
loads from context/plans.yaml, and sections 6, 7 and 10 of the claims manual.
"""

from dataclasses import dataclass
from math import ceil, inf
from typing import Any, Literal, TypedDict

from pydantic import BaseModel, Field
from sqlalchemy import Connection, select

from backend import db

MEALS_PER_TRAVELER_PER_DAY = db.load("company.json")["meal_allowance_without_receipts"][
    "amount"
]
CASH_LIMIT = 100.0
HOTEL_NIGHT_LIMIT = 350.0

BENEFIT_MAXIMUM = {
    "trip_cancellation": "trip_cancellation_max",
    "trip_interruption": "trip_cancellation_max",
    "trip_delay": "trip_delay_max",
    "baggage_delay": "baggage_delay_max",
    "baggage": "baggage_max",
    "passport": "passport_max",
    "emergency_medical": "emergency_medical_max",
}


class Line(BaseModel):
    description: str
    amount: float = Field(ge=0)
    quantity: int = Field(ge=1)
    kind: Literal[
        "item", "electronics", "cash", "expense", "hotel", "meals_without_receipts"
    ]
    nights: int = Field(ge=0)
    hours: float = Field(ge=0)


class Loss(BaseModel):
    benefit: Literal[
        "trip_cancellation",
        "trip_interruption",
        "trip_delay",
        "baggage_delay",
        "baggage",
        "passport",
        "emergency_medical",
    ]
    lines: list[Line]
    paid_by_others: float = Field(ge=0)


@dataclass(frozen=True)
class Cover:
    """A policy with what its plan and add-ons pay."""

    policy: dict[str, Any]
    plan: dict[str, Any]
    electronics_plus_limit: float
    deductible_benefits: list[str]


def cover_of(conn: Connection, policy_id: str) -> Cover:
    """Return a policy's cover, from the records."""
    kinds = ["plan", "add_on", "payout_rule"]
    query = select(db.records).where(
        db.records.c.kind.in_(kinds)
        | ((db.records.c.kind == "policy") & (db.records.c.id == policy_id))
    )
    found = {(row.kind, row.id): row.data for row in conn.execute(query)}
    policy = found["policy", policy_id]
    electronics_plus = found["add_on", "electronics_plus"]
    return Cover(
        policy=policy,
        plan=found["plan", policy["plan"]],
        electronics_plus_limit=electronics_plus["electronics_per_item_limit"],
        deductible_benefits=found["payout_rule", "deductible_applies_to"],
    )


class Step(TypedDict):
    step: str
    amount: float


class Payout(TypedDict):
    calculation: list[Step]
    payout: float
    needs_sign_off: bool


def step(description: str, amount: float) -> Step:
    """Make one line of the calculation, rounded to the cent."""
    return {"step": description, "amount": round(amount, 2)}


def limit_for(line: Line, cover: Cover) -> float:
    """Return the most UnderCover pays for one line of a claim."""
    plan = cover.plan
    travelers = len(cover.policy["travelers"])
    match line.kind:
        case "item":
            return plan["per_item_limit"] * line.quantity
        case "electronics":
            plus = "electronics_plus" in cover.policy["add_ons"]
            per_item = cover.electronics_plus_limit if plus else plan["per_item_limit"]
            return per_item * line.quantity
        case "hotel":
            return HOTEL_NIGHT_LIMIT * ceil(travelers / 2) * line.nights
        case "meals_without_receipts":
            return MEALS_PER_TRAVELER_PER_DAY * travelers * ceil(line.hours / 24)
        case _:
            return inf


def eligible_amount(line: Line, cover: Cover) -> Step:
    """Return the amount claimed for a line, or its limit if that is lower."""
    limit = limit_for(line, cover)
    if line.amount > limit:
        return step(f"{line.description}, limited to ${limit:,.2f}", limit)
    return step(line.description, line.amount)


def benefit_maximum(cover: Cover, benefit: str) -> float:
    """Return the most the plan pays for a benefit. Trip Cancellation and Interruption
    are also capped at the trip cost."""
    maximum = cover.plan[BENEFIT_MAXIMUM[benefit]]
    if benefit in {"trip_cancellation", "trip_interruption"}:
        return min(maximum, cover.policy["trip"]["trip_cost"])
    return maximum


def work_out_payout(cover: Cover, loss: Loss, approval_limit: float) -> Payout:
    """Work out the payout on an approved claim, following section 10 of the wording."""
    calculation = [
        eligible_amount(line, cover) for line in loss.lines if line.kind != "cash"
    ]
    cash = sum(line.amount for line in loss.lines if line.kind == "cash")
    if cash:
        calculation.append(
            step(f"Cash, up to ${CASH_LIMIT:,.0f} in all", min(cash, CASH_LIMIT))
        )
    total = sum(entry["amount"] for entry in calculation)

    if loss.paid_by_others:
        calculation.append(
            step("Less what others have paid or refunded", -loss.paid_by_others)
        )
        total -= loss.paid_by_others

    if loss.benefit in cover.deductible_benefits and total > 0:
        deductible = min(cover.plan["deductible"], total)
        if deductible:
            calculation.append(step("Less the deductible", -deductible))
            total -= deductible

    maximum = benefit_maximum(cover, loss.benefit)
    if total > maximum:
        calculation.append(
            step(
                f"Less the amount over the maximum of ${maximum:,.0f}", maximum - total
            )
        )
        total = maximum

    if total < 0:
        calculation.append(step("Nothing is left to pay", -total))
        total = 0.0

    payout = round(total, 2)
    return {
        "calculation": calculation,
        "payout": payout,
        "needs_sign_off": payout > approval_limit,
    }
