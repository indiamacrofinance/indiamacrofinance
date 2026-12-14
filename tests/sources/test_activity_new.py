"""UPI (RBI PSI), e-way bills (GST portal) and air traffic (AAI), pinned to real files."""
from pipelines.sources.aai.traffic import SOURCE as AAI
from pipelines.sources.gst.ewaybills import SOURCE as EWB
from pipelines.sources.rbi.payments import SOURCE as PSI


def at(df, sid, period):
    return df[(df.series_id == sid) & (df.period == period)].value.item()


def test_upi_from_psi(raw_from):
    df = PSI.parse([raw_from("rbi/psi_2026-09.xlsx")])
    assert at(df, "upi_volume", "2026-09-01") == 2406.838          # 240,683.80 lakh -> crore
    assert at(df, "upi_value", "2026-09-01") == 29.374             # Rs crore -> lakh crore
    assert at(df, "upi_volume", "2025-09-01") == 1963.3433         # year-earlier column
    assert at(df, "upi_volume", "2026-08-01") == 2450.8958         # previous-month column
    assert len(df) == 6                                            # FY-to-date column skipped


def test_ewaybills_sum_within_and_outgoing(raw_from):
    df = EWB.parse([raw_from("gst/ewb-data-2026-27.xlsx")])
    # Aug 2026: within 90,300,765 + outgoing 46,982,311 = 13.73 crore
    assert at(df, "ewaybills_count", "2026-08-01") == 13.7283
    assert sorted(df.period.unique())[0] == "2026-04-01"
    old = EWB.parse([raw_from("gst/ewb-data-2018-19.xlsx")])        # older header layout
    assert sorted(old.period.unique())[0] == "2018-07-01"
    assert at(old, "ewaybills_count", "2019-03-01") == 5.3426


def test_aai_month_and_year_earlier(raw_from):
    df = AAI.parse([raw_from("aai/TRSep2k_26.pdf")])
    assert at(df, "air_passengers_domestic", "2026-09-01") == 24.0
    assert at(df, "air_passengers_domestic", "2025-09-01") == 25.61
    assert at(df, "air_passengers_international", "2026-09-01") == 6.1
    assert at(df, "air_freight_total", "2026-09-01") == 372.27      # month, not April-to-date


def test_aai_split_digits(raw_from):
    # This PDF prints "5 . 56" and "2 2 0 .70"; the % change on the line is the check.
    df = AAI.parse([raw_from("aai/TRApr2k26.pdf")])
    assert at(df, "air_passengers_international", "2026-04-01") == 5.56
    assert at(df, "air_freight_total", "2026-04-01") == 347.56


def test_aai_report_names_and_months():
    """Since Dec 2026 AAI's page no longer links the reports; names are tried (issue #136)."""
    from datetime import date
    from pipelines.sources.aai.traffic import candidate_names, months_to_try
    # Every name AAI used in 2026 is among the candidates for its month.
    for month, name in [("2026-01-01", "TRJan2k26_0.pdf"), ("2026-03-01", "TRMar2k26_2.pdf"),
                        ("2026-07-01", "TRjul2k26.pdf"), ("2026-09-01", "TRSep2k_26.pdf"),
                        ("2026-10-01", "TROct2k26.pdf"), ("2025-12-01", "TRDec2k25.pdf")]:
        assert name in candidate_names(month)
    assert candidate_names("2026-03-01").index("TRMar2k26_2.pdf") < candidate_names("2026-03-01").index("TRMar2k26.pdf")
    # From the latest month held through last month, across a year end.
    assert months_to_try("2026-10-01", date(2026, 12, 14)) == ["2026-10-01", "2026-11-01"]
    assert months_to_try("2026-11-01", date(2027, 1, 20)) == ["2026-11-01", "2026-12-01"]
    assert len(months_to_try(None, date(2026, 12, 14))) == 12
