"""What the queue agent and the claim agents share: the backend, the model and the
middleware that puts problems right."""

import json
import os
from typing import Any

import httpx
from dotenv import load_dotenv
from langchain.agents.middleware import (
    AgentMiddleware,
    ModelRetryMiddleware,
    ToolErrorMiddleware,
    ToolRetryMiddleware,
)
from langchain.agents.middleware.types import ToolCallRequest
from langchain_core.messages import AIMessage, BaseMessage, ToolMessage
from langchain_openai import ChatOpenAI
from pydantic import SecretStr

load_dotenv(override=True)

BACKEND_URL = "http://localhost:8000"
OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
DEFAULT_MODEL = "deepseek/deepseek-v4.1-flash"
MODEL_TIMEOUT = 120
RETRY_DELAY = 2.0


class BackendError(Exception):
    """The backend refused a call."""


def backend() -> httpx.Client:
    """Return a client for the UnderCover backend."""
    return httpx.Client(base_url=BACKEND_URL, timeout=30)


def request(method: str, path: str, body: dict[str, Any] | None = None) -> Any:
    """Call the backend and return its response."""
    with backend() as client:
        return client.request(method, path, json=body)


def call(method: str, path: str, body: dict[str, Any] | None = None) -> Any:
    """Call the backend and return its JSON, raising on an error."""
    response = request(method, path, body)
    if response.is_error:
        raise BackendError(f"{method} {path}: {refusal(response)}")
    return response.json()


def refusal(response: httpx.Response) -> str:
    """Describe a response the backend refused."""
    return f"Refused ({response.status_code}): {response.json()['detail']}"


def attempt(method: str, path: str, body: dict[str, Any]) -> str:
    """Call the backend and tell the model what happened, refusals included."""
    response = request(method, path, body)
    if response.is_error:
        return refusal(response)
    return f"Done: {response.json()['status']}"


def instructions(kind: str) -> str:
    """Return the agent's instructions for running the queue or working a claim."""
    return call("GET", "/api/instructions")[kind]


def model() -> ChatOpenAI:
    """Return the model named in MODEL_NAME, or DeepSeek V4.1 Flash by default."""
    name = os.getenv("MODEL_NAME")
    return ChatOpenAI(
        model=name or DEFAULT_MODEL,
        base_url=OPENROUTER_BASE_URL,
        api_key=SecretStr(os.environ["OPENROUTER_API_KEY"]),
        reasoning_effort=None if name else "low",
        timeout=MODEL_TIMEOUT,
    )


def tool_error(error: Exception, _: ToolCallRequest) -> str | None:
    """Tell the model when a backend call failed, so it can carry on."""
    return f"Error: {error}" if isinstance(error, BackendError) else None


def middleware() -> list[AgentMiddleware[Any, Any]]:
    """Retry failed model calls and dropped connections, and report tool errors."""
    return [
        ModelRetryMiddleware(
            max_retries=3, on_failure="error", initial_delay=RETRY_DELAY
        ),
        ToolErrorMiddleware(on_error=tool_error),
        ToolRetryMiddleware(
            max_retries=2,
            retry_on=(httpx.TransportError,),
            on_failure="error",
            initial_delay=RETRY_DELAY,
        ),
    ]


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
