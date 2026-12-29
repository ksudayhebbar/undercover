"""The claim agent's own API document. The Gateway makes a tool of each operation in it,
so it holds nothing the claim agent mustn't reach."""

from typing import Any

from fastapi import APIRouter, Request
from fastapi.openapi.utils import get_openapi

from backend.auth import EITHER

router = APIRouter()

OPERATIONS = {
    "get_claim",
    "get_policy",
    "get_claim_history",
    "search_documents",
    "read_section",
    "calculate_payout",
    "record_decision",
    "pay_claim",
}


@router.get(
    "/api/agent/openapi.json", operation_id="get_agent_api", dependencies=EITHER
)
def get_agent_api(request: Request) -> dict[str, Any]:
    """Get the OpenAPI document of the claim agent's operations."""
    routes = [
        route
        for route in request.app.routes
        if getattr(route, "operation_id", None) in OPERATIONS
    ]
    return get_openapi(title="UnderCover claim agent", version="1.0.0", routes=routes)
