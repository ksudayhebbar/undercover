"""Starts work for the tests as the app does, without asking the agent or making the
work take turns."""

from backend import configuration, db, evaluations, improvement, runs


def dispatch(agents=5):
    with db.transaction() as conn:
        return runs.add_dispatch(conn, agents)


def evaluation(claim_set="evaluation", tiny=True, agents=5):
    with db.transaction() as conn:
        version = configuration.current(conn)
        return evaluations.add_evaluation(conn, version, claim_set, tiny, agents=agents)


def open_round(handler_id="HND-01"):
    with db.transaction() as conn:
        return improvement.add_round(conn, handler_id)
