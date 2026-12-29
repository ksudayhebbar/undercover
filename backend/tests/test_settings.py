import pytest

from backend.tests.sign_in import signed_in
from backend.tests.test_decide import decide


def change(client, name, value, **request):
    return client.put(f"/api/settings/{name}", json={"value": value}, **request)


def test_the_settings_start_with_the_labs_values(client):
    found = client.get("/api/settings").json()
    settings = found["settings"]
    assert settings["approval_limit"] == 1000
    assert settings["objective.accuracy"] == 0.6
    assert settings["tolerance.cost_per_claim"] == 1.0
    assert (settings["spending_limit"], settings["agents"]) == (0.5, 25)
    assert found["changes"] == []
    assert found["models"][0]["input_price"] == 0.1


def test_a_change_records_who_made_it_and_when(client):
    assert change(client, "agents", 10).status_code == 200
    assert change(client, "agents", 12).status_code == 200
    found = client.get("/api/settings").json()
    assert found["settings"]["agents"] == 12
    newest = found["changes"][0]
    assert (newest["name"], newest["old_value"], newest["new_value"]) == (
        "agents",
        10,
        12,
    )
    assert newest["changed_by"] == "HND-01"
    assert newest["changed_at"]


def test_only_a_senior_handler_changes_a_setting(client):
    refused = change(client, "agents", 10, headers=signed_in("marcus"))
    assert refused.status_code == 403
    assert "Marcus Oyelaran" in refused.json()["detail"]
    assert change(client, "agents", 10, headers={"Authorization": ""}).is_client_error
    assert client.get("/api/settings").json()["settings"]["agents"] == 25


@pytest.mark.parametrize(
    ("name", "value", "code"),
    [
        ("nothing", 1, 404),
        ("agents", 26, 422),
        ("agents", 0, 422),
        ("agents", 2.5, 422),
        ("objective.accuracy", 1.5, 422),
        ("approval_limit", -1, 422),
    ],
)
def test_a_value_out_of_range_is_refused(client, name, value, code):
    assert change(client, name, value).status_code == code


def test_a_new_limit_applies_to_the_next_decision(client):
    held = decide(client, "CLM-1003", 3750)
    assert held.json()["status"] == "awaiting_sign_off"
    change(client, "approval_limit", 5000)
    paid = client.post("/api/claims/CLM-1003/payment", json={"amount": 3750})
    assert paid.status_code == 409
    assert client.get("/api/claims/CLM-1003").json()["approval_limit"] == 1000

    assert decide(client, "CLM-1001", 3750).json()["status"] == "in_progress"
    paid = client.post("/api/claims/CLM-1001/payment", json={"amount": 3750})
    assert paid.json()["status"] == "decided"


def test_a_payment_is_held_to_the_limit_as_it_is_now(client):
    decide(client, "CLM-1001", 900)
    change(client, "approval_limit", 500)
    paid = client.post("/api/claims/CLM-1001/payment", json={"amount": 900})
    assert (paid.status_code, "$500.00" in paid.text) == (403, True)
    assert client.get("/api/claims/CLM-1001").json()["payment"] is None
