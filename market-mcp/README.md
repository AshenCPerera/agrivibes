# AgriVibe Market MCP

An MCP server with **made-up** paddy market prices for AgriVibe's Market Agent (extension Case 1).
These are not real market prices. Every row in the data file says `MADE-UP DEMO DATA`, and every
tool reply carries a `data_note` that says so.

## Data

`src/market_mcp/data/prices.csv`: 12 rows, 2 varieties (Nadu, Samba), 6 weeks
(2026-10-26 to 2026-11-30), prices in LKR per kg, plus each variety's guaranteed price.
The newest week counts as "last week".

The server reads the file once, at startup, and refuses to start if it is malformed (missing
columns, negative prices, non-ISO dates, the same week twice, or a row not labelled as made up).
Set `MARKET_DATA_PATH` to read another file; Docker Compose mounts the data folder read-only, so
`docker compose restart market` picks up an edited file.

## Tools

| Tool | Arguments | Returns |
|---|---|---|
| `get_paddy_prices` | `variety` (optional, every variety if empty), `weeks` 1–6 | weekly prices, newest first |
| `get_guaranteed_price` | `variety` (optional, every variety if empty) | guaranteed price per variety |

Both are read-only. An unknown variety fails with `VARIETY_NOT_FOUND` and names the known ones.

## Run

```bash
uv sync
uv run market-mcp --transport http --port 8002
```

`--fail` (or `MARKET_FAIL=true`) makes every tool fail with `MARKET_SOURCE_UNAVAILABLE`, to demo
the outage path. Stopping the server works too: the backend then says prices are unavailable.

## Test

```bash
uv run pytest
uvx ruff check src tests
uv run mypy
```
