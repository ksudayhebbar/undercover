"""The agent's hold on what it works: it tells the backend every minute that it is still
working, so the work of an agent that stops is picked up again after five."""

from collections.abc import Callable
from contextlib import suppress
from threading import Event, Thread
from typing import Self
from uuid import uuid4

import httpx

from agent.main import BackendError, call, lost_claims

EVERY = 60.0
CONFLICT = 409


class Beat:
    """Says every minute that some work goes on, until it ends or is refused."""

    def __init__(
        self, path: str, body: dict[str, str], when_refused: Callable[[str], None]
    ) -> None:
        self.path, self.body, self.when_refused = path, body, when_refused
        self.over = Event()

    def __enter__(self) -> Self:
        Thread(target=self.run, daemon=True).start()
        return self

    def __exit__(self, *_: object) -> None:
        self.over.set()

    def run(self) -> None:
        while not self.over.wait(EVERY):
            if not self.tell():
                return

    def tell(self) -> bool:
        """Tell the backend once, and say whether to go on."""
        try:
            call("POST", self.path, self.body)
        except BackendError as error:
            if error.status == CONFLICT and not self.over.is_set():
                self.when_refused(error.detail)
                return False
        except (httpx.TransportError, ValueError):
            pass  # the next minute tries again
        return True


class Hold(Beat):
    """A claim that is ours to work until we let go of it."""

    def __init__(self, claim_id: str, holder: str) -> None:
        super().__init__(
            f"/api/claims/{claim_id}/keep",
            {"holder": holder},
            lambda _: lost_claims.add(claim_id),
        )
        self.claim_id = claim_id

    def __exit__(self, *_: object) -> None:
        self.let_go()

    def let_go(self) -> None:
        self.over.set()
        # The hold ends by itself when the backend is away
        with suppress(httpx.TransportError):
            call("POST", f"/api/claims/{self.claim_id}/let-go", self.body)


def take(claim_id: str, run_id: int | None) -> Hold | None:
    """Take a claim to work it, or return None when it is already being worked."""
    holder = f"run-{run_id}-{uuid4().hex}"
    try:
        call("POST", f"/api/claims/{claim_id}/take", {"holder": holder})
    except BackendError as error:
        if error.status != CONFLICT:
            raise
        return None
    lost_claims.discard(claim_id)
    return Hold(claim_id, holder)
