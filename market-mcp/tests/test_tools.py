"""The MCP surface: the two tools, their schemas, their replies and their errors."""

from typing import Any

import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError

from market_mcp.server import INSTRUCTIONS, create_server

mcp = create_server()


async def call(name: str, args: dict[str, Any], server: Any = mcp) -> Any:
    async with Client(server) as client:
        result = await client.call_tool(name, args)
    return result.structured_content


async def test_server_advertises_two_read_only_tools_and_says_made_up() -> None:
    async with Client(mcp) as client:
        tools = {tool.name: tool for tool in await client.list_tools()}
        instructions = client.instructions
    assert sorted(tools) == ["get_guaranteed_price", "get_paddy_prices"]
    for tool in tools.values():
        assert tool.annotations is not None
        assert tool.annotations.read_only_hint is True
    weeks = tools["get_paddy_prices"].input_schema["properties"]["weeks"]
    assert (weeks["minimum"], weeks["maximum"]) == (1, 6)
    assert instructions == INSTRUCTIONS
    assert "Made-up" in INSTRUCTIONS


async def test_last_week_is_the_newest_row() -> None:
    reply = await call("get_paddy_prices", {"variety": "Nadu"})
    assert reply["unit"] == "LKR/kg"
    assert reply["prices"] == [
        {
            "variety": "Nadu",
            "week_start": "2026-11-30",
            "price_lkr_per_kg": 119.0,
            "market": "Dambulla",
        }
    ]
    assert "made-up" in reply["data_note"]


async def test_six_weeks_newest_first_and_variety_is_case_insensitive() -> None:
    reply = await call("get_paddy_prices", {"variety": "samba", "weeks": 6})
    weeks = [row["week_start"] for row in reply["prices"]]
    assert weeks == sorted(weeks, reverse=True)
    assert [row["price_lkr_per_kg"] for row in reply["prices"]] == [126, 127, 128, 129, 131, 132]


async def test_no_variety_returns_every_variety() -> None:
    reply = await call("get_paddy_prices", {"weeks": 2})
    assert [(row["variety"], row["week_start"]) for row in reply["prices"]] == [
        ("Nadu", "2026-11-30"),
        ("Nadu", "2026-11-23"),
        ("Samba", "2026-11-30"),
        ("Samba", "2026-11-23"),
    ]


async def test_guaranteed_price() -> None:
    reply = await call("get_guaranteed_price", {"variety": "Nadu"})
    assert reply["prices"] == [{"variety": "Nadu", "guaranteed_price_lkr_per_kg": 120.0}]
    assert reply["unit"] == "LKR/kg"
    assert "made-up" in reply["data_note"]


async def test_guaranteed_price_without_a_variety_covers_every_variety() -> None:
    reply = await call("get_guaranteed_price", {})
    assert reply["prices"] == [
        {"variety": "Nadu", "guaranteed_price_lkr_per_kg": 120.0},
        {"variety": "Samba", "guaranteed_price_lkr_per_kg": 125.0},
    ]


@pytest.mark.parametrize("tool", ["get_paddy_prices", "get_guaranteed_price"])
async def test_unknown_variety_is_a_clear_tool_error(tool: str) -> None:
    with pytest.raises(ToolError, match=r"VARIETY_NOT_FOUND.*Nadu, Samba"):
        await call(tool, {"variety": "Red raw rice"})


async def test_weeks_outside_1_to_6_are_rejected() -> None:
    with pytest.raises(ToolError):
        await call("get_paddy_prices", {"variety": "Nadu", "weeks": 7})


@pytest.mark.parametrize("tool", ["get_paddy_prices", "get_guaranteed_price"])
async def test_fail_mode_fails_every_call(tool: str) -> None:
    with pytest.raises(ToolError, match="MARKET_SOURCE_UNAVAILABLE"):
        await call(tool, {"variety": "Nadu"}, server=create_server(fail=True))
