"""Evaluations: runs over copies of the labelled claims, scored for the scoreboard.
Only this module reads the handlers' decisions."""

from typing import Any, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from sqlalchemy import ColumnElement, Connection, insert, select

from backend import agent_service, configuration, db, scoring
from backend.auth import Handler
from backend.db import Db
from backend.runs import Agents, add_run, claims_of, totals

router = APIRouter()


class EvaluationRequest(BaseModel):
    claim_set: Literal["evaluation", "held_out"]
    tiny: bool
    agents: Agents


def labelled(conn: Connection, claim_set: str, tiny: bool) -> list[dict[str, Any]]:
    """Return the records of a labelled set's claims, oldest submitted first."""
    source = db.held_out_claims if claim_set == "held_out" else db.claims
    query = select(source.c.data).join(
        db.handler_decisions, db.handler_decisions.c.claim_id == source.c.claim_id
    )
    if tiny:
        query = query.where(db.handler_decisions.c.tiny)
    return sorted(
        conn.scalars(query),
        key=lambda claim: (claim["submitted_on"], claim["claim_id"]),
    )


def evaluations(conn: Connection, *where: ColumnElement[bool]) -> list[dict[str, Any]]:
    """Return the evaluations that match, newest first, with their claims scored
    beside the handlers' decisions. Only a finished one has measures."""
    query = select(db.runs).where(db.runs.c.kind == "evaluation", *where)
    ordered = query.order_by(db.runs.c.run_id.desc())
    runs = [dict(run) for run in conn.execute(ordered).mappings()]
    found = claims_of(conn, [run["run_id"] for run in runs])
    handlers = {
        row["claim_id"]: dict(row)
        for row in conn.execute(select(db.handler_decisions)).mappings()
    }
    results = []
    for run in runs:
        claims = [
            {
                **claim,
                "handler_decision": handlers[claim["copy_of"]]["decision"],
                "handler_payout": handlers[claim["copy_of"]]["payout"],
                **scoring.score(claim, handlers[claim["copy_of"]]),
            }
            for claim in found[run["run_id"]]
        ]
        finished = run["status"] == "finished"
        scores = scoring.measures(claims) if finished else None
        results.append({**totals(run, claims), "claims": claims, "measures": scores})
    return results


def version_scores(conn: Connection) -> dict[int, dict[str, dict[str, Any]]]:
    """Return each version's scores on each set: the averages of the evaluations of the
    whole set that rounds ran on it."""
    found: dict[int, dict[str, list[dict[str, Any]]]] = {}
    whole = (db.runs.c.round_id.is_not(None), db.runs.c.tiny.is_(False))
    for run in evaluations(conn, *whole, db.runs.c.status == "finished"):
        sets = found.setdefault(run["version"], {})
        sets.setdefault(run["claim_set"], []).append(run["measures"])
    return {
        version: {name: scoring.average(runs) for name, runs in sets.items()}
        for version, sets in found.items()
    }


@router.post(
    "/api/agent/evaluation", operation_id="ask_for_evaluation", status_code=202
)
def ask_for_evaluation(request: EvaluationRequest, _: Handler) -> dict[str, str]:
    """Ask the agent's service to start an evaluation, with N claim agents at once."""
    return agent_service.start("/evaluations", request.model_dump())


@router.post("/api/evaluations", operation_id="create_evaluation")
def create_evaluation(new: EvaluationRequest, conn: Db) -> dict[str, int]:
    """Create an evaluation of the current version."""
    run_id = add_evaluation(conn, configuration.current(conn), **new.model_dump())
    return {"run_id": run_id}


def add_evaluation(
    conn: Connection, version: dict[str, Any], claim_set: str, tiny: bool, **run: int
) -> int:
    """Create an evaluation over its own copies of a labelled set's claims, and return
    its id."""
    records = labelled(conn, claim_set, tiny)
    labels = {"claim_set": claim_set, "tiny": tiny}
    run_id = add_run(conn, version, kind="evaluation", **labels, **run)
    copies = []
    for position, record in enumerate(records):
        original = record["claim_id"]
        claim_id = f"EV{run_id}-{original.removeprefix('CLM-')}"
        copies.append(
            {
                "claim_id": claim_id,
                "position": position,
                "status": "waiting",
                "run_id": run_id,
                "copy_of": original,
                "data": {**record, "claim_id": claim_id},
            }
        )
    conn.execute(insert(db.claims), copies)
    db.add_run_claims(conn, run_id, [copy["claim_id"] for copy in copies])
    return run_id


@router.get("/api/evaluations", operation_id="list_evaluations")
def list_evaluations(conn: Db) -> list[dict[str, Any]]:
    """List the evaluations, newest first, with their measures."""
    return [
        {key: value for key, value in evaluation.items() if key != "claims"}
        for evaluation in evaluations(conn)
    ]


@router.get("/api/evaluations/{run_id}", operation_id="get_evaluation")
def get_evaluation(run_id: int, conn: Db) -> dict[str, Any]:
    """Get an evaluation with each claim beside the handler's decision."""
    found = evaluations(conn, db.runs.c.run_id == run_id)
    if not found:
        raise HTTPException(404, f"No evaluation {run_id}")
    return found[0]
