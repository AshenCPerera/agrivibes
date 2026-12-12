"""Frozen contracts: one row of the data file, and what the tools return.

Like FieldSat's contracts, they forbid unknown fields and cannot change after they are built, so the
evidence shape the Market Agent reads cannot drift.
"""

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

DATA_NOTE = "made-up demo data, not real market prices"
MADE_UP = "MADE-UP DEMO DATA"


class StrictContract(BaseModel):
    """Base model that forbids fields outside the contract."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class PriceRow(StrictContract):
    """One row of prices.csv. Every row must say it is made up."""

    variety: str = Field(min_length=1)
    week_start: date
    price_lkr_per_kg: float = Field(gt=0)
    guaranteed_price_lkr_per_kg: float = Field(gt=0)
    market: str = Field(min_length=1)
    source: Literal["MADE-UP DEMO DATA"]


class WeeklyPrice(StrictContract):
    variety: str
    week_start: str  # ISO date of the Monday the week starts on
    price_lkr_per_kg: float
    market: str


class PriceHistory(StrictContract):
    unit: Literal["LKR/kg"] = "LKR/kg"
    prices: list[WeeklyPrice]  # newest week first, per variety
    data_note: str = DATA_NOTE


class GuaranteedPrice(StrictContract):
    variety: str
    guaranteed_price_lkr_per_kg: float


class GuaranteedPrices(StrictContract):
    unit: Literal["LKR/kg"] = "LKR/kg"
    prices: list[GuaranteedPrice]  # one per variety
    data_note: str = DATA_NOTE
