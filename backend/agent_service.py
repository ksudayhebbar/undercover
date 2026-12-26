"""The backend's calls to the agent's service."""

import logging
import os
from typing import Any

import httpx
from fastapi import HTTPException

AGENT_URL = "http://127.0.0.1:8002"
logger = logging.getLogger("uvicorn.error")


def post(path: str, body: dict[str, Any]) -> httpx.Response:
    """Call the agent's service."""
    url = os.getenv("UNDERCOVER_AGENT", AGENT_URL)
    return httpx.post(f"{url}{path}", json=body, timeout=10)


def resume(claim_id: str) -> None:
    """Ask the agent to pick a claim up. If it can't, the next dispatch does."""
    try:
        post(f"/claims/{claim_id}/resume", {}).raise_for_status()
    except httpx.HTTPError as error:
        logger.warning("The agent did not pick up %s: %s", claim_id, error)


def start(path: str, body: dict[str, Any]) -> dict[str, str]:
    """Ask the agent to start a run, or raise its refusal."""
    try:
        response = post(path, body)
    except httpx.TransportError as error:
        raise HTTPException(503, "The agent's service isn't running") from error
    if response.is_error:
        raise HTTPException(response.status_code, response.json()["detail"])
    return response.json()
