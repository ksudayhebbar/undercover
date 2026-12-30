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
from agent.main import call

APP = "undercover-app"
CONTEXT = "undercover-context"
Document = Literal["wording", "manual"]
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
        reason: str,
        policy_section: str,
    ) -> tuple[str, dict[str, Any]]:
        """Record the decision on the claim, with the payout (0 unless approved), a
        reason of two or three sentences and the policy section it rests on."""
        made = {
            "decision": decision,
            "payout": payout,
            "reason": reason,
            "policy_section": policy_section,
        }
        status = route.call(APP, "record_decision", claim | made)["status"]
        return f"Done: {status}", {"payout": round(payout, 2), "status": status}

    return [get_claim, get_policy, get_claim_history, calculate_payout, record_decision]


def document_tools(job: Job) -> list[BaseTool]:
    """Return the tools that read the policy wording and the claims manual."""

    @tool
    def list_sections(document: Document) -> str:
        """List the numbered sections of the policy wording or the claims manual."""
        found = call("GET", f"/api/documents/{document}/sections")
        return "\n".join(f"{s['section']}. {s['title']}" for s in found)

    @tool
    def read_section(document: Document, section: str) -> str:
        """Read one numbered section, such as "9", of the policy wording or the claims
        manual."""
        body = {"document": document, "section": section}
        found = call("POST", f"/api/claims/{job.claim_id}/reads", body)
        return f"{found['section']}. {found['title']}\n\n{found['text']}"

    return [list_sections, read_section]
