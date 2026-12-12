from api.models import Finding, Source
from contracts import evidence


def test_citations_become_numbers_or_the_guide_code():
    sources = [
        Source(id="cg-07-rice-35f25c-2", source="CG-07_rice.pdf", page=1, text=""),
        Source(id="cg-06-fert-1a12a4-3", source="CG-06_fert.pdf", page=3, text=""),
    ]
    text = evidence.cite("Bg 352 [cg-07-rice-35f25c-2]. Rates [cg-06-fert-5, cg-06-fert-9]. Other [zz-99-q]. Not [this].", sources)

    assert text == "Bg 352 [1]. Rates [2]. Other [ZZ-99]. Not [this]."


def test_a_knowledge_question_the_guides_do_not_cover_says_so():
    assert evidence.status(Finding(summary="Not covered.", data={"found": False})) == "Not in the guides"


def test_data_keys_read_as_plain_words():
    assert evidence.metric("rainfall_last_7_days_mm", 112.0) == ("Rainfall last 7 days", "112 mm")
    assert evidence.metric("ndvi_change_percentage", -15.2) == ("NDVI change", "-15.2%")
    assert evidence.metric("current_mean_ndvi", 0.56) == ("Current mean NDVI", "0.56")
    assert evidence.metric("trend", "significant_decline") == ("Trend", "significant decline")
    assert evidence.metric("heavy_rain_expected", True) == ("Heavy rain expected", "Yes")


def test_a_specialist_with_no_data_says_so():
    assert evidence.status(Finding(summary="Satellite timed out.", data={})) == "No data"
    assert evidence.status(Finding(summary="46 mm.", data={"rainfall_mm": 46.0})) == "Done"


MARKET = {
    "get_paddy_prices": {
        "unit": "LKR/kg",
        "prices": [
            {"variety": "Nadu", "week_start": "2026-11-30", "price_lkr_per_kg": 119.0, "market": "Dambulla"},
            {"variety": "Nadu", "week_start": "2026-11-23", "price_lkr_per_kg": 117.0, "market": "Dambulla"},
        ],
        "data_note": "made-up demo data",
    },
    "get_guaranteed_price": {"unit": "LKR/kg", "data_note": "made-up demo data",
                             "prices": [{"variety": "Nadu", "guaranteed_price_lkr_per_kg": 120.0}]},
}


def test_the_market_agent_has_a_name_and_a_finding():
    assert evidence.STEPS["ask_market_agent"] == "Market agent"
    assert evidence.FINDING_OF["ask_market_agent"] == "market"
    assert "made-up" in evidence.FINDING_TITLES["market"]


def test_market_prices_read_with_unit_and_week():
    text = evidence.evidence(Finding(summary="Nadu rose to LKR 119/kg.", data=MARKET), [])

    assert "Nadu 2026-11-30 **119 LKR/kg**" in text
    assert "Nadu guaranteed **120 LKR/kg**" in text


def test_market_down_shows_no_data():
    finding = Finding(summary="Price information is unavailable.", data={})

    assert evidence.status(finding) == "No data"
    assert evidence.evidence(finding, []) == "Price information is unavailable."
