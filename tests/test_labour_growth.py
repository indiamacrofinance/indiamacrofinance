"""Population, the labour force and growth (pipelines/build/labour_growth.py).

Helpers on synthetic data (exact answers), the identity on stored data, and inputs pinned to
PLFS annual reports (rates that are final)."""
import math

import pandas as pd
import pytest

from pipelines.build import labour_growth as lg


@pytest.fixture(scope="module")
def analysis():
    return lg.analyse()


def test_decomposition_adds_up_exactly():
    a = {"population": 100.0, "adult_share": 70.0, "lfpr": 50.0, "ur": 6.0, "gdp_per_worker": 4.0, "gdp": 0}
    b = {"population": 101.0, "adult_share": 71.0, "lfpr": 52.0, "ur": 5.0, "gdp_per_worker": 4.2, "gdp": 0}
    for d in (a, b):   # GDP consistent with the identity
        d["gdp"] = d["population"] * d["adult_share"] / 100 * d["lfpr"] / 100 * (1 - d["ur"] / 100) * d["gdp_per_worker"]
    out = lg.decompose(a, b)
    assert sum(out["parts"].values()) == pytest.approx(out["total"])
    assert out["parts"]["population"] == pytest.approx(100 * math.log(1.01))
    assert out["parts"]["employment_rate"] == pytest.approx(100 * math.log(95 / 94))


def test_population_interpolated_to_mid_period():
    pop = pd.DataFrame({"total": [100.0, 110.0]}, index=[2020, 2021])
    assert lg.at(pop, 2020, 0.5)["total"] == 105.0       # 1 Jan 2021: PLFS year 2020-21
    assert lg.at(pop, 2020, 0.25)["total"] == 102.5      # 1 Oct 2020: FY 2020-21
    assert lg.at(pop, 2021, 0.5) is None


def test_gdp_linked_on_old_base_growth(monkeypatch):
    data = {"gdp_real_level_fy": pd.Series([200.0, 210.0], index=[2022, 2023]),
            "gdp_real_level_fy_2011base": pd.Series([100.0, 110.0, 120.0], index=[2020, 2021, 2022])}
    monkeypatch.setattr(lg, "annual", lambda sid: data[sid])
    g = lg.linked_gdp()
    assert g[2022] == 200.0 and g[2023] == 210.0                 # new base kept as published
    assert g[2021] == pytest.approx(200 * 110 / 120)            # old-base growth carried back
    assert g[2020] == pytest.approx(200 * 100 / 120)


def test_stored_inputs_match_plfs_reports(analysis):
    y = {r["label"]: r for r in analysis["years"]}
    # PLFS annual reports, usual status (PS+SS), 15+: LFPR / UR.
    assert (y["2017-18"]["lfpr"], y["2017-18"]["ur"]) == (49.8, 6.0)
    assert (y["2023-24"]["lfpr"], y["2023-24"]["ur"]) == (60.1, 3.2)
    assert y["2017-18"]["wpr"] == pytest.approx(46.8, abs=0.05)     # PLFS 2017-18 WPR 46.8


def test_every_year_adds_up(analysis):
    for s in analysis["steps"]:
        assert sum(s["parts"].values()) == pytest.approx(s["total"], abs=0.03), s["label"]
    for s in analysis["long_run"]["steps"]:
        assert sum(s["parts"].values()) == pytest.approx(s["total"], abs=0.03), s["label"]
    sm = analysis["summary"]
    assert sm["employment"] + sm["avg"]["productivity"] == pytest.approx(sm["total"], abs=0.02)
