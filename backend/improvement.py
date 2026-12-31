"""Rounds of improvement: what the improver may see and propose, the rule that keeps
or rolls back a version, and what a round may spend. The improver asks, and this module
says yes or no."""

from typing import Any, Literal
from uuid import uuid4

from fastapi import APIRouter, BackgroundTasks, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import Connection, Table, delete, func, insert, select

from backend import agent_service, configuration, db, going, scoring, settings
from backend.auth import AGENT, HANDLER, SeniorHandler
from backend.configuration import KEPT, ROLLED_BACK, TESTING
from backend.db import Db
from backend.evaluations import (
    add_evaluation,
    evaluations,
    labelled,
    mistakes,
    version_scores,
)
from backend.going import OPEN, WAITING, make_way, settle_version, update_round
from backend.runs import Failure

router = APIRouter()

# What a version needs before we trust its scores
WANTED = {"evaluation": 1, "held_out": 2}
RULE = (
    "A new version is kept when it meets the objectives on the held-out set, at least "
    "one measure improves by more than the noise and none gets worse by more than the "
    "tolerance. Accuracy and the grade are compared as differences, and cost and time "
    "as fractions of the current version's."
)

Row = dict[str, Any]


class Change(BaseModel):
    instructions: str = Field(min_length=1)
    model: str
    reasoning_effort: str
    reason: str = Field(min_length=1)


class Recipe(BaseModel):
    recipe: str = Field(min_length=1)
    reason: str = Field(min_length=1)


class Answer(BaseModel):
    """A handler's answer to a proposal, by its number, so nobody answers one they
    haven't seen."""

    proposal: int
    decision: Literal["approve", "reject"]
    reason: str


class ImproverWork(BaseModel):
    cost: float = Field(ge=0)


def round_of(conn: Connection, round_id: int, *, lock: bool = False) -> Row:
    """Return a round, locked if we are to change it, or raise a 404."""
    query = select(db.rounds).where(db.rounds.c.round_id == round_id)
    if lock:
        query = query.with_for_update()
    found = conn.execute(query).mappings().first()
    if not found:
        raise HTTPException(404, f"No round {round_id}")
    return dict(found)


def open_round(conn: Connection, round_id: int) -> Row:
    """Lock and return a round, or raise a 409 once it has finished or stopped."""
    found = round_of(conn, round_id, lock=True)
    if found["stage"] not in OPEN:
        raise HTTPException(409, f"Round {round_id} has {found['stage']}")
    return found


def newest_recipe(conn: Connection) -> Row:
    ordered = select(db.recipes).order_by(db.recipes.c.version.desc()).limit(1)
    return dict(conn.execute(ordered).mappings().one())


def spent(conn: Connection, found: Row) -> float:
    """Return what a round has spent: the improver, its claim agents and the judge."""
    in_round = db.runs.c.round_id == found["round_id"]
    agents = (
        select(func.coalesce(func.sum(db.work.c.cost), 0.0))
        .join(db.runs, db.runs.c.run_id == db.work.c.run_id)
        .where(in_round)
    )
    judge = (
        select(func.coalesce(func.sum(db.grades.c.cost), 0.0))
        .join(db.claims, db.claims.c.claim_id == db.grades.c.claim_id)
        .join(db.runs, db.runs.c.run_id == db.claims.c.run_id)
        .where(in_round)
    )
    both = select(agents.scalar_subquery() + judge.scalar_subquery())
    return found["improver_cost"] + (conn.scalar(both) or 0.0)


def left(conn: Connection, found: Row) -> float:
    return found["settings"]["spending_limit"] - spent(conn, found)


def check_run_goes_on(conn: Connection, claim_id: str) -> None:
    """Raise a 409 when a claim's evaluation has stopped or its round has spent its
    limit, so no new claim starts."""
    query = (
        select(db.runs.c.status, db.runs.c.round_id)
        .join(db.claims, db.claims.c.run_id == db.runs.c.run_id)
        .where(db.claims.c.claim_id == claim_id)
    )
    run = conn.execute(query).first()
    if not run:
        return
    if run.status != "running":
        raise HTTPException(409, f"The evaluation of {claim_id} has {run.status}")
    if run.round_id and left(conn, round_of(conn, run.round_id)) <= 0:
        raise HTTPException(409, f"Round {run.round_id} has spent its limit")


def evaluations_needed(conn: Connection, version: int) -> list[str]:
    """Return the sets a version still has to be evaluated on, once for each time."""
    query = (
        select(db.runs.c.claim_set, func.count())
        .where(
            db.runs.c.version == version,
            db.runs.c.round_id.is_not(None),
            db.runs.c.tiny.is_(False),
            db.runs.c.status == "finished",
        )
        .group_by(db.runs.c.claim_set)
    )
    done = {name: count for name, count in conn.execute(query)}
    return [
        name for name, times in WANTED.items() for _ in range(times - done.get(name, 0))
    ]


def estimate(conn: Connection, version: Row, claims: int) -> float:
    """Estimate what working some claims costs: the highest cost per claim seen for the
    model, or for a model not seen yet, the current one's scaled by their prices."""
    seen: dict[str, float] = {}
    for run in evaluations(conn, db.runs.c.status == "finished"):
        cost = run["measures"]["cost_per_claim"]
        seen[run["model"]] = max(cost, seen.get(run["model"], 0.0))
    if version["model"] in seen:
        return claims * seen[version["model"]]
    prices = {model["model"]: model for model in configuration.models_allowed()}
    now = configuration.current(conn)["model"]
    ratios = [
        prices[version["model"]][price] / prices[now][price]
        for price in ("input_price", "output_price")
        if prices[now][price]
    ]
    return claims * seen.get(now, 0.0) * max(ratios, default=1.0)


# What handlers do


@router.post("/api/agent/round", operation_id="ask_for_round", status_code=202)
def ask_for_round(handler: SeniorHandler) -> dict[str, int]:
    """Start a round of improvement, unless something is going."""
    with db.transaction() as conn:
        make_way(conn)
        round_id = add_round(conn, handler["handler_id"])
    try:
        agent_service.ask("work_round", round_id=round_id)
    except agent_service.NotTaken as refusal:
        with db.transaction() as conn:
            found = round_of(conn, round_id, lock=True)
            if found["stage"] in OPEN:
                going.stop_round(conn, found, refusal.detail)
        raise
    return {"round_id": round_id}


def add_round(conn: Connection, handler_id: str) -> int:
    """Open a round on the newest recipe and the settings as they are now."""
    still_open = select(db.rounds.c.round_id).where(db.rounds.c.stage.in_(OPEN))
    if (already := conn.scalar(still_open)) is not None:
        raise HTTPException(409, f"Round {already} is still open")
    values = {
        "thread_id": uuid4().hex[:8],
        "stage": "first_evaluations",
        "settings": settings.read(conn),
        "recipe_version": newest_recipe(conn)["version"],
        "base_version": configuration.current(conn)["version"],
        "started_by": handler_id,
    }
    query = insert(db.rounds).values(**values).returning(db.rounds.c.round_id)
    return conn.execute(query).scalar_one()


@router.post(
    "/api/agent/rounds/{round_id}/decision",
    operation_id="answer_proposal",
    status_code=202,
)
def answer_proposal(
    round_id: int, answer: Answer, handler: SeniorHandler
) -> dict[str, int]:
    """Record the handler's answer to a proposal, save what they approve, and have the
    agent carry the round on, unless something is going."""
    with db.transaction() as conn:
        make_way(conn)
        before = open_round(conn, round_id)
        record_answer(conn, before, answer, handler["handler_id"])
    try:
        proposal_id = answer.proposal
        agent_service.ask("carry_round_on", round_id=round_id, proposal_id=proposal_id)
    except agent_service.NotTaken:
        with db.transaction() as conn:
            clear_answer(conn, before)
        raise
    return {"round_id": round_id}


def record_answer(
    conn: Connection, found: Row, answer: Answer, handler_id: str
) -> None:
    """Record a handler's answer to the waiting proposal, and save what they approve."""
    round_id, proposal = found["round_id"], found["proposal"]
    if not proposal or proposal["number"] != answer.proposal:
        raise HTTPException(409, "That proposal isn't waiting for an answer any more")
    if answer.decision == "reject" and not answer.reason.strip():
        raise HTTPException(422, "A rejection needs a reason for the improver")
    conn.execute(
        insert(db.round_decisions).values(
            round_id=round_id,
            number=proposal["number"],
            kind=proposal["kind"],
            decision=answer.decision,
            proposed=proposal["reason"],
            reason=answer.reason.strip(),
            decided_by=handler_id,
        )
    )
    values: Row = {"stage": "improver_working", "proposal": None}
    if answer.decision == "approve":
        table = saved_in(proposal)
        version = (conn.scalar(select(func.max(table.c.version))) or 0) + 1
        saved: Row = {
            "version": version,
            "round_id": round_id,
            "approved_by": handler_id,
            **{k: v for k, v in proposal.items() if k not in ("kind", "number")},
        }
        if proposal["kind"] == "change":
            saved |= {"based_on": found["base_version"], "verdict": TESTING}
            values["version"] = version
        conn.execute(insert(table).values(**saved))
    update_round(conn, round_id, heard_at=db.now(), **values)


def saved_in(proposal: Row) -> Table:
    """Return the table an approved proposal is saved in."""
    return db.configurations if proposal["kind"] == "change" else db.recipes


def clear_answer(conn: Connection, before: Row) -> None:
    """Undo an answer the agent never took, so its proposal waits for one again."""
    round_id, proposal = before["round_id"], before["proposal"]
    if round_of(conn, round_id, lock=True)["stage"] not in OPEN:
        return
    # A round saves one version and one recipe at most
    for table, theirs in (
        (saved_in(proposal), saved_in(proposal).c.round_id == round_id),
        (db.round_decisions, db.round_decisions.c.number == proposal["number"]),
    ):
        conn.execute(delete(table).where(theirs))
    kept = {key: before[key] for key in ("stage", "proposal", "version", "heard_at")}
    update_round(conn, round_id, **kept)


@router.post("/api/rounds/{round_id}/stop", operation_id="stop_round")
def stop_round(
    round_id: int, handler: SeniorHandler, conn: Db, background: BackgroundTasks
) -> dict[str, str]:
    """Stop an open round as the signed-in handler, and tell the agent."""
    going.stop_round(conn, open_round(conn, round_id), f"Stopped by {handler['name']}")
    background.add_task(agent_service.tell, "stop_round", round_id=round_id)
    return {"stage": "stopped"}


# What the dashboard reads


@router.get(
    "/api/configurations", operation_id="list_configurations", dependencies=HANDLER
)
def list_configurations(conn: Db) -> list[Row]:
    """List every version of the configuration, newest first, with its scores and what
    it changed."""
    ordered = select(db.configurations).order_by(db.configurations.c.version)
    versions = [dict(row) for row in conn.execute(ordered).mappings()]
    by_number = {version["version"]: version for version in versions}
    scores = version_scores(conn)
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


@router.get("/api/recipes", operation_id="list_recipes", dependencies=HANDLER)
def list_recipes(conn: Db) -> list[Row]:
    """List every version of the recipe, newest first, with what it changed."""
    ordered = select(db.recipes).order_by(db.recipes.c.version)
    recipes = [dict(row) for row in conn.execute(ordered).mappings()]
    befores = [None, *(recipe["recipe"] for recipe in recipes[:-1])]
    listed = [
        {**recipe, "changes": before and configuration.diff(before, recipe["recipe"])}
        for before, recipe in zip(befores, recipes, strict=True)
    ]
    return listed[::-1]


def shown_proposal(conn: Connection, found: Row) -> Row | None:
    """Return a waiting proposal with what it would change."""
    proposal = found["proposal"]
    if not proposal:
        return None
    if proposal["kind"] == "recipe":
        changes = configuration.diff(newest_recipe(conn)["recipe"], proposal["recipe"])
        return {**proposal, "changes": changes}
    base = configuration.version_of(conn, found["base_version"])
    changes = configuration.diff(base["instructions"], proposal["instructions"])
    before = {key: base[key] for key in ("version", "model", "effort")}
    return {**proposal, "from": before, "changes": changes}


@router.get("/api/rounds", operation_id="list_rounds", dependencies=HANDLER)
def list_rounds(conn: Db) -> list[Row]:
    """List the rounds, newest first, with where each has got to and what it cost."""
    ordered = select(db.rounds).order_by(db.rounds.c.round_id.desc())
    rounds = [dict(row) for row in conn.execute(ordered).mappings()]
    runs = evaluations(conn, db.runs.c.round_id.is_not(None))
    made = conn.execute(select(db.round_decisions).order_by(db.round_decisions.c.id))
    decisions = [dict(row) for row in made.mappings()]
    versions = {
        row.version: row
        for row in conn.execute(
            select(
                db.configurations.c.version,
                db.configurations.c.model,
                db.configurations.c.effort,
                db.configurations.c.reason,
            )
        )
    }
    keys = ("run_id", "version", "claim_set", "status")
    listed = []
    for found in rounds:
        its_runs = [r for r in runs if r["round_id"] == found["round_id"]][::-1]
        costs = {
            "improver": found["improver_cost"],
            "evaluations": sum(run["cost"] for run in its_runs),
            "judge": sum(run["judge_cost"] for run in its_runs),
        }
        tried = versions.get(found["version"])
        listed.append(
            {
                **{k: v for k, v in found.items() if k != "thread_id"},
                "proposal": shown_proposal(conn, found),
                "tried": tried and dict(tried._mapping),
                "evaluations": [{key: run[key] for key in keys} for run in its_runs],
                "decisions": [
                    d for d in decisions if d["round_id"] == found["round_id"]
                ],
                "costs": costs,
                "cost": sum(costs.values()),
            }
        )
    return listed


# What the agent records and the improver asks for


@router.post(
    "/api/rounds/{round_id}/working", operation_id="report_round", dependencies=AGENT
)
def report_round(round_id: int, conn: Db) -> dict[str, str]:
    """Say that the agent is working on a round and its evaluation, or learn that the
    round is over."""
    found = open_round(conn, round_id)
    update_round(conn, round_id, heard_at=db.now())
    return {"stage": found["stage"]}


@router.get(
    "/api/rounds/{round_id}/answers/{proposal_id}",
    operation_id="get_answer",
    dependencies=AGENT,
)
def get_answer(round_id: int, proposal_id: int, conn: Db) -> Row:
    """Get a handler's answer to one of a round's proposals."""
    made = db.round_decisions
    query = select(made.c.decision, made.c.reason).where(
        made.c.round_id == round_id, made.c.number == proposal_id
    )
    found = conn.execute(query).mappings().first()
    if not found:
        raise HTTPException(404, f"Proposal {proposal_id} has no answer")
    return dict(found)


@router.get("/api/rounds/{round_id}", operation_id="get_round", dependencies=AGENT)
def get_round(round_id: int, conn: Db) -> Row:
    """Get what the improver starts a stretch of work from: its thread and recipe."""
    found = open_round(conn, round_id)
    query = select(db.recipes.c.recipe)
    recipe = conn.scalar(query.where(db.recipes.c.version == found["recipe_version"]))
    thread_id = f"round-{round_id}-{found['thread_id']}"
    return {"thread_id": thread_id, "recipe": recipe, "version": found["version"]}


@router.post(
    "/api/rounds/{round_id}/evaluations",
    operation_id="next_evaluation",
    dependencies=AGENT,
)
def next_evaluation(round_id: int, conn: Db) -> Row:
    """Create the next evaluation the round needs, for the version under test or else
    the current one, or return none. It is refused when all those still needed are
    likely to cost more than the round has left."""
    found = open_round(conn, round_id)
    version = configuration.version_of(conn, found["version"] or found["base_version"])
    needed = [] if found["verdict"] else evaluations_needed(conn, version["version"])
    if not needed:
        update_round(conn, round_id, stage="improver_working")
        return {"run_id": None, "agents": 0}
    claims = sum(len(labelled(conn, name, tiny=False)) for name in needed)
    cost, budget = estimate(conn, version, claims), left(conn, found)
    if budget <= 0 or cost > budget:
        problem = f"The evaluations of version {version['version']} could cost about"
        problem += (
            f" ${cost:.2f}, and ${max(budget, 0):.2f} of the round's limit is left"
        )
        raise HTTPException(409, problem)
    stage = "evaluations" if found["version"] else "first_evaluations"
    update_round(conn, round_id, stage=stage)
    agents = int(found["settings"]["agents"])
    run_id = add_evaluation(
        conn, version, needed[0], tiny=False, agents=agents, round_id=round_id
    )
    return {"run_id": run_id, "agents": agents}


@router.get(
    "/api/rounds/{round_id}/results", operation_id="get_results", dependencies=AGENT
)
def get_results(round_id: int, conn: Db) -> Row:
    """Get what the improver may see. Of the held-out set, that is the scores only."""
    found = open_round(conn, round_id)
    version = configuration.current(conn)
    keys = ("version", "instructions", "model", "effort")
    working_to = found["settings"]

    def group(name: str) -> dict[str, float]:
        start = f"{name}."
        return {
            key.removeprefix(start): value
            for key, value in working_to.items()
            if key.startswith(start)
        }

    return {
        "current_version": {key: version[key] for key in keys},
        "scores": version_scores(conn).get(version["version"], {}),
        "evaluation_set": mistakes(conn, version["version"]),
        "earlier_rounds": earlier_rounds(conn, round_id),
        "objectives_on_the_held_out_set": group("objective"),
        "noise": group("noise"),
        "tolerance": group("tolerance"),
        "rule": RULE,
        "budget_left": round(left(conn, found), 4),
        "models_allowed": configuration.models_allowed(),
    }


def earlier_rounds(conn: Connection, round_id: int) -> list[Row]:
    """Return what the rounds before this one tried and how each came out."""
    keys = ("round_id", "recipe_version", "stage", "tried", "decisions")
    keys += ("verdict", "why", "before", "after")
    rounds = list_rounds(conn)[::-1]
    return [
        {key: found[key] for key in keys}
        for found in rounds
        if found["round_id"] < round_id
    ]


def propose(conn: Connection, found: Row, kind: str, proposal: Row) -> dict[str, str]:
    """Leave a proposal waiting for a handler."""
    if found["stage"] != "improver_working":
        raise HTTPException(409, "A proposal is already waiting for a handler")
    count = select(func.count()).select_from(db.round_decisions)
    waiting = {"kind": kind, "number": (conn.scalar(count) or 0) + 1, **proposal}
    update_round(conn, found["round_id"], stage=WAITING[kind], proposal=waiting)
    return {"stage": WAITING[kind]}


@router.post(
    "/api/rounds/{round_id}/change", operation_id="propose_change", dependencies=AGENT
)
def propose_change(round_id: int, change: Change, conn: Db) -> dict[str, str]:
    """Propose a new version of the configuration, for a handler to approve."""
    found = open_round(conn, round_id)
    if found["version"]:
        problem = f"This round has already tried version {found['version']}"
        raise HTTPException(409, f"{problem}. Carry on with the recipe's next step")
    efforts = {m["model"]: m["efforts"] for m in configuration.models_allowed()}
    model, effort = change.model, change.reasoning_effort
    if effort not in efforts.get(model, []):
        problem = f"{model} at {effort} isn't allowed. Choose from the models allowed"
        raise HTTPException(422, problem)
    new = {"instructions": change.instructions, "model": model, "effort": effort}
    base = configuration.version_of(conn, found["base_version"])
    if all(base[key] == value for key, value in new.items()):
        raise HTTPException(422, "This is the same as the current version")
    return propose(conn, found, "change", {**new, "reason": change.reason})


@router.post(
    "/api/rounds/{round_id}/recipe", operation_id="propose_recipe", dependencies=AGENT
)
def propose_recipe(round_id: int, new: Recipe, conn: Db) -> dict[str, str]:
    """Propose a new version of the recipe, for a handler to approve."""
    found = open_round(conn, round_id)
    if found["version"] and not found["verdict"]:
        raise HTTPException(409, f"Evaluate version {found['version']} first")
    newest = newest_recipe(conn)
    if newest["round_id"] == round_id:
        raise HTTPException(409, "This round has already changed the recipe")
    if newest["recipe"].strip() == new.recipe.strip():
        raise HTTPException(422, "This is the same as the current recipe")
    return propose(conn, found, "recipe", new.model_dump())


@router.post(
    "/api/rounds/{round_id}/verdict", operation_id="settle_round", dependencies=AGENT
)
def settle_round(round_id: int, conn: Db) -> Row:
    """Keep the version under test or roll it back, by our rule."""
    found = open_round(conn, round_id)
    version = found["version"]
    if not version or found["verdict"]:
        raise HTTPException(409, "There's no new version to evaluate")
    scores = version_scores(conn)
    before = scores.get(found["base_version"], {}).get("held_out")
    after = scores.get(version, {}).get("held_out")
    if not before or not after or evaluations_needed(conn, version):
        kept, why = False, "its evaluations did not fit in the round's spending limit"
    else:
        kept, why = scoring.keep_or_roll_back(after, before, found["settings"])
    verdict = KEPT if kept else ROLLED_BACK
    settle_version(conn, version, verdict)
    made = {"verdict": verdict, "why": why, "before": before, "after": after}
    update_round(conn, round_id, stage="improver_working", **made)
    return {
        "version": version,
        **made,
        "evaluation_after": scores.get(version, {}).get("evaluation"),
        "current_version": configuration.current(conn)["version"],
    }


@router.post(
    "/api/rounds/{round_id}/work",
    operation_id="record_improver_work",
    dependencies=AGENT,
)
def record_improver_work(round_id: int, work: ImproverWork, conn: Db) -> dict[str, str]:
    """Record what a model call of the improver's cost."""
    found = open_round(conn, round_id)
    update_round(conn, round_id, improver_cost=found["improver_cost"] + work.cost)
    return {"status": "recorded"}


@router.post(
    "/api/rounds/{round_id}/finish", operation_id="finish_round", dependencies=AGENT
)
def finish_round(round_id: int, conn: Db) -> dict[str, str]:
    """Finish a round. A version nobody evaluated is rolled back."""
    found = open_round(conn, round_id)
    values: Row = {"stage": "finished", "finished_at": db.now()}
    if found["version"] and not found["verdict"]:
        settle_version(conn, found["version"], ROLLED_BACK)
        values |= {"verdict": ROLLED_BACK, "why": "it was never evaluated"}
    update_round(conn, round_id, **values)
    return {"stage": "finished"}


@router.post(
    "/api/rounds/{round_id}/fail", operation_id="fail_round", dependencies=AGENT
)
def fail_round(round_id: int, failure: Failure, conn: Db) -> dict[str, str]:
    """Stop an open round that can't go on, with why."""
    going.stop_round(conn, open_round(conn, round_id), failure.note)
    return {"stage": "stopped"}
