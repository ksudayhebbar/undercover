"""The claim agent: works one claim from a clean start."""

import json
from typing import Literal

from langchain.agents import create_agent
from langchain_core.language_models import BaseChatModel
from langchain_core.tools import tool
from pydantic import BaseModel, Field

from agent.main import attempt, call, instructions, middleware, refusal, request, steps
from agent.tracing import tracing

STEP_LIMIT = 40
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


@tool
def get_claim(claim_id: str) -> str:
    """Get a claim in full, with the policy, plan, add-ons and customer history."""
    return json.dumps(call("GET", f"/api/claims/{claim_id}"))


@tool
def list_sections(document: Document) -> str:
    """List the numbered sections of the policy wording or the claims manual."""
    found = call("GET", f"/api/documents/{document}/sections")
    return "\n".join(f"{s['section']}. {s['title']}" for s in found)


@tool
def read_section(claim_id: str, document: Document, section: str) -> str:
    """Read one numbered section, such as "9", of the policy wording or the claims
    manual for a claim."""
    body = {"document": document, "section": section}
    response = request("POST", f"/api/claims/{claim_id}/reads", body)
    if response.is_error:
        return refusal(response)
    found = response.json()
    return f"{found['section']}. {found['title']}\n\n{found['text']}"


@tool(parse_docstring=True)
def calculate_payout(
    claim_id: str, benefit: Benefit, lines: list[Line], paid_by_others: float = 0.0
) -> str:
    """Work out the payout on an approved claim with UnderCover's payout rules.

    Args:
        claim_id: The claim's id
        benefit: The benefit the claim is paid under
        lines: The covered items and expenses, one for each line of the claim, with
            any excluded ones left out. A pair or a set counts as one item
        paid_by_others: Anything a carrier, hotel or other party has paid or refunded
            for the same loss
    """
    body = {
        "benefit": benefit,
        "lines": [line.model_dump() for line in lines],
        "paid_by_others": paid_by_others,
    }
    return json.dumps(call("POST", f"/api/claims/{claim_id}/payout", body))


@tool
def record_decision(
    claim_id: str,
    decision: Literal["approve", "decline", "refer"],
    payout: float,
    reason: str,
    policy_section: str,
) -> str:
    """Record the decision on a claim, with the payout (0 unless approved), a reason
    of two or three sentences and the policy section it rests on."""
    body = {
        "decision": decision,
        "payout": payout,
        "reason": reason,
        "policy_section": policy_section,
    }
    return attempt("POST", f"/api/claims/{claim_id}/decision", body)


@tool
def pay_claim(claim_id: str, amount: float) -> str:
    """Pay the approved payout on a claim."""
    return attempt("POST", f"/api/claims/{claim_id}/payment", {"amount": amount})


TOOLS = [get_claim, list_sections, read_section, calculate_payout]
TOOLS += [record_decision, pay_claim]


def work(claim_id: str, thread_id: str, llm: BaseChatModel) -> str:
    """Work one claim already in progress, recording each step on it, and return
    the agent's final reply."""
    agent = create_agent(
        llm,
        tools=TOOLS,
        system_prompt=instructions("claim"),
        middleware=middleware(),
    )
    reply = ""
    with tracing(thread_id) as callbacks:
        for chunk in agent.stream(
            {
                "messages": [
                    {"role": "user", "content": f"Please work claim {claim_id}."}
                ]
            },
            config={
                "configurable": {"thread_id": thread_id},
                "recursion_limit": STEP_LIMIT,
                "callbacks": callbacks,
            },
            stream_mode="updates",
        ):
            for update in chunk.values():
                for message in (update or {}).get("messages", []):
                    for step in steps(message):
                        call("POST", f"/api/claims/{claim_id}/steps", step)
                        reply = step["content"] if step["kind"] == "reply" else reply
    return reply
