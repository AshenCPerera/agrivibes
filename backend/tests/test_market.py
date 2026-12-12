"""Case 1, the Fifth Specialist: the Market Agent and the optional market MCP server."""

import asyncio

import pytest
from langchain_core.messages import AIMessage

from agrivibe.agents.market import build_market_agent
from agrivibe.agents.orchestrator.tools import MARKET_UNAVAILABLE
from agrivibe.config import Settings
from agrivibe.core.mcp import MarketConnection, load_fieldsat, load_market, pick_tools
from tests.fakes import ScriptedChatModel, fake_market
from tests.test_chat import calls, chat, use_orchestrator

MINNERIYA = "SL-PADDY-MINNERIYA"
DOWN = "http://127.0.0.1:9/mcp"  # nothing listens here
ON = Settings(_env_file=None, guardrails=True)

PRICE = {
    "orchestrator": [
        calls(("ask_market_agent", {"question": "Nadu price last week"})),
        AIMessage(content="Nadu was LKR 119 per kg last week (made-up demo data)."),
    ],
    "market": [
        calls(("get_paddy_prices", {"variety": "Nadu", "weeks": 1})),
        AIMessage(content="Nadu: LKR 119/kg in the week of 2026-11-30. Made-up demo data."),
    ],
}

SELL_OR_WAIT = {
    "orchestrator": [
        calls(("save_requirements", {"field_id": MINNERIYA, "crop": "paddy", "problem": "sell now or wait",
                                     "timeframe": "next two weeks"})),
        calls(("ask_market_agent", {"question": "Prices over 6 weeks and the guaranteed price"}),
              ("ask_weather_agent", {"task": "Rain in the next 48 hours"})),
        calls(("ask_advisory_agent", {"decision": "Should the farmer sell now or wait two weeks?"})),
    ],
    "market": [
        calls(("get_paddy_prices", {"weeks": 6}), ("get_guaranteed_price", {"variety": "Nadu"})),
        AIMessage(content="Nadu rose from LKR 108 to 119/kg over six weeks; guaranteed LKR 120/kg. Made-up data."),
    ],
    "weather": [
        calls(("get_weather_context", {"field_id": MINNERIYA})),
        AIMessage(content="46 mm of rain expected in 48 hours."),
    ],
    "advisory": [AIMessage(content="Wait: prices are rising (market) and heavy rain is coming (weather).")],
}


def test_a_market_server_that_is_down_returns_none_instead_of_raising():
    assert asyncio.run(load_market(DOWN)) is None
    assert asyncio.run(load_market(None)) is None
    # FieldSat is still required: the same failure there stops the app.
    with pytest.raises(RuntimeError):
        asyncio.run(load_fieldsat(DOWN))


def test_market_tools_load_like_fieldsat_tools():
    server = asyncio.run(load_market(fake_market()))

    assert {tool.name for tool in server.tools} == {"get_paddy_prices", "get_guaranteed_price"}
    assert "Made-up" in server.prompt("You are the Market Agent.")


def test_a_renamed_market_tool_fails_at_build_time():
    server = asyncio.run(load_market(fake_market()))
    with pytest.raises(KeyError):
        pick_tools(server.tools, "get_rice_price")
    build_market_agent(ScriptedChatModel(replies=[]), server)  # the real names build fine


def test_a_price_question_calls_only_the_market_agent(client, vector_store):
    use_orchestrator(vector_store, market_server=fake_market(), **PRICE)

    body = chat(client, "What was the price of Nadu rice last week?")

    assert body["tools_called"] == ["ask_market_agent"]  # no field, so no save_requirements
    market = body["findings"]["market"]
    # The data is the tool's own reply, not the model's words.
    assert market["data"]["get_paddy_prices"]["prices"][0] == {
        "variety": "Nadu", "week_start": "2026-11-30", "price_lkr_per_kg": 119.0, "market": "Dambulla"}
    assert market["data"]["get_paddy_prices"]["data_note"] == "made-up demo data"


def test_sell_or_wait_asks_market_and_weather_then_advisory(client, vector_store):
    _, models = use_orchestrator(vector_store, market_server=fake_market(), **SELL_OR_WAIT)

    body = chat(client, "Should I sell my harvest now or wait two weeks? My field is Minneriya.")

    assert body["tools_called"] == ["save_requirements", "ask_market_agent", "ask_weather_agent", "ask_advisory_agent"]
    assert body["answer"].startswith("Wait")
    market = body["findings"]["market"]["data"]
    assert set(market) == {"get_paddy_prices", "get_guaranteed_price"}  # every tool reply is kept
    assert {row["variety"] for row in market["get_paddy_prices"]["prices"]} == {"Nadu", "Samba"}
    # The Advisory Agent reads the market finding from central memory.
    advisory_input = models["advisory"].received[0][-1].text
    assert "market:" in advisory_input and "119" in advisory_input


def test_market_server_down_says_prices_are_unavailable(client, vector_store):
    _, models = use_orchestrator(
        vector_store, market_server=DOWN,
        orchestrator=[calls(("ask_market_agent", {"question": "Samba price this week"})),
                      AIMessage(content="Price information is unavailable right now.")],
    )

    body = chat(client, "What is the Samba price this week?")

    assert body["findings"]["market"] == {"summary": MARKET_UNAVAILABLE, "data": {}}
    assert "tool_error" in body["guardrails"]
    assert models["market"].calls == 0  # no agent runs, so nothing can invent a price
    tool_reply = [m for m in models["orchestrator"].received[1] if getattr(m, "name", "") == "ask_market_agent"]
    assert "unavailable" in tool_reply[0].text


def test_market_off_says_prices_are_unavailable(client, vector_store):
    use_orchestrator(vector_store,
                     orchestrator=[calls(("ask_market_agent", {"question": "Nadu price"})),
                                   AIMessage(content="Price information is unavailable.")])

    body = chat(client, "What is the Nadu price?")

    assert body["findings"]["market"]["data"] == {}
    assert "unavailable" in body["findings"]["market"]["summary"]


def test_an_unknown_variety_is_a_tool_error_and_no_price(client, vector_store):
    use_orchestrator(
        vector_store, settings=ON, moderate=None, market_server=fake_market(),
        orchestrator=[calls(("ask_market_agent", {"question": "Red rice price"})),
                      AIMessage(content="There is no price data for red rice.")],
        market=[calls(("get_paddy_prices", {"variety": "Red rice"})),
                AIMessage(content="No price data for red rice.")],
    )

    body = chat(client, "What is the price of red rice?")

    finding = body["findings"]["market"]
    assert finding["data"] == {}
    assert "unavailable" in finding["summary"]
    assert "tool_error" in body["guardrails"]


def test_a_failing_market_agent_does_not_end_the_chat(client, vector_store):
    # The scripted market model has no replies, so the agent raises on its first model call.
    use_orchestrator(vector_store, market_server=fake_market(),
                     orchestrator=[calls(("ask_market_agent", {"question": "Nadu price"})),
                                   AIMessage(content="I could not get prices just now.")])

    body = chat(client, "What is the Nadu price?")

    assert body["answer"] == "I could not get prices just now."
    assert "failed" in body["findings"]["market"]["summary"]


def test_the_market_connects_once_the_server_comes_up():
    connection = MarketConnection(DOWN, retry_seconds=0)
    assert asyncio.run(connection.get()) is None

    connection.url = fake_market()  # the server "comes up"
    server = asyncio.run(connection.get())

    assert server is not None and server.name == "Market"


def test_reconnection_attempts_are_rate_limited():
    connection = MarketConnection(DOWN, retry_seconds=3600)
    assert asyncio.run(connection.get()) is None

    connection.url = fake_market()
    assert asyncio.run(connection.get()) is None  # too soon to try again


def test_prices_are_not_mistaken_for_a_fertiliser_dose(client, vector_store):
    # The dose check withholds kg/ha amounts above the limit. A price per kg is not a dose.
    script = dict(SELL_OR_WAIT)
    script["advisory"] = [AIMessage(content="Wait: Nadu is LKR 119 per kg and rising (market).")]
    use_orchestrator(vector_store, settings=ON, moderate=None, market_server=fake_market(), **script)

    body = chat(client, "Should I sell my harvest now or wait two weeks? My field is Minneriya.")

    assert body["answer"] == "Wait: Nadu is LKR 119 per kg and rising (market)."
    assert "dose_out_of_range" not in body["guardrails"]
