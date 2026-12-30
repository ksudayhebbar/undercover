"""The context layer: an MCP server that serves the business's definitions, plans,
rules, reference data and documents. Every tool only reads."""

from collections.abc import Callable
from typing import Any, Literal

from mangum import Mangum
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations

from context import files

PORT = 8006
Answer = dict[str, Any]


def lookup_term(term: str) -> Answer:
    """Look up a term the policy wording defines, with the sections it comes from."""
    terms = {entry["term"].lower(): entry for entry in files.GLOSSARY["terms"]}
    found = terms.get(term.strip().lower())
    if not found:
        defined = [entry["term"] for entry in files.GLOSSARY["terms"]]
        problem = f"The glossary doesn't define {term}. It defines these terms."
        found = {"problem": problem, "terms": defined}
    return {**found, "sources": [files.GLOSSARY_SOURCE]}


def describe_fields(record: Literal["claim", "policy", "previous_claim"]) -> Answer:
    """Describe the fields of a claim, a policy or a previous claim."""
    records = {entry["record"]: entry for entry in files.DICTIONARY["records"]}
    return {**records[record], "sources": [files.DICTIONARY_SOURCE]}


def get_plan(plan: Literal["economy", "premium", "first"]) -> Answer:
    """Get a plan's limits, waiting periods and deductible, with the add-ons."""
    plans = {entry["plan"]: entry for entry in files.PLANS["plans"]}
    return {
        **plans[plan],
        "deductible_applies_to": files.PLANS["deductible_applies_to"],
        "add_ons": files.PLANS["add_ons"],
        "sources": [files.PLANS_SOURCE],
    }


def get_claim_rules() -> Answer:
    """Get the rules on filing, pre-existing conditions, repeat claims and meals."""
    return {"rules": files.RULES["rules"], "sources": [files.RULES_SOURCE]}


def search_reference_data(query: str) -> Answer:
    """Find outside facts on events, places and products that have every word given."""
    words = query.lower().split()
    facts = [
        {"topic": topic["topic"], "fact": fact}
        for topic in files.REFERENCE["topics"]
        for fact in topic["facts"]
        if words and all(word in fact.lower() for word in words)
    ]
    return {"facts": facts, "sources": [files.REFERENCE_SOURCE]}


def search_documents(query: str) -> Answer:
    """Search the policy wording and the claims manual for the sections on a topic."""
    sources = [source for _, source in files.SECTIONS.values()]
    return {"sections": files.search_sections(query), "sources": sources}


def read_section(
    document: Literal["policy_wording", "claims_manual"], number: int
) -> Answer:
    """Read one numbered section of the policy wording or the claims manual."""
    sections, source = files.SECTIONS[document]
    if number not in sections:
        raise ValueError(f"No section {number} in the {files.DOCUMENTS[document]}")
    return {**sections[number], "sources": [source]}


TOOLS: list[Callable[..., Answer]] = [
    lookup_term,
    describe_fields,
    get_plan,
    get_claim_rules,
    search_reference_data,
    search_documents,
    read_section,
]


def build_server(security: TransportSecuritySettings | None = None) -> FastMCP:
    """Build the server, which by default answers only requests to this computer."""
    server = FastMCP(
        "undercover-context",
        port=PORT,
        stateless_http=True,
        json_response=True,
        transport_security=security,
    )
    for tool in TOOLS:
        read_only = ToolAnnotations(readOnlyHint=True)
        server.add_tool(tool, annotations=read_only, structured_output=False)
    return server


def handler(event: Any, context: Any) -> Any:
    """Answer a request on Lambda. Its session manager runs only once, so each request
    has a server of its own. The Function URL's IAM auth guards it, on any host."""
    anywhere = TransportSecuritySettings(enable_dns_rebinding_protection=False)
    app = build_server(anywhere).streamable_http_app()
    return Mangum(app, lifespan="auto")(event, context)
