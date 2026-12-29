"""The claim agent's own operations, and the document the Gateway reads them from."""

from backend.agent_api import OPERATIONS
from backend.tests.test_auth import HANDLER_ONLY, KEY_ONLY, NOBODY

DOCUMENT = "/api/agent/openapi.json"


def inputs(schema, schemas):
    """Return every property of a request body, with whether it is required."""
    schema = schemas[schema["$ref"].rpartition("/")[2]] if "$ref" in schema else schema
    if "items" in schema:
        yield from inputs(schema["items"], schemas)
    for name, inner in schema.get("properties", {}).items():
        yield name, name in schema.get("required", [])
        yield from inputs(inner, schemas)


def test_the_document_has_exactly_the_agents_operations(client):
    found = client.get(DOCUMENT).json()
    assert "servers" not in found
    assert "securitySchemes" not in found["components"]
    operations = [o for path in found["paths"].values() for o in path.values()]
    assert {o["operationId"] for o in operations} == OPERATIONS
    assert len(operations) == 8
    for operation in operations:
        assert "\n" not in operation["description"]
        parameters = operation.get("parameters", [])
        assert {p["in"] for p in parameters} <= {"path", "query"}
        assert all(p["required"] for p in parameters)
        body = operation.get("requestBody")
        if body:
            schema = body["content"]["application/json"]["schema"]
            fields = dict(inputs(schema, found["components"]["schemas"]))
            assert all(fields.values()), fields
    payment = found["components"]["schemas"]["Payment"]
    assert list(payment["properties"]) == ["amount"]


def test_the_document_needs_the_key_or_a_handler(client):
    assert client.get(DOCUMENT, headers=NOBODY).status_code == 401
    assert client.get(DOCUMENT, headers=KEY_ONLY).is_success
    assert client.get(DOCUMENT, headers=HANDLER_ONLY).is_success


def test_get_policy(client):
    found = client.get("/api/policies/POL-2001").json()
    assert found["policy"]["policy_id"] == "POL-2001"
    assert (found["plan"]["plan"], found["add_ons"]) == ("premium", [])
    assert client.get("/api/policies/POL-9999").status_code == 404


def test_get_claim_history(client):
    claim = client.get("/api/claims/CLM-1001").json()
    customer_id = claim["claim"]["customer_id"]
    found = client.get(f"/api/customers/{customer_id}/claims").json()
    assert found == claim["customer"]["previous_claims"]
    assert client.get("/api/customers/CUS-9999/claims").status_code == 404


def test_search_documents(client):
    def search(query):
        return client.get("/api/documents/search", params={"query": query}).json()

    found = search("unattended belongings")
    assert found
    assert len(found) <= 5
    assert "unattended" in found[0]["passage"].lower()
    assert {"document", "section", "title", "passage"} == set(found[0])
    assert search("meals without receipts")[0]["title"] == "Meals without receipts"
    assert search("xyzzy") == []
