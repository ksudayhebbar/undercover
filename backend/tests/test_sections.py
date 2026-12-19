def test_the_manual_lists_its_sections(client):
    listed = client.get("/api/documents/manual/sections").json()
    assert [s["section"] for s in listed] == [str(n) for n in range(1, 15)]
    assert listed[8] == {"section": "9", "title": "Repeat claims"}


def test_the_wording_lists_its_sections(client):
    listed = client.get("/api/documents/wording/sections").json()
    assert listed[2] == {"section": "3", "title": "Trip Delay"}


def test_read_one_section_and_record_it(client):
    body = {"document": "manual", "section": "9"}
    found = client.post("/api/claims/CLM-1001/reads", json=body).json()
    assert found["title"] == "Repeat claims"
    assert "12 months" in found["text"]
    assert "## " not in found["text"]
    assert "Meals without receipts" not in found["text"]
    steps = client.get("/api/claims/CLM-1001/steps").json()
    assert [(s["kind"], s["content"]) for s in steps] == [
        ("read", "Claims manual 9. Repeat claims")
    ]


def test_unknown_section(client):
    body = {"document": "wording", "section": "99"}
    assert client.post("/api/claims/CLM-1001/reads", json=body).status_code == 404


def test_unknown_document(client):
    assert client.get("/api/documents/evals/sections").status_code == 422
