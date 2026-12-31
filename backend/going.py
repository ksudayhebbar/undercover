"""What the agent is working on. We keep one piece of its work going at a time: a
dispatch, an evaluation, or a round of improvement while it isn't waiting for a
handler."""

from typing import Any

from fastapi import HTTPException
from sqlalchemy import ColumnElement, Connection, select, update

from backend import db
from backend.configuration import ROLLED_BACK
from backend.holds import QUIET, let_go_of_runs

WORKING = ["first_evaluations", "improver_working", "evaluations"]
WAITING = {"change": "change_waiting", "recipe": "recipe_waiting"}
OPEN = [*WORKING, *WAITING.values()]
WENT_QUIET = "The agent stopped answering"

Row = dict[str, Any]


def make_way(conn: Connection) -> None:
    """Raise a 409 that names what is going, unless the agent has gone quiet on it,
    when it is stopped. Requests take turns here until they commit."""
    conn.execute(update(db.turn).values(taken=db.turn.c.taken + 1))
    since = db.now() - QUIET
    # A round's evaluations are never stopped by themselves
    alone = (db.runs.c.status == "running") & db.runs.c.round_id.is_(None)
    for run in conn.execute(select(db.runs).where(alone)).all():
        if run.heard_at > since:
            refuse(f"{run.kind.capitalize()} {run.run_id} is running")
        stop_runs(conn, db.runs.c.run_id == run.run_id, WENT_QUIET)
    working = select(db.rounds).where(db.rounds.c.stage.in_(WORKING))
    for found in conn.execute(working).mappings().all():
        if found["heard_at"] > since:
            refuse(f"Round {found['round_id']} is working")
        stop_round(conn, dict(found), WENT_QUIET)


def refuse(going: str) -> None:
    raise HTTPException(409, f"{going}. Try again when it's done")


def stop_runs(conn: Connection, which: ColumnElement[bool], note: str) -> None:
    """Stop the runs that match and are still going, with why."""
    going = update(db.runs).where(which, db.runs.c.status == "running")
    stopped = going.values(status="stopped", note=note).returning(db.runs.c.run_id)
    let_go_of_runs(conn, list(conn.scalars(stopped)))


def update_round(conn: Connection, round_id: int, **values: Any) -> None:
    query = update(db.rounds).where(db.rounds.c.round_id == round_id)
    conn.execute(query.values(**values))


def settle_version(conn: Connection, version: int, verdict: str) -> None:
    query = update(db.configurations).where(db.configurations.c.version == version)
    conn.execute(query.values(verdict=verdict))


def stop_round(conn: Connection, found: Row, note: str) -> None:
    """Stop an open round with its evaluation. A version without its verdict is rolled
    back."""
    values: Row = {"stage": "stopped", "note": note, "proposal": None}
    if found["version"] and not found["verdict"]:
        settle_version(conn, found["version"], ROLLED_BACK)
        values |= {"verdict": ROLLED_BACK, "why": "the round stopped"}
    update_round(conn, found["round_id"], finished_at=db.now(), **values)
    stop_runs(conn, db.runs.c.round_id == found["round_id"], note)
