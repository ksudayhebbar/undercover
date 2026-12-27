import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute

from backend import auth
from backend.main import app
from backend.tests.sign_in import signed_in

HANDLER_ACTIONS = {
    "sign_off",
    "ask_for_dispatch",
    "ask_for_evaluation",
    "change_setting",
    "ask_for_round",
    "answer_proposal",
    "stop_round",
}
OTHER_KEY = ec.generate_private_key(ec.SECP256R1())


def checks(dependant: Dependant) -> set:
    found = {dependant.call}
    for inner in dependant.dependencies:
        found |= checks(inner)
    return found


def routes(router) -> list[APIRoute]:
    """Return every route, with those of the routers inside."""
    found = []
    for route in router.routes:
        if isinstance(route, APIRoute):
            found.append(route)
        elif hasattr(route, "original_router"):
            found += routes(route.original_router)
    return found


def test_every_handler_action_checks_the_handler():
    checked = {
        route.operation_id
        for route in routes(app)
        if auth.signed_in in checks(route.dependant)
    }
    assert checked == HANDLER_ACTIONS


@pytest.mark.parametrize(
    "headers",
    [
        {"Authorization": ""},
        {"Authorization": "Bearer nonsense"},
        signed_in(minutes=-1),
        signed_in(key=OTHER_KEY),
        signed_in(audience="anon"),
        signed_in("stranger"),
    ],
    ids=["none", "nonsense", "expired", "other key", "other audience", "stranger"],
)
@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("/api/claims/CLM-1003/sign-off", None),
        ("/api/agent/dispatch", {"agents": 3}),
        ("/api/agent/evaluation", {"claim_set": "held_out", "tiny": True, "agents": 3}),
    ],
)
def test_a_handler_action_needs_a_valid_sign_in(client, path, body, headers):
    assert client.post(path, json=body, headers=headers).status_code == 401


def test_the_keys_come_from_supabase(monkeypatch):
    monkeypatch.setenv("VITE_SUPABASE_URL", "https://project.test")
    auth.public_keys.cache_clear()
    monkeypatch.setattr(jwt.PyJWKClient, "fetch_data", lambda self: self.uri)
    uri = auth.public_keys().fetch_data()
    auth.public_keys.cache_clear()
    assert uri == "https://project.test/auth/v1/.well-known/jwks.json"


def test_a_sign_in_waits_for_supabase_to_answer(client, monkeypatch):
    def away():
        raise jwt.PyJWKClientConnectionError("no answer")

    monkeypatch.setattr(auth, "public_keys", away)
    assert client.post("/api/claims/CLM-1003/sign-off").status_code == 503
