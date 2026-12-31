"""The agent as an AgentCore app, which runs the same way on a laptop and on AgentCore
Runtime. Each request names an operation, which answers at once and works on."""

import os
import secrets
from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager
from threading import Thread
from typing import Any

from bedrock_agentcore.runtime import BedrockAgentCoreApp, RequestContext
from pydantic import BaseModel, ValidationError
from starlette.applications import Starlette
from starlette.exceptions import HTTPException

from agent import dispatcher, harness, improver, improver_api, tracing
from agent.hold import Beat
from agent.main import (
    BackendError,
    call,
    claim_model,
    describe,
    improver_model,
    stopped_rounds,
    stopped_runs,
)
from agent.ready import get_ready, on_runtime

ACCEPTED = {"accepted": True}


@asynccontextmanager
async def stop_at_once(_: Starlette) -> AsyncGenerator[None]:
    """Drop any work still going when the app is stopped: a claim's progress is saved
    after every step."""
    yield
    if app.get_async_task_info()["active_count"]:
        os._exit(0)


app = BedrockAgentCoreApp(lifespan=stop_at_once)


class Nothing(BaseModel):
    pass


class RunId(BaseModel):
    run_id: int


class RoundId(BaseModel):
    round_id: int


class ProposalId(RoundId):
    proposal_id: int


class ClaimId(BaseModel):
    claim_id: str


def in_background(work: Callable[[], None]) -> None:
    Thread(target=work, daemon=True).start()


def start(name: str, work: Callable[[], None]) -> None:
    """Work in the background as a task of the app's, which keeps a Runtime session
    going until the task is completed."""
    task = app.add_async_task(name)

    def run() -> None:
        try:
            work()
            tracing.flush()
        except Exception as error:  # the next work must still be able to start
            print(f"{name} stopped: {error!r}", flush=True)
        finally:
            app.complete_async_task(task)

    in_background(run)


def health(_: Nothing) -> dict[str, bool]:
    """Check that the agent is ready."""
    return {"healthy": True}


def why(error: Exception) -> str:
    """Return the reason to record for work that broke."""
    return error.detail if isinstance(error, BackendError) else repr(error)


def work_run(request: RunId) -> dict[str, bool]:
    """Work a dispatch or an evaluation the backend has made."""
    run_id = request.run_id
    working = f"/api/runs/{run_id}/working"
    # Refused when the run isn't going
    agents = call("POST", working)["agents"]

    def work() -> None:
        try:
            with Beat(working, {}, lambda _: stopped_runs.add(run_id)):
                dispatcher.work_run(run_id, agents, claim_model)
        except Exception as error:
            call("POST", f"/api/runs/{run_id}/fail", {"note": why(error)})
            raise

    start(f"Run {run_id}", work)
    return ACCEPTED


def improve(round_id: int, answer: dict[str, str] | None) -> dict[str, bool]:
    """Work a round until it needs a handler or is done. One that breaks is stopped."""
    improver_api.report(round_id)

    def work() -> None:
        working = f"/api/rounds/{round_id}/working"
        try:
            with Beat(working, {}, lambda _: stopped_rounds.add(round_id)):
                improver.work(round_id, improver_model(), claim_model, answer)
        except Exception as error:
            if round_id not in stopped_rounds:
                improver_api.fail(round_id, why(error))
            raise

    start(f"Round {round_id}", work)
    return ACCEPTED


def work_round(request: RoundId) -> dict[str, bool]:
    """Work a round of improvement from its start."""
    return improve(request.round_id, None)


def carry_round_on(request: ProposalId) -> dict[str, bool]:
    """Carry a round on with its handler's answer to a proposal."""
    answer = improver_api.get_answer(request.round_id, request.proposal_id)
    approved = answer["decision"] == "approve"
    decision = {"type": "approve"} if approved else improver.reject(answer["reason"])
    return improve(request.round_id, decision)


def stop_round(request: RoundId) -> dict[str, bool]:
    """Start no more claims or model calls for a round the backend has stopped."""
    stopped_rounds.add(request.round_id)
    return ACCEPTED


def resume_claim(request: ClaimId) -> dict[str, bool]:
    """Carry on a paused claim with its handler's answer, beside any run."""
    work = harness.resume(request.claim_id, claim_model)
    start(f"Claim {request.claim_id}", lambda: print(work(), flush=True))
    return ACCEPTED


Operation = tuple[type[BaseModel], Callable[[Any], dict[str, bool]]]
OPERATIONS: dict[str, Operation] = {
    "health": (Nothing, health),
    "work_run": (RunId, work_run),
    "work_round": (RoundId, work_round),
    "carry_round_on": (ProposalId, carry_round_on),
    "stop_round": (RoundId, stop_round),
    "resume_claim": (ClaimId, resume_claim),
}


def check_key(context: RequestContext) -> None:
    """Raise a 401 unless a request carries the agent's key. On Runtime, AWS has
    checked the caller already."""
    ours = os.getenv("UNDERCOVER_API_KEY")
    sent = (context.request_headers or {}).get("Authorization", "")
    if on_runtime() or (
        ours and secrets.compare_digest(sent.encode(), f"Bearer {ours}".encode())
    ):
        return
    raise HTTPException(401, "This needs the agent's API key")


def read(payload: Any) -> tuple[str, dict[str, Any]]:
    """Return a payload's operation and its inputs, or raise a 400."""
    inputs = dict(payload) if isinstance(payload, dict) else {}
    name = inputs.pop("operation", None)
    if not isinstance(name, str) or name not in OPERATIONS:
        known = ", ".join(OPERATIONS)
        raise HTTPException(400, f"No operation {name!r}. The operations are {known}")
    return name, inputs


@app.entrypoint
def invoke(payload: Any, context: RequestContext) -> dict[str, Any]:
    """Take a request for one of the agent's operations."""
    if not isinstance(payload, dict) or payload.get("operation") != "health":
        check_key(context)
    name, inputs = read(payload)
    shape, operation = OPERATIONS[name]
    try:
        request = shape(**inputs)
    except ValidationError as error:
        raise HTTPException(400, describe(error.errors())) from error
    get_ready()
    try:
        return operation(request)
    except harness.CannotResume as refusal:
        return {"refused": str(refusal)}
    except BackendError as refusal:
        return {"refused": refusal.detail}
