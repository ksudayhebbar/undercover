"""The agent as an AgentCore app, which runs the same way on a laptop and on AgentCore
Runtime. Each request names an operation, which answers at once and works on."""

import os
import secrets
from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager
from threading import Lock, Thread
from typing import Annotated, Any, Literal

from bedrock_agentcore.runtime import BedrockAgentCoreApp, RequestContext
from pydantic import BaseModel, Field, ValidationError
from starlette.applications import Starlette
from starlette.exceptions import HTTPException

from agent import harness, improver, improver_api, tracing
from agent.dispatcher import work_run
from agent.main import (
    BackendError,
    call,
    claim_model,
    describe,
    improver_model,
    stopped_rounds,
)
from agent.ready import get_ready, on_runtime

ACCEPTED = {"accepted": True}


class CannotStart(Exception):
    """The agent can't take the work it was asked for."""


@asynccontextmanager
async def stop_at_once(_: Starlette) -> AsyncGenerator[None]:
    """Drop any work still going when the app is stopped: a claim's progress is saved
    after every step."""
    yield
    if app.get_async_task_info()["active_count"]:
        os._exit(0)


app = BedrockAgentCoreApp(lifespan=stop_at_once)


class OneAtATime:
    """Lets one dispatch, evaluation or stretch of the improver's work go at a time,
    and says what is going when it refuses another."""

    def __init__(self) -> None:
        self.lock = Lock()
        self.going = ""

    def take(self, what: str) -> None:
        if not self.lock.acquire(blocking=False):
            raise CannotStart(f"{self.going}. Try again when it's done")
        self.going = what

    def release(self) -> None:
        self.lock.release()


RUN = OneAtATime()


class Nothing(BaseModel):
    pass


class DispatchRequest(BaseModel):
    agents: Annotated[int, Field(ge=1, le=25)]


class EvaluationRequest(DispatchRequest):
    claim_set: Literal["evaluation", "held_out"]
    tiny: bool


class RoundRequest(BaseModel):
    handler_id: str


class HandlersAnswer(RoundRequest):
    round_id: int
    proposal: int
    decision: Literal["approve", "reject"]
    reason: str


class RoundId(BaseModel):
    round_id: int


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


def start_run(what: str, create: str, request: DispatchRequest) -> dict[str, bool]:
    """Create a run through the backend and work it, unless something is going."""
    RUN.take(f"{what} is running")

    def work() -> None:
        try:
            run_id = call("POST", create, request.model_dump())["run_id"]
            work_run(run_id, request.agents, claim_model)
        except Exception:
            call("POST", "/api/runs/stop")
            raise
        finally:
            RUN.release()

    start(what, work)
    return ACCEPTED


def start_dispatch(request: DispatchRequest) -> dict[str, bool]:
    """Start a dispatch, with up to N claim agents at once."""
    return start_run("A dispatch", "/api/dispatches", request)


def start_evaluation(request: EvaluationRequest) -> dict[str, bool]:
    """Start an evaluation, with up to N claim agents at once."""
    return start_run("An evaluation", "/api/evaluations", request)


def work_round(round_id: int, answer: dict[str, str] | None) -> None:
    """Work a round until it needs a handler. One that breaks is stopped."""
    try:
        improver.work(round_id, improver_model(), claim_model, answer)
    except Exception as error:
        if round_id not in stopped_rounds:
            note = error.detail if isinstance(error, BackendError) else repr(error)
            improver_api.fail(round_id, note)
        raise
    finally:
        RUN.release()


def start_round(request: RoundRequest) -> dict[str, bool]:
    """Open a round of improvement and work it."""
    RUN.take("A round of improvement is starting")
    try:
        round_id = improver_api.create_round(request.handler_id)
    except BaseException:
        RUN.release()
        raise
    RUN.going = f"Round {round_id} is working"
    start(f"Round {round_id}", lambda: work_round(round_id, None))
    return ACCEPTED


def answer(request: HandlersAnswer) -> dict[str, bool]:
    """Record a handler's answer to a proposal, then carry the round on with it."""
    round_id = request.round_id
    RUN.take(f"Round {round_id} is working")
    try:
        body = request.model_dump(exclude={"round_id"})
        improver_api.record_answer(round_id, body)
    except BaseException:
        RUN.release()
        raise
    approved = request.decision == "approve"
    decision = {"type": "approve"} if approved else improver.reject(request.reason)
    start(f"Round {round_id}", lambda: work_round(round_id, decision))
    return ACCEPTED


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
    "start_dispatch": (DispatchRequest, start_dispatch),
    "start_evaluation": (EvaluationRequest, start_evaluation),
    "start_round": (RoundRequest, start_round),
    "answer": (HandlersAnswer, answer),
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
    except (CannotStart, harness.CannotResume) as refusal:
        return {"refused": str(refusal)}
    except BackendError as refusal:
        return {"refused": refusal.detail}
