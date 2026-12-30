"""The claim agent: a graph that works one claim and saves its progress."""

import time
from typing import Annotated, Any, NotRequired, TypedDict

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
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.graph.state import CompiledStateGraph
from langgraph.prebuilt import ToolNode
from langgraph.prebuilt.tool_node import ToolInvocationError
from langgraph.types import RetryPolicy

from agent import check
from agent.main import (
    RETRY_DELAY,
    BackendError,
    Refused,
    RefusedByGateway,
    RoundStopped,
    call,
    check_round,
    steps,
)
from agent.tools import (
    APP,
    Job,
    Route,
    app_tools,
    claim_text,
    document_tools,
    find_route,
)
from agent.tracing import tracing

MODEL_CALL_LIMIT = 30
RECURSION_LIMIT = 100


class ClaimState(TypedDict):
    """What the graph keeps for one claim."""

    messages: Annotated[list[AnyMessage], add_messages]
    claim_id: str
    model_calls: int
    payout: float
    status: NotRequired[str]


class TooManyModelCalls(Exception):
    """The agent used up its model calls on a claim."""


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


def tool_error(error: Refused | BackendError | ToolInvocationError) -> str:
    """Tell the model when a tool call was refused, so it can carry on."""
    return str(error)


def after_check(state: ClaimState) -> str:
    """Hand the claim to the agent, unless the check has referred it."""
    return END if state.get("status") else "agent"


def after_agent(state: ClaimState) -> str:
    """Run the tools the model asked for, or stop."""
    last = state["messages"][-1]
    return "tools" if isinstance(last, AIMessage) and last.tool_calls else END


def after_tools(state: ClaimState) -> str:
    """Carry on until there is a decision, then pay what needs no sign-off. The backend
    pays the rest when a handler signs off."""
    match state.get("status"):
        case None:
            return "agent"
        case "in_progress":
            return "pay"
        case _:
            return END


def make_payment(route: Route, claim_id: str, payout: float) -> tuple[str, str]:
    """Pay a claim, and return its status and what happened. A payment the Gateway
    refuses waits for a handler's sign-off."""
    inputs = {"claim_id": claim_id, "amount": payout}
    try:
        paid = route.call(APP, "pay_claim", inputs)
    except RefusedByGateway as refused:
        held = call("POST", f"/api/claims/{claim_id}/hold")
        return held["status"], str(refused)
    return paid["status"], f"paid ${payout:,.2f}"


def retry(attempts: int, on: Any) -> RetryPolicy:
    """Return how often, and on what, a part of the graph is tried again."""
    return RetryPolicy(
        initial_interval=RETRY_DELAY, max_attempts=attempts, jitter=False, retry_on=on
    )


def build_graph(
    job: Job, llm: BaseChatModel, checkpointer: BaseCheckpointSaver[str]
) -> CompiledStateGraph[ClaimState, None, ClaimState, ClaimState]:
    """Build the graph that works a claim."""
    route = find_route()
    claim_tools = [*app_tools(job, route), *document_tools(job)]
    model_with_tools = llm.bind_tools(claim_tools)
    tool_node = ToolNode(claim_tools, handle_tool_errors=tool_error)
    recorder = Recorder(job)

    def security_check(state: ClaimState) -> dict[str, str]:
        """Refer a claim that tries to instruct us, before the agent's model sees it."""
        check_round(job.round_id)
        path = f"/api/claims/{state['claim_id']}"
        claim = claim_text(call("GET", path))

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
        status, result = make_payment(route, state["claim_id"], state["payout"])
        content = f"{route.name(APP, 'pay_claim')}: {result}"
        recorder.record([{"kind": "tool_result", "content": content}], None)
        return {"status": status}

    dropped = retry(3, httpx.TransportError)
    failed = retry(4, lambda error: not isinstance(error, SETTLED_ELSEWHERE))
    builder = StateGraph(ClaimState)
    builder.add_node("security_check", security_check, retry_policy=dropped)
    builder.add_node("agent", agent, retry_policy=failed)
    builder.add_node("tools", tools, retry_policy=dropped)
    builder.add_node("pay", pay, retry_policy=dropped)

    builder.add_edge(START, "security_check")
    builder.add_conditional_edges("security_check", after_check, ["agent", END])
    builder.add_conditional_edges("agent", after_agent, ["tools", END])
    builder.add_conditional_edges("tools", after_tools, ["agent", "pay", END])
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
        started = graph.get_state(config).created_at
        step = None if started else beginning(job.claim_id, instructions)
        result = graph.invoke(step, config, durability="sync")
    return result["messages"][-1].text
