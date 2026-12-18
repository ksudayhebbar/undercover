import json
from pathlib import Path

from backend import db


def test_list_claims(client):
    claims = client.get("/api/claims").json()
    assert len(claims) == 25
    assert {c["status"] for c in claims} == {"waiting"}
    assert claims[0]["claim_id"] == "CLM-1001"
    assert claims[0]["customer_name"] == "Maya Patel"
    assert claims[0]["decision"] is None


def test_get_claim(client):
    detail = client.get("/api/claims/CLM-1001").json()
    assert detail["claim"]["status"] == "waiting"
    assert detail["policy"]["policy_id"] == "POL-2001"
    assert detail["plan"]["plan"] == "premium"
    assert detail["add_ons"] == []
    assert len(detail["customer"]["previous_claims"]) == 1
    assert detail["approval_limit"] == 1000
    assert detail["decision"] is None
    assert detail["payment"] is None


def test_get_claim_with_add_ons(client):
    claims = json.loads((db.DATA / "claims.json").read_text())
    policies = {p["policy_id"]: p for p in db.load("policies.json")}
    claim = next(c for c in claims if policies[c["policy_id"]]["add_ons"])
    detail = client.get(f"/api/claims/{claim['claim_id']}").json()
    assert detail["add_ons"][0]["name"]


def test_unknown_claim(client):
    assert client.get("/api/claims/CLM-9999").status_code == 404


def test_policy_wording(client):
    text = client.get("/api/policy-wording").json()["text"]
    assert "## 10. How we work out your payment" in text


def test_instructions(client):
    assert "UnderCover Agent" in client.get("/api/instructions").json()["text"]


def test_seed_keeps_out_the_answer_key():
    assert not any("evals" in name for name in db.SEED_FILES)
    for folder in ("backend", "agent"):
        for source in Path(folder).glob("*.py"):
            assert "evals" not in source.read_text(), source


def test_reset_reseeds(client, monkeypatch):
    with db.connect() as conn:
        conn.execute("UPDATE claims SET status = 'decided'")
    conn.close()
    db.init(reset=True)
    assert {c["status"] for c in client.get("/api/claims").json()} == {"waiting"}
