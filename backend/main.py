"""The UnderCover backend."""

import os
from asyncio import Semaphore
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import timedelta
from typing import Any, Literal
from uuid import uuid4

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from mangum import Mangum
from pydantic import BaseModel, Field
from sqlalchemy import (
    Connection,
    RowMapping,
    Table,
    insert,
    select,
    tuple_,
    update,
)
from starlette.convertors import Convertor, register_url_convertor

from backend import (
    agent_api,
    configuration,
    db,
    documents,
    evaluations,
    improvement,
    payout,
    runs,
    settings,
)
from backend.auth import AGENT, EITHER, HANDLER, SeniorHandler
from backend.db import Db

DASHBOARD = db.ROOT / "dashboard" / "dist"

MAX_ATTEMPTS = 2


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
    app.state.slots = Semaphore(db.POOL_SIZE)  # one for each event loop
    db.init(reset=os.getenv("UNDERCOVER_RESET") == "1")
    yield


class PagePath(Convertor[str]):
    """Matches any path but the API's."""

    regex = r"(?!api(?:/|$)).*"

    def convert(self, value: str) -> str:
        return value

    def to_string(self, value: str) -> str:
        return value


register_url_convertor("page", PagePath())

# FastAPI's own pages give way to the dashboard's
app = FastAPI(
    title="UnderCover",
    lifespan=lifespan,
    openapi_url=None if DASHBOARD.is_dir() else "/openapi.json",
)
# Lambda never runs the lifespan
app.state.slots = Semaphore(db.POOL_SIZE)
app.include_router(agent_api.router)
app.include_router(runs.router)
app.include_router(evaluations.router)
app.include_router(configuration.router)
app.include_router(improvement.router)
app.include_router(settings.router)


class Decision(BaseModel):
    decision: Literal["approve", "decline", "refer"]
    payout: float = Field(ge=0)
    reason: str
    policy_section: str


class Payment(BaseModel):
    amount: float = Field(gt=0)


class Step(BaseModel):
    kind: Literal["check", "tool_call", "tool_result", "reply", "read"]
    content: str


class Read(BaseModel):
    document: documents.Name
    section: str


class Work(BaseModel):
    run_id: int | None
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)
    cost: float = Field(ge=0)
    seconds: float = Field(ge=0)
    steps: list[Step]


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


@app.get("/api/claims", operation_id="list_claims", dependencies=HANDLER)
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
        .where(db.claims.c.run_id.is_(None))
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


@app.get("/api/claims/{claim_id}", operation_id="get_claim", dependencies=EITHER)
def get_claim(claim_id: str, conn: Db) -> dict[str, Any]:
    """Get a claim in full, with its policy, plan, customer and decision."""
    found = claim_so_far(conn, claim_id)
    claim = found["claim"]
    keys = [("policy", claim["policy_id"]), ("customer", claim["customer_id"])]
    query = select(db.records).where(
        tuple_(db.records.c.kind, db.records.c.id).in_(keys)
        | db.records.c.kind.in_(["plan", "add_on"])
    )
    records = {(r.kind, r.id): r.data for r in conn.execute(query)}
    policy = records["policy", claim["policy_id"]]
    return {
        **found,
        "policy": policy,
        "plan": records["plan", policy["plan"]],
        "add_ons": [records["add_on", add_on] for add_on in policy["add_ons"]],
        "customer": records["customer", claim["customer_id"]],
        "approval_limit": limit_on(conn, found["decision"]),
    }


def limit_on(conn: Connection, decision: dict[str, Any] | None) -> float:
    """Return the approval limit a decision was made under, or the one set now."""
    if decision:
        return decision["approval_limit"]
    return settings.read(conn)["approval_limit"]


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
    return {"claim": claim_from(found), "run_id": found["run_id"], **made}


@app.get("/api/policies/{policy_id}", operation_id="get_policy", dependencies=AGENT)
def get_policy(policy_id: str, conn: Db) -> dict[str, Any]:
    """Get a customer's policy, with its plan's limits and any add-ons."""
    policy = db.record(conn, "policy", policy_id)
    if not policy:
        raise HTTPException(404, f"No policy {policy_id}")
    add_ons = db.records_of(conn, "add_on")
    return {
        "policy": policy,
        "plan": db.record(conn, "plan", policy["plan"]),
        "add_ons": [add_ons[name] for name in policy["add_ons"]],
    }


@app.get(
    "/api/customers/{customer_id}/claims",
    operation_id="get_claim_history",
    dependencies=AGENT,
)
def get_claim_history(customer_id: str, conn: Db) -> list[dict[str, Any]]:
    """Get a customer's earlier claims, with the date and outcome of each."""
    customer = db.record(conn, "customer", customer_id)
    if not customer:
        raise HTTPException(404, f"No customer {customer_id}")
    return customer["previous_claims"]


@app.get("/api/documents/search", operation_id="search_documents", dependencies=AGENT)
def search_documents(query: str) -> list[dict[str, str]]:
    """Search the policy wording and the claims manual for the sections on a topic."""
    return documents.search(query)


@app.get(
    "/api/documents/{document}/sections",
    operation_id="list_sections",
    dependencies=AGENT,
)
def list_sections(document: documents.Name) -> list[dict[str, str]]:
    """List the numbered sections of the policy wording or the claims manual."""
    return [
        {"section": s["section"], "title": s["title"]}
        for s in documents.sections(document).values()
    ]


@app.post(
    "/api/claims/{claim_id}/reads", operation_id="read_section", dependencies=AGENT
)
def read_section(claim_id: str, read: Read, conn: Db) -> dict[str, str]:
    """Read one section of the wording or the manual, recorded on the claim."""
    find_claim(conn, claim_id)
    found = documents.sections(read.document).get(read.section)
    if not found:
        raise HTTPException(404, f"No section {read.section} in the {read.document}")
    content = f"{documents.TITLES[read.document]} {read.section}. {found['title']}"
    conn.execute(
        insert(db.steps).values(claim_id=claim_id, kind="read", content=content)
    )
    return found


@app.post(
    "/api/claims/{claim_id}/payout", operation_id="calculate_payout", dependencies=AGENT
)
def calculate_payout(claim_id: str, loss: payout.Loss, conn: Db) -> payout.Payout:
    """Work out the payout on a claim with the payout rules, step by step."""
    policy = db.record(conn, "policy", find_claim(conn, claim_id)["policy_id"])
    return payout.work_out_payout(policy, loss, limit_on(conn, None))


@app.post(
    "/api/claims/{claim_id}/start", operation_id="start_claim", dependencies=AGENT
)
def start_claim(claim_id: str, conn: Db) -> dict[str, str]:
    """Mark a waiting claim as in progress, on a new thread for the agent."""
    claim_in(conn, claim_id, "waiting")
    improvement.check_run_goes_on(conn, claim_id)
    thread_id = f"{claim_id}-{uuid4().hex[:8]}"
    update_claim(conn, claim_id, status="in_progress", thread_id=thread_id)
    return {"status": "in_progress", "thread_id": thread_id}


@app.post(
    "/api/claims/{claim_id}/release", operation_id="release_claim", dependencies=AGENT
)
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


@app.post(
    "/api/claims/{claim_id}/decision",
    operation_id="record_decision",
    dependencies=AGENT,
)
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
    limit = limit_on(conn, None)
    values = {**decision.model_dump(), "payout": payout, "approval_limit": limit}
    conn.execute(insert(db.decisions).values(claim_id=claim_id, **values))
    if decision.decision != "approve":
        return update_claim(conn, claim_id, status="decided")
    if payout > limit:
        return update_claim(conn, claim_id, status="awaiting_sign_off")
    return claim


@app.post(
    "/api/claims/{claim_id}/payment", operation_id="pay_claim", dependencies=AGENT
)
def pay_claim(claim_id: str, payment: Payment, conn: Db) -> dict[str, Any]:
    """Pay the approved payout on a claim once, up to the approval limit."""
    limit = limit_on(conn, None)
    if payment.amount > limit:
        problem = f"A payment over the approval limit of ${limit:,.2f}"
        raise HTTPException(403, f"{problem} needs a handler's sign-off")
    claim = find_claim(conn, claim_id, lock=True)
    found = claim_so_far(conn, claim_id)
    decision = found["decision"]
    if not decision or decision["decision"] != "approve":
        raise HTTPException(409, f"Claim {claim_id} has no approval to pay")
    if payment.amount != decision["payout"]:
        raise HTTPException(400, f"The approved payout is {decision['payout']:.2f}")
    if found["payment"]:
        return claim
    require_status(claim, "in_progress")
    conn.execute(insert(db.payments).values(claim_id=claim_id, amount=payment.amount))
    return update_claim(conn, claim_id, status="decided")


@app.post(
    "/api/claims/{claim_id}/hold", operation_id="hold_for_sign_off", dependencies=AGENT
)
def hold_for_sign_off(claim_id: str, conn: Db) -> dict[str, Any]:
    """Leave an approved claim whose payment the Gateway refused for a sign-off."""
    claim = find_claim(conn, claim_id, lock=True)
    decision = row(conn, db.decisions, claim_id)
    if not decision or decision["decision"] != "approve":
        raise HTTPException(409, f"Claim {claim_id} has no approval to hold")
    if claim["status"] == "awaiting_sign_off":
        return claim
    require_status(claim, "in_progress")
    return update_claim(conn, claim_id, status="awaiting_sign_off")


@app.post("/api/claims/{claim_id}/sign-off", operation_id="sign_off")
def sign_off(claim_id: str, handler: SeniorHandler, conn: Db) -> dict[str, Any]:
    """Sign off a payout that waits for it as the signed-in handler, and pay it."""
    claim_in(conn, claim_id, "awaiting_sign_off")
    copy = select(db.claims.c.run_id).where(db.claims.c.claim_id == claim_id)
    if conn.scalar(copy) is not None:
        raise HTTPException(409, f"{claim_id} is part of an evaluation")
    signed = {
        "claim_id": claim_id,
        "signed_off_by": handler["handler_id"],
        "signed_off_at": db.now(),
    }
    conn.execute(insert(db.sign_offs).values(**signed))
    payout = claim_so_far(conn, claim_id)["decision"]["payout"]
    conn.execute(insert(db.payments).values(**signed, amount=payout))
    return update_claim(conn, claim_id, status="decided")


@app.get("/api/claims/{claim_id}/thread", operation_id="get_thread", dependencies=AGENT)
def get_thread(claim_id: str, conn: Db) -> dict[str, Any]:
    """Get where a claim stands and whose it is, with its thread, run and round."""
    query = (
        select(
            db.claims.c.claim_id,
            db.claims.c.status,
            db.claims.c.thread_id,
            db.claims.c.run_id,
            db.runs.c.round_id,
            db.claims.c.data,
        )
        .outerjoin(db.runs, db.runs.c.run_id == db.claims.c.run_id)
        .where(db.claims.c.claim_id == claim_id)
    )
    found = conn.execute(query).mappings().first()
    if not found:
        raise HTTPException(404, f"No claim {claim_id}")
    thread = dict(found)
    data = thread.pop("data")
    return thread | {key: data[key] for key in ("policy_id", "customer_id")}


@app.get("/api/handlers", operation_id="list_handlers", dependencies=HANDLER)
def list_handlers(conn: Db) -> list[dict[str, Any]]:
    """List the claims handlers."""
    return list(db.records_of(conn, "handler").values())


@app.post("/api/claims/{claim_id}/work", operation_id="record_work", dependencies=AGENT)
def record_work(claim_id: str, work: Work, conn: Db) -> dict[str, str]:
    """Record steps the agent took on a claim, with their cost, time and run."""
    find_claim(conn, claim_id)
    values = work.model_dump(exclude={"steps"})
    started_at = db.now() - timedelta(seconds=work.seconds)
    conn.execute(
        insert(db.work).values(claim_id=claim_id, started_at=started_at, **values)
    )
    if work.steps:
        rows = [{"claim_id": claim_id, **step.model_dump()} for step in work.steps]
        conn.execute(insert(db.steps), rows)
    return {"status": "recorded"}


@app.get(
    "/api/claims/{claim_id}/steps", operation_id="list_steps", dependencies=HANDLER
)
def list_steps(claim_id: str, conn: Db) -> list[dict[str, Any]]:
    """List the steps the agent took on a claim, oldest first."""
    find_claim(conn, claim_id)
    rows = conn.execute(
        select(db.steps).where(db.steps.c.claim_id == claim_id).order_by(db.steps.c.id)
    )
    return [dict(found) for found in rows.mappings()]


@app.get("/{path:page}", operation_id="get_page", include_in_schema=False)
def get_page(path: str) -> FileResponse:
    """Serve the dashboard's build: a file at its own path, or else the dashboard."""
    if not DASHBOARD.is_dir():
        raise HTTPException(404, "Not Found")
    file = (DASHBOARD / path).resolve()
    if file.is_file() and file.is_relative_to(DASHBOARD.resolve()):
        return FileResponse(file)
    return FileResponse(DASHBOARD / "index.html")


# Seeding is left to npm run seed: nothing on Lambda creates the tables
handler = Mangum(app, lifespan="off")
