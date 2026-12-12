"""The price file: 12 rows, 2 varieties, 6 weeks, every row made up, and bad files rejected."""

from pathlib import Path

import pytest

from market_mcp.data import PriceDataError, load_prices, parse_prices

HEADER = "variety,week_start,price_lkr_per_kg,guaranteed_price_lkr_per_kg,market,source\n"


def test_bundled_file_has_12_rows_2_varieties_6_weeks_all_made_up() -> None:
    rows = load_prices()
    assert len(rows) == 12
    assert sorted({row.variety for row in rows}) == ["Nadu", "Samba"]
    for variety in ("Nadu", "Samba"):
        assert len({row.week_start for row in rows if row.variety == variety}) == 6
    assert {row.source for row in rows} == {"MADE-UP DEMO DATA"}


def test_market_data_path_overrides_the_bundled_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    custom = tmp_path / "prices.csv"
    custom.write_text(HEADER + "Nadu,2026-12-07,150,120,Dambulla,MADE-UP DEMO DATA\n")
    monkeypatch.setenv("MARKET_DATA_PATH", str(custom))

    rows = load_prices()

    assert [(row.variety, row.price_lkr_per_kg) for row in rows] == [("Nadu", 150.0)]


@pytest.mark.parametrize(
    "body",
    [
        "Nadu,2026-11-30,119,120,Dambulla,REAL DATA\n",  # not labelled as made up
        "Nadu,2026-11-30,-5,120,Dambulla,MADE-UP DEMO DATA\n",  # negative price
        "Nadu,30/11/2026,119,120,Dambulla,MADE-UP DEMO DATA\n",  # not an ISO date
        "",  # no rows
        "Nadu,2026-11-30,119,120,Dambulla,MADE-UP DEMO DATA\n"
        "Nadu,2026-11-30,118,120,Dambulla,MADE-UP DEMO DATA\n",  # the same week twice
        "Nadu,2026-11-23,117,120,Dambulla,MADE-UP DEMO DATA\n"
        "Nadu,2026-11-30,119,121,Dambulla,MADE-UP DEMO DATA\n",  # two guaranteed prices
    ],
)
def test_a_bad_file_stops_the_server_at_startup(body: str) -> None:
    with pytest.raises(PriceDataError):
        parse_prices(HEADER + body)
