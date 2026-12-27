"""The agent's runs over the claims, with their cost and time."""

from typing import Annotated, Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import Connection, func, insert, select, update

from backend import agent_service, configuration, db
from backend.auth import Handler
from backend.db import Db

router = APIRouter()
Agents = Annotated[int, Field(ge=1, le=db.MAX_AGENTS)]


class DispatchRequest(BaseModel):
    agents: Agents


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
        "unfinished": where.get("in_progress", []) + where.get("waiting", []),
    }


@router.post("/api/agent/dispatch", operation_id="ask_for_dispatch", status_code=202)
def ask_for_dispatch(request: DispatchRequest, _: Handler) -> dict[str, str]:
    """Ask the agent's service to start a dispatch, with N claim agents at once."""
    return agent_service.start("/dispatches", request.model_dump())


@router.post("/api/dispatches", operation_id="create_dispatch")
def create_dispatch(new: DispatchRequest, conn: Db) -> dict[str, int]:
    """Create a dispatch over the claims in progress and waiting, oldest first."""
    query = select(db.claims).where(
        db.claims.c.run_id.is_(None),
        db.claims.c.status.in_(["in_progress", "waiting"]),
    )
    rows = sorted(
        conn.execute(query),
        key=lambda found: (found.data["submitted_on"], found.position),
    )
    run_id = add_run(
        conn, configuration.current(conn), kind="dispatch", agents=new.agents
    )
    db.add_run_claims(conn, run_id, [found.claim_id for found in rows])
    return {"run_id": run_id}


@router.get("/api/dispatches/current", operation_id="get_current_dispatch")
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


@router.get("/api/runs/{run_id}/claims", operation_id="list_run_claims")
def list_run_claims(run_id: int, conn: Db) -> list[str]:
    """List the ids of a run's claims, in the order to work them."""
    find_run(conn, run_id)
    query = select(db.run_claims.c.claim_id).where(db.run_claims.c.run_id == run_id)
    return list(conn.scalars(query.order_by(db.run_claims.c.position)))


@router.post("/api/runs/{run_id}/finish", operation_id="finish_run")
def finish_run(run_id: int, conn: Db) -> dict[str, str]:
    """Mark a run as finished."""
    find_run(conn, run_id)
    conn.execute(
        update(db.runs)
        .where(db.runs.c.run_id == run_id)
        .values(status="finished", finished_at=db.now())
    )
    return {"status": "finished"}


@router.post("/api/runs/stop", operation_id="stop_runs")
def stop_runs(conn: Db) -> dict[str, str]:
    """Mark any run still running as stopped."""
    conn.execute(
        update(db.runs).where(db.runs.c.status == "running").values(status="stopped")
    )
    return {"status": "stopped"}
