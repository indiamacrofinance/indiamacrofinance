"""RBI home page snapshot parser, pinned to the page as read on 2026-10-28."""
from pipelines.sources.rbi.home_rates import SOURCE


def test_parse_snapshot(raw_from):
    df = SOURCE.parse([raw_from("rbi/home_rates/2026-10-28.html")]).set_index("series_id")
    assert df.loc["repo_rate", "value"] == 5.50 and df.loc["repo_rate", "period"] == "2026-10-28"
    assert df.loc["sdf_rate", "value"] == 5.25
    assert df.loc["msf_rate", "value"] == 5.75
    assert df.loc["crr", "value"] == 3.00 and df.loc["slr", "value"] == 18.00
    assert df.loc["usdinr_ref", "value"] == 95.2278 and df.loc["usdinr_ref", "period"] == "2026-10-28"
    assert df.loc["gsec_10y_yield", "value"] == 7.4533
    assert df.loc["gsec_10y_yield", "period"] == "2026-10-27"
    assert "6.94% GS 2036" in df.loc["gsec_10y_yield", "note"]
    assert df.loc["tbill_91d", "value"] == 5.9337
    assert df.loc["sensex_close", "value"] == 73598.67
    assert df.loc["nifty50_close", "value"] == 22749.75
    assert len(df) == len(SOURCE.series_ids)


def test_same_day_rows_are_snapshots_and_raise_no_alert(raw_from):
    # Issues #102-#105: the page changes during the day (MPC decision at 10:00, T-bill auction).
    import pandas as pd
    from pipelines.core.validate import revisions
    df = SOURCE.parse([raw_from("rbi/home_rates/2026-10-28.html")]).set_index("series_id")
    for sid in ("repo_rate", "sdf_rate", "msf_rate", "crr", "slr", "tbill_91d"):
        assert "snapshot of RBI's home page at" in df.loc[sid, "note"], sid
    assert "snapshot" not in df.loc["usdinr_ref", "note"]        # dated by the page itself
    old = pd.DataFrame({"period": ["2026-12-04"], "value": [5.5], "note": [df.loc["repo_rate", "note"]]})
    assert revisions(old, pd.DataFrame({"period": ["2026-12-04"], "value": [6.0]}), 0.1).empty


def test_parse_rebuilt_home_page(raw_from):
    # Saved 2027-01-02. The rebuilt page renders the rates panel client-side;
    # the values and dates are in the embedded <script id="ng-state"> JSON.
    df = SOURCE.parse([raw_from("rbi/home_rates/2027-01-02.html")]).set_index("series_id")
    assert df.loc["repo_rate", "value"] == 6.00 and df.loc["repo_rate", "period"] == "2026-10-28"
    assert df.loc["sdf_rate", "value"] == 5.75   # label is now "Standing Deposit Facility (SDF) Rate"
    assert df.loc["msf_rate", "value"] == 6.25   # label is now "Marginal Standing Facility (MSF) Rate"
    assert df.loc["crr", "value"] == 3.00 and df.loc["slr", "value"] == 18.00
    assert df.loc["usdinr_ref", "value"] == 93.6409 and df.loc["usdinr_ref", "period"] == "2027-01-01"
    assert df.loc["gsec_10y_yield", "value"] == 7.2699
    assert df.loc["gsec_10y_yield", "period"] == "2027-01-01"
    assert "6.94% GS 2036" in df.loc["gsec_10y_yield", "note"]
    assert df.loc["tbill_91d", "value"] == 6.1077
    assert df.loc["sensex_close", "value"] == 82965.33 and df.loc["sensex_close", "period"] == "2027-01-01"
    assert df.loc["nifty50_close", "value"] == 25526.00
    assert len(df) == len(SOURCE.series_ids)
