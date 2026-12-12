"""MCP servers' tools, loaded as LangChain tools, and their instructions for using them.

FieldSat (built in Level 6 Lesson 3) runs as its own process. This app never imports
its code: it asks the server which tools it has, over MCP, when the app starts. The market
server (Case 1, `market-mcp/`) is loaded the same way.

How to use the tools (which one to call first, what each argument means) is the server's
business, because only the server knows when its tools change. So the agents' own prompts
never describe the tools: each tool's description and argument schema come from the server,
and the server's instructions are added to the prompt of every agent that uses it.

The one difference between the two servers is on purpose: FieldSat is required, so the app
refuses to start without it. The market server is optional: when it cannot be reached the app
still starts, and price questions are answered with "price information is unavailable".
"""

import logging
import time
import warnings
from dataclasses import dataclass
from typing import cast

from fastmcp import Client, FastMCP
from langchain.tools import BaseTool

with warnings.catch_warnings():
    warnings.simplefilter("ignore")  # langchain.mcp is marked beta; the warning is expected
    from langchain.mcp import MCPAdapter

logger = logging.getLogger(__name__)

START_FIELDSAT = "uv run fieldsat --demo --transport http --port 8001"
START_MARKET = "uv run market-mcp --transport http --port 8002"


@dataclass
class McpServer:
    """What an MCP server sent when the app connected."""

    tools: list[BaseTool]  # one LangChain tool per server tool, with the server's descriptions
    instructions: str  # the server's own guidance on its tools. Empty if it sent none.
    name: str = "FieldSat"

    def prompt(self, system_prompt: str) -> str:
        """Returns an agent's system prompt with the server's instructions after it."""
        if not self.instructions:
            return system_prompt
        return (
            f"{system_prompt}\n\n"
            f"The {self.name} server's instructions for its tools (you may have only some of them):\n"
            f"{self.instructions}"
        )


# FieldSat was the only server before Case 1. The old name stays, so existing code and tests read the same.
FieldSat = McpServer


async def load_mcp_server(url: str | FastMCP, name: str) -> McpServer:
    """Connects to an MCP server and reads its tools and its instructions.

    The tools remember where the server is, so they still work after this function
    returns: each call opens a session, runs the tool on the server and closes it.

    Args:
        url: The server's Streamable HTTP endpoint, for example http://127.0.0.1:8001/mcp.
            Tests pass a FastMCP server instead, which is reached in memory.
        name: The server's name, used in the agents' prompts.

    Returns:
        The server's tools and the instructions it sent when the session started.
    """
    async with MCPAdapter(url) as adapter:
        tools = await adapter.list_tools()
        # Sent once, when the session starts, so it is read while still connected.
        client = cast(Client, adapter.client)  # one server gives one client, never a ClientGroup
        return McpServer(tools=tools, instructions=client.instructions or "", name=name)


async def load_fieldsat(url: str | FastMCP) -> McpServer:
    """Connects to the FieldSat MCP server and reads its tools and its instructions.

    Args:
        url: The server's Streamable HTTP endpoint, for example http://127.0.0.1:8001/mcp.
            Tests pass a FastMCP server instead, which is reached in memory.

    Returns:
        The server's tools (list_fields, get_satellite_analysis and get_weather_context)
        and the instructions it sent when the session started.

    Raises:
        RuntimeError: If the server cannot be reached. FieldSat is required.
    """
    try:
        return await load_mcp_server(url, "FieldSat")
    except Exception as error:
        raise RuntimeError(
            f"Could not reach the FieldSat MCP server at {url}. "
            f"Start it from your Level 6 Lesson 3 repo with: {START_FIELDSAT}"
        ) from error


async def load_market(url: str | FastMCP | None) -> McpServer | None:
    """Connects to the market MCP server (Case 1). Optional: returns None instead of raising.

    Args:
        url: The server's Streamable HTTP endpoint, for example http://127.0.0.1:8002/mcp, or a FastMCP
            server in tests. None or empty turns the market off.

    Returns:
        The market tools and instructions, or None when the server cannot be reached.
    """
    if not url:
        return None
    try:
        return await load_mcp_server(url, "Market")
    except Exception as error:  # noqa: BLE001 - optional server: log and carry on without prices
        logger.warning("Market MCP server at %s unavailable (%s). Start it with: %s", url, error, START_MARKET)
        return None


class MarketConnection:
    """The market server, connected on first use and again later if it was down.

    The app tries once at startup. If the market server was not up yet (or was stopped), the next price
    question tries again, at most once every `retry_seconds`, so the market comes back without a backend
    restart.

    Args:
        url: The market server's endpoint, or a FastMCP server in tests. None turns the market off.
        retry_seconds: The shortest time between two connection attempts while the server is down.
    """

    def __init__(self, url: str | FastMCP | None, retry_seconds: float = 30.0):
        self.url = url
        self.retry_seconds = retry_seconds
        self.server: McpServer | None = None
        self._last_attempt: float | None = None

    async def get(self) -> McpServer | None:
        """Returns the market server, connecting if needed. None while it cannot be reached."""
        if self.server is not None or not self.url:
            return self.server
        now = time.monotonic()
        if self._last_attempt is not None and now - self._last_attempt < self.retry_seconds:
            return None
        self._last_attempt = now
        self.server = await load_market(self.url)
        return self.server


def pick_tools(tools: list[BaseTool], *names: str) -> list[BaseTool]:
    """Returns the tools with these names, in that order.

    Each agent gets only the tools it needs. A name the server does not offer raises
    a KeyError, so a renamed tool fails at startup rather than in the middle of a chat.

    Args:
        tools: Every tool the server offers.
        names: The tools to keep.

    Returns:
        The named tools.
    """
    by_name = {tool.name: tool for tool in tools}
    return [by_name[name] for name in names]
