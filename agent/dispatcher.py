"""The dispatcher: a graph with no model that hands a run's claims to claim agents."""

import operator
from contextvars import Context
from typing import Annotated, NotRequired, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.runtime import Runtime
from langgraph.types import RetryPolicy, Send

from agent import harness
from agent.main import call, stopped_runs

RETRY_WAIT = 5.0
MAX_ATTEMPTS = 4


class Dispatch(TypedDict):
    """What the dispatcher keeps for one run."""

    run_id: int
    claims: NotRequired[list[str]]
    results: Annotated[list[str], operator.add]


class Work(TypedDict):
    """One claim for a claim agent, and the run it is in."""

    run_id: int
    claim_id: str


def list_claims(state: Dispatch) -> dict[str, list[str]]:
    """List the claims to work in this run."""
    return {"claims": call("GET", f"/api/runs/{state['run_id']}/claims")}


def fan_out(state: Dispatch) -> list[Send]:
    """Send each claim to a claim agent."""
    return [
        Send("work_claim", {"run_id": state["run_id"], "claim_id": claim_id})
        for claim_id in state.get("claims", [])
    ]


def build_dispatcher(
    make_model: harness.ModelFactory,
) -> CompiledStateGraph[Dispatch, None, Dispatch, Dispatch]:
    """Build the graph that works a run."""

    def work_claim(state: Work, runtime: Runtime[None]) -> dict[str, list[str]]:
        """Hand a claim to a claim agent. An error leaves the claim where it is for the
        next dispatch, so it never stops this one."""
        claim_id, info = state["claim_id"], runtime.execution_info
        if state["run_id"] in stopped_runs:
            return {"results": [f"{claim_id}: left, because the run was stopped"]}
        try:
            # Its own context, or LangGraph would save the claim as part of this graph
            result = Context().run(
                harness.work_claim, claim_id, state["run_id"], make_model
            )
        except Exception as error:
            waitable = isinstance(error, harness.WAITABLE)
            if waitable and info and info.node_attempt < MAX_ATTEMPTS:
                raise
            result = f"{claim_id}: left as it is ({error!r})"
        print(result, flush=True)
        return {"results": [result]}

    builder = StateGraph(Dispatch)
    builder.add_node("list_claims", list_claims)
    builder.add_node(
        "work_claim",
        work_claim,
        input_schema=Work,
        retry_policy=RetryPolicy(
            initial_interval=RETRY_WAIT,
            max_attempts=MAX_ATTEMPTS,
            retry_on=harness.WAITABLE,
        ),
    )
    builder.add_edge(START, "list_claims")
    builder.add_conditional_edges("list_claims", fan_out, ["work_claim"])
    builder.add_edge("work_claim", END)
    return builder.compile()


def work_run(run_id: int, agents: int, make_model: harness.ModelFactory) -> str:
    """Work a run's claims with up to N claim agents at once, then finish the run and
    return how it ended."""
    dispatcher = build_dispatcher(make_model)
    dispatcher.invoke({"run_id": run_id, "results": []}, {"max_concurrency": agents})
    return call("POST", f"/api/runs/{run_id}/finish")["status"]
