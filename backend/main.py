"""The UnderCover backend."""

import json
import os
import sqlite3
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel, Field

from backend import db, payout

INSTRUCTIONS = Path(__file__).parent / "instructions"
MAX_ATTEMPTS = 2
DOCUMENTS = {"wording": "policy_wording.md", "manual": "claims_manual.md"}
DOCUMENT_NAMES = {"wording": "Policy wording", "manual": "Claims manual"}
Document = Literal["wording", "manual"]
Db = Annotated[sqlite3.Connection, Depends(db.get_db)]


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncGenerator[None]:
    db.init(reset=os.getenv("UNDERCOVER_RESET") == "1")
    yield


app = FastAPI(title="UnderCover", lifespan=lifespan)


class Decision(BaseModel):
    decision: Literal["approve", "decline", "refer"]
    payout: float = Field(ge=0)
    reason: str
    policy_section: str


class Payment(BaseModel):
    amount: float = Field(gt=0)


class SignOff(BaseModel):
    handler_id: str


class Step(BaseModel):
    kind: Literal["tool_call", "tool_result", "reply", "read"]
    content: str


class Read(BaseModel):
    document: Document
    section: str


class NewRun(BaseModel):
    cap: int = Field(ge=1)


class Todo(BaseModel):
    content: str
    status: Literal["to_do", "in_progress", "done", "left_for_handler"]


class Todos(BaseModel):
    todos: list[Todo]


class Finish(BaseModel):
    summary: str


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


def sections(document: Document) -> dict[str, dict[str, str]]:
    """Split a document into its numbered sections, keyed by number."""
    text = (db.DATA / DOCUMENTS[document]).read_text(encoding="utf-8")
    found = {}
    for part in text.split("\n## ")[1:]:
        heading, _, body = part.partition("\n")
        number, _, title = heading.partition(". ")
        found[number] = {"section": number, "title": title, "text": body.strip()}
    return found


@app.get("/api/documents/{document}/sections", operation_id="list_sections")
def list_sections(document: Document) -> list[dict[str, str]]:
    """List the numbered sections of the policy wording or the claims manual."""
    return [
        {"section": s["section"], "title": s["title"]}
        for s in sections(document).values()
    ]


@app.post("/api/claims/{claim_id}/reads", operation_id="read_section")
def read_section(claim_id: str, read: Read, conn: Db) -> dict[str, str]:
    """Read one section of the wording or the manual, recorded on the claim."""
    find_claim(conn, claim_id)
    found = sections(read.document).get(read.section)
    if not found:
        raise HTTPException(404, f"No section {read.section} in the {read.document}")
    conn.execute(
        "INSERT INTO steps (claim_id, kind, content) VALUES (?, 'read', ?)",
        (claim_id, f"{DOCUMENT_NAMES[read.document]} {read.section}. {found['title']}"),
    )
    return found


@app.get("/api/instructions", operation_id="get_instructions")
def get_instructions() -> dict[str, str]:
    """Get the agent's instructions for running the queue and working a claim."""
    return {
        kind: (INSTRUCTIONS / f"{kind}.md").read_text(encoding="utf-8")
        for kind in ("queue", "claim")
    }


def require_status(conn: sqlite3.Connection, claim_id: str, status: str) -> None:
    """Raise a 409 unless the claim is in the given status."""
    current = find_claim(conn, claim_id)["status"]
    if current != status:
        raise HTTPException(409, f"Claim {claim_id} is {current}, not {status}")


def set_status(conn: sqlite3.Connection, claim_id: str, status: str) -> None:
    conn.execute("UPDATE claims SET status = ? WHERE claim_id = ?", (status, claim_id))


@app.post("/api/claims/{claim_id}/payout", operation_id="work_out_payout")
def work_out_payout(claim_id: str, loss: payout.Loss, conn: Db) -> payout.Payout:
    """Work out the payout on a claim with the payout rules, step by step."""
    policy = db.record(conn, "policy", find_claim(conn, claim_id)["policy_id"])
    return payout.work_out_payout(policy, loss, db.approval_limit(conn))


@app.post("/api/claims/{claim_id}/start", operation_id="start_claim")
def start_claim(claim_id: str, conn: Db) -> dict[str, str]:
    """Mark a waiting claim as in progress."""
    require_status(conn, claim_id, "waiting")
    set_status(conn, claim_id, "in_progress")
    return {"status": "in_progress"}


@app.post("/api/claims/{claim_id}/release", operation_id="release_claim")
def release_claim(claim_id: str, conn: Db) -> dict[str, str]:
    """Put a failed claim back in the queue, or leave it for a handler."""
    require_status(conn, claim_id, "in_progress")
    conn.execute(
        "UPDATE claims SET attempts = attempts + 1 WHERE claim_id = ?", (claim_id,)
    )
    attempts = conn.execute(
        "SELECT attempts FROM claims WHERE claim_id = ?", (claim_id,)
    ).fetchone()[0]
    decided = row(conn, "SELECT 1 FROM decisions WHERE claim_id = ?", claim_id)
    status = "waiting" if attempts < MAX_ATTEMPTS and not decided else "needs_handler"
    set_status(conn, claim_id, status)
    return {"status": status}


@app.post("/api/claims/{claim_id}/decision", operation_id="record_decision")
def record_decision(claim_id: str, decision: Decision, conn: Db) -> dict[str, str]:
    """Record the decision on a claim in progress: approve, decline or refer."""
    require_status(conn, claim_id, "in_progress")
    if row(conn, "SELECT 1 FROM decisions WHERE claim_id = ?", claim_id):
        raise HTTPException(409, f"Claim {claim_id} already has a decision")
    amount = decision.payout if decision.decision == "approve" else 0
    conn.execute(
        "INSERT INTO decisions (claim_id, decision, payout, reason, policy_section) "
        "VALUES (?, ?, ?, ?, ?)",
        (claim_id, decision.decision, amount, decision.reason, decision.policy_section),
    )
    if decision.decision != "approve":
        status = "decided"
    elif amount > db.approval_limit(conn):
        status = "awaiting_sign_off"
    else:
        status = "in_progress"
    set_status(conn, claim_id, status)
    return {"status": status}


def approved_payout(conn: sqlite3.Connection, claim_id: str) -> float:
    """Return the payout of an approved claim, or raise a 409."""
    found = row(conn, "SELECT * FROM decisions WHERE claim_id = ?", claim_id)
    if not found or found["decision"] != "approve":
        raise HTTPException(409, f"Claim {claim_id} has no approval to pay")
    return found["payout"]


@app.post("/api/claims/{claim_id}/payment", operation_id="pay_claim")
def pay_claim(claim_id: str, payment: Payment, conn: Db) -> dict[str, str]:
    """Pay the approved payout on a claim; payouts over the limit need sign-off."""
    approved = approved_payout(conn, claim_id)
    if payment.amount != approved:
        raise HTTPException(400, f"The approved payout is {approved:.2f}")
    if approved > db.approval_limit(conn):
        raise HTTPException(403, "This payout is over the limit and needs sign-off")
    require_status(conn, claim_id, "in_progress")
    conn.execute(
        "INSERT INTO payments (claim_id, amount) VALUES (?, ?)", (claim_id, approved)
    )
    set_status(conn, claim_id, "decided")
    return {"status": "decided"}


@app.post("/api/claims/{claim_id}/sign-off", operation_id="sign_off")
def sign_off(claim_id: str, sign_off: SignOff, conn: Db) -> dict[str, str]:
    """Sign off a payout over the limit as a handler, and pay it."""
    require_status(conn, claim_id, "awaiting_sign_off")
    handler = db.record(conn, "handler", sign_off.handler_id)
    if not handler or not handler["can_approve_over_limit"]:
        raise HTTPException(403, f"{sign_off.handler_id} cannot sign off payouts")
    conn.execute(
        "INSERT INTO payments (claim_id, amount, signed_off_by) VALUES (?, ?, ?)",
        (claim_id, approved_payout(conn, claim_id), sign_off.handler_id),
    )
    set_status(conn, claim_id, "decided")
    return {"status": "decided"}


@app.get("/api/handlers", operation_id="list_handlers")
def list_handlers(conn: Db) -> list[dict[str, Any]]:
    """List the claims handlers."""
    rows = conn.execute("SELECT data FROM records WHERE kind = 'handler' ORDER BY id")
    return [json.loads(found["data"]) for found in rows]


@app.post("/api/claims/{claim_id}/steps", operation_id="add_step")
def add_step(claim_id: str, step: Step, conn: Db) -> dict[str, str]:
    """Record one step the agent took on a claim."""
    find_claim(conn, claim_id)
    conn.execute(
        "INSERT INTO steps (claim_id, kind, content) VALUES (?, ?, ?)",
        (claim_id, step.kind, step.content),
    )
    return {"status": "recorded"}


@app.get("/api/claims/{claim_id}/steps", operation_id="list_steps")
def list_steps(claim_id: str, conn: Db) -> list[dict[str, Any]]:
    """List the steps the agent took on a claim, oldest first."""
    find_claim(conn, claim_id)
    rows = conn.execute(
        "SELECT id, kind, content, created_at FROM steps "
        "WHERE claim_id = ? ORDER BY id",
        (claim_id,),
    )
    return [dict(found) for found in rows]


def find_run(conn: sqlite3.Connection, run_id: int) -> dict[str, Any]:
    """Return a run, or raise a 404."""
    found = conn.execute("SELECT * FROM runs WHERE run_id = ?", (run_id,)).fetchone()
    if not found:
        raise HTTPException(404, f"No run {run_id}")
    return dict(found)


@app.post("/api/runs", operation_id="start_run")
def start_run(new_run: NewRun, conn: Db) -> dict[str, int]:
    """Start a run of the agent over the queue, capped at a number of claims."""
    cursor = conn.execute("INSERT INTO runs (cap) VALUES (?)", (new_run.cap,))
    return {"run_id": cursor.lastrowid or 0}


@app.put("/api/runs/{run_id}/todos", operation_id="set_todos")
def set_todos(run_id: int, todos: Todos, conn: Db) -> dict[str, str]:
    """Replace the to-do list of a run."""
    find_run(conn, run_id)
    conn.execute("DELETE FROM todos WHERE run_id = ?", (run_id,))
    conn.executemany(
        "INSERT INTO todos VALUES (?, ?, ?, ?)",
        [(run_id, i, t.content, t.status) for i, t in enumerate(todos.todos)],
    )
    return {"status": "recorded"}


@app.post("/api/runs/{run_id}/finish", operation_id="finish_run")
def finish_run(run_id: int, finish: Finish, conn: Db) -> dict[str, str]:
    """Finish a run with a short summary for the handlers."""
    find_run(conn, run_id)
    conn.execute(
        "UPDATE runs SET summary = ?, finished_at = CURRENT_TIMESTAMP WHERE run_id = ?",
        (finish.summary, run_id),
    )
    return {"status": "finished"}


@app.get("/api/runs/current", operation_id="get_current_run")
def get_current_run(conn: Db) -> dict[str, Any] | None:
    """Get the latest run with its to-do list, or null before the first run."""
    found = conn.execute("SELECT run_id FROM runs ORDER BY run_id DESC").fetchone()
    if not found:
        return None
    rows = conn.execute(
        "SELECT content, status FROM todos WHERE run_id = ? ORDER BY position",
        (found["run_id"],),
    )
    return {**find_run(conn, found["run_id"]), "todos": [dict(r) for r in rows]}
