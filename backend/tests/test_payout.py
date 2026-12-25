import pytest

LINE = {"description": "A line", "quantity": 1, "nights": 0, "hours": 0}


def work_out(client, benefit, *lines, paid_by_others=0, claim_id="CLM-1001"):
    """CLM-1001 is on the Premium plan: one traveler, no add-ons."""
    body = {
        "benefit": benefit,
        "lines": [{**LINE, **line} for line in lines],
        "paid_by_others": paid_by_others,
    }
    response = client.post(f"/api/claims/{claim_id}/payout", json=body)
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.parametrize(
    ("benefit", "line", "payout"),
    [
        ("baggage", {"kind": "item", "amount": 500}, 250),
        ("baggage", {"kind": "item", "amount": 500, "quantity": 2}, 450),
        ("baggage", {"kind": "electronics", "amount": 900}, 250),
        ("baggage", {"kind": "cash", "amount": 400}, 50),
        ("trip_delay", {"kind": "hotel", "amount": 900, "nights": 2}, 700),
        (
            "trip_delay",
            {"kind": "meals_without_receipts", "amount": 90, "hours": 25},
            70,
        ),
        ("trip_delay", {"kind": "expense", "amount": 420}, 420),
        ("trip_delay", {"kind": "expense", "amount": 5000}, 800),
        ("emergency_medical", {"kind": "expense", "amount": 40}, 0),
    ],
)
def test_limits_deductible_and_maximum(client, benefit, line, payout):
    assert work_out(client, benefit, line)["payout"] == payout


def test_the_calculation_adds_up(client):
    found = work_out(
        client,
        "baggage",
        {"kind": "item", "amount": 500},
        {"kind": "cash", "amount": 80},
        {"kind": "cash", "amount": 80},
        paid_by_others=100,
    )
    assert [entry["amount"] for entry in found["calculation"]] == [300, 100, -100, -50]
    assert found["payout"] == 250


def test_others_paid_more_than_the_loss(client):
    line = {"kind": "expense", "amount": 100}
    found = work_out(client, "trip_delay", line, paid_by_others=150)
    assert found["payout"] == 0
    assert found["calculation"][-1]["step"] == "Nothing is left to pay"


def test_electronics_plus_raises_the_limit(client):
    claims = [c["claim_id"] for c in client.get("/api/claims").json()]
    details = [client.get(f"/api/claims/{c}").json() for c in claims]
    claim_id = next(
        d["claim"]["claim_id"]
        for d in details
        if "electronics_plus" in d["policy"]["add_ons"]
    )
    line = {"kind": "electronics", "amount": 5000}
    found = work_out(client, "baggage", line, claim_id=claim_id)
    assert found["calculation"][0]["amount"] == 1200


def test_cancellation_is_capped_at_the_trip_cost(client):
    cost = client.get("/api/claims/CLM-1001").json()["policy"]["trip"]["trip_cost"]
    line = {"kind": "expense", "amount": 1_000_000}
    found = work_out(client, "trip_cancellation", line)
    assert found["payout"] == min(cost, 5000)


@pytest.mark.parametrize(("amount", "needed"), [(1050, False), (1050.01, True)])
def test_sign_off_is_needed_only_over_the_limit(client, amount, needed):
    found = work_out(client, "emergency_medical", {"kind": "expense", "amount": amount})
    assert found["needs_sign_off"] is needed


def test_every_input_is_required(client):
    body = {"benefit": "baggage", "lines": []}
    response = client.post("/api/claims/CLM-1001/payout", json=body)
    assert response.status_code == 422
