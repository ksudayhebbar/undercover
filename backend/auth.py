"""Who is signed in: checks a handler's token from Supabase Auth."""

import os
from functools import lru_cache
from typing import Annotated, Any

import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from backend import db

ALGORITHMS = ["ES256", "RS256"]
AUDIENCE = "authenticated"

bearer = HTTPBearer(auto_error=False)


@lru_cache
def public_keys() -> jwt.PyJWKClient:
    """Return the client for the keys Supabase Auth signs with."""
    url = os.environ["VITE_SUPABASE_URL"]
    return jwt.PyJWKClient(f"{url}/auth/v1/.well-known/jwks.json", timeout=10)


def signed_in(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> dict[str, Any]:
    """Return the handler who sent a request, or raise a 401. The connection goes back
    before the request does its work, which may be a call to the agent."""
    if not credentials:
        raise HTTPException(401, "Sign in first")
    try:
        key = public_keys().get_signing_key_from_jwt(credentials.credentials)
        token = jwt.decode(
            credentials.credentials, key, algorithms=ALGORITHMS, audience=AUDIENCE
        )
    except jwt.PyJWKClientConnectionError as error:
        raise HTTPException(503, "The sign-in service isn't answering") from error
    except jwt.PyJWTError as error:
        raise HTTPException(401, "Your sign-in has ended. Sign in again") from error
    with db.engine().connect() as conn:
        handlers = db.records_of(conn, "handler").values()
    found = next((h for h in handlers if h["email"] == token.get("email")), None)
    if not found:
        raise HTTPException(401, "This account isn't a claims handler's")
    return found


Handler = Annotated[dict[str, Any], Depends(signed_in)]


def senior(handler: Handler) -> dict[str, Any]:
    """Return the handler, or raise a 403 unless they can sign off over the limit."""
    if not handler["can_approve_over_limit"]:
        problem = f"{handler['name']} can't do this. It needs a senior handler"
        raise HTTPException(403, problem)
    return handler


SeniorHandler = Annotated[dict[str, Any], Depends(senior)]
