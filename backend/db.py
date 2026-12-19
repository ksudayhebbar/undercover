"""The SQLite store, seeded from the business data in data/."""

import json
import os
import sqlite3
from collections.abc import Generator
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
SEED_FILES = ["claims.json", "policies.json", "customers.json", "plans.json"]
SEED_FILES += ["handlers.json", "company.json"]

SCHEMA = """
CREATE TABLE IF NOT EXISTS claims (
    claim_id TEXT PRIMARY KEY,
    position INTEGER NOT NULL,
    status TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    data TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS records (
    kind TEXT NOT NULL,
    id TEXT NOT NULL,
    data TEXT NOT NULL,
    PRIMARY KEY (kind, id)
);
CREATE TABLE IF NOT EXISTS decisions (
    claim_id TEXT PRIMARY KEY,
    decision TEXT NOT NULL,
    payout REAL NOT NULL,
    reason TEXT NOT NULL,
    policy_section TEXT NOT NULL,
    decided_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS payments (
    claim_id TEXT PRIMARY KEY,
    amount REAL NOT NULL,
    signed_off_by TEXT,
    paid_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS steps (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    claim_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    content TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS runs (
    run_id INTEGER PRIMARY KEY AUTOINCREMENT,
    cap INTEGER NOT NULL,
    summary TEXT,
    started_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    finished_at TEXT
);
CREATE TABLE IF NOT EXISTS todos (
    run_id INTEGER NOT NULL,
    position INTEGER NOT NULL,
    content TEXT NOT NULL,
    status TEXT NOT NULL,
    PRIMARY KEY (run_id, position)
);
"""


def path() -> Path:
    """Return the database file, from UNDERCOVER_DB or the default."""
    return Path(os.getenv("UNDERCOVER_DB", str(ROOT / "backend" / "undercover.db")))


def connect() -> sqlite3.Connection:
    """Open a connection that returns rows as dictionaries."""
    conn = sqlite3.connect(path(), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def get_db() -> Generator[sqlite3.Connection]:
    """Yield a connection for one request and commit it afterwards."""
    with connect() as conn:
        yield conn
    conn.close()


def load(name: str) -> Any:
    """Read one JSON file from data/."""
    return json.loads((DATA / name).read_text(encoding="utf-8"))


def init(reset: bool) -> None:
    """Create the tables and seed them from data/ when the store is empty."""
    if reset:
        path().unlink(missing_ok=True)
    with connect() as conn:
        conn.executescript(SCHEMA)
        if conn.execute("SELECT COUNT(*) FROM claims").fetchone()[0] == 0:
            seed(conn)
    conn.close()


def seed(conn: sqlite3.Connection) -> None:
    """Load the claims queue and the records behind it."""
    for position, claim in enumerate(load("claims.json")):
        claim.pop("status")
        conn.execute(
            "INSERT INTO claims (claim_id, position, status, data) "
            "VALUES (?, ?, 'waiting', ?)",
            (claim["claim_id"], position, json.dumps(claim)),
        )
    plans = load("plans.json")
    records = [
        *(("policy", p["policy_id"], p) for p in load("policies.json")),
        *(("customer", c["customer_id"], c) for c in load("customers.json")),
        *(("plan", p["plan"], p) for p in plans["plans"]),
        *(("add_on", a["add_on"], a) for a in plans["add_ons"]),
        *(("handler", h["handler_id"], h) for h in load("handlers.json")),
        ("company", "company", load("company.json")),
    ]
    conn.executemany(
        "INSERT INTO records VALUES (?, ?, ?)",
        [(kind, id_, json.dumps(data)) for kind, id_, data in records],
    )


def record(conn: sqlite3.Connection, kind: str, id_: str) -> Any:
    """Return one stored record, or None."""
    row = conn.execute(
        "SELECT data FROM records WHERE kind = ? AND id = ?", (kind, id_)
    ).fetchone()
    return json.loads(row["data"]) if row else None


def approval_limit(conn: sqlite3.Connection) -> float:
    """Return the payout over which a handler must sign off."""
    return record(conn, "company", "company")["payout_approval_limit"]
