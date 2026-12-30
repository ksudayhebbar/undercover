"""The claim agent's configuration, in versions, and the models it may use."""

import difflib
import os
from typing import Any

from fastapi import APIRouter
from sqlalchemy import Connection, RowMapping, select

from backend import db, documents
from backend.auth import AGENT
from backend.db import Db

router = APIRouter()

KEPT = "kept"
ROLLED_BACK = "rolled_back"
TESTING = "testing"


def models_allowed() -> list[dict[str, Any]]:
    """Return the models the claim agent may use: only MODEL_NAME, when it is set."""
    if name := os.getenv("MODEL_NAME"):
        prices = {"input_price": 0.0, "output_price": 0.0}
        return [{"model": name, "efforts": ["default"], **prices}]
    return db.load("models.json")


def usable(version: RowMapping) -> dict[str, Any]:
    """Return a version with the model it runs on, which MODEL_NAME decides when set."""
    if name := os.getenv("MODEL_NAME"):
        return dict(version) | {"model": name, "effort": "default"}
    return dict(version)


def version_of(conn: Connection, version: int) -> dict[str, Any]:
    """Return one version of the configuration."""
    query = select(db.configurations).where(db.configurations.c.version == version)
    return usable(conn.execute(query).mappings().one())


def current(conn: Connection) -> dict[str, Any]:
    """Return the current version, which is the newest one kept."""
    kept = select(db.configurations).where(db.configurations.c.verdict == KEPT)
    newest = kept.order_by(db.configurations.c.version.desc()).limit(1)
    return usable(conn.execute(newest).mappings().one())


def diff(old: str, new: str) -> list[dict[str, str]]:
    """Return the lines that changed between two texts, with a few lines around them."""
    kinds = {"+": "added", "-": "removed", " ": "same", "@": "gap"}
    lines = difflib.unified_diff(old.splitlines(), new.splitlines(), lineterm="", n=2)
    return [
        {"kind": kinds[line[0]], "text": "" if line[0] == "@" else line[1:]}
        for line in list(lines)[2:]
        # A diff that starts at the first line has nothing left out before it
        if not line.startswith(("@@ -1 ", "@@ -1,"))
    ]


@router.get(
    "/api/claims/{claim_id}/configuration",
    operation_id="get_configuration",
    dependencies=AGENT,
)
def get_configuration(claim_id: str, conn: Db) -> dict[str, Any]:
    """Get the version a claim agent works a claim with, its evaluation's or the current
    one, with the documents' contents after its instructions."""
    query = (
        select(db.runs.c.version)
        .join(db.claims, db.claims.c.run_id == db.runs.c.run_id)
        .where(db.claims.c.claim_id == claim_id)
    )
    version = conn.scalar(query)
    found = version_of(conn, version) if version else current(conn)
    contents = f"# The documents' sections\n\n{documents.contents(conn)}\n"
    found["instructions"] = f"{found['instructions'].rstrip()}\n\n{contents}"
    return {key: found[key] for key in ("version", "instructions", "model", "effort")}
