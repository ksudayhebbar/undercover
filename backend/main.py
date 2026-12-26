"""The UnderCover backend."""

import logging
import os
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Any, Literal
from uuid import uuid4

import httpx
from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import Connection, Table, delete, func, insert, select, update

from backend import db, payout

INSTRUCTIONS = Path(__file__).parent / "instructions"
MAX_ATTEMPTS = 2
AGENT_URL = "http://127.0.0.1:8002"
DOCUMENTS = {"wording": "policy_wording.md", "manual": "claims_manual.md"}
DOCUMENT_NAMES = {"wording": "Policy wording", "manual": "Claims manual"}
Document = Literal["wording", "manual"]
# The function scope commits before the response goes out
Db = Annotated[Connection, Depends(db.get_db, scope="function")]


logger = logging.getLogger("uvicorn.error")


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


def row(conn: Connection, table: Table, claim_id: str) -> dict[str, Any] | None:
    """Return a claim's row in a table as a dictionary, or None."""
    query = select(table).where(table.c.claim_id == claim_id)
    found = conn.execute(query).mappings().first()
    return dict(found) if found else None


def find_claim(conn: Connection, claim_id: str) -> dict[str, Any]:
    """Return a claim with its status, or raise a 404."""
    found = row(conn, db.claims, claim_id)
    if not found:
        raise HTTPException(404, f"No claim {claim_id}")
    return {**found["data"], "status": found["status"]}


@app.get("/api/health", operation_id="health")
def health() -> dict[str, str]:
    """Check that the backend is running."""
    return {"status": "ok"}


@app.get("/api/claims", operation_id="list_claims")
def list_claims(conn: Db) -> list[dict[str, Any]]:
    """List the claims queue in order, with each claim's status and decision."""
    customers = db.records_of(conn, "customer")
    rows = conn.execute(
        select(
            db.claims.c.status,
            db.claims.c.data,
            db.decisions.c.decision,
            db.decisions.c.payout,
        )
        .outerjoin(db.decisions, db.decisions.c.claim_id == db.claims.c.claim_id)
        .order_by(db.claims.c.position)
    )
    return [
        {
            "claim_id": found.data["claim_id"],
            "customer_name": customers[found.data["customer_id"]]["name"],
            "claim_type": found.data["claim_type"],
            "summary": found.data["summary"],
            "submitted_on": found.data["submitted_on"],
            "amount_claimed": found.data["amount_claimed"],
            "status": found.status,
            "decision": found.decision,
            "payout": found.payout,
        }
        for found in rows
    ]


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
        "decision": row(conn, db.decisions, claim_id),
        "sign_off": row(conn, db.sign_offs, claim_id),
        "payment": row(conn, db.payments, claim_id),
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
    content = f"{DOCUMENT_NAMES[read.document]} {read.section}. {found['title']}"
    conn.execute(
        insert(db.steps).values(claim_id=claim_id, kind="read", content=content)
    )
    return found


@app.get("/api/instructions", operation_id="get_instructions")
def get_instructions() -> dict[str, str]:
    """Get the agent's instructions for running the queue and working a claim."""
    return {
        kind: (INSTRUCTIONS / f"{kind}.md").read_text(encoding="utf-8")
        for kind in ("queue", "claim")
    }


def lock_claim(conn: Connection, claim_id: str) -> None:
    """Hold a claim until the request ends, so two requests can't both act on it."""
    query = select(db.claims.c.claim_id).where(db.claims.c.claim_id == claim_id)
    conn.execute(query.with_for_update())


def require_status(conn: Connection, claim_id: str, status: str) -> None:
    """Raise a 409 unless the claim is in the given status."""
    current = find_claim(conn, claim_id)["status"]
    if current != status:
        raise HTTPException(409, f"Claim {claim_id} is {current}, not {status}")


def set_thread(conn: Connection, claim_id: str, thread_id: str | None) -> None:
    conn.execute(
        update(db.claims)
        .where(db.claims.c.claim_id == claim_id)
        .values(thread_id=thread_id)
    )


def set_status(conn: Connection, claim_id: str, status: str) -> None:
    conn.execute(
        update(db.claims).where(db.claims.c.claim_id == claim_id).values(status=status)
    )


@app.post("/api/claims/{claim_id}/payout", operation_id="work_out_payout")
def work_out_payout(claim_id: str, loss: payout.Loss, conn: Db) -> payout.Payout:
    """Work out the payout on a claim with the payout rules, step by step."""
    policy = db.record(conn, "policy", find_claim(conn, claim_id)["policy_id"])
    return payout.work_out_payout(policy, loss, db.approval_limit(conn))


@app.post("/api/claims/{claim_id}/start", operation_id="start_claim")
def start_claim(claim_id: str, conn: Db) -> dict[str, str]:
    """Mark a waiting claim as in progress, on a new thread for the agent."""
    lock_claim(conn, claim_id)
    require_status(conn, claim_id, "waiting")
    thread_id = f"{claim_id}-{uuid4().hex[:8]}"
    set_status(conn, claim_id, "in_progress")
    set_thread(conn, claim_id, thread_id)
    return {"status": "in_progress", "thread_id": thread_id}


@app.post("/api/claims/{claim_id}/release", operation_id="release_claim")
def release_claim(claim_id: str, conn: Db) -> dict[str, str]:
    """Put a failed claim back in the queue, or leave it for a handler."""
    require_status(conn, claim_id, "in_progress")
    attempts = conn.execute(
        update(db.claims)
        .where(db.claims.c.claim_id == claim_id)
        .values(attempts=db.claims.c.attempts + 1)
        .returning(db.claims.c.attempts)
    ).scalar_one()
    decided = row(conn, db.decisions, claim_id)
    status = "waiting" if attempts < MAX_ATTEMPTS and not decided else "needs_handler"
    set_status(conn, claim_id, status)
    set_thread(conn, claim_id, None)
    return {"status": status}


@app.post("/api/claims/{claim_id}/decision", operation_id="record_decision")
def record_decision(claim_id: str, decision: Decision, conn: Db) -> dict[str, Any]:
    """Record the decision on a claim in progress; the same decision again is done."""
    lock_claim(conn, claim_id)
    payout = round(decision.payout, 2) if decision.decision == "approve" else 0
    recorded = row(conn, db.decisions, claim_id)
    if recorded:
        if (recorded["decision"], recorded["payout"]) != (decision.decision, payout):
            raise HTTPException(409, f"Claim {claim_id} already has a decision")
        return find_claim(conn, claim_id)
    require_status(conn, claim_id, "in_progress")
    values = {**decision.model_dump(), "payout": payout}
    conn.execute(insert(db.decisions).values(claim_id=claim_id, **values))
    if decision.decision != "approve":
        set_status(conn, claim_id, "decided")
    elif payout > db.approval_limit(conn):
        set_status(conn, claim_id, "awaiting_sign_off")
    return find_claim(conn, claim_id)


def approved_payout(conn: Connection, claim_id: str) -> float:
    """Return the payout of an approved claim, or raise a 409."""
    found = row(conn, db.decisions, claim_id)
    if not found or found["decision"] != "approve":
        raise HTTPException(409, f"Claim {claim_id} has no approval to pay")
    return found["payout"]


@app.post("/api/claims/{claim_id}/payment", operation_id="pay_claim")
def pay_claim(claim_id: str, payment: Payment, conn: Db) -> dict[str, Any]:
    """Pay the approved payout on a claim once; over the limit it needs sign-off."""
    lock_claim(conn, claim_id)
    approved = approved_payout(conn, claim_id)
    if payment.amount != approved:
        raise HTTPException(400, f"The approved payout is {approved:.2f}")
    if row(conn, db.payments, claim_id):
        return find_claim(conn, claim_id)
    signed = row(conn, db.sign_offs, claim_id)
    if approved > db.approval_limit(conn) and not signed:
        raise HTTPException(403, "This payout is over the limit and needs sign-off")
    require_status(conn, claim_id, "in_progress")
    values = {**(signed or {}), "claim_id": claim_id, "amount": approved}
    conn.execute(insert(db.payments).values(values))
    set_status(conn, claim_id, "decided")
    return find_claim(conn, claim_id)


@app.post("/api/claims/{claim_id}/sign-off", operation_id="sign_off")
def sign_off(
    claim_id: str, sign_off: SignOff, conn: Db, background: BackgroundTasks
) -> dict[str, Any]:
    """Sign off a payout over the limit as a handler, for the agent to pay."""
    lock_claim(conn, claim_id)
    require_status(conn, claim_id, "awaiting_sign_off")
    handler = db.record(conn, "handler", sign_off.handler_id)
    if not handler or not handler["can_approve_over_limit"]:
        raise HTTPException(403, f"{sign_off.handler_id} cannot sign off payouts")
    conn.execute(
        insert(db.sign_offs).values(
            claim_id=claim_id, signed_off_by=sign_off.handler_id
        )
    )
    set_status(conn, claim_id, "in_progress")
    # Runs after the sign-off is committed and the response is sent
    background.add_task(call_agent, claim_id)
    return find_claim(conn, claim_id)


def call_agent(claim_id: str) -> None:
    """Ask the agent's service to pick a claim up. If it can't be reached, the
    agent's next run does."""
    url = os.getenv("UNDERCOVER_AGENT", AGENT_URL)
    try:
        httpx.post(f"{url}/claims/{claim_id}/resume", timeout=5).raise_for_status()
    except httpx.HTTPError as error:
        logger.warning("The agent did not pick up %s: %s", claim_id, error)


@app.get("/api/threads", operation_id="list_threads")
def list_threads(conn: Db) -> list[dict[str, Any]]:
    """List the claims in progress, each with its thread and any sign-off."""
    rows = conn.execute(
        select(
            db.claims.c.claim_id, db.claims.c.thread_id, db.sign_offs.c.signed_off_by
        )
        .outerjoin(db.sign_offs, db.sign_offs.c.claim_id == db.claims.c.claim_id)
        .where(db.claims.c.status == "in_progress")
        .order_by(db.claims.c.position)
    )
    return [dict(found) for found in rows.mappings()]


@app.get("/api/handlers", operation_id="list_handlers")
def list_handlers(conn: Db) -> list[dict[str, Any]]:
    """List the claims handlers."""
    return list(db.records_of(conn, "handler").values())


@app.post("/api/claims/{claim_id}/steps", operation_id="add_step")
def add_step(claim_id: str, step: Step, conn: Db) -> dict[str, str]:
    """Record one step the agent took on a claim."""
    find_claim(conn, claim_id)
    conn.execute(insert(db.steps).values(claim_id=claim_id, **step.model_dump()))
    return {"status": "recorded"}


@app.get("/api/claims/{claim_id}/steps", operation_id="list_steps")
def list_steps(claim_id: str, conn: Db) -> list[dict[str, Any]]:
    """List the steps the agent took on a claim, oldest first."""
    find_claim(conn, claim_id)
    rows = conn.execute(
        select(db.steps).where(db.steps.c.claim_id == claim_id).order_by(db.steps.c.id)
    )
    return [dict(found) for found in rows.mappings()]


def find_run(conn: Connection, run_id: int) -> dict[str, Any]:
    """Return a run, or raise a 404."""
    query = select(db.runs).where(db.runs.c.run_id == run_id)
    found = conn.execute(query).mappings().first()
    if not found:
        raise HTTPException(404, f"No run {run_id}")
    return dict(found)


@app.post("/api/runs", operation_id="start_run")
def start_run(new_run: NewRun, conn: Db) -> dict[str, int]:
    """Start a run of the agent over the queue, capped at a number of claims."""
    query = insert(db.runs).values(cap=new_run.cap).returning(db.runs.c.run_id)
    return {"run_id": conn.execute(query).scalar_one()}


@app.put("/api/runs/{run_id}/todos", operation_id="set_todos")
def set_todos(run_id: int, todos: Todos, conn: Db) -> dict[str, str]:
    """Replace the to-do list of a run."""
    find_run(conn, run_id)
    conn.execute(delete(db.todos).where(db.todos.c.run_id == run_id))
    if todos.todos:
        rows = [
            {"run_id": run_id, "position": i, **todo.model_dump()}
            for i, todo in enumerate(todos.todos)
        ]
        conn.execute(insert(db.todos), rows)
    return {"status": "recorded"}


@app.post("/api/runs/{run_id}/finish", operation_id="finish_run")
def finish_run(run_id: int, finish: Finish, conn: Db) -> dict[str, str]:
    """Finish a run with a short summary for the handlers."""
    find_run(conn, run_id)
    conn.execute(
        update(db.runs)
        .where(db.runs.c.run_id == run_id)
        .values(summary=finish.summary, finished_at=db.now())
    )
    return {"status": "finished"}


@app.get("/api/runs/current", operation_id="get_current_run")
def get_current_run(conn: Db) -> dict[str, Any] | None:
    """Get the latest run with its to-do list, or null before the first run."""
    run_id = conn.scalar(select(func.max(db.runs.c.run_id)))
    if run_id is None:
        return None
    rows = conn.execute(
        select(db.todos.c.content, db.todos.c.status)
        .where(db.todos.c.run_id == run_id)
        .order_by(db.todos.c.position)
    )
    todos = [dict(found) for found in rows.mappings()]
    return {**find_run(conn, run_id), "todos": todos}
