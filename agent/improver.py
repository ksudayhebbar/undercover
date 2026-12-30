"""The improver: an agent that follows a recipe to improve the claim agent. It pauses at
each proposal until a handler answers, and the backend decides everything else."""

import json
from contextvars import Context
from typing import Any

from langchain.agents import create_agent
from langchain.agents.middleware import (
    AgentMiddleware,
    AgentState,
    HumanInTheLoopMiddleware,
    ModelCallLimitMiddleware,
)
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import BaseTool, tool
from langgraph.graph.state import CompiledStateGraph
from langgraph.runtime import Runtime
from langgraph.types import Command

from agent import improver_api, progress
from agent.dispatcher import work_run
from agent.harness import ModelFactory
from agent.main import BackendError, check_round
from agent.tracing import tracing

MODEL_CALL_LIMIT = 30
RECURSION_LIMIT = 200
ONE_AT_A_TIME = "Make one proposal at a time"

INSTRUCTIONS = """You improve the configuration of UnderCover's claim agent, an AI \
agent that decides travel insurance claims. The goal is a version our handlers would \
rather have: more accurate, closer to their reasoning, cheaper or faster, and never \
below the business objectives.

The claim agent works from:
- its instructions, which you can change, and which it gets with only the list of the \
documents' sections added
- the context layer: the wording's terms, what each field means, the plans, the claim \
rules, facts from outside, and the policy wording and the claims manual section by \
section, with the tools lookup_term, describe_fields, get_plan, get_claim_rules, \
search_reference_data, search_documents and read_section
- the claim, the customer's policy, and the customer's earlier claims, with the tools \
get_claim, get_policy and get_claim_history
- calculate_payout, which works out a payout by our rules, and record_decision

A good change teaches the claim agent something that holds for claims it hasn't seen. \
The held-out set decides whether a version is kept, so a change never names a claim, a \
customer or the details of one case. Keep what already works in the instructions: the \
claim agent gets your text in place of the current one, so propose it complete.

A handler reads every proposal before it takes effect. When one is rejected, the \
reason says what to do differently. Our code decides whether a version is kept.

Follow your recipe one step at a time. When its last step is done, say in a sentence \
what this round did.

# Your recipe

{recipe}
"""


class RoundWatch(AgentMiddleware):
    """Stops the improver when its round is stopped, and records what each call cost."""

    def __init__(self, round_id: int) -> None:
        super().__init__()
        self.round_id = round_id

    def before_model(self, state: AgentState[Any], runtime: Runtime[Any]) -> None:
        check_round(self.round_id)

    def after_model(self, state: AgentState[Any], runtime: Runtime[Any]) -> None:
        usage = state["messages"][-1].response_metadata.get("token_usage") or {}
        improver_api.record_cost(self.round_id, usage.get("cost") or 0.0)


def work_evaluations(round_id: int, make_model: ModelFactory) -> None:
    """Work the evaluations a round needs. Raises when the backend refuses one."""
    while run_id := (found := improver_api.next_evaluation(round_id))["run_id"]:
        # Its own context, or LangGraph would save the dispatcher in the improver's
        # thread
        status = Context().run(work_run, run_id, found["agents"], make_model)
        if status != "finished":
            raise BackendError(f"Evaluation {run_id} {status}")


def make_tools(round_id: int, make_model: ModelFactory) -> list[BaseTool]:
    """Return the improver's tools for one round."""

    @tool
    def read_results() -> str:
        """Read the current version of the claim agent's configuration, its scores, its
        mistakes and weakest explanations on the evaluation set, the earlier rounds, the
        objectives, the budget and the models allowed."""
        return json.dumps(improver_api.results(round_id), indent=2)

    @tool(parse_docstring=True)
    def propose_change(
        instructions: str, model: str, reasoning_effort: str, reason: str
    ) -> str:
        """Propose a new version of the claim agent's configuration. A handler reviews
        it before it's saved.

        Args:
            instructions: The claim agent's complete instructions
            model: One of the models allowed
            reasoning_effort: A reasoning effort allowed for that model
            reason: Why this change should improve the scores
        """
        version = improver_api.get_round(round_id)["version"]
        return f"Approved and saved as version {version}. Run the evaluation next."

    @tool
    def run_evaluation() -> str:
        """Run the newest version once on the evaluation set and twice on the held-out
        set, then keep it or roll it back."""
        try:
            work_evaluations(round_id, make_model)
            problem = None
        except BackendError as error:
            check_round(round_id)
            problem = error.detail
        try:
            settled = improver_api.settle(round_id)
        except BackendError as error:
            return f"Refused: {error.detail}"
        return json.dumps({"problem": problem, **settled}, indent=2)

    @tool(parse_docstring=True)
    def propose_recipe(recipe: str, reason: str) -> str:
        """Propose a new version of your recipe for improving the claim agent. A handler
        reviews it before it's saved.

        Args:
            recipe: The complete new recipe
            reason: What this round showed, and why the new recipe should lead to better
                changes
        """
        return "Approved and saved. The next round will follow it."

    return [read_results, propose_change, run_evaluation, propose_recipe]


def build_improver(
    round_id: int, recipe: str, llm: BaseChatModel, make_model: ModelFactory
) -> CompiledStateGraph[Any, Any, Any, Any]:
    """Build the improver for one round."""
    answers: Any = {"allowed_decisions": ["approve", "reject"]}
    # The call limit keeps its count in a state of its own
    middleware: list[AgentMiddleware[Any, Any, Any]] = [
        HumanInTheLoopMiddleware(
            interrupt_on={"propose_change": answers, "propose_recipe": answers}
        ),
        ModelCallLimitMiddleware(thread_limit=MODEL_CALL_LIMIT),
        RoundWatch(round_id),
    ]
    return create_agent(
        model=llm,
        tools=make_tools(round_id, make_model),
        system_prompt=INSTRUCTIONS.format(recipe=recipe),
        middleware=middleware,
        checkpointer=progress.improver_saver(),
    )


def reject(reason: str) -> dict[str, str]:
    return {"type": "reject", "message": reason}


def waiting_for_a_handler(round_id: int, requests: list[dict[str, Any]]) -> str | None:
    """Leave the improver's proposal for a handler, or return why the backend refuses
    it, which goes back to the improver without a handler seeing it."""
    if len(requests) > 1:
        return ONE_AT_A_TIME
    kind = requests[0]["name"].removeprefix("propose_")
    try:
        improver_api.propose(round_id, kind, requests[0]["args"])
    except BackendError as error:
        check_round(round_id)
        return error.detail
    return None


def work(
    round_id: int,
    llm: BaseChatModel,
    make_model: ModelFactory,
    answer: dict[str, str] | None = None,
) -> None:
    """Work a round until it needs a handler or is done: from its start, or from the
    handler's answer to the proposal it was waiting on."""
    if not answer:
        work_evaluations(round_id, make_model)
    found = improver_api.get_round(round_id)
    improver = build_improver(round_id, found["recipe"], llm, make_model)
    step: Any = {"messages": [HumanMessage("Please carry out one round.")]}
    if answer:
        step = Command(resume={"decisions": [answer]})
    with tracing(found["thread_id"]) as callbacks:
        config: RunnableConfig = {
            "configurable": {"thread_id": found["thread_id"]},
            "recursion_limit": RECURSION_LIMIT,
            "callbacks": callbacks,
            "metadata": {"langfuse_tags": [f"round-{round_id}"]},
        }
        while True:
            improver.invoke(step, config, durability="sync")
            state = improver.get_state(config)
            if not state.interrupts:
                break
            requests = state.interrupts[0].value["action_requests"]
            refused = waiting_for_a_handler(round_id, requests)
            if not refused:
                return
            step = Command(resume={"decisions": [reject(refused)] * len(requests)})
    last = state.values["messages"][-1]
    print(f"Round {round_id}: {last.text if isinstance(last, AIMessage) else 'done'}")
    improver_api.finish(round_id)
