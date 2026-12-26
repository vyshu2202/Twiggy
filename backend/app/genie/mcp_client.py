"""Authenticated Streamable HTTP client for the existing Twiggy MCP server."""
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

import anyio
import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from app.config import settings

TOOLS = {"search_restaurants", "get_menu", "add_to_cart", "view_cart", "preview_order",
         "place_order", "track_order", "cancel_order"}


class MCPUnavailable(Exception):
    pass


SAFE_TOOL_ERRORS = (
    "A delivery address with coordinates is required",
    "Delivery address coordinates are required",
    "Delivery address must be in the restaurant city",
    "Invalid delivery coordinates",
    "Address not found",
    "Cart is empty",
    "Cart must contain dishes from one restaurant",
    "Restaurant is closed",
    "Dish is unavailable",
    "Dish conflicts with dietary or allergen restrictions",
    "Order not found",
    "Order cannot be cancelled at this stage",
    "Cart or pricing changed; request a new preview",
    "Confirmation expired or already used",
)


def safe_tool_error(result):
    # Only return known application messages, never arbitrary server exception text.
    for part in result.content or []:
        text = getattr(part, "text", "") or ""
        for message in SAFE_TOOL_ERRORS:
            if message in text:
                return message
    return "The request was rejected. Check the tool details or request a new preview."


class TwiggyMCP:
    def __init__(self, session, tools):
        self.session = session
        self.tools = tools

    async def call(self, name, args):
        if name not in self.tools:
            return {"error": "Unknown tool"}, True
        from jsonschema import Draft202012Validator
        if not Draft202012Validator(self.tools[name].inputSchema).is_valid(args):
            return {"error": "Invalid tool arguments"}, True
        try:
            result = await self.session.call_tool(name, args)
        except Exception:
            raise MCPUnavailable() from None
        if result.isError:
            return {"error": safe_tool_error(result)}, True
        if not isinstance(result.structuredContent, dict):
            return {"error": "The tool returned an unexpected response."}, True
        return result.structuredContent, False


@asynccontextmanager
async def connect_mcp(token):
    url = settings.mcp_server_url or f"http://127.0.0.1:{settings.port}/mcp"
    parsed = urlsplit(url)
    if (parsed.username or parsed.password or parsed.query or parsed.fragment or not parsed.hostname or
            (parsed.scheme != "https" and not
             (parsed.scheme == "http" and parsed.hostname in {"localhost", "127.0.0.1", "::1"}))):
        raise MCPUnavailable()
    caller_error = None
    try:
        async with httpx.AsyncClient(headers={"Authorization": f"Bearer {token}"},
                                     timeout=httpx.Timeout(60, connect=5)) as http:
            async with streamable_http_client(url, http_client=http) as (read, write, _):
                async with ClientSession(read, write) as session:
                    with anyio.fail_after(15):
                        await session.initialize()
                        tools = {}
                        cursor = None
                        for _ in range(10):
                            page = await session.list_tools(cursor=cursor)
                            tools.update({t.name: t for t in page.tools if t.name in TOOLS})
                            cursor = page.nextCursor
                            if not cursor:
                                break
                        if set(tools) != TOOLS or cursor:
                            raise MCPUnavailable()
                    # Keep caller exceptions out of the SDK's task groups.
                    try:
                        yield TwiggyMCP(session, tools)
                    except Exception as exc:
                        caller_error = exc
    except Exception:
        raise MCPUnavailable() from None
    if caller_error:
        raise caller_error
