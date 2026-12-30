from sqlalchemy import insert, update

from backend import configuration, db
from backend.configuration import diff


def add_version(version, instructions="Be brief.", verdict="kept", **values):
    """Add a version of the configuration, based on version 1."""
    row = {
        "version": version,
        "based_on": 1,
        "instructions": instructions,
        "model": "deepseek/deepseek-v4.1-flash",
        "effort": "low",
        "reason": "Shorter.",
        "verdict": verdict,
        **values,
    }
    with db.engine().begin() as conn:
        conn.execute(insert(db.configurations).values(row))


def get(client, claim_id="CLM-1001"):
    return client.get(f"/api/claims/{claim_id}/configuration").json()


def test_version_1_is_the_agent_as_it_was(client):
    found = get(client)
    assert (found["version"], found["model"], found["effort"]) == (
        1,
        "openai/gpt-6-luna",
        "low",
    )
    assert found["instructions"].startswith("# Working a claim")
    # The claim agent gets no scores, and no word of who changed what
    assert set(found) == {"version", "instructions", "model", "effort"}


def test_the_newest_version_kept_is_the_current_one(client):
    add_version(2)
    add_version(3, verdict="rolled_back")
    add_version(4, verdict="testing")
    assert get(client)["version"] == 2
    listed = client.get("/api/configurations").json()
    assert [v["version"] for v in listed] == [4, 3, 2, 1]
    assert [v["current"] for v in listed] == [False, False, True, False]


def test_a_run_records_the_version_it_uses(client):
    evaluation = {"agents": 5, "claim_set": "held_out", "tiny": True}
    first = client.post("/api/evaluations", json=evaluation).json()["run_id"]
    add_version(2)
    client.post("/api/evaluations", json=evaluation)
    client.post("/api/dispatches", json={"agents": 5})
    found = client.get("/api/evaluations").json()
    assert [run["version"] for run in found] == [2, 1]
    dispatch = client.get("/api/dispatches/current").json()
    assert (dispatch["version"], dispatch["model"]) == (
        2,
        "deepseek/deepseek-v4.1-flash",
    )
    # A copy is worked with its own evaluation's version
    copy = client.get(f"/api/runs/{first}/claims").json()[0]
    assert get(client, copy)["version"] == 1


def test_each_version_shows_what_it_changed(client):
    add_version(2, "# Working a claim\nBe brief.")
    newest, first = client.get("/api/configurations").json()
    assert first["changes"] is None
    assert newest["changes"]["from"] == {
        "version": 1,
        "model": "openai/gpt-6-luna",
        "effort": "low",
    }
    changed = newest["changes"]["instructions"]
    assert {"kind": "added", "text": "Be brief."} in changed
    assert {"kind": "same", "text": "# Working a claim"} in changed


def test_a_diff_from_the_first_line_starts_without_a_gap():
    assert diff("one\ntwo", "1\ntwo") == [
        {"kind": "removed", "text": "one"},
        {"kind": "added", "text": "1"},
        {"kind": "same", "text": "two"},
    ]


def test_a_diff_keeps_a_few_lines_around_a_change():
    lines = [str(number) for number in range(20)]
    new = [*lines[:10], "ten", *lines[11:]]
    assert diff("\n".join(lines), "\n".join(new)) == [
        {"kind": "gap", "text": ""},
        {"kind": "same", "text": "8"},
        {"kind": "same", "text": "9"},
        {"kind": "removed", "text": "10"},
        {"kind": "added", "text": "ten"},
        {"kind": "same", "text": "11"},
        {"kind": "same", "text": "12"},
    ]
    assert diff("same", "same") == []


def test_model_name_is_the_only_model_allowed(client, monkeypatch):
    monkeypatch.delenv("MODEL_NAME", raising=False)
    assert len(configuration.models_allowed()) == 3
    monkeypatch.setenv("MODEL_NAME", "openrouter/free")
    free = {"model": "openrouter/free", "efforts": ["default"]}
    assert configuration.models_allowed() == [
        {**free, "input_price": 0.0, "output_price": 0.0}
    ]
    assert (get(client)["model"], get(client)["effort"]) == (
        "openrouter/free",
        "default",
    )


def test_an_unfinished_evaluation_scores_nothing(client):
    evaluation = {"agents": 5, "claim_set": "held_out", "tiny": False}
    client.post("/api/evaluations", json=evaluation)
    with db.engine().begin() as conn:
        conn.execute(update(db.runs).values(round_id=1))
    assert client.get("/api/configurations").json()[0]["scores"] == {}


def test_the_documents_sections_follow_the_instructions_but_are_not_stored(client):
    sent = client.get("/api/claims/CLM-1001/configuration").json()["instructions"]
    assert "`policy_wording`\n\n1. Your plan\n" in sent
    assert sent.endswith("14. Records\n")
    (stored,) = client.get("/api/configurations").json()
    assert "14. Records" not in stored["instructions"]
    assert sent.startswith(stored["instructions"].rstrip())


def test_no_request_reads_the_context_files(client, monkeypatch, tmp_path):
    monkeypatch.setattr(db, "CONTEXT", tmp_path / "not in the package")
    line = {"description": "A bill", "amount": 200, "quantity": 1, "kind": "expense"}
    loss = {"benefit": "emergency_medical", "paid_by_others": 0}
    loss["lines"] = [{**line, "nights": 0, "hours": 0}]
    worked_out = client.post("/api/claims/CLM-1001/payout", json=loss)
    assert worked_out.json()["payout"] == 150
    assert client.get("/api/claims/CLM-1001/configuration").is_success
