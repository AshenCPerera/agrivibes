"""Read the price file: about 12 rows, 2 varieties, 6 weeks, every row labelled as made up.

The file is the single source of truth. It is read once when the server starts, and every row is
checked, so a typo stops the server at startup instead of giving a wrong price in a chat.

Where it comes from:
- MARKET_DATA_PATH, when set. Docker Compose mounts the data folder there read-only, so editing the
  file and running `docker compose restart market` serves the new prices without a rebuild.
- Otherwise the copy bundled in the package (src/market_mcp/data/prices.csv).
"""

import csv
import os
from importlib.resources import files
from pathlib import Path

from market_mcp.contracts import PriceRow


class PriceDataError(ValueError):
    """The price file is missing, empty or inconsistent."""


def read_price_text(path: str | os.PathLike[str] | None = None) -> str:
    """Returns the CSV text from `path`, MARKET_DATA_PATH, or the bundled file."""
    chosen = path or os.environ.get("MARKET_DATA_PATH")
    if chosen:
        return Path(chosen).read_text(encoding="utf-8")
    return files("market_mcp").joinpath("data/prices.csv").read_text(encoding="utf-8")


def parse_prices(text: str) -> tuple[PriceRow, ...]:
    """Validates every row, and that each variety has one guaranteed price and no repeated week."""
    try:
        rows = tuple(PriceRow.model_validate(row) for row in csv.DictReader(text.splitlines()))
    except ValueError as error:
        raise PriceDataError(f"invalid row in the price file: {error}") from error
    if not rows:
        raise PriceDataError("the price file has no rows")
    for variety in {row.variety for row in rows}:
        own = [row for row in rows if row.variety == variety]
        if len({row.guaranteed_price_lkr_per_kg for row in own}) != 1:
            raise PriceDataError(f"{variety} has more than one guaranteed price")
        if len({row.week_start for row in own}) != len(own):
            raise PriceDataError(f"{variety} has the same week twice")
    return rows


def load_prices(path: str | os.PathLike[str] | None = None) -> tuple[PriceRow, ...]:
    """Reads and validates the price file."""
    return parse_prices(read_price_text(path))
