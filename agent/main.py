"""What the parts of the agent share: the backend, the model and the steps shown."""

import os
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

import httpx
from langchain_openai import ChatOpenAI
from pydantic import SecretStr

BACKEND_URL = "http://localhost:8000"
OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
MODEL_TIMEOUT = 120
IMPROVER_MODEL = "openai/gpt-6-luna"
CHECK_MODEL = "openai/gpt-6-luna"
IMPROVER_EFFORT = "medium"
IMPROVER_TIMEOUT = 300
# Long enough to wait for a database connection when many claims are worked at once
BACKEND_TIMEOUT = 300
RETRY_DELAY = 2.0


class BackendError(Exception):
    """The backend refused a call."""

    def __init__(self, message: str, detail: str = "", status: int = 409) -> None:
        super().__init__(message)
        self.detail = detail or message
        self.status = status


BY_GATEWAY = "Refused by the Gateway"


class Refused(Exception):
    """A tool the claim agent used was refused, by the app or the context layer."""


class RefusedByGateway(Refused):
    """The Gateway refused a call before it reached the app or the context layer."""


class RoundStopped(Exception):
    """A handler stopped the round this work was for."""


# The rounds that were stopped while we worked them
stopped_rounds: set[int] = set()


class ClaimLost(Exception):
    """Another worker took a claim we had gone quiet on."""


# The claims we held and lost
lost_claims: set[str] = set()


# The runs that were stopped while we worked them
stopped_runs: set[int] = set()


def check_round(round_id: int | None) -> None:
    """Raise when the round some work is for has been stopped."""
    if round_id in stopped_rounds:
        raise RoundStopped(f"Round {round_id} was stopped")


@lru_cache
def backend() -> httpx.Client:
    """Return the client for the UnderCover backend."""
    url = os.getenv("UNDERCOVER_API") or BACKEND_URL
    return httpx.Client(base_url=url, timeout=BACKEND_TIMEOUT)


def request(method: str, path: str, body: dict[str, Any] | None = None) -> Any:
    """Call the backend with our key and return its response. The key is read here
    because the command line loads .env after its imports."""
    headers = {"X-API-Key": os.environ["UNDERCOVER_API_KEY"]}
    return backend().request(method, path, json=body, headers=headers)


def call(method: str, path: str, body: dict[str, Any] | None = None) -> Any:
    """Call the backend and return its JSON, raising on an error."""
    response = request(method, path, body)
    if response.is_error:
        message = f"{method} {path}: {refusal(response)}"
        detail = str(response.json()["detail"])
        raise BackendError(message, detail, response.status_code)
    return response.json()


def describe(detail: Any) -> str:
    """Return the reason in a refusal, which is a list when the inputs are wrong."""
    if isinstance(detail, str):
        return detail
    return "; ".join(f"{part['loc'][-1]}: {part['msg']}" for part in detail)


def refusal(response: httpx.Response) -> str:
    """Describe a response the backend refused."""
    return f"Refused ({response.status_code}): {describe(response.json()['detail'])}"


@dataclass(frozen=True)
class Configuration:
    """One version of the claim agent's configuration."""

    version: int
    instructions: str
    model: str
    effort: str


@dataclass(frozen=True)
class Job:
    """A claim to work: its thread, whose it is, the version of the configuration that
    works it, the run and round it is part of, and the handler's review it was sent back
    with."""

    claim_id: str
    thread_id: str
    policy_id: str
    customer_id: str
    version: int
    run_id: int | None = None
    round_id: int | None = None
    evaluation: bool = False
    review: dict[str, Any] | None = None


def check_going(job: Job) -> None:
    """Raise when a claim is no longer ours to work, or its round has been stopped."""
    if job.claim_id in lost_claims:
        raise ClaimLost(f"{job.claim_id} was taken by another worker")
    check_round(job.round_id)


def configuration(claim_id: str) -> Configuration:
    """Return the version to work a claim with."""
    return Configuration(**call("GET", f"/api/claims/{claim_id}/configuration"))


def model(name: str, effort: str, **settings: Any) -> ChatOpenAI:
    """Return a model at a reasoning effort, where default leaves it to the model."""
    return ChatOpenAI(
        model=name,
        base_url=OPENROUTER_BASE_URL,
        api_key=SecretStr(os.environ["OPENROUTER_API_KEY"]),
        reasoning_effort=None if effort == "default" else effort,
        **{"timeout": MODEL_TIMEOUT, **settings},
    )


def claim_model(version: Configuration) -> ChatOpenAI:
    """Return the model a version of the claim agent uses."""
    return model(version.model, version.effort)


def fixed_model(name: str, effort: str, **settings: Any) -> ChatOpenAI:
    """Return a model that no version sets, which MODEL_NAME replaces when set."""
    if chosen := os.getenv("MODEL_NAME"):
        return model(chosen, "default", **settings)
    return model(name, effort, **settings)


def improver_model() -> ChatOpenAI:
    """Return the model the improver uses. It makes one tool call at a time, so a reply
    never holds two proposals."""
    settings = {"parallel_tool_calls": False}
    return fixed_model(
        IMPROVER_MODEL, IMPROVER_EFFORT, timeout=IMPROVER_TIMEOUT, model_kwargs=settings
    )


def check_model() -> ChatOpenAI:
    """Return the model that checks a claim for hidden instructions."""
    return fixed_model(CHECK_MODEL, "none")
