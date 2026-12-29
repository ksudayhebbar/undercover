"""Who is asking: a handler, by their token from Supabase Auth, or the agent, by its
API key. The key never stands in for a handler."""

import os
import secrets
from functools import lru_cache
from typing import Annotated, Any

import jwt
from fastapi import Depends, Header, HTTPException
from sqlalchemy import Connection

from backend import db
from backend.db import Db

ALGORITHMS = ["ES256", "RS256"]
AUDIENCE = "authenticated"

# Left out of the API document, where they would become inputs of the agent's tools
Authorization = Annotated[str | None, Header(include_in_schema=False)]
ApiKey = Annotated[str | None, Header(alias="X-API-Key", include_in_schema=False)]


@lru_cache
def public_keys() -> jwt.PyJWKClient:
    """Return the client for the keys Supabase Auth signs with."""
    url = os.environ["VITE_SUPABASE_URL"]
    return jwt.PyJWKClient(f"{url}/auth/v1/.well-known/jwks.json", timeout=10)


def is_agents(key: str | None) -> bool:
    """Say whether a key is the agent's. With none set, no key is."""
    ours = os.getenv("UNDERCOVER_API_KEY")
    if not key or not ours:
        return False
    return secrets.compare_digest(key.encode(), ours.encode())


def agent(key: ApiKey = None) -> None:
    """Raise a 401 unless a request carries the agent's key."""
    if not is_agents(key):
        raise HTTPException(401, "This needs the agent's API key")


def account(authorization: Authorization = None) -> str | None:
    """Return the email of the account that sent a request, or raise a 401."""
    scheme, _, sent = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not sent:
        raise HTTPException(401, "Sign in first")
    try:
        key = public_keys().get_signing_key_from_jwt(sent)
        token = jwt.decode(sent, key, algorithms=ALGORITHMS, audience=AUDIENCE)
    except jwt.PyJWKClientConnectionError as error:
        raise HTTPException(503, "The sign-in service isn't answering") from error
    except jwt.PyJWTError as error:
        raise HTTPException(401, "Your sign-in has ended. Sign in again") from error
    return token.get("email")


Account = Annotated[str | None, Depends(account)]


def handler_with(conn: Connection, email: str | None) -> dict[str, Any]:
    """Return the handler with an email, or raise a 401."""
    handlers = db.records_of(conn, "handler").values()
    found = next((h for h in handlers if h["email"] == email), None)
    if not found:
        raise HTTPException(401, "This account isn't a claims handler's")
    return found


def signed_in(email: Account) -> dict[str, Any]:
    """Return the handler who sent a request, or raise a 401. The connection goes back
    before the request does its work, which may be a call to the agent."""
    with db.engine().connect() as conn:
        return handler_with(conn, email)


def viewer(email: Account, conn: Db) -> None:
    """Raise a 401 unless a handler sent a read, checked on the read's connection."""
    handler_with(conn, email)


def sender(key: ApiKey = None, authorization: Authorization = None) -> dict[str, Any]:
    """Return who sent a request that the agent or a handler may send."""
    if is_agents(key):
        return {"agent": True}
    return {"agent": False, "email": account(authorization)}


def agent_or_viewer(
    sent_by: Annotated[dict[str, Any], Depends(sender)], conn: Db
) -> None:
    """Raise a 401 unless the agent or a handler sent a read."""
    if not sent_by["agent"]:
        handler_with(conn, sent_by["email"])


Handler = Annotated[dict[str, Any], Depends(signed_in)]


def senior(handler: Handler) -> dict[str, Any]:
    """Return the handler, or raise a 403 unless they can sign off over the limit."""
    if not handler["can_approve_over_limit"]:
        problem = f"{handler['name']} can't do this. It needs a senior handler"
        raise HTTPException(403, problem)
    return handler


SeniorHandler = Annotated[dict[str, Any], Depends(senior)]

# Who may call a route that has no use for the handler's name
AGENT = [Depends(agent)]
HANDLER = [Depends(viewer)]
EITHER = [Depends(agent_or_viewer)]
