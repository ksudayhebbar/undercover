"""The UnderCover backend."""

import os
from asyncio import Semaphore
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import timedelta
from typing import Annotated, Any, Literal, Self
from uuid import uuid4

from fastapi import BackgroundTasks, FastAPI, HTTPException
from fastapi.responses import FileResponse
from mangum import Mangum
from pydantic import (
    BaseModel,
    Field,
    StringConstraints,
    ValidationInfo,
    field_validator,
    model_validator,
)
from pydantic_core import PydanticCustomError
from sqlalchemy import (
    Connection,
    RowMapping,
    Table,
    delete,
    insert,
    select,
    tuple_,
    update,
)
from starlette.convertors import Convertor, register_url_convertor

from backend import (
    agent_api,
    agent_service,
    configuration,
    db,
    evaluations,
    holds,
    improvement,
    payout,
    runs,
    settings,
)
from backend.auth import AGENT, EITHER, HANDLER, SeniorHandler
from backend.db import Db

DASHBOARD = db.ROOT / "dashboard" / "dist"
MANUAL_VERSION = select(db.documents.c.version).where(
    db.documents.c.name == "claims_manual"
)

MAX_ATTEMPTS = 2
SECTION_14 = "Claims manual section 14"
MISSING = {
    "section": "the section relied on",
    "reason": "a reason in plain language",
    "decided_by": "who or what made the decision",
}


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
app.include_router(holds.router)
app.include_router(runs.router)
app.include_router(evaluations.router)
app.include_router(configuration.router)
app.include_router(improvement.router)
app.include_router(settings.router)


def incomplete(problem: str) -> PydanticCustomError:
    """Return the refusal of a record that falls short of the claims manual."""
    context = {"problem": f"{SECTION_14}: {problem}"}
    return PydanticCustomError("incomplete_record", "{problem}", context)


class Decision(BaseModel):
    decision: Literal["approve", "decline", "refer"]
    payout: float
    section: str
    reason: str
    decided_by: str

    @field_validator("section", "reason", "decided_by")
    @classmethod
    def is_filled_in(cls, value: str, info: ValidationInfo) -> str:
        if not value.strip():
            raise incomplete(f"the record needs {MISSING[info.field_name or '']}")
        return value

    @model_validator(mode="after")
    def pays_only_an_approval(self) -> Self:
        if self.decision == "approve" and round(self.payout, 2) <= 0:
            raise incomplete("an approval needs a payout of more than $0")
        if self.decision != "approve" and self.payout != 0:
            raise incomplete("only an approval has a payout, so this one must be 0")
        return self


class Review(BaseModel):
    """A handler's note on a decision they send back."""

    note: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)
    ]


class Payment(BaseModel):
    amount: float = Field(gt=0)


class Source(BaseModel):
    """A context file, with the system it comes from and its owner."""

    file: str
    system: str
    owner: str
    reviewed: str


class Detail(BaseModel):
    """What a lookup or the memory gave and where it came from, or who refused."""

    result: str
    sources: list[Source]
    by_gateway: bool


class Step(BaseModel):
    kind: Literal[
        "check",
        "tool_call",
        "tool_result",
        "reply",
        "lookup",
        "memory_search",
        "memory_save",
        "refusal",
    ]
    content: str
    detail: Detail | None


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


def move_claim(
    conn: Connection, claim_id: str, before: str, after: str, **values: Any
) -> dict[str, Any]:
    """Move a claim from one status to another and return it, or raise a 409 when it
    isn't there any more. One conditional write, so of two at once only one goes on."""
    query = update(db.claims).where(
        db.claims.c.claim_id == claim_id, db.claims.c.status == before
    )
    moved = query.values(status=after, **values).returning(db.claims)
    found = conn.execute(moved).mappings().first()
    if not found:
        require_status(find_claim(conn, claim_id), before)
        raise HTTPException(409, f"Claim {claim_id} has just changed. Try again")
    return claim_from(found)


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
    """Get a claim in full, with its policy, plan, customer and decisions."""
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
        "sent_back": sent_back_on(conn, claim_id),
    }


def sent_back_on(conn: Connection, claim_id: str) -> list[dict[str, Any]]:
    """Return the decisions that were sent back on a claim, newest first."""
    query = select(db.sent_back).where(db.sent_back.c.claim_id == claim_id)
    ordered = query.order_by(db.sent_back.c.id.desc())
    return [dict(found) for found in conn.execute(ordered).mappings()]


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


@app.post(
    "/api/claims/{claim_id}/payout", operation_id="calculate_payout", dependencies=AGENT
)
def calculate_payout(claim_id: str, loss: payout.Loss, conn: Db) -> payout.Payout:
    """Work out the payout on a claim with the payout rules, step by step."""
    cover = payout.cover_of(conn, find_claim(conn, claim_id)["policy_id"])
    found = payout.work_out_payout(cover, loss, limit_on(conn, None))
    kept = {"lines": found["calculation"], "payout": found["payout"]}
    update_claim(conn, claim_id, calculation=kept)
    return found


def new_thread(claim_id: str) -> str:
    return f"{claim_id}-{uuid4().hex[:8]}"


@app.post(
    "/api/claims/{claim_id}/start", operation_id="start_claim", dependencies=AGENT
)
def start_claim(claim_id: str, conn: Db) -> dict[str, str]:
    """Mark a waiting claim as in progress, on a new thread for the agent."""
    claim_in(conn, claim_id, "waiting")
    improvement.check_run_goes_on(conn, claim_id)
    started = {"status": "in_progress", "thread_id": new_thread(claim_id)}
    update_claim(conn, claim_id, calculation=None, **started)
    return started


@app.post(
    "/api/claims/{claim_id}/reopen", operation_id="reopen_claim", dependencies=AGENT
)
def reopen_claim(claim_id: str, conn: Db) -> dict[str, str]:
    """Take a sent-back claim for work, once, on its own thread if it still has one."""
    claim = move_claim(conn, claim_id, "sent_back", "in_progress")
    query = select(db.claims.c.thread_id).where(db.claims.c.claim_id == claim_id)
    thread_id = conn.scalar(query) or new_thread(claim_id)
    update_claim(conn, claim_id, thread_id=thread_id)
    return {"status": claim["status"], "thread_id": thread_id}


@app.post(
    "/api/claims/{claim_id}/release", operation_id="release_claim", dependencies=AGENT
)
def release_claim(claim_id: str, conn: Db) -> dict[str, str]:
    """Put a failed claim back in the queue, or leave it for a handler. One that was
    sent back keeps its note for the next attempt."""
    claim_in(conn, claim_id, "in_progress")
    attempts = conn.execute(
        update(db.claims)
        .where(db.claims.c.claim_id == claim_id)
        .values(attempts=db.claims.c.attempts + 1)
        .returning(db.claims.c.attempts)
    ).scalar_one()
    decided = row(conn, db.decisions, claim_id)
    status = "sent_back" if sent_back_on(conn, claim_id) else "waiting"
    if attempts >= MAX_ATTEMPTS or decided:
        status = "needs_handler"
    update_claim(conn, claim_id, status=status, thread_id=None)
    return {"status": status}


def calculation_for(conn: Connection, claim_id: str, payout: float) -> dict[str, Any]:
    """Return the calculation behind an approval, or raise a 422 when this attempt has
    none or it comes to another payout."""
    query = select(db.claims.c.calculation).where(db.claims.c.claim_id == claim_id)
    found = conn.scalar(query)
    if not found:
        problem = "an approval needs its calculation, from calculate_payout"
        raise HTTPException(422, f"{SECTION_14}: {problem}")
    if found["payout"] != payout:
        problem = f"the calculation comes to ${found['payout']:,.2f}"
        raise HTTPException(422, f"{SECTION_14}: {problem}, not ${payout:,.2f}")
    return found


@app.post(
    "/api/claims/{claim_id}/decision",
    operation_id="record_decision",
    dependencies=AGENT,
)
def record_decision(claim_id: str, decision: Decision, conn: Db) -> dict[str, Any]:
    """Record the decision on a claim in progress; the same decision again is done."""
    claim = find_claim(conn, claim_id, lock=True)
    payout = round(decision.payout, 2)
    recorded = row(conn, db.decisions, claim_id)
    if recorded:
        if (recorded["decision"], recorded["payout"]) != (decision.decision, payout):
            raise HTTPException(409, f"Claim {claim_id} already has a decision")
        return claim
    require_status(claim, "in_progress")
    limit = limit_on(conn, None)
    values = {
        **decision.model_dump(),
        "payout": payout,
        "calculation": None,
        "manual_version": conn.scalar(MANUAL_VERSION),
        "approval_limit": limit,
    }
    if decision.decision == "approve":
        values["calculation"] = calculation_for(conn, claim_id, payout)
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


def refuse_a_copy(conn: Connection, claim_id: str) -> None:
    """Raise a 409 on an evaluation's copy, which no handler answers for."""
    copy = select(db.claims.c.run_id).where(db.claims.c.claim_id == claim_id)
    if conn.scalar(copy) is not None:
        raise HTTPException(409, f"{claim_id} is part of an evaluation")


@app.post("/api/claims/{claim_id}/sign-off", operation_id="sign_off")
def sign_off(
    claim_id: str, handler: SeniorHandler, conn: Db, background: BackgroundTasks
) -> dict[str, Any]:
    """Sign off a payout that waits for it as the signed-in handler, and pay it."""
    refuse_a_copy(conn, claim_id)
    claim = move_claim(conn, claim_id, "awaiting_sign_off", "decided")
    signed = {
        "claim_id": claim_id,
        "signed_off_by": handler["handler_id"],
        "signed_off_at": db.now(),
    }
    conn.execute(insert(db.sign_offs).values(**signed))
    payout = claim_so_far(conn, claim_id)["decision"]["payout"]
    conn.execute(insert(db.payments).values(**signed, amount=payout))
    # After the commit and the answer, so both stand whatever the agent does
    background.add_task(agent_service.tell, "resume_claim", claim_id=claim_id)
    return claim


@app.post("/api/claims/{claim_id}/send-back", operation_id="send_back_claim")
def send_back_claim(
    claim_id: str,
    review: Review,
    handler: SeniorHandler,
    conn: Db,
    background: BackgroundTasks,
) -> dict[str, Any]:
    """Send a decision that waits for a sign-off back to the agent, with a note."""
    refuse_a_copy(conn, claim_id)
    # A new decision needs a calculation of its own, and has both its attempts
    fresh = {"calculation": None, "attempts": 0}
    claim = move_claim(conn, claim_id, "awaiting_sign_off", "sent_back", **fresh)
    sent = {"note": review.note, "sent_back_by": handler["handler_id"]}
    decision = row(conn, db.decisions, claim_id)
    conn.execute(insert(db.sent_back).values(**(decision or {}), **sent))
    conn.execute(delete(db.decisions).where(db.decisions.c.claim_id == claim_id))
    noted = f"{handler['name']}: {review.note}"
    conn.execute(
        insert(db.steps).values(claim_id=claim_id, kind="sent_back", content=noted)
    )
    background.add_task(agent_service.tell, "resume_claim", claim_id=claim_id)
    return claim


@app.get("/api/claims/{claim_id}/thread", operation_id="get_thread", dependencies=AGENT)
def get_thread(claim_id: str, conn: Db) -> dict[str, Any]:
    """Get where a claim stands and whose it is, with its thread, run and round, and
    the review it was last sent back with until it is decided again."""
    query = (
        select(
            db.claims.c.claim_id,
            db.claims.c.status,
            db.claims.c.thread_id,
            db.claims.c.run_id,
            db.runs.c.round_id,
            db.claims.c.data,
            db.sign_offs.c.claim_id.is_not(None).label("signed_off"),
        )
        .outerjoin(db.runs, db.runs.c.run_id == db.claims.c.run_id)
        .outerjoin(db.sign_offs, db.sign_offs.c.claim_id == db.claims.c.claim_id)
        .where(db.claims.c.claim_id == claim_id)
    )
    found = conn.execute(query).mappings().first()
    if not found:
        raise HTTPException(404, f"No claim {claim_id}")
    thread = dict(found)
    data = thread.pop("data")
    owners = {key: data[key] for key in ("policy_id", "customer_id")}
    return {**thread, **owners, "review": review_of(conn, claim_id)}


def review_of(conn: Connection, claim_id: str) -> dict[str, Any] | None:
    """Return the latest decision sent back on a claim, with its note and who sent it,
    or None when the claim has a decision again."""
    sent = sent_back_on(conn, claim_id)
    if not sent or row(conn, db.decisions, claim_id):
        return None
    handler = db.record(conn, "handler", sent[0]["sent_back_by"])
    keys = ("decision", "payout", "reason", "note")
    by = handler["name"] if handler else sent[0]["sent_back_by"]
    return {**{key: sent[0][key] for key in keys}, "by": by}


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
