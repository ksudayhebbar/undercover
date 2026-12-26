"""The agent's service: starts runs, and picks claims up after a handler's sign-off."""

import os
import time
from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager
from threading import Lock, Thread
from typing import Annotated, Literal

import httpx
from fastapi import BackgroundTasks, FastAPI, HTTPException
from pydantic import BaseModel, Field

from agent import progress, tracing
from agent.dispatcher import work_run
from agent.harness import work_claim
from agent.main import call, model, model_settings

# Held while a run is going, and while the service starts
RUN = Lock()


class DispatchRequest(BaseModel):
    agents: Annotated[int, Field(ge=1, le=25)]


class EvaluationRequest(DispatchRequest):
    claim_set: Literal["evaluation", "held_out"]
    tiny: bool


def in_background(work: Callable[[], None]) -> None:
    Thread(target=work, daemon=True).start()


def tidy_up() -> None:
    """Mark any run that was going when the service stopped as stopped, once the
    backend answers."""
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
    RUN.acquire()
    in_background(tidy_up)
    yield
    if RUN.locked():
        # Stop at once: each claim's progress is saved after every step
        os._exit(0)


app = FastAPI(title="UnderCover Agent", lifespan=lifespan)


def start(create: str, request: DispatchRequest) -> dict[str, str]:
    """Create a run through the backend and work it, unless one is going."""
    if not RUN.acquire(blocking=False):
        raise HTTPException(409, "A run is already going, or the agent is starting")

    body = {**request.model_dump(), **model_settings()}

    def work() -> None:
        try:
            run_id = call("POST", create, body)["run_id"]
            work_run(run_id, request.agents, model)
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
    return start("/api/dispatches", request)


@app.post("/evaluations", operation_id="start_evaluation", status_code=202)
def start_evaluation(request: EvaluationRequest) -> dict[str, str]:
    """Start an evaluation in the background, with up to N claim agents at once."""
    return start("/api/evaluations", request)


def resume(claim_id: str) -> None:
    print(work_claim(claim_id, None, model), flush=True)
    tracing.flush()


@app.post("/claims/{claim_id}/resume", operation_id="resume_claim", status_code=202)
def resume_claim(claim_id: str, background: BackgroundTasks) -> dict[str, str]:
    """Pick a claim up from where the agent stopped, in the background."""
    background.add_task(resume, claim_id)
    return {"status": "accepted"}
