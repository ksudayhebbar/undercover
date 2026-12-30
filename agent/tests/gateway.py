"""Stands in for the AgentCore Gateway: an MCP server in memory with a tool for each
operation in the app's API document and one for each of the context layer's, named as
the Gateway names them."""

from contextlib import asynccontextmanager
from typing import Any

from mcp import types
from mcp.server.fastmcp.exceptions import ToolError
from mcp.server.lowlevel import Server
from mcp.shared.exceptions import McpError
from mcp.shared.memory import create_connected_server_and_client_session

from agent import mcp_client
from context.server import build_server

URL = "https://gateway.test/mcp"
APP = "undercover-app___"
CONTEXT = "undercover-context___"


def answer(text: str, refused: bool = False) -> types.ServerResult:
    content: list[types.ContentBlock] = [types.TextContent(type="text", text=text)]
    return types.ServerResult(types.CallToolResult(content=content, isError=refused))


class StandInGateway:
    """Calls the app with the key, as the Gateway does, and keeps what it was asked.
    It denies the tools in denied and any payment over its limit."""

    def __init__(self, app: Any, limit: float = 1000) -> None:
        self.app = app
        self.limit = limit
        self.denied: set[str] = set()
        self.calls: list[tuple[str, dict[str, Any]]] = []
        found = app.get("/api/agent/openapi.json").json()["paths"]
        self.operations = {
            f"{APP}{operation['operationId']}": (method, path)
            for path, methods in found.items()
            for method, operation in methods.items()
        }
        self.server = Server("gateway")
        self.server.request_handlers[types.CallToolRequest] = self.call
        self.server.request_handlers[types.ListToolsRequest] = self.list

    async def list(self, _: types.ListToolsRequest) -> types.ServerResult:
        tools = [types.Tool(name=name, inputSchema={}) for name in self.operations]
        return types.ServerResult(types.ListToolsResult(tools=tools))

    async def call(self, asked: types.CallToolRequest) -> types.ServerResult:
        name, inputs = asked.params.name, dict(asked.params.arguments or {})
        self.calls.append((name, inputs))
        if name in self.denied or inputs.get("amount", 0) > self.limit:
            problem = "Tool Execution Denied: a policy forbids it"
            raise McpError(types.ErrorData(code=-32002, message=problem))
        if name.startswith(CONTEXT):
            try:
                found: Any = await build_server().call_tool(
                    name.removeprefix(CONTEXT), inputs
                )
            except ToolError as error:
                return answer(str(error), refused=True)
            return answer(found[0].text)
        method, path = self.operations[name]
        body = {k: v for k, v in inputs.items() if f"{{{k}}}" not in path}
        response = self.app.request(method, path.format(**inputs), json=body or None)
        return answer(response.text, response.is_error)


def serve(monkeypatch, server) -> None:
    """Have the agent's MCP sessions reach a server in memory."""

    @asynccontextmanager
    async def connect(url, auth):
        async with create_connected_server_and_client_session(server) as session:
            yield session

    monkeypatch.setattr(mcp_client, "connect", connect)
