"""The claim agent: works one claim from a clean start."""

import json
from typing import Literal

from langchain.agents import create_agent
from langchain_core.language_models import BaseChatModel
from langchain_core.tools import tool

from agent.main import attempt, call, instructions, middleware, refusal, request, steps

STEP_LIMIT = 40
Document = Literal["wording", "manual"]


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


TOOLS = [get_claim, list_sections, read_section, record_decision, pay_claim]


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
    for chunk in agent.stream(
        {"messages": [{"role": "user", "content": f"Please work claim {claim_id}."}]},
        config={
            "configurable": {"thread_id": thread_id},
            "recursion_limit": STEP_LIMIT,
        },
        stream_mode="updates",
    ):
        for update in chunk.values():
            for message in (update or {}).get("messages", []):
                for step in steps(message):
                    call("POST", f"/api/claims/{claim_id}/steps", step)
                    reply = step["content"] if step["kind"] == "reply" else reply
    return reply
