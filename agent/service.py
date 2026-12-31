"""The agent's service: starts runs and rounds, and carries a round on once answered."""

import os
import time
from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager
from threading import Lock, Thread
from typing import Annotated, Literal

import httpx
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from agent import harness, improver, improver_api, progress, tracing
from agent.dispatcher import work_run
from agent.main import (
    BackendError,
    call,
    claim_model,
    improver_model,
    stopped_rounds,
)


class OneAtATime:
    """Lets one dispatch, evaluation or stretch of the improver's work go at a time,
    and says what is going when it refuses another."""

    def __init__(self) -> None:
        self.lock = Lock()
        self.going = ""

    def take(self, what: str) -> None:
        if not self.lock.acquire(blocking=False):
            raise HTTPException(409, f"{self.going}. Try again when it's done")
        self.going = what

    def release(self) -> None:
        self.lock.release()


RUN = OneAtATime()


class DispatchRequest(BaseModel):
    agents: Annotated[int, Field(ge=1, le=25)]


class EvaluationRequest(DispatchRequest):
    claim_set: Literal["evaluation", "held_out"]
    tiny: bool


class RoundRequest(BaseModel):
    handler_id: str


class HandlersAnswer(RoundRequest):
    proposal: int
    decision: Literal["approve", "reject"]
    reason: str


def in_background(work: Callable[[], None]) -> None:
    Thread(target=work, daemon=True).start()


def tidy_up() -> None:
    """Mark any run or round that was being worked when the service stopped as stopped,
    once the backend answers."""
    while True:
        try:
            call("POST", "/api/runs/stop")
            break
        except httpx.TransportError:
            time.sleep(1)
    progress.set_up()
    RUN.release()


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncGenerator[None]:
    if not os.getenv("UNDERCOVER_API_KEY"):
        raise RuntimeError("UNDERCOVER_API_KEY is missing. Add it to .env")
    RUN.take("The agent is starting")
    in_background(tidy_up)
    yield
    if RUN.lock.locked():
        # Stop at once: each claim's progress is saved after every step
        os._exit(0)


app = FastAPI(title="UnderCover Agent", lifespan=lifespan)


def start(what: str, create: str, request: DispatchRequest) -> dict[str, str]:
    """Create a run through the backend and work it, unless something is going."""
    RUN.take(f"{what} is running")

    def work() -> None:
        try:
            run_id = call("POST", create, request.model_dump())["run_id"]
            work_run(run_id, request.agents, claim_model)
        except Exception as error:  # the next run must still be able to start
            print(f"The run stopped: {error!r}", flush=True)
            call("POST", "/api/runs/stop")
        finally:
            RUN.release()
            tracing.flush()

    in_background(work)
    return {"status": "accepted"}


@app.post("/dispatches", operation_id="start_dispatch", status_code=202)
def start_dispatch(request: DispatchRequest) -> dict[str, str]:
    """Start a dispatch in the background, with up to N claim agents at once."""
    return start("A dispatch", "/api/dispatches", request)


@app.post("/evaluations", operation_id="start_evaluation", status_code=202)
def start_evaluation(request: EvaluationRequest) -> dict[str, str]:
    """Start an evaluation in the background, with up to N claim agents at once."""
    return start("An evaluation", "/api/evaluations", request)


@app.post("/claims/{claim_id}/resume", operation_id="resume_claim", status_code=202)
def resume_claim(claim_id: str) -> dict[str, str]:
    """Carry on a paused claim with its handler's answer, beside any run."""
    try:
        harness.check_paused(claim_id)
    except (harness.NotPaused, BackendError) as error:
        raise HTTPException(409, str(error)) from error

    def work() -> None:
        try:
            print(harness.work_claim(claim_id, None, claim_model), flush=True)
        except Exception as error:  # the claim keeps its place for the next dispatch
            print(f"{claim_id}: left as it is ({error!r})", flush=True)
        finally:
            tracing.flush()

    in_background(work)
    return {"status": "accepted"}


def work_round(round_id: int, answer: dict[str, str] | None) -> None:
    """Work a round until it needs a handler. One that breaks is stopped."""
    try:
        improver.work(round_id, improver_model(), claim_model, answer)
    except Exception as error:  # the next run must still be able to start
        print(f"Round {round_id} stopped: {error!r}", flush=True)
        if round_id not in stopped_rounds:
            note = error.detail if isinstance(error, BackendError) else repr(error)
            improver_api.fail(round_id, note)
    finally:
        RUN.release()
        tracing.flush()


@app.post("/rounds", operation_id="start_round", status_code=202)
def start_round(request: RoundRequest) -> dict[str, str]:
    """Open a round of improvement and work it in the background."""
    RUN.take("A round of improvement is starting")
    try:
        round_id = improver_api.create_round(request.handler_id)
    except BackendError as error:
        RUN.release()
        raise HTTPException(error.status, error.detail) from error
    RUN.going = f"Round {round_id} is working"
    in_background(lambda: work_round(round_id, None))
    return {"status": "accepted"}


@app.post("/rounds/{round_id}/decision", operation_id="answer", status_code=202)
def answer(round_id: int, request: HandlersAnswer) -> dict[str, str]:
    """Record a handler's answer to a proposal, then carry the round on with it."""
    RUN.take(f"Round {round_id} is working")
    try:
        improver_api.record_answer(round_id, request.model_dump())
    except BackendError as error:
        RUN.release()
        raise HTTPException(error.status, error.detail) from error
    approved = request.decision == "approve"
    decision = {"type": "approve"} if approved else improver.reject(request.reason)
    in_background(lambda: work_round(round_id, decision))
    return {"status": "accepted"}


@app.post("/rounds/{round_id}/stop", operation_id="stop_round", status_code=202)
def stop_round(round_id: int) -> dict[str, str]:
    """Start no more claims or model calls for a round the backend has stopped."""
    stopped_rounds.add(round_id)
    return {"status": "accepted"}
