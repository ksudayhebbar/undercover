import json
from pathlib import Path

from sqlalchemy import update
from sqlalchemy.pool import QueuePool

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


def test_instructions(client):
    found = client.get("/api/instructions").json()
    assert found["claim"].startswith("# Working a claim")
    assert "list_sections" in found["claim"]
    assert list(found) == ["claim"]


def test_instructions_never_draw_on_the_answer_key():
    for source in Path("backend/instructions").glob("*.md"):
        assert "evals" not in source.read_text(), source


def test_seed_keeps_out_the_answer_key():
    assert not any("evals" in name for name in db.SEED_FILES)
    for folder in ("backend", "agent"):
        for source in Path(folder).rglob("*.py"):
            if "tests" in source.parts:
                continue
            found = source.read_text()
            assert "evals" not in found or source == Path("backend/db.py"), source
            readers = (Path("backend/db.py"), Path("backend/evaluations.py"))
            assert "handler_decisions" not in found or source in readers, source


def test_reset_reseeds(client, monkeypatch):
    with db.engine().begin() as conn:
        conn.execute(update(db.claims).values(status="decided"))
    db.init(reset=True)
    assert {c["status"] for c in client.get("/api/claims").json()} == {"waiting"}


def test_database_url_selects_postgres(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:pass@host:5432/postgres")
    assert db.url() == "postgresql+psycopg://user:pass@host:5432/postgres"
    engine = db.engine_for.__wrapped__(db.url())
    assert engine.dialect.name == "postgresql"
    assert isinstance(engine.pool, QueuePool)
    assert engine.pool.size() == 4
