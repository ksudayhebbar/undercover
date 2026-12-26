"""The agent's service, which the backend calls after a handler's sign-off."""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from threading import BoundedSemaphore

from fastapi import BackgroundTasks, FastAPI

from agent import progress
from agent.main import model
from agent.queue import carry_on

# Each claim uses one database connection while the agent works on it
SLOTS = BoundedSemaphore(progress.POOL_SIZE)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncGenerator[None]:
    progress.pool()
    yield
    progress.pool().close()


app = FastAPI(title="UnderCover Agent", lifespan=lifespan)


def resume(claim_id: str) -> None:
    with SLOTS:
        print(carry_on(claim_id, model), flush=True)


@app.post("/claims/{claim_id}/resume", operation_id="resume_claim", status_code=202)
def resume_claim(claim_id: str, background: BackgroundTasks) -> dict[str, str]:
    """Pick a claim up from where the agent stopped, in the background."""
    background.add_task(resume, claim_id)
    return {"status": "accepted"}
