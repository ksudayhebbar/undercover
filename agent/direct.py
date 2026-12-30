"""The claim agent's tools with no Gateway: the app with our key, and the context layer
over MCP."""

import os
from typing import Any

from agent import main, mcp_client

CONTEXT_URL = "http://127.0.0.1:8006/mcp"
OPERATIONS = {
    "get_claim": ("GET", "/api/claims/{claim_id}"),
    "get_policy": ("GET", "/api/policies/{policy_id}"),
    "get_claim_history": ("GET", "/api/customers/{customer_id}/claims"),
    "calculate_payout": ("POST", "/api/claims/{claim_id}/payout"),
    "record_decision": ("POST", "/api/claims/{claim_id}/decision"),
    "pay_claim": ("POST", "/api/claims/{claim_id}/payment"),
}


class Direct:
    """The route straight to the app and to the context layer."""

    def __init__(self) -> None:
        self.context = os.getenv("UNDERCOVER_CONTEXT") or CONTEXT_URL

    def name(self, target: str, operation: str) -> str:
        return operation

    def call(self, target: str, operation: str, inputs: dict[str, Any]) -> Any:
        """Call an operation and return its answer, raising when it is refused."""
        if operation not in OPERATIONS:
            return mcp_client.call_tool(self.context, operation, inputs)
        method, path = OPERATIONS[operation]
        body = {key: v for key, v in inputs.items() if f"{{{key}}}" not in path}
        response = main.request(method, path.format(**inputs), body or None)
        if response.is_error:
            raise main.Refused(main.refusal(response))
        return response.json()
