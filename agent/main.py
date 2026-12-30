"""What the parts of the agent share: the backend, the model and the steps shown."""

import json
import os
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

import httpx
from langchain_core.messages import AIMessage, BaseMessage, ToolMessage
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


class Refused(Exception):
    """A tool the claim agent used was refused, by the app or the context layer."""


class RefusedByGateway(Refused):
    """The Gateway refused a call before it reached the app or the context layer."""


class RoundStopped(Exception):
    """A handler stopped the round this work was for."""


# The rounds this service was told to stop
stopped_rounds: set[int] = set()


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


def steps(message: BaseMessage) -> list[dict[str, str]]:
    """Turn one message from an agent into the steps the dashboard shows."""
    if isinstance(message, ToolMessage):
        return [{"kind": "tool_result", "content": f"{message.name}: {message.text}"}]
    found = []
    if message.text:
        found.append({"kind": "reply", "content": message.text})
    if isinstance(message, AIMessage):
        found += [
            {"kind": "tool_call", "content": f"{c['name']} {json.dumps(c['args'])}"}
            for c in message.tool_calls
        ]
    return found
