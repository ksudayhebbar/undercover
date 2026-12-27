"""The improver's calls to the backend. The claim agent has no way to them."""

from typing import Any

from agent.main import call


def create_round(handler_id: str) -> int:
    """Open a round and return its id."""
    return call("POST", "/api/rounds", {"handler_id": handler_id})["round_id"]


def get_round(round_id: int) -> dict[str, Any]:
    """Return a round's thread, its recipe and the version it is trying, if any."""
    return call("GET", f"/api/rounds/{round_id}")


def next_evaluation(round_id: int) -> dict[str, Any]:
    """Create the next evaluation a round needs, if any."""
    return call("POST", f"/api/rounds/{round_id}/evaluations")


def results(round_id: int) -> dict[str, Any]:
    """Return what the improver may see."""
    return call("GET", f"/api/rounds/{round_id}/results")


def propose(round_id: int, kind: str, proposal: dict[str, Any]) -> None:
    """Leave a change or a recipe waiting for a handler."""
    call("POST", f"/api/rounds/{round_id}/{kind}", proposal)


def record_answer(round_id: int, answer: dict[str, Any]) -> None:
    """Record a handler's answer to the waiting proposal."""
    call("POST", f"/api/rounds/{round_id}/decision", answer)


def settle(round_id: int) -> dict[str, Any]:
    """Have the backend keep the new version or roll it back."""
    return call("POST", f"/api/rounds/{round_id}/verdict")


def record_cost(round_id: int, cost: float) -> None:
    """Record what a model call cost."""
    call("POST", f"/api/rounds/{round_id}/work", {"cost": cost})


def finish(round_id: int) -> None:
    """Finish a round."""
    call("POST", f"/api/rounds/{round_id}/finish")


def fail(round_id: int, note: str) -> None:
    """Stop a round that can't go on."""
    call("POST", f"/api/rounds/{round_id}/fail", {"note": note})
