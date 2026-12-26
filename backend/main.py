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
from sqlalchemy import (
    Connection,
    RowMapping,
    Table,
    delete,
    func,
    insert,
    select,
    tuple_,
    update,
)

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


class RunClaim(BaseModel):
    claim_id: str


class Finish(BaseModel):
    summary: str


def row(conn: Connection, table: Table, claim_id: str) -> dict[str, Any] | None:
    """Return a claim's row in a table as a dictionary, or None."""
    query = select(table).where(table.c.claim_id == claim_id)
    found = conn.execute(query).mappings().first()
    return dict(found) if found else None


def claim_from(claim: RowMapping) -> dict[str, Any]:
    """Return a claim's data with its status."""
    return {**claim["data"], "status": claim["status"]}


def find_claim(conn: Connection, claim_id: str, lock: bool = False) -> dict[str, Any]:
    """Return a claim with its status, or raise a 404. A lock holds it until the
    request ends, so two requests can't both act on it."""
    query = select(db.claims).where(db.claims.c.claim_id == claim_id)
    found = conn.execute(query.with_for_update() if lock else query).mappings().first()
    if not found:
        raise HTTPException(404, f"No claim {claim_id}")
    return claim_from(found)


def claim_in(conn: Connection, claim_id: str, status: str) -> dict[str, Any]:
    """Lock and return a claim, or raise a 409 unless it is in the given status."""
    claim = find_claim(conn, claim_id, lock=True)
    require_status(claim, status)
    return claim


def require_status(claim: dict[str, Any], status: str) -> None:
    """Raise a 409 unless the claim is in the given status."""
    if claim["status"] != status:
        problem = f"Claim {claim['claim_id']} is {claim['status']}, not {status}"
        raise HTTPException(409, problem)


def update_claim(conn: Connection, claim_id: str, **values: Any) -> dict[str, Any]:
    """Change a claim and return it."""
    query = update(db.claims).where(db.claims.c.claim_id == claim_id).values(**values)
    return claim_from(conn.execute(query.returning(db.claims)).mappings().one())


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
    found = claim_so_far(conn, claim_id)
    claim = found["claim"]
    keys = [("policy", claim["policy_id"]), ("customer", claim["customer_id"])]
    query = select(db.records).where(
        tuple_(db.records.c.kind, db.records.c.id).in_(keys)
        | db.records.c.kind.in_(["plan", "add_on", "company"])
    )
    records = {(r.kind, r.id): r.data for r in conn.execute(query)}
    policy = records["policy", claim["policy_id"]]
    return {
        **found,
        "policy": policy,
        "plan": records["plan", policy["plan"]],
        "add_ons": [records["add_on", add_on] for add_on in policy["add_ons"]],
        "customer": records["customer", claim["customer_id"]],
        "approval_limit": records["company", "company"]["payout_approval_limit"],
    }


def claim_so_far(conn: Connection, claim_id: str) -> dict[str, Any]:
    """Return a claim with its decision, sign-off and payment, each None until made.
    One query, so the claim's status always matches the rest."""
    tables = {
        "decision": db.decisions,
        "sign_off": db.sign_offs,
        "payment": db.payments,
    }
    columns = [c.label(f"{name}.{c.name}") for name, t in tables.items() for c in t.c]
    joined = db.claims
    for table in tables.values():
        joined = joined.outerjoin(table, table.c.claim_id == db.claims.c.claim_id)
    query = select(db.claims, *columns).select_from(joined)
    found = (
        conn.execute(query.where(db.claims.c.claim_id == claim_id)).mappings().first()
    )
    if not found:
        raise HTTPException(404, f"No claim {claim_id}")
    made = {
        name: {c.name: found[f"{name}.{c.name}"] for c in table.c}
        if found[f"{name}.claim_id"]
        else None
        for name, table in tables.items()
    }
    return {"claim": claim_from(found), **made}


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


@app.post("/api/claims/{claim_id}/payout", operation_id="work_out_payout")
def work_out_payout(claim_id: str, loss: payout.Loss, conn: Db) -> payout.Payout:
    """Work out the payout on a claim with the payout rules, step by step."""
    policy = db.record(conn, "policy", find_claim(conn, claim_id)["policy_id"])
    return payout.work_out_payout(policy, loss, db.approval_limit(conn))


@app.post("/api/claims/{claim_id}/start", operation_id="start_claim")
def start_claim(claim_id: str, conn: Db) -> dict[str, str]:
    """Mark a waiting claim as in progress, on a new thread for the agent."""
    claim_in(conn, claim_id, "waiting")
    thread_id = f"{claim_id}-{uuid4().hex[:8]}"
    update_claim(conn, claim_id, status="in_progress", thread_id=thread_id)
    return {"status": "in_progress", "thread_id": thread_id}


@app.post("/api/claims/{claim_id}/release", operation_id="release_claim")
def release_claim(claim_id: str, conn: Db) -> dict[str, str]:
    """Put a failed claim back in the queue, or leave it for a handler."""
    claim_in(conn, claim_id, "in_progress")
    attempts = conn.execute(
        update(db.claims)
        .where(db.claims.c.claim_id == claim_id)
        .values(attempts=db.claims.c.attempts + 1)
        .returning(db.claims.c.attempts)
    ).scalar_one()
    decided = row(conn, db.decisions, claim_id)
    status = "waiting" if attempts < MAX_ATTEMPTS and not decided else "needs_handler"
    update_claim(conn, claim_id, status=status, thread_id=None)
    return {"status": status}


@app.post("/api/claims/{claim_id}/decision", operation_id="record_decision")
def record_decision(claim_id: str, decision: Decision, conn: Db) -> dict[str, Any]:
    """Record the decision on a claim in progress; the same decision again is done."""
    claim = find_claim(conn, claim_id, lock=True)
    payout = round(decision.payout, 2) if decision.decision == "approve" else 0
    recorded = row(conn, db.decisions, claim_id)
    if recorded:
        if (recorded["decision"], recorded["payout"]) != (decision.decision, payout):
            raise HTTPException(409, f"Claim {claim_id} already has a decision")
        return claim
    require_status(claim, "in_progress")
    values = {**decision.model_dump(), "payout": payout}
    conn.execute(insert(db.decisions).values(claim_id=claim_id, **values))
    if decision.decision != "approve":
        return update_claim(conn, claim_id, status="decided")
    if payout > db.approval_limit(conn):
        return update_claim(conn, claim_id, status="awaiting_sign_off")
    return claim


@app.post("/api/claims/{claim_id}/payment", operation_id="pay_claim")
def pay_claim(claim_id: str, payment: Payment, conn: Db) -> dict[str, Any]:
    """Pay the approved payout on a claim once; over the limit it needs sign-off."""
    claim = find_claim(conn, claim_id, lock=True)
    found = claim_so_far(conn, claim_id)
    decision, signed = found["decision"], found["sign_off"]
    if not decision or decision["decision"] != "approve":
        raise HTTPException(409, f"Claim {claim_id} has no approval to pay")
    if payment.amount != decision["payout"]:
        raise HTTPException(400, f"The approved payout is {decision['payout']:.2f}")
    if found["payment"]:
        return claim
    if not signed and payment.amount > db.approval_limit(conn):
        raise HTTPException(403, "This payout is over the limit and needs sign-off")
    require_status(claim, "in_progress")
    values = {**(signed or {}), "claim_id": claim_id, "amount": payment.amount}
    conn.execute(insert(db.payments).values(values))
    return update_claim(conn, claim_id, status="decided")


@app.post("/api/claims/{claim_id}/sign-off", operation_id="sign_off")
def sign_off(
    claim_id: str, sign_off: SignOff, conn: Db, background: BackgroundTasks
) -> dict[str, Any]:
    """Sign off a payout over the limit as a handler, for the agent to pay."""
    claim_in(conn, claim_id, "awaiting_sign_off")
    handler = db.record(conn, "handler", sign_off.handler_id)
    if not handler or not handler["can_approve_over_limit"]:
        raise HTTPException(403, f"{sign_off.handler_id} cannot sign off payouts")
    conn.execute(
        insert(db.sign_offs).values(
            claim_id=claim_id, signed_off_by=sign_off.handler_id
        )
    )
    # Runs after the sign-off is committed and the response is sent
    background.add_task(call_agent, claim_id)
    return update_claim(conn, claim_id, status="in_progress")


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


def worked_by(conn: Connection, run_id: int) -> list[str]:
    """Return the ids of the claims a run has worked."""
    query = select(db.run_claims.c.claim_id).where(db.run_claims.c.run_id == run_id)
    return list(conn.scalars(query.order_by(db.run_claims.c.claim_id)))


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


@app.post("/api/runs/{run_id}/claims", operation_id="add_run_claim")
def add_run_claim(run_id: int, claim: RunClaim, conn: Db) -> dict[str, str]:
    """Record that a run is working a claim, which counts towards its cap once."""
    find_run(conn, run_id)
    if claim.claim_id not in worked_by(conn, run_id):
        values = {"run_id": run_id, "claim_id": claim.claim_id}
        conn.execute(insert(db.run_claims).values(values))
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
    """Get the latest run with its to-dos and claims, or null before the first run."""
    run_id = conn.scalar(select(func.max(db.runs.c.run_id)))
    if run_id is None:
        return None
    rows = conn.execute(
        select(db.todos.c.content, db.todos.c.status)
        .where(db.todos.c.run_id == run_id)
        .order_by(db.todos.c.position)
    )
    todos = [dict(found) for found in rows.mappings()]
    worked = worked_by(conn, run_id)
    return {**find_run(conn, run_id), "todos": todos, "worked": worked}
