"""The steps the dashboard shows of the agent's work on a claim."""

import json
from collections.abc import Callable
from typing import Any

from langchain_core.messages import AIMessage, BaseMessage, ToolMessage

from agent.main import BY_GATEWAY

Step = dict[str, Any]


def step(kind: str, content: str) -> Step:
    return {"kind": kind, "content": content, "detail": None}


def detailed(
    kind: str, content: str, result: str, sources: list[dict[str, str]]
) -> Step:
    """Return a step with what it gave and the files that came from."""
    detail = {"result": result, "sources": sources, "by_gateway": False}
    return {"kind": kind, "content": content, "detail": detail}


def lookup(what: str, answer: dict[str, Any]) -> Step:
    """Return the step for an answer from the context layer."""
    found = {key: value for key, value in answer.items() if key != "sources"}
    return detailed("lookup", what, json.dumps(found, indent=2), answer["sources"])


def refusal(name: str, reason: str) -> Step:
    """Return the step for a refused call, which says when it was the Gateway's."""
    found = detailed("refusal", f"{name}: {reason}", "", [])
    found["detail"]["by_gateway"] = reason.startswith(BY_GATEWAY)
    return found


def steps(message: BaseMessage, name_of: Callable[[str], str]) -> list[Step]:
    """Turn one message from the agent into steps, with each tool under its name on the
    agent's route."""
    if isinstance(message, ToolMessage):
        name = name_of(message.name or "")
        if message.status == "error":
            return [refusal(name, message.text)]
        if message.artifact and "step" in message.artifact:
            return [message.artifact["step"]]
        return [step("tool_result", f"{name}: {message.text}")]
    found = [step("reply", message.text)] if message.text else []
    if isinstance(message, AIMessage):
        for call in message.tool_calls:
            asked = f"{name_of(call['name'])} {json.dumps(call['args'])}"
            found.append(step("tool_call", asked))
    return found
