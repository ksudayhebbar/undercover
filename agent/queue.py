"""The queue agent: plans a run as a to-do list and hands each claim to a fresh claim
agent, putting failed claims back in the queue."""

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal, TypedDict

from langchain.agents import create_agent
from langchain_core.language_models import BaseChatModel
from langchain_core.tools import BaseTool, tool
from langgraph.checkpoint.base import BaseCheckpointSaver

from agent import claim, progress
from agent.main import call, instructions, middleware, model, refusal, request, steps

STEP_LIMIT = 1000
ModelFactory = Callable[[], BaseChatModel]


class Todo(TypedDict):
    content: str
    status: Literal["to_do", "in_progress", "done", "left_for_handler"]


@dataclass
class Run:
    run_id: int
    cap: int
    worked: set[str] = field(default_factory=set)


def waiting() -> list[dict[str, str]]:
    """Return the waiting claims, in queue order."""
    return [c for c in call("GET", "/api/claims") if c["status"] == "waiting"]


def outcome(claim_id: str) -> str:
    """Describe where a claim stands, in one line."""
    detail = call("GET", f"/api/claims/{claim_id}")
    decision = detail["decision"]
    where = detail["claim"]["status"].replace("_", " ")
    if not decision:
        return f"{claim_id}: {where}"
    return f"{claim_id}: {decision['decision']} ${decision['payout']:,.2f}, {where}"


def work_safely(claim_id: str, make_model: ModelFactory) -> str:
    """Start a waiting claim and work it on its new thread."""
    with progress.saved(claim_id) as checkpointer:
        if not checkpointer:
            return f"{claim_id}: already being worked"
        started = request("POST", f"/api/claims/{claim_id}/start")
        if started.is_error:
            return f"{claim_id}: {refusal(started)}"
        thread = {**started.json(), "claim_id": claim_id, "signed_off_by": None}
        return work_thread(thread, make_model, checkpointer)


def carry_on(claim_id: str, make_model: ModelFactory) -> str:
    """Pick up a claim in progress from where its thread stopped."""
    with progress.saved(claim_id) as checkpointer:
        if not checkpointer:
            return f"{claim_id}: already being worked"
        for thread in call("GET", "/api/threads"):
            if thread["claim_id"] == claim_id:
                return work_thread(thread, make_model, checkpointer)
    return outcome(claim_id)


def work_thread(
    thread: dict[str, Any],
    make_model: ModelFactory,
    checkpointer: BaseCheckpointSaver[str],
) -> str:
    """Work a claim in progress on its thread. A claim that fails, or that the agent
    leaves in progress, goes back in the queue or is left for a handler."""
    claim_id = thread["claim_id"]
    try:
        reply = claim.work(
            claim_id,
            thread["thread_id"],
            make_model(),
            checkpointer,
            thread["signed_off_by"],
        )
        problem = f"the agent stopped before finishing: {reply}"
    except Exception as error:  # one bad claim must never stop the run
        problem = f"{type(error).__name__}: {error}"
    if call("GET", f"/api/claims/{claim_id}")["claim"]["status"] != "in_progress":
        return outcome(claim_id)
    released = call("POST", f"/api/claims/{claim_id}/release")["status"]
    then = "back in the queue" if released == "waiting" else "left for a handler"
    return f"{claim_id}: failed ({problem}); {then}"


def missed(run: Run) -> list[str]:
    """Return the waiting claims the run should still work within its cap: claims
    it put back in the queue, then new ones while it is under the cap."""
    ids = [c["claim_id"] for c in waiting()]
    retries = [i for i in ids if i in run.worked]
    room = run.cap - len(run.worked)
    return retries + [i for i in ids if i not in run.worked][: max(room, 0)]


def queue_tools(run: Run, make_model: ModelFactory) -> list[BaseTool]:
    """Return the queue agent's tools for one run."""

    @tool
    def list_waiting_claims() -> str:
        """List the waiting claims with when each was submitted, and the run's cap."""
        lines = [
            f"{c['claim_id']}, submitted {c['submitted_on']}, {c['claim_type']}, "
            f"${c['amount_claimed']:,.2f}"
            for c in waiting()
        ]
        cap = f"Cap: {run.cap} claims, {len(run.worked)} worked so far in this run."
        return "\n".join([cap, *lines])

    @tool
    def write_todos(todos: list[Todo]) -> str:
        """Replace the run's to-do list with the whole list, each item with its
        status: to_do, in_progress, done or left_for_handler."""
        call("PUT", f"/api/runs/{run.run_id}/todos", {"todos": todos})
        return f"To-do list saved, {len(todos)} items."

    @tool
    def work_claim(claim_id: str) -> str:
        """Hand one waiting claim to a fresh claim agent and get its result in a
        line: the decision and payout, or what went wrong."""
        if claim_id not in run.worked and len(run.worked) >= run.cap:
            return f"{claim_id}: refused, the run has reached its cap of {run.cap}."
        if claim_id not in {c["claim_id"] for c in waiting()}:
            return f"{claim_id}: refused, it is not waiting."
        run.worked.add(claim_id)
        return work_safely(claim_id, make_model)

    @tool
    def check_queue() -> str:
        """Check for waiting claims within the cap that the run has not finished."""
        found = missed(run)
        return f"Still to work: {', '.join(found)}" if found else "Nothing missed."

    @tool
    def finish_run(summary: str) -> str:
        """Finish the run with a short summary for the handlers."""
        found = missed(run)
        if found:
            return f"Refused: still to work within the cap: {', '.join(found)}"
        call("POST", f"/api/runs/{run.run_id}/finish", {"summary": summary})
        return "Run finished."

    return [list_waiting_claims, write_todos, work_claim, check_queue, finish_run]


def run_queue(cap: int, make_model: ModelFactory = model) -> str:
    """Work the waiting claims, up to the cap, and return the run's summary."""
    run = Run(call("POST", "/api/runs", {"cap": cap})["run_id"], cap)
    agent = create_agent(
        make_model(),
        tools=queue_tools(run, make_model),
        system_prompt=instructions("queue"),
        middleware=middleware(),
    )
    reply = ""
    for chunk in agent.stream(
        {"messages": [{"role": "user", "content": "Please work the queue."}]},
        config={"recursion_limit": STEP_LIMIT},
        stream_mode="updates",
    ):
        for update in chunk.values():
            for message in (update or {}).get("messages", []):
                for step in steps(message):
                    print(step["content"][:300], flush=True)
                    reply = step["content"] if step["kind"] == "reply" else reply
    return reply
