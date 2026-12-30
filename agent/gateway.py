"""The claim agent's tools through the AgentCore Gateway, whose Policy covers them."""

from collections.abc import Generator
from typing import Any

import boto3
import httpx
from botocore.auth import SigV4Auth
from botocore.awsrequest import AWSRequest
from mcp.shared.exceptions import McpError

from agent import mcp_client
from agent.main import BY_GATEWAY, RefusedByGateway

DENIED = "Tool Execution Denied"
SIGNED = ("Authorization", "X-Amz-Date", "X-Amz-Security-Token")


class Signature(httpx.Auth):
    """Signs each request with AWS Signature Version 4, with the AWS CLI's credentials
    and region."""

    requires_request_body = True

    def __init__(self) -> None:
        session = boto3.Session()
        credentials = session.get_credentials()
        if not credentials or not session.region_name:
            raise RuntimeError("The Gateway needs the AWS CLI's credentials and region")
        self.credentials = credentials
        self.region = session.region_name

    def auth_flow(
        self, request: httpx.Request
    ) -> Generator[httpx.Request, httpx.Response]:
        headers = {
            "Host": request.url.netloc.decode(),
            "Content-Type": request.headers.get("content-type", ""),
        }
        signed = AWSRequest(
            method=request.method,
            url=str(request.url),
            data=request.content,
            headers=headers,
        )
        credentials = self.credentials.get_frozen_credentials()
        SigV4Auth(credentials, "bedrock-agentcore", self.region).add_auth(signed)
        for name in SIGNED:
            if name in signed.headers:
                request.headers[name] = signed.headers[name]
        yield request


class Gateway:
    """The route through the Gateway, which names each tool after its target."""

    def __init__(self, url: str) -> None:
        self.url = url
        self.auth = Signature()

    def name(self, target: str, operation: str) -> str:
        return f"{target}___{operation}"

    def call(self, target: str, operation: str, inputs: dict[str, Any]) -> Any:
        """Call an operation and return its answer, raising when it is refused."""
        name = self.name(target, operation)
        try:
            return mcp_client.call_tool(self.url, name, inputs, self.auth)
        except McpError as error:
            if error.error.message.startswith(DENIED):
                problem = f"{BY_GATEWAY}: {error.error.message}"
                raise RefusedByGateway(problem) from None
            raise
