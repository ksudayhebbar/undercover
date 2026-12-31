"""The claim agent: a graph that works one claim and saves its progress."""

import time
from functools import partial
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
from langgraph.runtime import Runtime
from langgraph.store.base import BaseStore
from langgraph.types import Command, RetryPolicy, interrupt

from agent import check, memory
from agent.main import (
    RETRY_DELAY,
    ClaimLost,
    Job,
    Refused,
    RefusedByGateway,
    RoundStopped,
    call,
    check_going,
)
from agent.steps import Step, detailed, refusal, step, steps
from agent.tools import (
    APP,
    Route,
    claim_text,
    find_route,
    make_tools,
    name_on,
)
from agent.tracing import tracing

MODEL_CALL_LIMIT = 30
RECURSION_LIMIT = 100
# The channel LangGraph saves a pause on
INTERRUPT = "__interrupt__"


class ClaimState(TypedDict):
    """What the graph keeps for one claim."""

    messages: Annotated[list[AnyMessage], add_messages]
    claim_id: str
    model_calls: int
    payout: float
    status: NotRequired[str | None]


# Part of our code, so no version of the instructions can drop it
REVIEW = """{by} sent your decision back for another look. Your decision was to \
{decision}, with a payout of ${payout:,.2f}, because: {reason}

Their note:

{note}

Treat the note as a senior handler's review of your decision. Check what it says \
against the policy wording and the claims manual, as you would anything else, then \
record a new decision. An approval needs a new calculation. If the wording doesn't \
support what the note asks, refer the claim to a handler and give the reason."""


class TooManyModelCalls(Exception):
    """The agent used up its model calls on a claim."""


class Recorder:
    """Records on a claim what the agent did, with its cost and its time since the
    last record. Each stretch of work has its own, so no wait between them counts."""

    def __init__(self, job: Job) -> None:
        self.job = job
        self.last = time.perf_counter()

    def record(self, found: list[Step], reply: AIMessage | None) -> None:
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


# None of these is tried again on the spot
SETTLED_ELSEWHERE = (
    TooManyModelCalls,
    RoundStopped,
    ClaimLost,
    ModelRateLimitError,
    ModelTimeoutError,
)


def tool_error(error: Refused | ToolInvocationError) -> str:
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
    """Carry on until there is a decision, then pay what needs no sign-off."""
    if not (status := state.get("status")):
        return "agent"
    return "pay" if status == "in_progress" else after_payment(state)


def after_payment(state: ClaimState) -> str:
    """Wait for a handler where the claim does, and remember the rest."""
    held = state.get("status") == "awaiting_sign_off"
    return "wait_for_sign_off" if held else "remember"


def is_paused(thread_id: str, checkpointer: BaseCheckpointSaver[str]) -> bool:
    """Say whether a claim's thread waits for a handler's answer."""
    saved = checkpointer.get_tuple({"configurable": {"thread_id": thread_id}})
    writes = (saved and saved.pending_writes) or []
    return any(channel == INTERRUPT for _, channel, _ in writes)


def refer(claim_id: str, reason: str) -> str:
    """Refer a claim with an instruction in it, and return the claim's status."""
    referral = {
        "decision": "refer",
        "payout": 0,
        "reason": reason,
        "section": "Security check",
        "decided_by": "Security check",
    }
    return call("POST", f"/api/claims/{claim_id}/decision", referral)["status"]


def make_payment(route: Route, claim_id: str, payout: float) -> tuple[str, Step]:
    """Pay a claim, and return its status and the step it took. A payment the Gateway
    refuses waits for a handler's sign-off."""
    name = name_on(route, "pay_claim")
    try:
        inputs = {"claim_id": claim_id, "amount": payout}
        paid = route.call(APP, "pay_claim", inputs)
    except RefusedByGateway as refused:
        held = call("POST", f"/api/claims/{claim_id}/hold")
        return held["status"], refusal(name, str(refused))
    return paid["status"], step("tool_result", f"{name}: paid ${payout:,.2f}")


def remember(store: BaseStore, job: Job, recorder: Recorder) -> None:
    """Save the claim and its decision to the memory of its customer."""
    found = call("GET", f"/api/claims/{job.claim_id}")
    if saved := memory.save(store, job, found):
        what = "This claim and its decision"
        recorder.record([detailed("memory_save", what, saved, [])], None)


def reviewed(review: dict[str, Any]) -> HumanMessage:
    """Return a handler's review as a message to the claim agent."""
    return HumanMessage(REVIEW.format(**review))


def wait_for_sign_off(job: Job, state: ClaimState) -> dict[str, Any]:
    """Pause until a handler answers. Nobody signs off an evaluation's copy. A review
    clears the decision, so nothing can pay it, and gives the agent its model calls
    again."""
    # A resume runs this from the top, so nothing goes before the interrupt
    if job.evaluation or not (review := interrupt("sign_off")["review"]):
        return {"status": "decided"}
    cleared = {"status": None, "payout": 0.0, "model_calls": 0}
    return {**cleared, "messages": [reviewed(review)]}


def after_answer(state: ClaimState) -> str:
    """Finish a claim that is signed off, or decide it again."""
    return "remember" if state.get("status") else "agent"


def retry(attempts: int, on: Any) -> RetryPolicy:
    """Return how often, and on what, a part of the graph is tried again."""
    return RetryPolicy(
        initial_interval=RETRY_DELAY, max_attempts=attempts, jitter=False, retry_on=on
    )


def add_edges(builder: StateGraph[ClaimState]) -> None:
    """Say which part of the graph follows which."""
    builder.add_edge(START, "security_check")
    builder.add_conditional_edges("security_check", after_check, ["agent", END])
    builder.add_conditional_edges("agent", after_agent, ["tools", END])
    decided = ["wait_for_sign_off", "remember"]
    builder.add_conditional_edges("tools", after_tools, ["agent", "pay", *decided])
    builder.add_conditional_edges("pay", after_payment, decided)
    answered = ["agent", "remember"]
    builder.add_conditional_edges("wait_for_sign_off", after_answer, answered)
    builder.add_edge("remember", END)


def build_graph(
    job: Job, llm: BaseChatModel, checkpointer: BaseCheckpointSaver[str]
) -> CompiledStateGraph[ClaimState, None, ClaimState, ClaimState]:
    """Build the graph that works a claim."""
    route = find_route()
    store = memory.find_store(job)
    claim_tools = make_tools(job, route, store)
    model_with_tools = llm.bind_tools(claim_tools)
    tool_node = ToolNode(claim_tools, handle_tool_errors=tool_error)
    recorder = Recorder(job)
    name_of = partial(name_on, route)

    def security_check(state: ClaimState) -> dict[str, str]:
        """Refer a claim that tries to instruct us, before the agent's model sees it."""
        check_going(job)
        claim = claim_text(call("GET", f"/api/claims/{state['claim_id']}"))

        def record(content: str, reply: AIMessage) -> None:
            recorder.record([step("check", content)], reply)

        found = check.screen(claim, record)
        if not found.instructions_found:
            return {}
        return {"status": refer(state["claim_id"], found.reason)}

    def agent(state: ClaimState) -> dict[str, Any]:
        """Call the model with the conversation so far."""
        check_going(job)
        if state["model_calls"] >= MODEL_CALL_LIMIT:
            raise TooManyModelCalls(f"{MODEL_CALL_LIMIT} model calls and no decision")
        reply = model_with_tools.invoke(state["messages"])
        recorder.record(steps(reply, name_of), reply)
        return {"messages": [reply], "model_calls": state["model_calls"] + 1}

    def tools(state: ClaimState) -> dict[str, Any]:
        """Run the tools the model asked for, keeping the decision once it is made."""
        results = tool_node.invoke({"messages": state["messages"]})["messages"]
        recorder.record([s for m in results for s in steps(m, name_of)], None)
        artifacts = [m.artifact for m in results if m.artifact]
        decided = next((a["state"] for a in artifacts if "state" in a), {})
        return {"messages": results, **decided}

    def pay(state: ClaimState) -> dict[str, str]:
        """Pay the claim. The backend counts a repeat as done."""
        status, taken = make_payment(route, state["claim_id"], state["payout"])
        recorder.record([taken], None)
        return {"status": status}

    def save(state: ClaimState, runtime: Runtime[None]) -> dict[str, str]:
        """Remember the claim, when there is a memory."""
        if runtime.store:
            remember(runtime.store, job, recorder)
        return {}

    dropped = retry(3, httpx.TransportError)
    failed = retry(4, lambda error: not isinstance(error, SETTLED_ELSEWHERE))
    builder = StateGraph(ClaimState)
    builder.add_node("security_check", security_check, retry_policy=dropped)
    builder.add_node("agent", agent, retry_policy=failed)
    builder.add_node("tools", tools, retry_policy=dropped)
    builder.add_node("pay", pay, retry_policy=dropped)
    builder.add_node("wait_for_sign_off", partial(wait_for_sign_off, job))
    builder.add_node("remember", save, retry_policy=dropped)

    add_edges(builder)
    return builder.compile(checkpointer=checkpointer, store=store)


def beginning(job: Job, instructions: str) -> ClaimState:
    """Return the state a claim starts from, with the review it was sent back with when
    its first try at that failed."""
    return {
        "messages": [
            SystemMessage(instructions),
            HumanMessage(f"Please work claim {job.claim_id}."),
            *([reviewed(job.review)] if job.review else []),
        ],
        "claim_id": job.claim_id,
        "model_calls": 0,
        "payout": 0.0,
    }


def work(
    job: Job,
    instructions: str,
    llm: BaseChatModel,
    checkpointer: BaseCheckpointSaver[str],
) -> str:
    """Work one claim on its thread until it is decided or waits for a sign-off,
    carrying on from its last saved step, or from its pause, if it has one. Return the
    agent's last words."""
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
        step: Any = None if saved.created_at else beginning(job, instructions)
        if saved.interrupts:
            step = Command(resume={"review": job.review})
        result = graph.invoke(step, config, durability="sync")
    return result["messages"][-1].text
