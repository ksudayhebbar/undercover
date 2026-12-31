"""The harness: works one claim from wherever it stands, and puts problems right."""

from collections.abc import Callable
from typing import Any

from langchain_core.exceptions import ModelRateLimitError, ModelTimeoutError
from langchain_core.language_models import BaseChatModel
from langgraph.checkpoint.base import BaseCheckpointSaver

from agent import claim, hold, progress
from agent.main import ClaimLost, Configuration, Job, call, configuration

ModelFactory = Callable[[Configuration], BaseChatModel]
Saver = BaseCheckpointSaver[str]
# The model may answer after a wait, so these leave the claim where it is
WAITABLE = (ModelRateLimitError, ModelTimeoutError)


class CannotResume(Exception):
    """A claim we were asked to resume isn't one we can."""


def outcome(claim_id: str) -> str:
    """Describe where a claim stands, in one line."""
    detail = call("GET", f"/api/claims/{claim_id}")
    decision = detail["decision"]
    where = detail["claim"]["status"].replace("_", " ")
    if not decision:
        return f"{claim_id}: {where}"
    return f"{claim_id}: {decision['decision']} ${decision['payout']:,.2f}, {where}"


def find_thread(claim_id: str) -> dict[str, Any]:
    return call("GET", f"/api/claims/{claim_id}/thread")


def is_signed_off(thread: dict[str, Any], saver: Saver) -> bool:
    """Say whether a claim is still paused on a sign-off it has since been given."""
    return thread["signed_off"] and claim.is_paused(thread["thread_id"], saver)


def resume(claim_id: str, make_model: ModelFactory) -> Callable[[], str]:
    """Take a paused claim whose handler has answered, and return its work. Raises when
    the claim can't be taken."""
    held = hold.take(claim_id, None)
    if not held:
        raise CannotResume(f"{claim_id} is already being worked")
    try:
        saver, thread = progress.saver(), find_thread(claim_id)
        sent_back = thread["status"] == "sent_back"
        if not claim.is_paused(thread["thread_id"], saver) or not (
            sent_back or thread["signed_off"]
        ):
            raise CannotResume(f"{claim_id} isn't paused with a handler's answer")
        if sent_back:
            call("POST", f"/api/claims/{claim_id}/reopen")
    except BaseException:
        held.let_go()
        raise

    def work() -> str:
        with held:
            return work_held(claim_id, None, make_model, saver)

    return work


def work_claim(claim_id: str, run_id: int | None, make_model: ModelFactory) -> str:
    """Work a claim in a run, or in none, unless it is already being worked. A rate
    limit or a timeout is raised with the claim still in progress."""
    held = hold.take(claim_id, run_id)
    if not held:
        return f"{claim_id}: already being worked"
    with held:
        return work_held(claim_id, run_id, make_model, progress.saver())


def open_claim(thread: dict[str, Any]) -> dict[str, Any]:
    """Start a waiting claim, or take up one that was sent back."""
    how = {"waiting": "start", "sent_back": "reopen"}.get(thread["status"])
    if not how:
        return thread
    return thread | call("POST", f"/api/claims/{thread['claim_id']}/{how}")


def work_held(
    claim_id: str, run_id: int | None, make_model: ModelFactory, saver: Saver
) -> str:
    """Work a claim we hold until it is settled or waits for a handler: start it, carry
    it on, decide it again with a handler's note, or finish it once it is signed off. A
    claim that fails is tried once more, then left for a handler."""
    problem = None
    while True:
        thread = find_thread(claim_id)
        if problem and thread["status"] == "in_progress":
            print(f"{claim_id}: failed ({problem})", flush=True)
            call("POST", f"/api/claims/{claim_id}/release")
            problem = None
            continue
        thread = open_claim(thread)
        if thread["status"] == "in_progress":
            problem = attempt(thread, run_id, make_model, saver)
            continue
        if is_signed_off(thread, saver):
            problem = attempt(thread, run_id, make_model, saver)
            if is_signed_off(thread, saver):
                print(f"{claim_id}: not finished ({problem})", flush=True)
        elif thread["run_id"] and thread["thread_id"]:
            # Nobody signs off an evaluation's copy, so its work is over
            saver.delete_thread(thread["thread_id"])
        return outcome(claim_id)


def attempt(
    thread: dict[str, Any], run_id: int | None, make_model: ModelFactory, saver: Saver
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
            review=thread["review"],
        )
        llm = make_model(version)
        reply = claim.work(job, version.instructions, llm, saver)
        return f"the agent stopped before finishing: {reply}"
    except (*WAITABLE, ClaimLost):
        raise
    except Exception as error:  # one bad claim must never stop the run
        return f"{type(error).__name__}: {error}"
