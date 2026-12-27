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
# Long enough to wait for a database connection when many claims are worked at once
BACKEND_TIMEOUT = 300
RETRY_DELAY = 2.0


class BackendError(Exception):
    """The backend refused a call."""


@lru_cache
def backend() -> httpx.Client:
    """Return the client for the UnderCover backend."""
    return httpx.Client(base_url=BACKEND_URL, timeout=BACKEND_TIMEOUT)


def request(method: str, path: str, body: dict[str, Any] | None = None) -> Any:
    """Call the backend and return its response."""
    return backend().request(method, path, json=body)


def call(method: str, path: str, body: dict[str, Any] | None = None) -> Any:
    """Call the backend and return its JSON, raising on an error."""
    response = request(method, path, body)
    if response.is_error:
        raise BackendError(f"{method} {path}: {refusal(response)}")
    return response.json()


def refusal(response: httpx.Response) -> str:
    """Describe a response the backend refused."""
    return f"Refused ({response.status_code}): {response.json()['detail']}"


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


def model(name: str, effort: str) -> ChatOpenAI:
    """Return a model at a reasoning effort, where default leaves it to the model."""
    return ChatOpenAI(
        model=name,
        base_url=OPENROUTER_BASE_URL,
        api_key=SecretStr(os.environ["OPENROUTER_API_KEY"]),
        reasoning_effort=None if effort == "default" else effort,
        timeout=MODEL_TIMEOUT,
    )


def claim_model(version: Configuration) -> ChatOpenAI:
    """Return the model a version of the claim agent uses."""
    return model(version.model, version.effort)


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
