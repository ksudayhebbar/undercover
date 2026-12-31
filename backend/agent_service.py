"""The backend's calls to the agent: on a laptop at its address, or on AgentCore Runtime
once we have its ARN. Each is tried once, since a second try could start work twice."""

import json
import logging
import os
from functools import lru_cache
from typing import Any
from uuid import uuid4

import boto3
import httpx
from botocore import exceptions as aws
from botocore.config import Config
from fastapi import HTTPException

AGENT_URL = "http://127.0.0.1:8080"
TIMEOUT = 10
# Inside Lambda's 30 seconds, with time left for our own writes
RUNTIME = Config(retries={"total_max_attempts": 1}, connect_timeout=5, read_timeout=20)
# Errors raised before a request to Runtime is sent
UNSENT = (
    aws.ConnectionError,
    aws.NoCredentialsError,
    aws.PartialCredentialsError,
    aws.CredentialRetrievalError,
    aws.NoRegionError,
    aws.ParamValidationError,
)
logger = logging.getLogger("uvicorn.error")


class NotTaken(HTTPException):
    """The agent didn't take the work, so what we did for it is undone."""


class NoAnswer(HTTPException):
    """The agent may have taken the work, so nothing is undone."""

    def __init__(self) -> None:
        problem = "The agent didn't answer in time. Reload the page to see whether "
        super().__init__(504, f"{problem}it went through")


@lru_cache
def runtime() -> Any:
    """Return the client for AgentCore Runtime, in the region the app runs in."""
    return boto3.Session().client("bedrock-agentcore", config=RUNTIME)


def ask_runtime(arn: str, payload: dict[str, Any]) -> Any:
    """Send a payload to the agent on Runtime, in a session of its own."""
    try:
        answer = runtime().invoke_agent_runtime(
            agentRuntimeArn=arn,
            runtimeSessionId=f"undercover-{uuid4()}",
            payload=json.dumps(payload),
        )
        return json.loads(answer["response"].read())
    except UNSENT as error:
        raise NotTaken(503, "The agent can't be reached") from error
    except aws.ClientError as error:
        raise NotTaken(502, f"The agent failed: {error}") from error
    except Exception as error:  # it was sent, so the agent may be working
        raise NoAnswer from error


def ask_laptop(payload: dict[str, Any]) -> Any:
    """Send a payload to the agent at its address, with its key."""
    url = os.getenv("UNDERCOVER_AGENT") or AGENT_URL
    headers = {"Authorization": f"Bearer {os.environ['UNDERCOVER_API_KEY']}"}
    try:
        answer = httpx.post(
            f"{url}/invocations", json=payload, headers=headers, timeout=TIMEOUT
        )
        if answer.is_error:
            raise NotTaken(502, f"The agent failed: {answer.text}")
        return answer.json()
    except (httpx.ConnectError, httpx.ConnectTimeout) as error:
        raise NotTaken(503, "The agent isn't running") from error
    except (httpx.HTTPError, ValueError) as error:
        raise NoAnswer from error


def ask(operation: str, **inputs: Any) -> None:
    """Ask the agent for an operation. Raises NotTaken when it refuses or can't have
    started, and NoAnswer when it may have."""
    payload = {"operation": operation, **inputs}
    arn = os.getenv("UNDERCOVER_AGENT_RUNTIME")
    answer = ask_runtime(arn, payload) if arn else ask_laptop(payload)
    if "refused" in answer:
        raise NotTaken(409, answer["refused"])


def tell(operation: str, **inputs: Any) -> None:
    """Tell the agent. What we recorded stands if it doesn't hear."""
    try:
        ask(operation, **inputs)
    except (NotTaken, NoAnswer) as error:
        logger.warning("The agent did not hear %s: %s", operation, error.detail)
