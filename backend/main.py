"""The UnderCover backend."""

import json
import os
import sqlite3
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Any

from fastapi import Depends, FastAPI, HTTPException

from backend import db

INSTRUCTIONS = Path(__file__).parent / "instructions.md"
Db = Annotated[sqlite3.Connection, Depends(db.get_db)]


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncGenerator[None]:
    db.init(reset=os.getenv("UNDERCOVER_RESET") == "1")
    yield


app = FastAPI(title="UnderCover", lifespan=lifespan)


def row(conn: sqlite3.Connection, sql: str, claim_id: str) -> dict[str, Any] | None:
    """Return one row for a claim as a dictionary, or None."""
    found = conn.execute(sql, (claim_id,)).fetchone()
    return dict(found) if found else None


def find_claim(conn: sqlite3.Connection, claim_id: str) -> dict[str, Any]:
    """Return a claim with its status, or raise a 404."""
    found = row(conn, "SELECT status, data FROM claims WHERE claim_id = ?", claim_id)
    if not found:
        raise HTTPException(404, f"No claim {claim_id}")
    return {**json.loads(found["data"]), "status": found["status"]}


@app.get("/api/health", operation_id="health")
def health() -> dict[str, str]:
    """Check that the backend is running."""
    return {"status": "ok"}


@app.get("/api/claims", operation_id="list_claims")
def list_claims(conn: Db) -> list[dict[str, Any]]:
    """List the claims queue in order, with each claim's status and decision."""
    rows = conn.execute(
        "SELECT c.status, c.data, d.decision, d.payout FROM claims c "
        "LEFT JOIN decisions d USING (claim_id) ORDER BY c.position"
    ).fetchall()
    claims = []
    for found in rows:
        claim = json.loads(found["data"])
        customer = db.record(conn, "customer", claim["customer_id"])
        claims.append(
            {
                "claim_id": claim["claim_id"],
                "customer_name": customer["name"],
                "claim_type": claim["claim_type"],
                "summary": claim["summary"],
                "submitted_on": claim["submitted_on"],
                "amount_claimed": claim["amount_claimed"],
                "status": found["status"],
                "decision": found["decision"],
                "payout": found["payout"],
            }
        )
    return claims


@app.get("/api/claims/{claim_id}", operation_id="get_claim")
def get_claim(claim_id: str, conn: Db) -> dict[str, Any]:
    """Get a claim in full, with its policy, plan, customer and decision."""
    claim = find_claim(conn, claim_id)
    policy = db.record(conn, "policy", claim["policy_id"])
    return {
        "claim": claim,
        "policy": policy,
        "plan": db.record(conn, "plan", policy["plan"]),
        "add_ons": [db.record(conn, "add_on", a) for a in policy["add_ons"]],
        "customer": db.record(conn, "customer", claim["customer_id"]),
        "approval_limit": db.approval_limit(conn),
        "decision": row(conn, "SELECT * FROM decisions WHERE claim_id = ?", claim_id),
        "payment": row(conn, "SELECT * FROM payments WHERE claim_id = ?", claim_id),
    }


@app.get("/api/policy-wording", operation_id="get_policy_wording")
def get_policy_wording() -> dict[str, str]:
    """Get the policy wording that every decision follows."""
    return {"text": (db.DATA / "policy_wording.md").read_text(encoding="utf-8")}


@app.get("/api/instructions", operation_id="get_instructions")
def get_instructions() -> dict[str, str]:
    """Get the UnderCover Agent's instructions."""
    return {"text": INSTRUCTIONS.read_text(encoding="utf-8")}
