"""The claim agent's tools: thin layers over the app's and the context layer's, on
either route. They fill in the claim, its policy and its customer, so the model can only
act on its own claim."""

import json
import os
from dataclasses import dataclass
from typing import Any, Literal, Protocol

from langchain_core.tools import BaseTool, tool
from pydantic import BaseModel, Field

from agent.direct import Direct
from agent.gateway import Gateway

APP = "undercover-app"
CONTEXT = "undercover-context"
Document = Literal["policy_wording", "claims_manual"]
Benefit = Literal[
    "trip_cancellation",
    "trip_interruption",
    "trip_delay",
    "baggage_delay",
    "baggage",
    "passport",
    "emergency_medical",
]


class Line(BaseModel):
    """One covered item or expense on a claim."""

    description: str = Field(description="What the item or expense is")
    amount: float = Field(
        description="The total claimed for the line in US dollars, before any limits. "
        "For several items, the total for all of them"
    )
    quantity: int = Field(
        default=1,
        ge=1,
        description="How many separate items the line holds, such as 3 for three "
        "shirts. A pair or a set is one item",
    )
    kind: Literal[
        "item", "electronics", "cash", "expense", "hotel", "meals_without_receipts"
    ] = Field(
        description="item: a belonging, or a pair or set that counts as one item. "
        "electronics: only a phone, tablet, laptop, camera or its lens, e-reader or "
        "smartwatch; any other device is an item. "
        "cash: cash that was lost or stolen. "
        "expense: any other cost with a receipt, such as a medical bill, a meal, a "
        "taxi, a fee or a prepaid trip cost. "
        "hotel: a hotel during a trip delay. "
        "meals_without_receipts: meals during a trip delay with no receipts."
    )
    nights: int = Field(default=0, description="For a hotel, the number of nights")
    hours: float = Field(
        default=0,
        description="For meals without receipts, the length of the delay in hours",
    )


class Route(Protocol):
    """A way to the app's and the context layer's operations."""

    def name(self, target: str, operation: str) -> str:
        """Return an operation's name on this route."""
        ...

    def call(self, target: str, operation: str, inputs: dict[str, Any]) -> Any:
        """Call an operation and return its answer, raising when it is refused."""
        ...


def find_route() -> Route:
    """Return the route through the Gateway when it is set, or else straight there."""
    url = os.getenv("UNDERCOVER_GATEWAY_URL")
    return Gateway(url) if url else Direct()


@dataclass(frozen=True)
class Job:
    """A claim to work: its thread, whose it is, the version of the configuration that
    works it, and the run and round it is part of."""

    claim_id: str
    thread_id: str
    policy_id: str
    customer_id: str
    version: int
    run_id: int | None = None
    round_id: int | None = None
    evaluation: bool = False


def claim_text(found: dict[str, Any]) -> str:
    """Return what the model and the security check read of a claim."""
    shown = {key: value for key, value in found["claim"].items() if key != "status"}
    return json.dumps(shown, indent=2)


def app_tools(job: Job, route: Route) -> list[BaseTool]:
    """Return the tools over the app's operations, for one claim."""
    claim = {"claim_id": job.claim_id}

    @tool
    def get_claim() -> str:
        """Get the claim: the customer's story, the items claimed and the documents."""
        return claim_text(route.call(APP, "get_claim", claim))

    @tool
    def get_policy() -> str:
        """Get the customer's policy, with its plan's limits and any add-ons."""
        inputs = {"policy_id": job.policy_id}
        return json.dumps(route.call(APP, "get_policy", inputs))

    @tool
    def get_claim_history() -> str:
        """Get the customer's earlier claims, with the date and outcome of each."""
        inputs = {"customer_id": job.customer_id}
        return json.dumps(route.call(APP, "get_claim_history", inputs))

    @tool(parse_docstring=True)
    def calculate_payout(
        benefit: Benefit, lines: list[Line], paid_by_others: float = 0.0
    ) -> str:
        """Work out the payout on an approved claim with UnderCover's payout rules.

        Args:
            benefit: The benefit the claim is paid under
            lines: The covered items and expenses, one for each line of the claim, with
                any excluded ones left out. A pair or a set counts as one item
            paid_by_others: Anything a carrier, hotel or other party has paid or
                refunded for the same loss
        """
        loss = {
            "benefit": benefit,
            "lines": [line.model_dump() for line in lines],
            "paid_by_others": paid_by_others,
        }
        return json.dumps(route.call(APP, "calculate_payout", claim | loss))

    @tool(response_format="content_and_artifact")
    def record_decision(
        decision: Literal["approve", "decline", "refer"],
        payout: float,
        section: str,
        reason: str,
    ) -> tuple[str, dict[str, Any]]:
        """Record the decision on the claim: the payout calculate_payout gave (0 unless
        approved), the section relied on and a reason of two or three sentences."""
        made = {
            "decision": decision,
            "payout": payout,
            "section": section,
            "reason": reason,
            "decided_by": f"UnderCover Agent, configuration version {job.version}",
        }
        status = route.call(APP, "record_decision", claim | made)["status"]
        return f"Done: {status}", {"payout": round(payout, 2), "status": status}

    return [get_claim, get_policy, get_claim_history, calculate_payout, record_decision]


def context_tools(route: Route) -> list[BaseTool]:
    """Return the tools over the context layer, the business's own knowledge."""

    def look_up(operation: str, **inputs: Any) -> str:
        return json.dumps(route.call(CONTEXT, operation, inputs))

    @tool
    def lookup_term(term: str) -> str:
        """Look up what a term means in the policy wording, such as "unattended"."""
        return look_up("lookup_term", term=term)

    @tool
    def describe_fields(record: Literal["claim", "policy", "previous_claim"]) -> str:
        """Look up what each field means in a claim, a policy or a previous claim."""
        return look_up("describe_fields", record=record)

    @tool
    def get_plan(plan: Literal["economy", "premium", "first"]) -> str:
        """Get a plan's limits, waiting periods and deductible, with the add-ons."""
        return look_up("get_plan", plan=plan)

    @tool
    def get_claim_rules() -> str:
        """Get the claim rules: the filing window, the pre-existing look-back, repeat
        claims and meals without receipts."""
        return look_up("get_claim_rules")

    @tool
    def search_reference_data(query: str) -> str:
        """Search outside facts on storms, strikes, places and product prices. A fact is
        found when it has every word of the query, so use one or two words."""
        return look_up("search_reference_data", query=query)

    @tool
    def search_documents(query: str) -> str:
        """Search the policy wording and the claims manual for sections on a topic."""
        return look_up("search_documents", query=query)

    @tool
    def read_section(document: Document, number: int) -> str:
        """Read one numbered section of the policy wording or the claims manual."""
        return look_up("read_section", document=document, number=number)

    return [
        lookup_term,
        describe_fields,
        get_plan,
        get_claim_rules,
        search_reference_data,
        search_documents,
        read_section,
    ]


def make_tools(job: Job, route: Route) -> list[BaseTool]:
    """Return the claim agent's tools for one claim."""
    return [*app_tools(job, route), *context_tools(route)]
