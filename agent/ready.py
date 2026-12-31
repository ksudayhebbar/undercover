"""Gets the agent ready on its first request. Nothing happens before that: on Runtime
every session starts from one snapshot, which would share a key or a connection."""

import os
import random
import re
from threading import Lock

from bedrock_agentcore.identity.auth import requires_api_key

from agent import progress

# Runtime names each credential's provider in a setting such as
# AGENTCORE_CREDENTIAL_DATABASE_URL_NAME
CREDENTIAL = re.compile(r"AGENTCORE_CREDENTIAL_(.+)_NAME")


class Readiness:
    """Whether this process is ready, which one request at a time sees to."""

    def __init__(self) -> None:
        self.lock = Lock()
        self.done = False


READINESS = Readiness()


def providers() -> dict[str, str]:
    """Return the provider of each credential Runtime gives us, by our setting."""
    matches = {name: CREDENTIAL.fullmatch(name) for name in os.environ}
    return {found[1]: os.environ[name] for name, found in matches.items() if found}


def on_runtime() -> bool:
    return bool(providers())


def fetch(provider: str) -> str:
    """Fetch a credential from AgentCore Identity, with the token of this request."""

    def value(*, api_key: str) -> str:
        return api_key

    return requires_api_key(provider_name=provider)(value)()


def get_ready() -> None:
    """Fetch the credentials and open the pool, once. When that fails, the next request
    tries again."""
    with READINESS.lock:
        if READINESS.done:
            return
        if on_runtime():
            random.seed()
            for name, provider in providers().items():
                os.environ[name] = fetch(provider)
        if not os.getenv("UNDERCOVER_API_KEY"):
            raise RuntimeError("UNDERCOVER_API_KEY is missing. Add it to .env")
        progress.set_up()
        READINESS.done = True
