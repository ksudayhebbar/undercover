"""The store, on Supabase when DATABASE_URL is set and SQLite otherwise, seeded from
the business data in data/, and the plans and documents in context/."""

import json
import os
from collections.abc import AsyncGenerator, Generator
from contextlib import AbstractContextManager
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any

import yaml
from fastapi import Depends, Request
from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    Connection,
    DateTime,
    Engine,
    Float,
    Integer,
    MetaData,
    Numeric,
    Table,
    Text,
    TypeDecorator,
    create_engine,
    func,
    insert,
    select,
    text,
)
from sqlalchemy.pool import NullPool

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
# Only seeding reads this: the app's package on Lambda leaves it out
CONTEXT = ROOT / "context"
DOCUMENTS = ["policy_wording", "claims_manual"]
SEED_FILES = ["claims.json", "policies.json", "customers.json"]
SEED_FILES += ["handlers.json", "company.json"]
ANSWER_KEY = ["evals/decisions.json", "evals/held_out_decisions.json"]
INSTRUCTIONS = Path(__file__).parent / "instructions"
HELD_OUT = "evals/held_out_claims.json"
SCHEMA = "undercover"
MAX_AGENTS = 25
POOL_SIZE = 4
POOL_TIMEOUT = 300


class UtcTime(TypeDecorator[datetime]):
    """A time in UTC, which SQLite would return with no timezone."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_result_value(self, value: datetime | None, dialect: Any) -> Any:
        return value and value.replace(tzinfo=value.tzinfo or UTC).astimezone(UTC)


def now() -> datetime:
    return datetime.now(UTC)


def money(name: str) -> Column[Any]:
    return Column(name, Numeric(12, 2, asdecimal=False), nullable=False)


def created(name: str) -> Column[Any]:
    return Column(name, UtcTime, nullable=False, default=now)


metadata = MetaData()
claims = Table(
    "claims",
    metadata,
    Column("claim_id", Text, primary_key=True),
    Column("position", Integer, nullable=False),
    Column("status", Text, nullable=False),
    Column("attempts", Integer, nullable=False, default=0),
    Column("thread_id", Text),
    # Who is working the claim, and when they last said so
    Column("held_by", Text),
    Column("held_at", UtcTime),
    # An evaluation works copies, which belong to its run and stay out of the queue
    Column("run_id", Integer),
    Column("copy_of", Text),
    # The latest payout worked out in this attempt
    Column("calculation", JSON(none_as_null=True)),
    Column("data", JSON, nullable=False),
)
records = Table(
    "records",
    metadata,
    Column("kind", Text, primary_key=True),
    Column("id", Text, primary_key=True),
    Column("data", JSON, nullable=False),
)
documents = Table(
    "documents",
    metadata,
    Column("name", Text, primary_key=True),
    Column("version", Text, nullable=False),
    Column("text", Text, nullable=False),
)


def decision_record() -> list[Column[Any]]:
    """Return the columns of a decision's record."""
    return [
        Column("decision", Text, nullable=False),
        money("payout"),
        Column("reason", Text, nullable=False),
        Column("section", Text, nullable=False),
        # An approval's, and none for a decline or a referral
        Column("calculation", JSON(none_as_null=True)),
        Column("decided_by", Text, nullable=False),
        Column("manual_version", Text, nullable=False),
        # The limit when it was made, which a later change of the setting leaves alone
        money("approval_limit"),
        created("decided_at"),
    ]


decisions = Table(
    "decisions",
    metadata,
    Column("claim_id", Text, primary_key=True),
    *decision_record(),
)
# The decisions a handler sent back, each with their note
sent_back = Table(
    "sent_back",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("claim_id", Text, nullable=False, index=True),
    *decision_record(),
    Column("note", Text, nullable=False),
    Column("sent_back_by", Text, nullable=False),
    created("sent_back_at"),
)
payments = Table(
    "payments",
    metadata,
    Column("claim_id", Text, primary_key=True),
    money("amount"),
    Column("signed_off_by", Text),
    Column("signed_off_at", UtcTime),
    created("paid_at"),
)
sign_offs = Table(
    "sign_offs",
    metadata,
    Column("claim_id", Text, primary_key=True),
    Column("signed_off_by", Text, nullable=False),
    created("signed_off_at"),
)
steps = Table(
    "steps",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("claim_id", Text, nullable=False, index=True),
    Column("kind", Text, nullable=False),
    Column("content", Text, nullable=False),
    Column("detail", JSON(none_as_null=True)),
    created("created_at"),
)
held_out_claims = Table(
    "held_out_claims",
    metadata,
    Column("claim_id", Text, primary_key=True),
    Column("data", JSON, nullable=False),
)
handler_decisions = Table(
    "handler_decisions",
    metadata,
    Column("claim_id", Text, primary_key=True),
    Column("decision", Text, nullable=False),
    money("payout"),
    Column("tiny", Boolean, nullable=False),
    Column("reason", Text, nullable=False),
    Column("reference", Text, nullable=False),
)
# A claim the judge could not grade has no row
grades = Table(
    "grades",
    metadata,
    Column("claim_id", Text, primary_key=True),
    Column("score", Float, nullable=False),
    Column("letter", Text, nullable=False),
    Column("same_grounds", Float, nullable=False),
    Column("same_section", Float, nullable=False),
    Column("cost", Float, nullable=False),
)
configurations = Table(
    "configurations",
    metadata,
    Column("version", Integer, primary_key=True),
    Column("based_on", Integer),
    Column("instructions", Text, nullable=False),
    Column("model", Text, nullable=False),
    Column("effort", Text, nullable=False),
    Column("reason", Text, nullable=False),
    Column("verdict", Text, nullable=False),
    Column("round_id", Integer),
    Column("approved_by", Text),
    created("created_at"),
)
recipes = Table(
    "recipes",
    metadata,
    Column("version", Integer, primary_key=True),
    Column("recipe", Text, nullable=False),
    Column("reason", Text, nullable=False),
    Column("round_id", Integer),
    Column("approved_by", Text),
    created("created_at"),
)
rounds = Table(
    "rounds",
    metadata,
    Column("round_id", Integer, primary_key=True),
    Column("thread_id", Text, nullable=False),
    Column("stage", Text, nullable=False),
    # The settings as they stood when the round started
    Column("settings", JSON, nullable=False),
    Column("recipe_version", Integer, nullable=False),
    Column("base_version", Integer, nullable=False),
    Column("version", Integer),
    Column("proposal", JSON),
    Column("verdict", Text),
    Column("why", Text),
    # The held-out scores of the version before and of the one tried
    Column("before", JSON),
    Column("after", JSON),
    Column("improver_cost", Float, nullable=False, default=0.0),
    Column("note", Text),
    Column("started_by", Text, nullable=False),
    created("heard_at"),
    created("started_at"),
    Column("finished_at", UtcTime),
)
round_decisions = Table(
    "round_decisions",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("round_id", Integer, nullable=False),
    # The proposal's
    Column("number", Integer, nullable=False),
    Column("kind", Text, nullable=False),
    Column("decision", Text, nullable=False),
    # The improver's reason for the proposal, and the handler's for the answer
    Column("proposed", Text, nullable=False),
    Column("reason", Text, nullable=False),
    Column("decided_by", Text, nullable=False),
    created("decided_at"),
)
settings = Table(
    "settings",
    metadata,
    Column("name", Text, primary_key=True),
    Column("value", Float, nullable=False),
)
setting_changes = Table(
    "setting_changes",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("name", Text, nullable=False),
    Column("old_value", Float, nullable=False),
    Column("new_value", Float, nullable=False),
    Column("changed_by", Text, nullable=False),
    created("changed_at"),
)
runs = Table(
    "runs",
    metadata,
    Column("run_id", Integer, primary_key=True),
    Column("kind", Text, nullable=False),
    Column("status", Text, nullable=False),
    Column("agents", Integer, nullable=False),
    Column("version", Integer, nullable=False),
    Column("model", Text, nullable=False),
    Column("effort", Text, nullable=False),
    # The round of improvement an evaluation is part of
    Column("round_id", Integer),
    Column("claim_set", Text),
    Column("tiny", Boolean),
    # Why it stopped, and when the agent last said it was working on it
    Column("note", Text),
    created("heard_at"),
    created("started_at"),
    Column("finished_at", UtcTime),
)
# One row, which a request changes before it checks that nothing else is going, so two
# at once take turns
turn = Table(
    "turn",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("taken", Integer, nullable=False),
)
run_claims = Table(
    "run_claims",
    metadata,
    Column("run_id", Integer, primary_key=True),
    Column("claim_id", Text, primary_key=True),
    Column("position", Integer, nullable=False),
)
work = Table(
    "work",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("claim_id", Text, nullable=False),
    Column("run_id", Integer, index=True),
    Column("input_tokens", Integer, nullable=False),
    Column("output_tokens", Integer, nullable=False),
    Column("cost", Float, nullable=False),
    Column("seconds", Float, nullable=False),
    Column("started_at", UtcTime, nullable=False),
)


def url() -> str:
    """Return the database's URL: DATABASE_URL, or the SQLite file in UNDERCOVER_DB."""
    if postgres := os.getenv("DATABASE_URL"):
        return "postgresql+psycopg://" + postgres.partition("://")[2]
    path = os.getenv("UNDERCOVER_DB", str(ROOT / "backend" / "undercover.db"))
    return f"sqlite:///{path}"


@lru_cache(maxsize=1)
def engine_for(database: str, on_lambda: bool) -> Engine:
    """Return the engine for a database. Postgres keeps our tables in their own schema
    and shares its few connections with the agent. Lambda runs a copy of us for each
    request at a busy time, so there each request opens a connection and keeps none,
    through a pooler that has no prepared statements."""
    if database.startswith("sqlite"):
        return create_engine(database, connect_args={"timeout": POOL_TIMEOUT})
    options = {"options": f"-c search_path={SCHEMA}"}
    if on_lambda:
        options = {**options, "prepare_threshold": None}
        return create_engine(database, poolclass=NullPool, connect_args=options)
    return create_engine(
        database,
        pool_size=POOL_SIZE,
        max_overflow=0,
        pool_timeout=POOL_TIMEOUT,
        pool_pre_ping=True,
        connect_args=options,
    )


def engine() -> Engine:
    return engine_for(url(), "AWS_LAMBDA_FUNCTION_NAME" in os.environ)


def transaction() -> AbstractContextManager[Connection]:
    """Return a transaction of its own, committed when its block ends, for a request
    that has to commit before it calls the agent."""
    return engine().begin()


async def slot(request: Request) -> AsyncGenerator[None]:
    """Wait for a database connection to be free. Waiting here, before the request
    takes a thread, leaves threads for the requests that have one."""
    async with request.app.state.slots:
        yield


def get_db(
    _: Annotated[None, Depends(slot, scope="function")],
) -> Generator[Connection]:
    """Yield a connection for one request and commit it afterwards."""
    with engine().begin() as conn:
        yield conn


# The function scope commits before the response goes out
Db = Annotated[Connection, Depends(get_db, scope="function")]


def load(name: str) -> Any:
    """Read one JSON file from data/."""
    return json.loads((DATA / name).read_text(encoding="utf-8"))


def init(reset: bool) -> None:
    """Create the tables and seed them from data/ when the store is empty. A reset
    clears everything first, the agent's saved progress included."""
    with engine().begin() as conn:
        if conn.dialect.name == "postgresql":
            if reset:
                conn.execute(text(f"DROP SCHEMA IF EXISTS {SCHEMA} CASCADE"))
            conn.execute(text(f"CREATE SCHEMA IF NOT EXISTS {SCHEMA}"))
        elif reset:
            metadata.drop_all(conn)
        metadata.create_all(conn)
        if not conn.scalar(select(func.count()).select_from(claims)):
            seed(conn)


def seed(conn: Connection) -> None:
    """Load the claims queue and the records behind it."""
    # The security team's claim joins the queue, without its handler's decision
    queue = [
        {**claim, "status": "waiting"}
        for claim in load("claims.json") + load("security/claims.json")
    ]
    conn.execute(
        insert(claims),
        [
            {
                "claim_id": claim["claim_id"],
                "position": position,
                "status": claim.pop("status"),
                "data": claim,
            }
            for position, claim in enumerate(queue)
        ],
    )
    plans = yaml.safe_load((CONTEXT / "plans.yaml").read_text(encoding="utf-8"))
    benefits = plans["deductible_applies_to"]
    policies = load("policies.json") + load("security/policies.json")
    customers = load("customers.json") + load("security/customers.json")
    found = [
        *(("policy", p["policy_id"], p) for p in policies),
        *(("customer", c["customer_id"], c) for c in customers),
        *(("plan", p["plan"], p) for p in plans["plans"]),
        *(("add_on", a["add_on"], a) for a in plans["add_ons"]),
        *(("handler", h["handler_id"], h) for h in load("handlers.json")),
        ("company", "company", load("company.json")),
        ("payout_rule", "deductible_applies_to", benefits),
    ]
    conn.execute(
        insert(records),
        [{"kind": kind, "id": id_, "data": data} for kind, id_, data in found],
    )
    conn.execute(insert(documents), [read_document(name) for name in DOCUMENTS])
    conn.execute(insert(turn).values(id=1, taken=0))
    seed_answer_key(conn)
    seed_improvement(conn)


def read_document(name: str) -> dict[str, str]:
    """Read a document in context/, with the version in its front matter."""
    text = (CONTEXT / f"{name}.md").read_text(encoding="utf-8")
    _, front, body = text.split("---\n", 2)
    version = yaml.safe_load(front)["version"]
    return {"name": name, "version": version, "text": body.strip()}


def seed_improvement(conn: Connection) -> None:
    """Load the settings, and version 1 of the configuration and of the recipe."""
    limit = load("company.json")["payout_approval_limit"]
    found = {"approval_limit": limit, **load("improvement.json")}
    conn.execute(
        insert(settings),
        [{"name": name, "value": value} for name, value in found.items()],
    )
    conn.execute(
        insert(configurations).values(
            version=1,
            instructions=(INSTRUCTIONS / "claim.md").read_text(encoding="utf-8"),
            model="openai/gpt-6-luna",
            effort="low",
            reason="The claim agent as our team wrote it.",
            verdict="kept",
        )
    )
    conn.execute(
        insert(recipes).values(
            version=1,
            recipe=(INSTRUCTIONS / "recipe.md").read_text(encoding="utf-8"),
            reason="Our team's first recipe.",
        )
    )


def seed_answer_key(conn: Connection) -> None:
    """Load the held-out claims and the handlers' decisions, for evaluations only."""
    held_out = [
        {key: value for key, value in claim.items() if key != "status"}
        for claim in load(HELD_OUT)
    ]
    conn.execute(
        insert(held_out_claims),
        [{"claim_id": claim["claim_id"], "data": claim} for claim in held_out],
    )
    keys = ("claim_id", "decision", "payout", "tiny", "reason", "reference")
    conn.execute(
        insert(handler_decisions),
        [
            {key: made[key] for key in keys}
            for name in ANSWER_KEY
            for made in load(name)
        ],
    )


def add_run_claims(conn: Connection, run_id: int, claim_ids: list[str]) -> None:
    """Add claims to a run, in the order given."""
    rows = [
        {"run_id": run_id, "claim_id": claim_id, "position": position}
        for position, claim_id in enumerate(claim_ids)
    ]
    if rows:
        conn.execute(insert(run_claims), rows)


def record(conn: Connection, kind: str, id_: str) -> Any:
    """Return one stored record, or None."""
    return conn.scalar(
        select(records.c.data).where(records.c.kind == kind, records.c.id == id_)
    )


def records_of(conn: Connection, kind: str) -> dict[str, Any]:
    """Return every stored record of a kind, by id."""
    found = conn.execute(
        select(records.c.id, records.c.data)
        .where(records.c.kind == kind)
        .order_by(records.c.id)
    )
    return {row.id: row.data for row in found}
