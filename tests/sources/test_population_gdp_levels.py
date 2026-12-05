"""World Bank population by age, and MoSPI annual real GDP levels on both bases."""
import pytest

from pipelines.sources.intl.population import CODES
from pipelines.sources.intl.population import SOURCE as POP
from pipelines.sources.mospi.nas_levels_fy import SOURCE as GDP


def pop_raws(raw_from):
    return [raw_from(f"worldbank/population_{code}.json") for code in CODES]


def test_population_by_age(raw_from):
    df = POP.parse(pop_raws(raw_from)).set_index(["series_id", "period"]).value
    # UN World Population Prospects 2024, India: 1,463.9 million in 2025; 1,250 million-ish in 2011.
    assert df["pop_total", "2025-01-01"] == pytest.approx(1463.87, abs=0.01)
    assert df["pop_15_64", "2025-01-01"] == pytest.approx(1001.70, abs=0.01)
    assert df["pop_65plus", "2025-01-01"] == pytest.approx(107.98, abs=0.01)
    assert df["pop_total", "1960-01-01"] == pytest.approx(435.99, abs=0.01)


def test_population_age_groups_must_add_up(raw_from):
    import json
    raws = pop_raws(raw_from)
    body = json.loads(raws[1].content)                       # ages 0-14
    body[1][0]["value"] *= 1.01
    raws[1] = raws[1].__class__(json.dumps(body).encode(), raws[1].url, raws[1].fetched_at, "x", ".json")
    with pytest.raises(ValueError, match="do not add up"):
        POP.parse(raws)


def test_gdp_levels_latest_estimate_each_base(raw_from):
    raws = [raw_from("mospi/nas_levels_fy/base_2022-23.json"), raw_from("mospi/nas_levels_fy/base_2011-12.json")]
    df = GDP.parse(raws).set_index(["series_id", "period"])
    new, old = df.loc["gdp_real_level_fy"], df.loc["gdp_real_level_fy_2011base"]
    # MoSPI press notes: 2023-24 First Revised Estimate Rs 176.51 lakh crore and 2024-25
    # Provisional Estimate Rs 187.97 lakh crore on the 2011-12 base.
    assert old.loc["2023-04-01", "value"] == pytest.approx(176.5059)
    assert old.loc["2024-04-01", "value"] == pytest.approx(187.96955)
    assert old.loc["2013-04-01", "note"].startswith("Additional Revision")     # after Third Revised
    assert old.loc["2017-04-01", "note"].startswith("Third Revised")           # not an earlier stage
    # New base: 2023-24 / 2022-23 - 1 = 7.3%, MoSPI's published growth for 2023-24.
    assert new.loc["2023-04-01", "value"] / new.loc["2022-04-01", "value"] - 1 == pytest.approx(0.073, abs=0.0006)
    assert "2021-04-01" not in new.index
