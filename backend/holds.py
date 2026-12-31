"""Who is working a claim. The agent holds a claim while it works it and says so every
minute, so a claim has one worker wherever the agent runs, and a hold the agent has gone
quiet on comes to an end by itself."""

from collections.abc import Iterable
from datetime import timedelta

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from sqlalchemy import (
    ColumnElement,
    Connection,
    Update,
    and_,
    false,
    func,
    not_,
    select,
    update,
)

from backend import db
from backend.auth import AGENT
from backend.db import Db

router = APIRouter(dependencies=AGENT)

# The agent checks in every minute
QUIET = timedelta(minutes=5)


class Holder(BaseModel):
    holder: str


def is_held() -> ColumnElement[bool]:
    """Say whether a claim is being worked."""
    heard = func.coalesce(db.claims.c.held_at > db.now() - QUIET, false())
    return and_(db.claims.c.held_by.is_not(None), heard)


def held_by(claim_id: str, holder: str) -> Update:
    """Return a change to a claim that one holder still has."""
    return update(db.claims).where(
        db.claims.c.claim_id == claim_id, db.claims.c.held_by == holder
    )


def let_go_of_runs(conn: Connection, run_ids: Iterable[int]) -> None:
    """Free the claims that stopped runs were working."""
    for run_id in run_ids:
        theirs = db.claims.c.held_by.startswith(f"run-{run_id}-", autoescape=True)
        conn.execute(update(db.claims).where(theirs).values(held_by=None, held_at=None))


@router.post("/api/claims/{claim_id}/take", operation_id="take_claim")
def take_claim(claim_id: str, new: Holder, conn: Db) -> dict[str, str]:
    """Take a claim to work it, unless it is being worked."""
    query = update(db.claims).where(db.claims.c.claim_id == claim_id, not_(is_held()))
    if not conn.execute(query.values(held_by=new.holder, held_at=db.now())).rowcount:
        known = select(db.claims.c.claim_id).where(db.claims.c.claim_id == claim_id)
        if conn.scalar(known) is None:
            raise HTTPException(404, f"No claim {claim_id}")
        raise HTTPException(409, f"Claim {claim_id} is already being worked")
    return {"status": "taken"}


@router.post("/api/claims/{claim_id}/keep", operation_id="keep_claim")
def keep_claim(claim_id: str, holder: Holder, conn: Db) -> dict[str, str]:
    """Say that a claim is still being worked, or learn that it was lost."""
    query = held_by(claim_id, holder.holder).values(held_at=db.now())
    if not conn.execute(query).rowcount:
        raise HTTPException(409, f"Claim {claim_id} is held by another worker")
    return {"status": "kept"}


@router.post("/api/claims/{claim_id}/let-go", operation_id="let_go_of_claim")
def let_go_of_claim(claim_id: str, holder: Holder, conn: Db) -> dict[str, str]:
    """Let go of a claim once its work is over."""
    query = held_by(claim_id, holder.holder).values(held_by=None, held_at=None)
    conn.execute(query)
    return {"status": "free"}
