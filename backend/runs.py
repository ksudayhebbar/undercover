"""The agent's runs over the claims, with their cost and time."""

from typing import Annotated, Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import Connection, func, insert, not_, select, update

from backend import agent_service, configuration, db
from backend.auth import AGENT, HANDLER, Handler
from backend.db import Db
from backend.going import make_way, stop_runs
from backend.holds import is_held

router = APIRouter()
Agents = Annotated[int, Field(ge=1, le=db.MAX_AGENTS)]


class DispatchRequest(BaseModel):
    agents: Agents


class Failure(BaseModel):
    note: str


def find_run(conn: Connection, run_id: int) -> dict[str, Any]:
    """Return a run, or raise a 404."""
    query = select(db.runs).where(db.runs.c.run_id == run_id)
    found = conn.execute(query).mappings().first()
    if not found:
        raise HTTPException(404, f"No run {run_id}")
    return dict(found)


def add_run(conn: Connection, version: dict[str, Any], **values: Any) -> int:
    """Create a run on a version of the configuration, and return its id."""
    used = {key: version[key] for key in ("version", "model", "effort")}
    query = insert(db.runs).values(status="running", **used, **values)
    return conn.execute(query.returning(db.runs.c.run_id)).scalar_one()


def claims_of(conn: Connection, run_ids: list[int]) -> dict[int, list[dict[str, Any]]]:
    """Return each run's claims with where each stands, its decision, and its cost and
    time in that run."""
    work = (
        select(
            db.work.c.run_id,
            db.work.c.claim_id,
            func.sum(db.work.c.cost).label("cost"),
            func.sum(db.work.c.seconds).label("seconds"),
            func.min(db.work.c.started_at).label("started_at"),
        )
        .where(db.work.c.run_id.in_(run_ids))
        .group_by(db.work.c.run_id, db.work.c.claim_id)
        .subquery()
    )
    joined = (
        db.run_claims.join(db.claims, db.claims.c.claim_id == db.run_claims.c.claim_id)
        .outerjoin(db.decisions, db.decisions.c.claim_id == db.run_claims.c.claim_id)
        .outerjoin(
            work,
            (work.c.claim_id == db.run_claims.c.claim_id)
            & (work.c.run_id == db.run_claims.c.run_id),
        )
    )
    query = (
        select(
            db.run_claims.c.run_id,
            db.claims.c.claim_id,
            db.claims.c.status,
            db.claims.c.copy_of,
            db.decisions.c.decision,
            db.decisions.c.payout,
            db.decisions.c.reason,
            db.decisions.c.section,
            func.coalesce(work.c.cost, 0.0).label("cost"),
            func.coalesce(work.c.seconds, 0.0).label("seconds"),
            work.c.started_at,
        )
        .select_from(joined)
        .where(db.run_claims.c.run_id.in_(run_ids))
        .order_by(db.run_claims.c.position)
    )
    claims: dict[int, list[dict[str, Any]]] = {run_id: [] for run_id in run_ids}
    for found in conn.execute(query).mappings():
        claims[found["run_id"]].append(dict(found))
    return claims


def totals(run: dict[str, Any], claims: list[dict[str, Any]]) -> dict[str, Any]:
    """Return a run with its model cost, and the seconds from its start to its end."""
    ended = db.now() if run["status"] == "running" else run["finished_at"]
    return {
        **run,
        "cost": sum(claim["cost"] for claim in claims),
        "seconds": (ended - run["started_at"]).total_seconds() if ended else None,
    }


def summary(claims: list[dict[str, Any]]) -> dict[str, Any]:
    """Sum a dispatch up from our records."""
    made = [claim["decision"] for claim in claims]
    where: dict[str, list[dict[str, Any]]] = {}
    for claim in claims:
        found = {"claim_id": claim["claim_id"], "payout": claim["payout"]}
        where.setdefault(claim["status"], []).append(found)
    return {
        "approved": made.count("approve"),
        "declined": made.count("decline"),
        "referred": made.count("refer"),
        "awaiting_sign_off": where.get("awaiting_sign_off", []),
        "needs_handler": where.get("needs_handler", []),
        "unfinished": sum(
            (where.get(s, []) for s in ("in_progress", "waiting", "sent_back")), []
        ),
    }


def start_run(run_id: int) -> dict[str, int]:
    """Ask the agent to work a run we have made. One it didn't take is stopped."""
    try:
        agent_service.ask("work_run", run_id=run_id)
    except agent_service.NotTaken as refusal:
        with db.transaction() as conn:
            stop_runs(conn, db.runs.c.run_id == run_id, refusal.detail)
        raise
    return {"run_id": run_id}


@router.post("/api/agent/dispatch", operation_id="ask_for_dispatch", status_code=202)
def ask_for_dispatch(request: DispatchRequest, _: Handler) -> dict[str, int]:
    """Start a dispatch, with N claim agents at once, unless something is going."""
    with db.transaction() as conn:
        make_way(conn)
        run_id = add_dispatch(conn, request.agents)
    return start_run(run_id)


def add_dispatch(conn: Connection, agents: int) -> int:
    """Create a dispatch over the claims nobody is working, oldest first: those in
    progress, waiting or sent back."""
    query = select(db.claims).where(
        db.claims.c.run_id.is_(None),
        db.claims.c.status.in_(["in_progress", "waiting", "sent_back"]),
        not_(is_held()),
    )
    rows = sorted(
        conn.execute(query),
        key=lambda found: (found.data["submitted_on"], found.position),
    )
    run_id = add_run(conn, configuration.current(conn), kind="dispatch", agents=agents)
    db.add_run_claims(conn, run_id, [found.claim_id for found in rows])
    return run_id


@router.post(
    "/api/runs/{run_id}/working", operation_id="report_run", dependencies=AGENT
)
def report_run(run_id: int, conn: Db) -> dict[str, int]:
    """Say that the agent is working a run, or learn that it is over. Returns how many
    claim agents may work at once."""
    going = (db.runs.c.run_id == run_id) & (db.runs.c.status == "running")
    heard = update(db.runs).where(going).values(heard_at=db.now())
    agents = conn.scalar(heard.returning(db.runs.c.agents))
    if agents is None:
        raise HTTPException(409, f"Run {run_id} is {find_run(conn, run_id)['status']}")
    return {"agents": agents}


@router.post("/api/runs/{run_id}/fail", operation_id="fail_run", dependencies=AGENT)
def fail_run(run_id: int, failure: Failure, conn: Db) -> dict[str, str]:
    """Stop a run the agent can't go on with, with why."""
    find_run(conn, run_id)
    stop_runs(conn, db.runs.c.run_id == run_id, failure.note)
    return {"status": find_run(conn, run_id)["status"]}


@router.get(
    "/api/dispatches/current", operation_id="get_current_dispatch", dependencies=HANDLER
)
def get_current_dispatch(conn: Db) -> dict[str, Any] | None:
    """Get the latest dispatch with its claims, or null before the first."""
    query = select(func.max(db.runs.c.run_id)).where(db.runs.c.kind == "dispatch")
    run_id = conn.scalar(query)
    if run_id is None:
        return None
    run, claims = find_run(conn, run_id), claims_of(conn, [run_id])[run_id]
    finished = run["status"] == "finished"
    return {
        **totals(run, claims),
        "claims": claims,
        "summary": summary(claims) if finished else None,
    }


@router.get(
    "/api/runs/{run_id}/claims", operation_id="list_run_claims", dependencies=AGENT
)
def list_run_claims(run_id: int, conn: Db) -> list[str]:
    """List the ids of a run's claims, in the order to work them."""
    find_run(conn, run_id)
    query = select(db.run_claims.c.claim_id).where(db.run_claims.c.run_id == run_id)
    return list(conn.scalars(query.order_by(db.run_claims.c.position)))
