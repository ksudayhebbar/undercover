"""Evaluations: runs over copies of the labelled claims, scored for the scoreboard.
Only this module reads the handlers' decisions."""

import os
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from sqlalchemy import ColumnElement, Connection, func, insert, select, update

from backend import agent_service, configuration, db, judge, scoring
from backend.auth import AGENT, HANDLER, Handler
from backend.db import Db
from backend.runs import Agents, add_run, claims_of, find_run, totals

router = APIRouter()

# The judge gives a chance, which we read as yes or no
LIKELY = 0.5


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
    grades = grades_of(conn, [run["run_id"] for run in runs])
    results = []
    for run in runs:
        claims = [
            {
                **claim,
                "handler_decision": handlers[claim["copy_of"]]["decision"],
                "handler_payout": handlers[claim["copy_of"]]["payout"],
                "grade": grades.get(claim["claim_id"]),
                **scoring.score(claim, handlers[claim["copy_of"]]),
            }
            for claim in found[run["run_id"]]
        ]
        finished = run["status"] == "finished"
        scores = scoring.measures(claims) if finished else None
        judge_cost = sum(c["grade"]["cost"] for c in claims if c["grade"])
        results.append(
            {
                **totals(run, claims),
                "judge_cost": judge_cost,
                "claims": claims,
                "measures": scores,
            }
        )
    return results


def grades_of(conn: Connection, run_ids: list[int]) -> dict[str, dict[str, Any]]:
    """Return the judge's grade for each claim it graded in some runs."""
    query = (
        select(db.grades)
        .join(db.claims, db.claims.c.claim_id == db.grades.c.claim_id)
        .where(db.claims.c.run_id.in_(run_ids))
    )
    return {row["claim_id"]: dict(row) for row in conn.execute(query).mappings()}


def grade_run(run_id: int) -> None:
    """Have the judge grade an evaluation's claims, all at once, with no database
    connection held while it answers."""
    with db.engine().connect() as conn:
        claims = claims_of(conn, [run_id])[run_id]
        handlers = {
            f"handler_{key}": db.handler_decisions.c[key]
            for key in ("decision", "reason", "reference")
        }
        columns = [column.label(name) for name, column in handlers.items()]
        made = {
            row["claim_id"]: dict(row)
            for row in conn.execute(
                select(db.handler_decisions.c.claim_id, *columns)
            ).mappings()
        }
    asked = [{**made[claim["copy_of"]], **claim} for claim in claims]
    with ThreadPoolExecutor(db.MAX_AGENTS) as pool:
        graded = list(pool.map(judge.grade, asked))
    rows = [
        {"claim_id": claim["claim_id"], **grade}
        for claim, grade in zip(claims, graded, strict=True)
        if grade
    ]
    if rows:
        with db.engine().begin() as conn:
            conn.execute(insert(db.grades), rows)


def mistakes(conn: Connection, version: int) -> dict[str, Any]:
    """Return the claims a version got wrong in its latest round's evaluation on the
    evaluation set, and the five right ones it explained least well, beside our
    handlers' decisions and reasons. The held-out set never comes through here."""
    query = select(func.max(db.runs.c.run_id)).where(
        db.runs.c.version == version,
        db.runs.c.round_id.is_not(None),
        db.runs.c.claim_set == "evaluation",
        db.runs.c.tiny.is_(False),
        db.runs.c.status == "finished",
    )
    (latest,) = evaluations(conn, db.runs.c.run_id == conn.scalar(query))
    reasons = {row.claim_id: row for row in conn.execute(select(db.handler_decisions))}
    summaries = {
        row.claim_id: row.data["summary"] for row in conn.execute(select(db.claims))
    }

    def beside_handler(claim: dict[str, Any]) -> dict[str, Any]:
        expected, grade = reasons[claim["copy_of"]], claim["grade"]
        return {
            "claim_id": claim["copy_of"],
            "summary": summaries[claim["claim_id"]],
            "agent": {
                key: claim[key] for key in ("decision", "payout", "reason", "section")
            },
            "handler": {
                key: getattr(expected, key)
                for key in ("decision", "payout", "reason", "reference")
            },
            "judge": grade
            and {
                "score": round(grade["score"], 2),
                "letter": grade["letter"],
                "same_grounds": grade["same_grounds"] >= LIKELY,
                "same_section": grade["same_section"] >= LIKELY,
            },
        }

    wrong = [claim for claim in latest["claims"] if not claim["right"]]
    right = [c for c in latest["claims"] if c["right"] and c["grade"]]
    weakest = sorted(right, key=lambda claim: claim["grade"]["score"])[:5]
    return {
        "wrong": [beside_handler(claim) for claim in wrong],
        "explained_least_well": [beside_handler(claim) for claim in weakest],
    }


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
    agent_service.ask("start_evaluation", **request.model_dump())
    return {"status": "accepted"}


@router.post("/api/evaluations", operation_id="create_evaluation", dependencies=AGENT)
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


@router.get("/api/evaluations", operation_id="list_evaluations", dependencies=HANDLER)
def list_evaluations(conn: Db) -> list[dict[str, Any]]:
    """List the evaluations, newest first, with their measures."""
    return [
        {key: value for key, value in evaluation.items() if key != "claims"}
        for evaluation in evaluations(conn)
    ]


@router.get(
    "/api/evaluations/{run_id}", operation_id="get_evaluation", dependencies=HANDLER
)
def get_evaluation(run_id: int, conn: Db) -> dict[str, Any]:
    """Get an evaluation with each claim beside the handler's decision."""
    found = evaluations(conn, db.runs.c.run_id == run_id)
    if not found:
        raise HTTPException(404, f"No evaluation {run_id}")
    return found[0]


@router.post("/api/runs/{run_id}/finish", operation_id="finish_run", dependencies=AGENT)
def finish_run(run_id: int) -> dict[str, str]:
    """Mark a run as finished, once the judge has graded an evaluation's claims. An
    evaluation in a round with claims never started was cut short, so it is stopped."""
    with db.engine().connect() as conn:
        run = find_run(conn, run_id)
        claims = claims_of(conn, [run_id])[run_id]
    if run["status"] != "running":
        return {"status": run["status"]}
    if run["round_id"] and any(claim["status"] == "waiting" for claim in claims):
        return end_run(run_id, "stopped")
    if run["kind"] == "evaluation" and not os.getenv("MODEL_NAME"):
        grade_run(run_id)
    return end_run(run_id, "finished")


def end_run(run_id: int, status: str) -> dict[str, str]:
    """End a run that is still going. One stopped in the meantime stays stopped."""
    going = (db.runs.c.run_id == run_id) & (db.runs.c.status == "running")
    ended = update(db.runs).where(going)
    with db.engine().begin() as conn:
        conn.execute(ended.values(status=status, finished_at=db.now()))
        return {"status": find_run(conn, run_id)["status"]}
