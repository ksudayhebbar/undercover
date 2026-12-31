import re

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute

from backend import auth
from backend.main import app
from backend.tests.sign_in import AGENT, API_KEY, signed_in

HANDLER_ACTIONS = {
    "sign_off",
    "send_back_claim",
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
        ("/api/claims/CLM-1003/send-back", {"note": "Look again."}),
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


NOBODY = {"Authorization": "", "X-API-Key": ""}
WRONG_KEY = {**NOBODY, "X-API-Key": "a-wrong-key"}
KEY_ONLY = {**NOBODY, **AGENT}
HANDLER_ONLY = {"X-API-Key": "", **signed_in()}


def answer(client, method, path, headers):
    return client.request(method, path, headers=headers).status_code


def test_every_api_route_but_health_says_who_may_call_it(client):
    open_routes = {
        route.operation_id
        for route in routes(app)
        for method in route.methods or ()
        if answer(client, method, re.sub(r"{\w+}", "1", route.path), NOBODY) != 401
    }
    assert open_routes == {"health", "get_page"}


@pytest.mark.parametrize(
    ("headers", "status"),
    [(NOBODY, 401), (WRONG_KEY, 401), (HANDLER_ONLY, 401), (KEY_ONLY, 200)],
    ids=["no key", "a wrong key", "a handler", "the key"],
)
def test_an_agent_route_needs_the_key(client, headers, status):
    assert answer(client, "POST", "/api/claims/CLM-1001/start", headers) == status


@pytest.mark.parametrize(
    ("headers", "status"),
    [(NOBODY, 401), (WRONG_KEY, 401), (HANDLER_ONLY, 200), (KEY_ONLY, 200)],
    ids=["nobody", "a wrong key", "a handler", "the key"],
)
def test_a_shared_read_takes_the_key_or_a_handler(client, headers, status):
    assert answer(client, "GET", "/api/claims/CLM-1001", headers) == status


def test_a_dashboard_read_needs_a_handler(client):
    assert answer(client, "GET", "/api/claims", KEY_ONLY) == 401
    assert answer(client, "GET", "/api/claims", HANDLER_ONLY) == 200
    stranger = {**NOBODY, **signed_in("stranger")}
    assert answer(client, "GET", "/api/claims", stranger) == 401


def test_the_key_never_stands_in_for_a_handler(client):
    assert answer(client, "POST", "/api/agent/round", KEY_ONLY) == 401
    sign_off = "/api/claims/CLM-1003/sign-off"
    assert answer(client, "POST", sign_off, KEY_ONLY) == 401


@pytest.mark.parametrize("sent", ["", API_KEY])
def test_with_no_key_set_handlers_still_work_and_the_agent_is_refused(
    client, monkeypatch, sent
):
    monkeypatch.delenv("UNDERCOVER_API_KEY")
    headers = {**HANDLER_ONLY, "X-API-Key": sent}
    assert answer(client, "GET", "/api/claims", headers) == 200
    assert answer(client, "POST", "/api/claims/CLM-1001/start", headers) == 401
