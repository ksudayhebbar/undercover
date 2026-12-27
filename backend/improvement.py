"""The improver's rounds, and the versions they made."""

from typing import Any

from fastapi import APIRouter
from sqlalchemy import select

from backend import configuration, db, evaluations
from backend.db import Db

router = APIRouter()


@router.get("/api/configurations", operation_id="list_configurations")
def list_configurations(conn: Db) -> list[dict[str, Any]]:
    """List every version of the configuration, newest first, with its scores and what
    it changed."""
    ordered = select(db.configurations).order_by(db.configurations.c.version)
    versions = [dict(row) for row in conn.execute(ordered).mappings()]
    by_number = {version["version"]: version for version in versions}
    scores = evaluations.version_scores(conn)
    current = configuration.current(conn)["version"]
    listed = []
    for version in versions:
        before = by_number.get(version["based_on"])
        changes = before and {
            "from": {key: before[key] for key in ("version", "model", "effort")},
            "instructions": configuration.diff(
                before["instructions"], version["instructions"]
            ),
        }
        listed.append(
            {
                **version,
                "current": version["version"] == current,
                "scores": scores.get(version["version"], {}),
                "changes": changes,
            }
        )
    return listed[::-1]
