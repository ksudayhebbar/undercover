"""Records decisions for the tests, each approval with the calculation it needs."""

from sqlalchemy import update

from backend import db

COMPLETE = {
    "decision": "approve",
    "payout": 420,
    "section": "Section 3",
    "reason": "Covered.",
    "decided_by": "UnderCover Agent, configuration version 1",
}


def calculate(claim_id, payout):
    """Put a calculation on file for a claim's current attempt."""
    lines = [{"step": "A stay in hospital", "amount": payout}]
    query = update(db.claims).where(db.claims.c.claim_id == claim_id)
    with db.engine().begin() as conn:
        conn.execute(query.values(calculation={"lines": lines, "payout": payout}))


def record(client, claim_id, **made):
    """Record a decision on a claim in progress."""
    made = {**COMPLETE, **made}
    if made["decision"] == "approve":
        calculate(claim_id, made["payout"])
    return client.post(f"/api/claims/{claim_id}/decision", json=made)
