"""The context layer's tools, against the real files, and its Lambda handler."""

import asyncio
import json
from typing import Any

import pytest
from mcp.server.fastmcp.exceptions import ToolError

from context import files
from context.server import TOOLS, build_server, handler


def ask(name, **inputs) -> Any:
    """Call a tool as an MCP client does, and return its answer."""
    loop = asyncio.new_event_loop()
    try:
        found: Any = loop.run_until_complete(build_server().call_tool(name, inputs))
    finally:
        loop.close()
    return json.loads(found[0].text)


def came_from(answer):
    return [source["file"] for source in answer["sources"]]


def test_every_tool_only_reads_and_has_one_line_and_no_optional_inputs():
    loop = asyncio.new_event_loop()
    listed = loop.run_until_complete(build_server().list_tools())
    loop.close()
    assert len(listed) == len(TOOLS) == 7
    for tool in listed:
        assert tool.annotations
        assert tool.annotations.readOnlyHint
        assert tool.description
        assert "\n" not in tool.description.strip()
        inputs = tool.inputSchema.get("properties", {})
        assert set(inputs) == set(tool.inputSchema.get("required", []))


@pytest.mark.parametrize("term", ["Unattended", "unattended", " UNATTENDED "])
def test_a_term_is_found_whatever_its_case(term):
    found = ask("lookup_term", term=term)
    assert found["definition"].startswith("Out of your sight")
    assert found["sections"] == [5]
    assert found["sources"] == [
        {
            "file": "glossary.yaml",
            "system": "The policy wording, version 2026.1",
            "owner": "Legal",
            "reviewed": "2026-09-01",
        }
    ]


def test_an_unknown_term_gets_the_terms_there_are():
    found = ask("lookup_term", term="Giraffe")
    assert "definition" not in found
    assert "Covered trip" in found["terms"]
    assert came_from(found) == ["glossary.yaml"]


@pytest.mark.parametrize("record", ["claim", "policy", "previous_claim"])
def test_the_fields_of_a_record(record):
    found = ask("describe_fields", record=record)
    assert found["record"] == record
    assert all(field["meaning"] for field in found["fields"])
    assert came_from(found) == ["data_dictionary.yaml"]


def test_a_plan():
    found = ask("get_plan", plan="premium")
    assert (found["deductible"], found["trip_delay_waiting_hours"]) == (50, 6)
    assert found["deductible_applies_to"] == ["baggage", "emergency_medical"]
    assert len(found["add_ons"]) == 3
    assert came_from(found) == ["plans.yaml"]


def test_the_claim_rules():
    found = ask("get_claim_rules")
    assert [rule["rule"] for rule in found["rules"]][0] == "filing_window"
    assert came_from(found) == ["claim_rules.yaml"]


def test_a_search_of_the_reference_data_needs_every_word():
    (fact,) = ask("search_reference_data", query="LISBON strike")["facts"]
    assert fact["topic"] == "events"
    assert "Portugal" in fact["fact"]
    missing = ask("search_reference_data", query="Lisbon giraffe")
    assert (missing["facts"], came_from(missing)) == ([], ["reference_data.yaml"])


def test_a_search_of_the_documents_names_each_sections_file():
    found = ask("search_documents", query="meals without receipts")
    first = found["sections"][0]
    assert (first["title"], first["number"]) == ("Meals without receipts", 10)
    assert first["file"] == "claims_manual.md"
    assert len(found["sections"]) <= 5
    assert came_from(found) == ["policy_wording.md", "claims_manual.md"]
    assert ask("search_documents", query="xyzzy")["sections"] == []


def test_a_section_and_its_source():
    found = ask("read_section", document="claims_manual", number=9)
    assert (found["title"], found["number"]) == ("Repeat claims", 9)
    assert "12 months" in found["text"]
    assert "Meals without receipts" not in found["text"]
    assert came_from(found) == ["claims_manual.md"]


def test_a_section_that_does_not_exist_is_refused():
    with pytest.raises(ToolError, match="No section 99 in the Claims manual"):
        ask("read_section", document="claims_manual", number=99)


def test_the_front_matter_is_in_no_section():
    for sections, _ in files.SECTIONS.values():
        assert list(sections) == list(range(1, len(sections) + 1))
        assert not [s for s in sections.values() if "reviewed:" in s["text"]]


def on_lambda(method, **params):
    """Send the handler the event a Function URL makes of an MCP request."""
    host = "abc123.lambda-url.us-east-1.on.aws"
    message = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
    event = {
        "version": "2.0",
        "routeKey": "$default",
        "rawPath": "/mcp",
        "rawQueryString": "",
        "headers": {
            "host": host,
            "content-type": "application/json",
            "accept": "application/json, text/event-stream",
        },
        "requestContext": {
            "http": {"method": "POST", "path": "/mcp", "sourceIp": "127.0.0.1"},
            "domainName": host,
        },
        "body": json.dumps(message),
        "isBase64Encoded": False,
    }
    answer = handler(event, None)
    assert answer["statusCode"] == 200, answer
    return json.loads(answer["body"])["result"]


def test_the_handler_answers_twice_in_one_process():
    asyncio.set_event_loop(asyncio.new_event_loop())
    listed = on_lambda("tools/list")["tools"]
    assert [tool["name"] for tool in listed] == [tool.__name__ for tool in TOOLS]
    called = on_lambda(
        "tools/call", name="lookup_term", arguments={"term": "Physician"}
    )
    assert "licensed medical doctor" in called["content"][0]["text"]
