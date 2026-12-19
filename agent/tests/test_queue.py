from langchain_core.messages import AIMessage

from agent import __main__ as cli
from agent import queue
from agent.queue import Run, queue_tools
from agent.tests.conftest import BrokenModel, call, decide, factory, replies


def todos(*statuses):
    return [
        {"content": f"Work CLM-100{n}", "status": s}
        for n, s in enumerate(statuses, start=1)
    ]


def runner(*claims, finish=True):
    """Script a queue agent that works the claims named, in order."""
    script = [call("list_waiting_claims"), call("write_todos", todos=todos("to_do"))]
    script += [call("work_claim", claim_id=c) for c in claims]
    script.append(call("check_queue"))
    if finish:
        script.append(call("finish_run", summary="Worked the claims."))
    script.append(AIMessage(content="Worked the claims."))
    return replies(*script)


def statuses(api):
    return {c["claim_id"]: c["status"] for c in api.get("/api/claims").json()}


def broken():
    return BrokenModel(messages=iter([]))


def test_a_capped_run_leaves_the_rest_waiting(api, capsys):
    models = factory(
        runner("CLM-1001", "CLM-1002", "CLM-1003"),
        decide("CLM-1001"),
        decide("CLM-1002", "decline", 0.0, pay=False),
    )
    assert queue.run_queue(2, models) == "Worked the claims."
    found = statuses(api)
    assert (found["CLM-1001"], found["CLM-1002"]) == ("decided", "decided")
    assert list(found.values()).count("waiting") == 23
    out = capsys.readouterr().out
    assert "CLM-1003: refused, the run has reached its cap of 2." in out
    run = api.get("/api/runs/current").json()
    assert (run["cap"], run["summary"]) == (2, "Worked the claims.")
    assert run["todos"] == todos("to_do")


def test_a_failed_claim_does_not_stop_the_run(api, capsys):
    models = factory(runner("CLM-1001", "CLM-1002"), broken(), decide("CLM-1002"))
    queue.run_queue(2, models)
    found = statuses(api)
    assert (found["CLM-1001"], found["CLM-1002"]) == ("waiting", "decided")
    out = capsys.readouterr().out
    assert "CLM-1001: failed (RuntimeError: provider unavailable); back in" in out
    assert "Still to work: CLM-1001" in out
    assert api.get("/api/runs/current").json()["summary"] is None


def test_a_failed_claim_is_tried_again(api):
    models = factory(
        runner("CLM-1001", "CLM-1001"), broken(), decide("CLM-1001", payout=420.0)
    )
    queue.run_queue(1, models)
    assert statuses(api)["CLM-1001"] == "decided"
    assert api.get("/api/runs/current").json()["summary"] == "Worked the claims."


def test_a_claim_that_fails_twice_is_left_for_a_handler(api, capsys):
    queue.run_queue(1, factory(runner("CLM-1001", "CLM-1001"), broken(), broken()))
    assert statuses(api)["CLM-1001"] == "needs_handler"
    assert "left for a handler" in capsys.readouterr().out
    assert api.get("/api/runs/current").json()["summary"] == "Worked the claims."


def test_the_check_finds_missed_claims(api):
    run = Run(api.post("/api/runs", json={"cap": 2}).json()["run_id"], 2)
    tools = {
        t.name: t
        for t in queue_tools(run, factory(decide("CLM-1003"), decide("CLM-1001")))
    }
    assert tools["check_queue"].invoke({}) == "Still to work: CLM-1001, CLM-1002"
    tools["work_claim"].invoke({"claim_id": "CLM-1003"})
    assert tools["check_queue"].invoke({}) == "Still to work: CLM-1001"
    refused = tools["finish_run"].invoke({"summary": "Done."})
    assert refused == "Refused: still to work within the cap: CLM-1001"
    tools["work_claim"].invoke({"claim_id": "CLM-1001"})
    assert tools["check_queue"].invoke({}) == "Nothing missed."
    assert tools["finish_run"].invoke({"summary": "Done."}) == "Run finished."


def test_the_queue_tools_report_and_refuse(api):
    run = Run(api.post("/api/runs", json={"cap": 1}).json()["run_id"], 1)
    tools = {t.name: t for t in queue_tools(run, factory())}
    listed = tools["list_waiting_claims"].invoke({})
    assert listed.startswith("Cap: 1 claims, 0 worked so far in this run.")
    assert "CLM-1001, submitted 2026-" in listed
    saved = tools["write_todos"].invoke({"todos": todos("in_progress", "done")})
    assert saved == "To-do list saved, 2 items."
    api.post("/api/claims/CLM-1002/start")
    refused = tools["work_claim"].invoke({"claim_id": "CLM-1002"})
    assert refused.startswith("CLM-1002: Refused (409)")
    assert run.worked == set()


def test_cli_works_a_named_claim_and_retries_it(api, monkeypatch, capsys):
    monkeypatch.setattr(cli, "model", factory(broken(), decide("CLM-1007")))
    cli.main(["CLM-1007"])
    out = capsys.readouterr().out
    assert "CLM-1007: failed" in out
    assert "CLM-1007: approve $420.00, decided" in out


def test_cli_runs_the_queue_with_a_cap(api, monkeypatch):
    caps = []
    monkeypatch.setattr(cli, "run_queue", caps.append)
    cli.main(["--cap", "5"])
    cli.main([])
    assert caps == [5, 25]
