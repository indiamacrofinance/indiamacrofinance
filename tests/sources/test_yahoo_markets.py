"""Yahoo source: only final daily bars are kept."""
import json
from datetime import datetime, timezone

from pipelines.core import Raw
from pipelines.sources.yahoo.markets import SOURCE


def raw(ticker, rows, fetched_utc):
    body = json.dumps({"ticker": ticker, "period": "1mo", "rows": rows}).encode()
    return Raw(body, f"yfinance:{ticker}", fetched_utc, "x", ".json")


def test_today_bar_rules():
    # 2026-10-28 11:00 UTC = 16:30 IST: Indian close is final; futures are still trading.
    t = datetime(2026, 10, 28, 11, 0, tzinfo=timezone.utc)
    rows = [["2026-10-27", 100.123], ["2026-10-28", 101.0]]
    df = SOURCE.parse([raw("^NSEI", rows, t), raw("BZ=F", rows, t)])
    assert set(df[df.series_id == "nifty50_close"].period) == {"2026-10-27", "2026-10-28"}
    assert set(df[df.series_id == "brent_usd"].period) == {"2026-10-27"}
    assert df[df.period == "2026-10-27"].value.iloc[0] == 100.12


def test_before_indian_close():
    t = datetime(2026, 10, 28, 6, 0, tzinfo=timezone.utc)  # 11:30 IST, market open
    df = SOURCE.parse([raw("^NSEI", [["2026-10-27", 1.0], ["2026-10-28", 2.0]], t)])
    assert list(df.period) == ["2026-10-27"]


def fx_raw(rows, hourly, ecb, fetched_utc):
    body = json.dumps({"ticker": "IDR=X", "period": "1mo", "rows": rows,
                       "hourly_last": hourly, "ecb": ecb}).encode()
    return Raw(body, "yfinance:IDR=X", fetched_utc, "x", ".json")


def test_fx_picks_the_candidate_nearer_the_ecb_rate():
    t = datetime(2026, 11, 6, 6, 0, tzinfo=timezone.utc)  # 11:30 IST
    rows = [["2026-10-16", 18020.1], ["2026-11-02", 18113.9], ["2026-11-03", 17472.2], ["2026-11-06", 18132.0]]
    hourly = [["2026-10-16", 17943.0], ["2026-11-03", 18148.0], ["2026-11-06", 18130.0]]
    ecb = {"2026-10-16": 18031.0, "2026-11-03": 18136.7}
    df = SOURCE.parse([fx_raw(rows, hourly, ecb, t)]).set_index("period")
    # 3 Nov: Yahoo's daily close was a bad tick ~3.5% below every hourly price.
    assert df.loc["2026-11-03", "value"] == 18148.0
    assert df.loc["2026-11-03", "note"].startswith("Yahoo Finance, last hourly price")
    # 16 Oct: the hourly bars were frozen at 17,943; the close is nearer the ECB rate.
    assert df.loc["2026-10-16", "value"] == 18020.1
    assert df.loc["2026-10-16", "note"] == "Yahoo Finance close"
    # No ECB rate (2 Nov here; today, before the ECB publishes): the daily close, as before.
    assert df.loc["2026-11-02", "value"] == 18113.9
    assert df.loc["2026-11-06", "value"] == 18132.0
    assert df.loc["2026-11-06", "note"].startswith("Yahoo Finance, live quote at 11:30")


def test_fx_ecb_guard_leaves_out_far_values():
    t = datetime(2026, 11, 6, 6, 0, tzinfo=timezone.utc)
    rows = [["2026-11-04", 17536.1], ["2026-11-05", 17509.2]]
    hourly = [["2026-11-04", 18140.0], ["2026-11-05", 17509.2]]   # 5 Nov: both candidates bad
    ecb = {"2026-11-04": 18129.0, "2026-11-05": 18069.0}
    df = SOURCE.parse([fx_raw(rows, hourly, ecb, t)])
    assert list(df.period) == ["2026-11-04"]    # 5 Nov is 3.1% from the ECB rate: left out
    assert df.value.iloc[0] == 18140.0


def test_weekend_bars_dropped_except_indian_indices():
    # Mon 16 Nov 2026 07:00 IST: Yahoo dated the Monday session of futures and FX on Sun 15 Nov.
    t = datetime(2026, 11, 16, 1, 30, tzinfo=timezone.utc)
    rows = [["2026-11-13", 95.84], ["2026-11-14", 95.9], ["2026-11-15", 94.85]]
    df = SOURCE.parse([raw("BZ=F", rows, t), raw("DX-Y.NYB", rows, t), raw("^NSEI", rows, t),
                       fx_raw(rows, [], {}, t)])
    for sid in ("brent_usd", "dxy_close", "usdidr_close"):
        assert list(df[df.series_id == sid].period) == ["2026-11-13"], sid
    # Indian exchanges do trade on some weekends (Muhurat trading, Sun 8 Nov 2026).
    assert list(df[df.series_id == "nifty50_close"].period) == ["2026-11-13", "2026-11-14", "2026-11-15"]


def test_futures_and_us_bars_provisional_until_new_york_midnight():
    # Issues #65/#67/#68. Fri 4 Dec 2026 07:01 IST = Thu 3 Dec 20:31 in New York: Yahoo's
    # 3 Dec bar is still live (it later moved 89.37 -> 92.94). It is stored (the morning email
    # needs it) but marked provisional; 2 Dec is final.
    rows = [["2026-12-02", 95.33], ["2026-12-03", 90.36], ["2026-12-04", 91.0]]
    early = datetime(2026, 12, 4, 1, 31, tzinfo=timezone.utc)
    df = SOURCE.parse([raw("BZ=F", rows, early), raw("DX-Y.NYB", rows, early)]).set_index("period")
    assert "2026-12-04" not in df.index                       # today (IST): never
    assert set(df.loc["2026-12-02", "note"]) == {"Yahoo Finance close"}
    assert all("provisional" in n for n in df.loc["2026-12-03", "note"])
    # 10:31 IST = 00:01 in New York: Yahoo had not always finalised the bar yet (26 Nov).
    df = SOURCE.parse([raw("GC=F", rows, datetime(2026, 12, 4, 5, 1, tzinfo=timezone.utc))])
    assert "provisional" in df.set_index("period").loc["2026-12-03", "note"]
    # 12:31 IST = 02:01 in New York: final.
    df = SOURCE.parse([raw("BZ=F", rows, datetime(2026, 12, 4, 7, 1, tzinfo=timezone.utc))])
    assert df.set_index("period").loc["2026-12-03", "note"] == "Yahoo Finance close"


def test_provisional_values_raise_no_revision_alert():
    import pandas as pd
    from pipelines.core.validate import revisions
    old = pd.DataFrame({"period": ["2026-12-02", "2026-12-03"], "value": [92.57, 89.37],
                        "note": ["Yahoo Finance close", "Yahoo Finance, provisional: New York session still open"]})
    new = pd.DataFrame({"period": ["2026-12-02", "2026-12-03"], "value": [95.33, 92.94]})
    assert list(revisions(old, new, 1.0).period) == ["2026-12-02"]     # a final value still alerts
    assert len(revisions(old.drop(columns="note"), new, 1.0)) == 2    # no notes: as before


def test_fx_ecb_outage_keeps_stored_days(monkeypatch):
    # Issues #88/#106: on 4 Dec 2026 the ECB API returned 503. Days already stored keep their
    # refereed value instead of flipping back to Yahoo's bad closes; new days are still added.
    import pandas as pd
    from pipelines.sources.yahoo import markets
    monkeypatch.setattr(markets, "load_series", lambda sid, **kw: pd.DataFrame(
        {"period": ["2026-11-04", "2026-12-03"], "value": [18140.0, 18396.0]}))
    t = datetime(2026, 12, 4, 6, 1, tzinfo=timezone.utc)    # 11:31 IST
    rows = [["2026-11-04", 17536.1], ["2026-12-03", 18396.0], ["2026-12-04", 18403.0]]
    body = json.dumps({"ticker": "IDR=X", "period": "1mo", "rows": rows,
                       "hourly_last": [], "ecb": None}).encode()
    df = SOURCE.parse([Raw(body, "yfinance:IDR=X", t, "x", ".json")])
    assert list(df.period) == ["2026-12-04"]        # today's live quote only
    monkeypatch.setattr(markets, "load_series", lambda sid, **kw: pd.DataFrame({"period": []}))
    df = SOURCE.parse([Raw(body, "yfinance:IDR=X", t, "x", ".json")])
    assert list(df.period) == ["2026-11-04", "2026-12-03", "2026-12-04"]   # new days still flow


def test_revisions_of_a_new_series_with_notes():
    import pandas as pd
    from pipelines.core.validate import revisions
    empty = pd.DataFrame(columns=["period", "value", "note"]).astype({"value": float})
    assert revisions(empty, pd.DataFrame({"period": ["2025-01-01"], "value": [1.0]}), 1.0).empty
