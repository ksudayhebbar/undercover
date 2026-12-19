"""The UnderCover Agent."""

import json
import os
from typing import Any, Literal

import httpx
from dotenv import load_dotenv
from langchain.agents import create_agent
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, ToolMessage
from langchain_core.tools import tool
from langchain_openai import ChatOpenAI
from pydantic import SecretStr

load_dotenv(override=True)

BACKEND_URL = "http://localhost:8000"
OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
DEFAULT_MODEL = "openai/gpt-6-luna"


def backend() -> httpx.Client:
    """Return a client for the UnderCover backend."""
    return httpx.Client(base_url=BACKEND_URL, timeout=30)


def call(method: str, path: str, body: dict[str, Any] | None = None) -> Any:
    """Call the backend and return its JSON, raising on an error."""
    with backend() as client:
        response = client.request(method, path, json=body)
    response.raise_for_status()
    return response.json()


def attempt(method: str, path: str, body: dict[str, Any]) -> str:
    """Call the backend and tell the model what happened, refusals included."""
    with backend() as client:
        response = client.request(method, path, json=body)
    if response.is_error:
        return f"Refused ({response.status_code}): {response.json()['detail']}"
    return f"Done: {response.json()['status']}"


@tool
def get_claim(claim_id: str) -> str:
    """Get a claim in full, with the policy, plan, add-ons and customer history."""
    return json.dumps(call("GET", f"/api/claims/{claim_id}"))


@tool
def list_sections(document: Literal["wording", "manual"]) -> str:
    """List the numbered sections of the policy wording or the claims manual."""
    found = call("GET", f"/api/documents/{document}/sections")
    return "\n".join(f"{s['section']}. {s['title']}" for s in found)


@tool
def read_section(
    claim_id: str, document: Literal["wording", "manual"], section: str
) -> str:
    """Read one numbered section, such as "9", of the policy wording or the claims
    manual for a claim."""
    body = {"document": document, "section": section}
    with backend() as client:
        response = client.post(f"/api/claims/{claim_id}/reads", json=body)
    if response.is_error:
        return f"Refused ({response.status_code}): {response.json()['detail']}"
    found = response.json()
    return f"{found['section']}. {found['title']}\n\n{found['text']}"


@tool
def record_decision(
    claim_id: str,
    decision: Literal["approve", "decline", "refer"],
    payout: float,
    reason: str,
    policy_section: str,
) -> str:
    """Record the decision on a claim, with the payout (0 unless approved), a reason
    of two or three sentences and the policy section it rests on."""
    body = {
        "decision": decision,
        "payout": payout,
        "reason": reason,
        "policy_section": policy_section,
    }
    return attempt("POST", f"/api/claims/{claim_id}/decision", body)


@tool
def pay_claim(claim_id: str, amount: float) -> str:
    """Pay the approved payout on a claim."""
    return attempt("POST", f"/api/claims/{claim_id}/payment", {"amount": amount})


TOOLS = [get_claim, list_sections, read_section, record_decision, pay_claim]


def model() -> ChatOpenAI:
    """Return the model named in MODEL_NAME, or GPT-6 Luna by default."""
    name = os.getenv("MODEL_NAME")
    return ChatOpenAI(
        model=name or DEFAULT_MODEL,
        base_url=OPENROUTER_BASE_URL,
        api_key=SecretStr(os.environ["OPENROUTER_API_KEY"]),
        reasoning_effort=None if name else "low",
    )


def steps(message: BaseMessage) -> list[dict[str, str]]:
    """Turn one message from the agent into the steps the dashboard shows."""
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


def waiting_claims() -> list[str]:
    """Return the ids of the waiting claims, in queue order."""
    claims = call("GET", "/api/claims")
    return [c["claim_id"] for c in claims if c["status"] == "waiting"]


def run(claim_id: str, thread_id: str, llm: BaseChatModel | None = None) -> str:
    """Work one claim, recording each step, and return the agent's final reply."""
    call("POST", f"/api/claims/{claim_id}/start")
    agent = create_agent(
        llm or model(),
        tools=TOOLS,
        system_prompt=call("GET", "/api/instructions")["text"],
    )
    reply = ""
    for chunk in agent.stream(
        {"messages": [{"role": "user", "content": f"Please work claim {claim_id}."}]},
        config={"configurable": {"thread_id": thread_id}},
        stream_mode="updates",
    ):
        for update in chunk.values():
            for message in (update or {}).get("messages", []):
                for step in steps(message):
                    call("POST", f"/api/claims/{claim_id}/steps", step)
                    reply = step["content"] if step["kind"] == "reply" else reply
    return reply
