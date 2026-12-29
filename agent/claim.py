"""The claim agent: a graph that works one claim and saves its progress."""

import json
import time
from dataclasses import dataclass
from typing import Annotated, Any, Literal, NotRequired, TypedDict

import httpx
from langchain_core.exceptions import ModelRateLimitError, ModelTimeoutError
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import (
    AIMessage,
    AnyMessage,
    HumanMessage,
    SystemMessage,
)
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.graph.state import CompiledStateGraph
from langgraph.prebuilt import ToolNode
from langgraph.prebuilt.tool_node import ToolInvocationError
from langgraph.types import Command, RetryPolicy, interrupt
from pydantic import BaseModel, Field

from agent import check
from agent.main import (
    RETRY_DELAY,
    BackendError,
    RoundStopped,
    call,
    check_round,
    refusal,
    request,
    steps,
)
from agent.tracing import tracing

MODEL_CALL_LIMIT = 30
RECURSION_LIMIT = 100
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


@tool(response_format="content_and_artifact")
def record_decision(
    claim_id: str,
    decision: Literal["approve", "decline", "refer"],
    payout: float,
    reason: str,
    policy_section: str,
) -> tuple[str, dict[str, Any] | None]:
    """Record the decision on a claim, with the payout (0 unless approved), a reason
    of two or three sentences and the policy section it rests on."""
    body = {
        "decision": decision,
        "payout": payout,
        "reason": reason,
        "policy_section": policy_section,
    }
    response = request("POST", f"/api/claims/{claim_id}/decision", body)
    if response.is_error:
        return refusal(response), None
    status = response.json()["status"]
    return f"Done: {status}", {"payout": round(payout, 2), "status": status}


TOOLS = [get_claim, list_sections, read_section, calculate_payout, record_decision]


class ClaimState(TypedDict):
    """What the graph keeps for one claim."""

    messages: Annotated[list[AnyMessage], add_messages]
    claim_id: str
    model_calls: int
    payout: float
    status: NotRequired[str]
    approved_by: NotRequired[str]


class TooManyModelCalls(Exception):
    """The agent used up its model calls on a claim."""


@dataclass(frozen=True)
class Job:
    """A claim to work: its thread, any sign-off, and the run and round it is part
    of."""

    claim_id: str
    thread_id: str
    signed_off_by: str | None
    run_id: int | None
    round_id: int | None = None


class Recorder:
    """Records on a claim what the agent did, with its cost and its time since the
    last record. Each stretch of work has its own, so no wait between them counts."""

    def __init__(self, job: Job) -> None:
        self.job = job
        self.last = time.perf_counter()

    def record(self, found: list[dict[str, str]], reply: AIMessage | None) -> None:
        """Record some steps, with the model reply they came from if there was one."""
        now = time.perf_counter()
        usage = (reply.response_metadata.get("token_usage") if reply else None) or {}
        body = {
            "run_id": self.job.run_id,
            "input_tokens": usage.get("prompt_tokens", 0),
            "output_tokens": usage.get("completion_tokens", 0),
            "cost": usage.get("cost") or 0.0,
            "seconds": now - self.last,
            "steps": found,
        }
        call("POST", f"/api/claims/{self.job.claim_id}/work", body)
        self.last = now


# The first two fail the claim, and the dispatcher waits out the others
SETTLED_ELSEWHERE = (
    TooManyModelCalls,
    RoundStopped,
    ModelRateLimitError,
    ModelTimeoutError,
)


def tool_error(error: BackendError | ToolInvocationError) -> str:
    """Tell the model when a tool call failed, so it can carry on."""
    return f"Error: {error}"


def after_check(state: ClaimState) -> str:
    """Hand the claim to the agent, unless the check has referred it."""
    return END if state.get("status") else "agent"


def after_agent(state: ClaimState) -> str:
    """Run the tools the model asked for, or stop."""
    last = state["messages"][-1]
    return "tools" if isinstance(last, AIMessage) and last.tool_calls else END


def after_tools(state: ClaimState) -> str:
    """Carry on until there is a decision, then do what the backend says is next."""
    match state.get("status"):
        case None:
            return "agent"
        case "awaiting_sign_off":
            return "approval"
        case "in_progress":
            return "pay"
        case _:
            return END


def approval(state: ClaimState) -> dict[str, str]:
    """Wait for a handler to sign off the payout."""
    answer = interrupt({"claim_id": state["claim_id"], "payout": state["payout"]})
    return {"approved_by": answer["handler"]}


def build_graph(
    job: Job, llm: BaseChatModel, checkpointer: BaseCheckpointSaver[str]
) -> CompiledStateGraph[ClaimState, None, ClaimState, ClaimState]:
    """Build the graph that works a claim."""
    model_with_tools = llm.bind_tools(TOOLS)
    tool_node = ToolNode(TOOLS, handle_tool_errors=tool_error)
    recorder = Recorder(job)

    def security_check(state: ClaimState) -> dict[str, str]:
        """Refer a claim that tries to instruct us, before the agent's model sees it."""
        check_round(job.round_id)
        path = f"/api/claims/{state['claim_id']}"
        claim = call("GET", path)["claim"]
        del claim["status"]

        def record(content: str, reply: AIMessage) -> None:
            recorder.record([{"kind": "check", "content": content}], reply)

        found = check.screen(claim, record)
        if not found.instructions_found:
            return {}
        referral = {
            "decision": "refer",
            "payout": 0,
            "reason": found.reason,
            "policy_section": "Security check",
        }
        return {"status": call("POST", f"{path}/decision", referral)["status"]}

    def agent(state: ClaimState) -> dict[str, Any]:
        """Call the model with the conversation so far."""
        check_round(job.round_id)
        if state["model_calls"] >= MODEL_CALL_LIMIT:
            raise TooManyModelCalls(f"{MODEL_CALL_LIMIT} model calls and no decision")
        reply = model_with_tools.invoke(state["messages"])
        recorder.record(steps(reply), reply)
        return {"messages": [reply], "model_calls": state["model_calls"] + 1}

    def tools(state: ClaimState) -> dict[str, Any]:
        """Run the tools the model asked for, keeping the decision once it is made."""
        results = tool_node.invoke({"messages": state["messages"]})["messages"]
        recorder.record([step for m in results for step in steps(m)], None)
        decided = next((m.artifact for m in results if m.artifact), {})
        return {"messages": results, **decided}

    def pay(state: ClaimState) -> dict[str, str]:
        """Pay the claim. The backend counts a repeat as done."""
        payout = state["payout"]
        path = f"/api/claims/{state['claim_id']}/payment"
        paid = call("POST", path, {"amount": payout})
        step = {"kind": "tool_result", "content": f"pay: paid ${payout:,.2f}"}
        recorder.record([step], None)
        return {"status": paid["status"]}

    dropped = RetryPolicy(
        initial_interval=RETRY_DELAY,
        max_attempts=3,
        jitter=False,
        retry_on=httpx.TransportError,
    )
    failed = RetryPolicy(
        initial_interval=RETRY_DELAY,
        max_attempts=4,
        jitter=False,
        retry_on=lambda error: not isinstance(error, SETTLED_ELSEWHERE),
    )
    builder = StateGraph(ClaimState)
    builder.add_node("security_check", security_check, retry_policy=dropped)
    builder.add_node("agent", agent, retry_policy=failed)
    builder.add_node("tools", tools, retry_policy=dropped)
    builder.add_node("approval", approval)
    builder.add_node("pay", pay, retry_policy=dropped)

    builder.add_edge(START, "security_check")
    builder.add_conditional_edges("security_check", after_check, ["agent", END])
    builder.add_conditional_edges("agent", after_agent, ["tools", END])
    builder.add_conditional_edges(
        "tools", after_tools, ["agent", "approval", "pay", END]
    )
    builder.add_edge("approval", "pay")
    builder.add_edge("pay", END)
    return builder.compile(checkpointer=checkpointer)


def beginning(claim_id: str, instructions: str) -> ClaimState:
    """Return the state a claim starts from."""
    return {
        "messages": [
            SystemMessage(instructions),
            HumanMessage(f"Please work claim {claim_id}."),
        ],
        "claim_id": claim_id,
        "model_calls": 0,
        "payout": 0.0,
    }


def work(
    job: Job,
    instructions: str,
    llm: BaseChatModel,
    checkpointer: BaseCheckpointSaver[str],
) -> str:
    """Work one claim in progress on its thread until it is decided or waits for a
    sign-off, carrying on from its last saved step if it has one. Return the agent's
    last words."""
    graph = build_graph(job, llm, checkpointer)
    parts = {"run": job.run_id, "round": job.round_id}
    tags = [f"{name}-{id_}" for name, id_ in parts.items() if id_]
    with tracing(job.thread_id) as callbacks:
        config: RunnableConfig = {
            "configurable": {"thread_id": job.thread_id},
            "recursion_limit": RECURSION_LIMIT,
            "callbacks": callbacks,
            "metadata": {"langfuse_tags": tags},
        }
        saved = graph.get_state(config)
        if not saved.created_at:
            step = beginning(job.claim_id, instructions)
        elif saved.interrupts:
            step = Command(resume={"handler": job.signed_off_by})
        else:
            step = None
        result = graph.invoke(step, config, durability="sync")
    return result["messages"][-1].text
