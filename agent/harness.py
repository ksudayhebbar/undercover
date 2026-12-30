"""The harness: works one claim from wherever it stands, and puts problems right."""

from collections.abc import Callable
from typing import Any

from langchain_core.exceptions import ModelRateLimitError, ModelTimeoutError
from langchain_core.language_models import BaseChatModel
from langgraph.checkpoint.base import BaseCheckpointSaver

from agent import claim, progress
from agent.main import Configuration, call, configuration
from agent.tools import Job

ModelFactory = Callable[[Configuration], BaseChatModel]
# The model may answer after a wait, so these leave the claim where it is
WAITABLE = (ModelRateLimitError, ModelTimeoutError)


def outcome(claim_id: str) -> str:
    """Describe where a claim stands, in one line."""
    detail = call("GET", f"/api/claims/{claim_id}")
    decision = detail["decision"]
    where = detail["claim"]["status"].replace("_", " ")
    if not decision:
        return f"{claim_id}: {where}"
    return f"{claim_id}: {decision['decision']} ${decision['payout']:,.2f}, {where}"


def work_claim(claim_id: str, run_id: int | None, make_model: ModelFactory) -> str:
    """Work a claim in a run, or in none: carry on one in progress, or start a waiting
    one. A claim that fails is tried once more, then left for a handler. A rate limit
    or a timeout is raised with the claim still in progress."""
    with progress.saved(claim_id) as checkpointer:
        if not checkpointer:
            return f"{claim_id}: already being worked"
        problem = None
        while True:
            thread = call("GET", f"/api/claims/{claim_id}/thread")
            if problem and thread["status"] == "in_progress":
                print(f"{claim_id}: failed ({problem})", flush=True)
                call("POST", f"/api/claims/{claim_id}/release")
                problem = None
                continue
            if thread["status"] == "waiting":
                thread |= call("POST", f"/api/claims/{claim_id}/start")
            if thread["status"] != "in_progress":
                if thread["run_id"] and thread["thread_id"]:
                    # Nobody signs off an evaluation's copy, so its work is over
                    checkpointer.delete_thread(thread["thread_id"])
                return outcome(claim_id)
            problem = attempt(thread, run_id, make_model, checkpointer)


def attempt(
    thread: dict[str, Any],
    run_id: int | None,
    make_model: ModelFactory,
    checkpointer: BaseCheckpointSaver[str],
) -> str:
    """Work a claim on its thread, and say what went wrong if it is not settled."""
    try:
        version = configuration(thread["claim_id"])
        job = Job(
            claim_id=thread["claim_id"],
            thread_id=thread["thread_id"],
            policy_id=thread["policy_id"],
            customer_id=thread["customer_id"],
            version=version.version,
            run_id=run_id,
            round_id=thread["round_id"],
            evaluation=thread["run_id"] is not None,
        )
        llm = make_model(version)
        reply = claim.work(job, version.instructions, llm, checkpointer)
        return f"the agent stopped before finishing: {reply}"
    except WAITABLE:
        raise
    except Exception as error:  # one bad claim must never stop the run
        return f"{type(error).__name__}: {error}"
