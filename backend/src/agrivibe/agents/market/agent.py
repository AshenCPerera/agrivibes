"""The Market Agent (Case 1): made-up paddy prices from the market MCP server.

Built like the Weather Agent (agents/weather/agent.py): one MCP server's tools, the server's
instructions after the prompt, and a report built from the tool replies themselves, so the model
never copies a price. Two differences from FieldSat's specialists:
- No field pinning: prices are about a variety and a week, not a field.
- The report keeps every tool reply, not only the last one: a sell-or-wait answer needs both the
  recent prices and the guaranteed price.

The market server is optional, so this agent is built on first use (MarketSpecialist), once the
server can be reached. After that, each tool call opens its own session, so a server that is
stopped and started again keeps working without a backend restart.
"""

from collections.abc import Callable
from typing import Any

from langchain.agents import create_agent
from langchain.agents.middleware import AgentMiddleware, AgentState
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import ToolMessage
from langgraph.runtime import Runtime
from pydantic import BaseModel

from agrivibe.agents.market.prompts import SYSTEM_PROMPT
from agrivibe.core.mcp import MarketConnection, McpServer, pick_tools

MARKET_TOOLS = ("get_paddy_prices", "get_guaranteed_price")


class MarketReport(BaseModel):
    """The Market Agent's answer, found under `structured_response`."""

    summary: str  # the agent's last message, in its own words
    data: dict[str, Any] | None  # each tool's reply as the server sent it, by tool name. None if none worked.


class MarketReportMiddleware(AgentMiddleware):
    """Builds the MarketReport from the market tools' own replies once the agent has finished."""

    def after_agent(self, state: AgentState, runtime: Runtime) -> dict:
        data = {
            m.name: m.artifact["structured_content"]
            for m in state["messages"]
            if isinstance(m, ToolMessage) and m.status != "error" and isinstance(m.artifact, dict)
            and m.artifact.get("structured_content") is not None
        }
        report = MarketReport(summary=state["messages"][-1].text, data=data or None)
        return {"structured_response": report}


def build_market_agent(model: BaseChatModel, market: McpServer, guardrails=()):
    """Builds the Market Agent: recent and guaranteed paddy prices, from the market server.

    Args:
        model: The chat model that reads the prices and writes the summary.
        market: The market server's tools and instructions. A tool name it does not offer raises KeyError.
        guardrails: Middleware around the market calls, such as the tool-output fence.

    Returns:
        A compiled agent graph. Run it with `ainvoke`. The result holds a `MarketReport` under
        `structured_response`.
    """
    return create_agent(
        model,
        tools=pick_tools(market.tools, *MARKET_TOOLS),
        system_prompt=market.prompt(SYSTEM_PROMPT),
        middleware=[*guardrails, MarketReportMiddleware()],
        name="market_agent",
    )


class MarketSpecialist:
    """The Market Agent, built once the market server can be reached.

    Args:
        connection: The (optional) market server connection.
        build: Builds the agent from the server's tools, for example
            `lambda server: build_market_agent(model, server, guards)`.
    """

    def __init__(self, connection: MarketConnection, build: Callable[[McpServer], Any]):
        self.connection = connection
        self.build = build
        self._server: McpServer | None = None
        self._agent = None

    async def agent(self):
        """Returns the Market Agent, or None while the market server cannot be reached."""
        server = await self.connection.get()
        if server is None:
            return None
        if self._agent is None or server is not self._server:
            self._server, self._agent = server, self.build(server)
        return self._agent
