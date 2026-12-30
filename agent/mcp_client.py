"""Calls a tool on an MCP server from the agent, which is synchronous."""

import asyncio
import json
from collections.abc import AsyncGenerator
from contextlib import AsyncExitStack, asynccontextmanager
from typing import Any

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.exceptions import McpError
from mcp.types import CallToolResult, TextContent

from agent.main import BACKEND_TIMEOUT, Refused, describe


@asynccontextmanager
async def connect(url: str, auth: httpx.Auth | None) -> AsyncGenerator[ClientSession]:
    """Open a session with the MCP server at an address."""
    async with AsyncExitStack() as stack:
        client = httpx.AsyncClient(auth=auth, timeout=BACKEND_TIMEOUT)
        await stack.enter_async_context(client)
        streams = streamable_http_client(url, http_client=client)
        read, write, _ = await stack.enter_async_context(streams)
        session = await stack.enter_async_context(ClientSession(read, write))
        await session.initialize()
        yield session


async def ask(
    url: str, auth: httpx.Auth | None, name: str, arguments: dict[str, Any]
) -> CallToolResult | McpError:
    """Call a tool in a session of its own. An error raised in the session would come
    out in a group, so the server's own is returned."""
    async with connect(url, auth) as session:
        try:
            return await session.call_tool(name, arguments)
        except McpError as error:
            return error


def run(work: Any) -> Any:
    """Run async work on a loop of its own. asyncio.run would leave the main thread
    with no loop, which Mangum needs."""
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(work)
    except BaseExceptionGroup as group:
        # A dropped connection comes out of the client inside groups
        error: BaseException = group
        while isinstance(error, BaseExceptionGroup):
            error = error.exceptions[0]
        raise error from None
    finally:
        loop.run_until_complete(loop.shutdown_asyncgens())
        loop.close()


def call_tool(
    url: str, name: str, arguments: dict[str, Any], auth: httpx.Auth | None = None
) -> Any:
    """Call a tool and return its answer, raising when the tool refuses."""
    result = run(ask(url, auth, name, arguments))
    if isinstance(result, McpError):
        raise result
    text = "".join(
        part.text for part in result.content if isinstance(part, TextContent)
    )
    if result.isError:
        raise Refused(f"Refused: {reason(text)}")
    return json.loads(text)


def reason(text: str) -> str:
    """Return why a tool refused: the app's detail, or else the whole text."""
    try:
        return describe(json.loads(text)["detail"])
    except (ValueError, KeyError, TypeError):
        return text
