"""Build the MCP server: one FastMCP object with the two market tools."""

from fastmcp import FastMCP

from market_mcp import __version__
from market_mcp.contracts import PriceRow
from market_mcp.data import load_prices
from market_mcp.tools import register_market_tools

INSTRUCTIONS = (
    "Made-up demo paddy market prices for Sri Lanka, in LKR per kg, by week. NOT real market data. "
    "The newest week in the data counts as 'last week'. Call get_paddy_prices for recent prices "
    "and get_guaranteed_price for the guaranteed price. Leave the variety empty in either tool to "
    "get every variety; never guess a variety."
)


def create_server(rows: tuple[PriceRow, ...] | None = None, fail: bool = False) -> FastMCP:
    """The market server. `rows` defaults to the price file; `fail=True` makes every tool fail."""
    mcp = FastMCP(
        name="AgriVibe Market MCP",
        instructions=INSTRUCTIONS,
        version=__version__,
        # Unexpected exceptions reach the client as a generic message, not a stack trace.
        # ToolError messages are always sent in full.
        mask_error_details=True,
    )
    register_market_tools(mcp, rows if rows is not None else load_prices(), fail=fail)
    return mcp
