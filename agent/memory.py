"""The agent's memory of each customer, in AgentCore Memory. The agent saves each claim
it decides, and AgentCore turns them into facts and summaries."""

import logging
import os
from functools import lru_cache
from threading import Lock
from typing import Any

import boto3
from botocore.exceptions import BotoCoreError, ClientError
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.store.base import BaseStore
from langgraph_checkpoint_aws import AgentCoreMemoryStore

from agent.main import Job, Refused

MOST_FOUND = 5
AWAY = (BotoCoreError, ClientError)
# boto3 can't make two clients at once
MAKING = Lock()
logger = logging.getLogger(__name__)


@lru_cache
def open_store(memory_id: str) -> BaseStore:
    """Open a memory, in the AWS CLI's region."""
    region = boto3.Session().region_name
    return AgentCoreMemoryStore(memory_id=memory_id, region_name=region)


def find_store(job: Job) -> BaseStore | None:
    """Return the memory for a claim's work. There is none when it isn't set, or in an
    evaluation, whose scores mustn't depend on it."""
    memory_id = os.getenv("UNDERCOVER_MEMORY_ID")
    if not memory_id or job.evaluation:
        return None
    with MAKING:
        return open_store(memory_id)


def describe_claim(claim: dict[str, Any]) -> str:
    """Return what we remember of a claim. The story and the documents stay out: a story
    could try to instruct us, and the documents hold medical records."""
    items = [f"{i['description']}, ${i['amount']:,.2f}" for i in claim["items"]]
    return (
        f"Claim {claim['claim_id']}: {claim['summary']}\n"
        f"Benefit claimed: {claim['claim_type'].replace('_', ' ')}\n"
        f"Incident: {claim['incident_date']}, {claim['incident_location']}\n"
        f"Items claimed: {'; '.join(items)}"
    )


def describe_decision(claim_id: str, decision: dict[str, Any]) -> str:
    return (
        f"Decision on claim {claim_id}: {decision['decision']}, "
        f"payout ${decision['payout']:,.2f}\n"
        f"Section: {decision['section']}\n"
        f"Reason: {decision['reason']}"
    )


def save(store: BaseStore, job: Job, found: dict[str, Any]) -> str | None:
    """Save a claim and its decision under its customer, and return what was saved. When
    AgentCore is away the claim keeps its decision, with nothing saved."""
    claim = describe_claim(found["claim"])
    decision = describe_decision(job.claim_id, found["decision"])
    session = (job.customer_id, job.claim_id)
    try:
        store.put(session, "claim", {"message": HumanMessage(claim)})
        store.put(session, "decision", {"message": AIMessage(decision)})
    except AWAY as error:
        logger.warning("Could not save %s to memory: %s", job.claim_id, error)
        return None
    return f"{claim}\n\n{decision}"


def search(store: BaseStore, job: Job, query: str) -> list[str]:
    """Search what we remember of a claim's customer, leaving out the summary of the
    claim itself."""
    customer = ("customers", job.customer_id)
    own = f"/customers/{job.customer_id}/claims/{job.claim_id}"
    try:
        found = store.search(customer, query=query, limit=MOST_FOUND + 1)
    except AWAY as error:
        raise Refused(f"Refused: the memory can't be reached ({error})") from None
    others = [
        item.value["content"]
        for item in found
        if own not in [name.rstrip("/") for name in item.value["namespaces"]]
    ]
    return others[:MOST_FOUND]
