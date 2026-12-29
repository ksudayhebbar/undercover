"""Signs handlers in for the tests, with a key of our own in place of Supabase's."""

from datetime import timedelta
from types import SimpleNamespace

import jwt
from cryptography.hazmat.primitives.asymmetric import ec

from backend import auth, db

KEY = ec.generate_private_key(ec.SECP256R1())
API_KEY = "a-stub-key-for-the-tests-of-the-agent"
AGENT = {"X-API-Key": API_KEY}
EMAILS = {
    "dana": "dana.whitfield@undercover.example",
    "marcus": "marcus.oyelaran@undercover.example",
    "stranger": "someone.else@undercover.example",
}


def signed_in(name="dana", key=KEY, minutes=60, audience=auth.AUDIENCE):
    """Return the headers of a request from a signed-in handler."""
    expires = db.now() + timedelta(minutes=minutes)
    claims = {"email": EMAILS[name], "aud": audience, "exp": expires}
    token = jwt.encode(claims, key, algorithm="ES256")
    return {"Authorization": f"Bearer {token}"}


def trust(monkeypatch):
    """Have the backend check sign-ins and the agent's API key against ours."""
    monkeypatch.setenv("UNDERCOVER_API_KEY", API_KEY)
    keys = SimpleNamespace(get_signing_key_from_jwt=lambda _: KEY.public_key())
    monkeypatch.setattr(auth, "public_keys", lambda: keys)
