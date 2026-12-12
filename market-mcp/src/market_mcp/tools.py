"""The two market tools: recent weekly prices, and the guaranteed price."""

from typing import Annotated

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from market_mcp.contracts import (
    GuaranteedPrice,
    GuaranteedPrices,
    PriceHistory,
    PriceRow,
    WeeklyPrice,
)

# Hints for the client and the model. They describe the tool; they enforce nothing.
READ_ONLY = ToolAnnotations(
    read_only_hint=True,
    destructive_hint=False,
    idempotent_hint=True,
    open_world_hint=False,  # a fixed local file, not the outside world
)
TOOL_TIMEOUT_SECONDS = 10.0
UNAVAILABLE = "MARKET_SOURCE_UNAVAILABLE: the market price source is unavailable."

OptionalVariety = Annotated[
    str | None,
    Field(max_length=40, description="A variety such as Nadu or Samba. Empty: every variety."),
]


def register_market_tools(mcp: FastMCP, rows: tuple[PriceRow, ...], fail: bool = False) -> None:
    """Adds get_paddy_prices and get_guaranteed_price. With fail=True every call fails (outage)."""
    varieties = sorted({row.variety for row in rows})

    def find_variety(variety: str) -> str:
        for name in varieties:
            if name.lower() == variety.strip().lower():
                return name
        known = ", ".join(varieties)
        raise ToolError(f"VARIETY_NOT_FOUND: no prices for {variety!r}. Known varieties: {known}.")

    @mcp.tool(
        name="get_paddy_prices",
        title="Get paddy prices",
        annotations=READ_ONLY,
        timeout=TOOL_TIMEOUT_SECONDS,
    )
    def get_paddy_prices(
        variety: OptionalVariety = None,
        weeks: Annotated[
            int, Field(ge=1, le=6, description="Recent weeks, newest first. 1 = last week.")
        ] = 1,
    ) -> PriceHistory:
        """Recent weekly paddy prices in LKR per kg, newest week first. Made-up demo data.

        The newest week in the data counts as "last week". Leave the variety empty to get every
        variety, for example to decide whether to sell now or wait.
        """
        if fail:
            raise ToolError(UNAVAILABLE)
        names = [find_variety(variety)] if variety else varieties
        prices = [
            WeeklyPrice(
                variety=row.variety,
                week_start=row.week_start.isoformat(),
                price_lkr_per_kg=row.price_lkr_per_kg,
                market=row.market,
            )
            for name in names
            for row in sorted(
                (r for r in rows if r.variety == name), key=lambda r: r.week_start, reverse=True
            )[:weeks]
        ]
        return PriceHistory(prices=prices)

    @mcp.tool(
        name="get_guaranteed_price",
        title="Get guaranteed price",
        annotations=READ_ONLY,
        timeout=TOOL_TIMEOUT_SECONDS,
    )
    def get_guaranteed_price(variety: OptionalVariety = None) -> GuaranteedPrices:
        """The guaranteed (floor) price per paddy variety, in LKR per kg. Made-up demo data.

        Leave the variety empty to get every variety.
        """
        if fail:
            raise ToolError(UNAVAILABLE)
        names = [find_variety(variety)] if variety else varieties
        prices = [
            GuaranteedPrice(
                variety=name,
                guaranteed_price_lkr_per_kg=next(
                    r.guaranteed_price_lkr_per_kg for r in rows if r.variety == name
                ),
            )
            for name in names
        ]
        return GuaranteedPrices(prices=prices)
